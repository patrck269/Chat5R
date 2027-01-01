/* Chat5R link layer: ACK/retry, PING/PONG, duplicate filter, channel access, retry combining.
 * SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r.h"
#ifdef C5R_LR
#include "c5r_lr.h"
#endif
#ifdef C5R_STRD
#include "c5r_strd.h"
#endif

#define ACK_DELAY_MS 250
#define ACK_WAIT_MS 2500
#ifdef C5R_FAST
#define FAST_ACK_DELAY_MS (c5r_trim ? 10 : 30)      /* fast mode (spec 7) */
#define FAST_ACK_WAIT_MS 400
#endif
#ifdef C5R_STRD
#define STRD_ACK_WAIT_MS 500        /* spec 9: an ACK is 0.17 s on air */
#endif
#ifdef C5R_LR
#define LR_ACK_WAIT_MS 6000         /* long range (spec 8): an ACK is 3.4 s on air */
#define LR_SLOTS 8                  /* answers to a broadcast PING: slots of 4 s, none hears the others */
#define LR_SLOT_MS 4000
#endif
/* repeats of a TEXT without an ACK, in the speed it was sent in, each after a random wait */
#define MAX_RETRIES 3
#define QUIET_MS 500                /* clear this long: send at once (not in legacy) */
#define FAST_RETRIES 2
#define LR_RETRIES 1
#define CLEAR_MS 100
#define SLOT_MS 50
#define DUP_N 8
#define DUP_MS 60000UL
/* Broadcast PING: answers start at a random 50 ms step over 5.6 s so that a later starter
 * hears the earlier carrier and defers; an answer that cannot start within 7 s is dropped so
 * it ends inside the sender's 8 s window (a PONG is about 0.65 s on air). */
#define BCAST_STEPS 112
#define BCAST_ANSWER_MS 7000
#define BCAST_WAIT_MS 8000
#define TIME_TOL_MS 5               /* spec 4.1: adopt or answer beyond +-5 ms */
#define HDR_TOL_MS 50               /* header time: answer a sender behind by more than this */
#define HDR_WIN_MS 2000             /* header time: used within +-2 s (16 bits wrap at 65.536 s) */
#define TIME_BOOT_MS 30000UL        /* send one TIME if none heard this long after power-on */
#define RATE_MIN_MS 20000           /* learn the clock rate over at least this span */
#define RATE_SPAN_MAX (1UL << 25)   /* 9.3 h: measure from a new base beyond (32-bit math) */
#define RATE_MAX 8389               /* +-8000 ppm, in units of 2^-20 */
#define RATE_Q_MAX 255900           /* 256 ms steps: rate x q stays within 32 bits (18 h) */
#define RATE_KEEP_MS 300000UL       /* a rate learned over this span is worth keeping */
#define RPT_ANSWER_MS 30000UL       /* repeater mode: drop an ACK/PONG busy this long */
#define ECHO_MS 2000                /* repeater mode: own frame heard back within this = echo */
#define TOD_DAY_MS 86400000UL

enum { O_IDLE, O_ACCESS, O_TX, O_WAIT, O_BACKOFF };
enum { TX_NONE, TX_OUT, TX_RESP };

c5r_call_t c5r_my_call;
uint8_t c5r_my_ssid;
uint16_t c5r_txd_ms = 300;
uint32_t c5r_clock_ofs;
uint8_t c5r_clock_synced;
uint8_t c5r_tod_valid;
uint32_t c5r_rx_ref_ms;
uint8_t c5r_rpt, c5r_rpt_auto;
uint16_t c5r_rpt_delay_ms;
uint16_t c5r_busylim_s[2] = {10, 60};
uint16_t c5r_txd_mode[2] = {300, 700};
#ifdef C5R_FAST
#ifdef C5R_STRD
#define SPD_FIRST C5R_SPD_STRD      /* at power-on, and always for TIME */
#else
#define SPD_FIRST C5R_SPD_FAST
#endif
uint8_t c5r_speed = SPD_FIRST, c5r_tx_speed, c5r_rx_speed;
const char *const C5R_SPD_NAMES[C5R_SPD_N] = {
    "LEGACY",
#ifdef C5R_STRD
    "STRD",
#endif
    "FAST",
#ifdef C5R_LR
    "LR",
#endif
};
#endif
#ifdef ENABLE_C5R_PROBE
uint8_t c5r_trace = 1;
#else
uint8_t c5r_trace;
#endif

static uint32_t now;
static uint8_t next_id;
static uint8_t time_done;           /* a TIME was heard or sent: no power-on TIME */
static uint8_t tx_id;               /* id and local reference instant of our last transmission */
static uint32_t tx_ref;
static uint32_t anchor;             /* local ms of the last TIME received */
static uint32_t base_local, base_shared; /* local and shared ms the rate is measured from */
static int32_t rate;                /* clock rate correction, units of 2^-20 (0.95 ppm) */
static uint32_t tod_ofs;            /* time of day = (shared + tod_ofs) mod 1 day (32-bit wrap) */
static uint8_t tx_active;
static uint8_t txbuf[C5R_MAX_FRAME + 6 + 1]; /* frame + fill, + 1: radios load the FIFO in pairs of 16-bit words */

/* listen before talk: CLEAR_MS of clear channel, then a random 0-7 slots (spec section 4) */
typedef struct {
    uint16_t clear_ms;
    int16_t slot_wait;
} lbt_t;

static struct {
    uint8_t state, tries;
#ifdef C5R_FAST
    uint8_t speed;
#endif
    lbt_t lbt;
    uint32_t t, access_start, wait_start;
    c5r_hdr_t h;
    uint8_t payload[C5R_MAX_PAYLOAD];
} out;

enum { S_NONE, S_BCAST, S_RPT };
static struct {
    uint8_t pending, sense;     /* S_BCAST: broadcast answers; S_RPT: ACK/PONG via a repeater */
#ifdef C5R_FAST
    uint8_t speed;
#endif
    lbt_t lbt;
    uint32_t due, limit, cap;   /* cap: repeater mode never waits past this */
    c5r_hdr_t h;
} resp;

static struct {
    c5r_call_t call;
    uint32_t t;
    uint8_t ssid, id, used;
} dups[DUP_N];
static uint8_t dup_next;

#ifdef C5R_COMBINE
static struct {
    uint8_t valid, ssid, id, len;
    c5r_call_t call;
    uint16_t words[C5R_MAX_WORDS];
    uint8_t fail[(C5R_MAX_WORDS + 7) / 8];
} comb;
#endif

static uint8_t due(uint32_t t)
{
    return (int32_t)(now - t) >= 0;
}

void c5r_link_init(c5r_call_t call, uint8_t ssid)
{
    c5r_my_call = call;
    c5r_my_ssid = ssid;
    memset(&out, 0, sizeof out);
    memset(&resp, 0, sizeof resp);
    memset(dups, 0, sizeof dups);
    tx_active = TX_NONE;
    now = 0;
    time_done = 0;
    c5r_clock_synced = 0;
    c5r_tod_valid = 0;
    rate = 0;
    next_id = (uint8_t)c5r_port_rand();
#ifdef C5R_COMBINE
    comb.valid = 0;
#endif
}

uint8_t c5r_link_busy(void)
{
    return out.state != O_IDLE;
}

#ifdef C5R_FAST
uint8_t c5r_speed_now(void)
{
    return c5r_rpt ? C5R_SPD_LEGACY : c5r_speed;    /* a repeater passes audio, not the carrier */
}

uint8_t c5r_link_fast_wait(void)
{
    return out.state == O_WAIT && out.speed == C5R_SPD_FAST;
}
#endif

static void lbt_reset(lbt_t *l)
{
    l->clear_ms = 0;
    l->slot_wait = -1;
}

/* One tick of listen before talk; returns 1 when the station may transmit now. */
uint8_t c5r_tx_answer;
static uint16_t quiet_ms;           /* nothing on the channel for this long, not even from us */

static uint8_t lbt_step(lbt_t *l, uint16_t ms)
{
    if (c5r_port_channel_busy()) {
        lbt_reset(l);
    } else if (l->slot_wait < 0) {
        l->clear_ms = (uint16_t)(l->clear_ms + ms);
        if (l->clear_ms >= CLEAR_MS)
            l->slot_wait = (int16_t)((c5r_port_rand() & 7) * SLOT_MS);
    } else if (l->slot_wait <= (int16_t)ms) {
        return 1;
    } else {
        l->slot_wait = (int16_t)(l->slot_wait - ms);
    }
    return 0;
}

void c5r_link_set_rpt(uint8_t on)
{
    c5r_rpt = on ? 1 : 0;
    c5r_txd_ms = c5r_txd_mode[c5r_rpt];
}

static void start_access(void)
{
    out.state = O_ACCESS;
    out.access_start = now;
    lbt_reset(&out.lbt);
}

static void finish(uint8_t st, c5r_call_t call, uint8_t ssid)
{
    uint8_t id = out.h.id;
    c5r_tl(12);
    out.state = O_IDLE;
    c5r_port_on_status(st, id, call, ssid);
}

static uint8_t is_cq(c5r_call_t c)
{
    return c5r_call_eq(c, C5R_CALL_CQ);
}

static int queue(const c5r_hdr_t *h, const uint8_t *payload)
{
    if (out.state != O_IDLE)
        return C5R_ERR_QFULL;
    out.h = *h;
    out.h.id = next_id++;
    if (payload)
        memcpy(out.payload, payload, h->len);
    out.tries = 0;
    c5r_tl(1);
#ifdef C5R_FAST
    out.speed = c5r_speed_now();
    if (h->type == C5R_TIME && !c5r_rpt)
        out.speed = SPD_FIRST;          /* whatever the user's choice */
#endif
    start_access();
    return out.h.id;
}

static void fill_src(c5r_hdr_t *h, c5r_call_t dst, uint8_t dst_ssid)
{
    h->src = c5r_my_call;
    h->src_ssid = c5r_my_ssid;
    h->dst = dst;
    h->dst_ssid = dst_ssid;
}

int c5r_link_send(c5r_call_t dst, uint8_t dst_ssid, const char *text)
{
    c5r_hdr_t h;
    if (!dst.hi || dst_ssid > 15)
        return C5R_ERR_BADCALL;
    if (out.state != O_IDLE)
        return C5R_ERR_QFULL;
    memset(&h, 0, sizeof h);
    h.len = c5r_text_encode(text, out.payload, &h.enc); /* the slot is free */
    if (!h.len)
        return C5R_ERR_TOOLONG;
    h.type = C5R_TEXT;
    if (is_cq(dst))
        dst_ssid = 0;
    h.ack_req = !is_cq(dst);
    fill_src(&h, dst, dst_ssid);
    return queue(&h, 0);
}

int c5r_link_ping(c5r_call_t dst, uint8_t dst_ssid)
{
    c5r_hdr_t h;
    if (!dst.hi || dst_ssid > 15)
        return C5R_ERR_BADCALL;
    if (is_cq(dst))
        dst_ssid = 0;
    memset(&h, 0, sizeof h);
    h.type = C5R_PING;
    fill_src(&h, dst, dst_ssid);
    return queue(&h, 0);
}

uint32_t c5r_clock_at(uint32_t local)
{
    int32_t q = (int32_t)(local - anchor) >> 8;     /* 256 ms steps since the anchor */
    if (q > RATE_Q_MAX)
        q = RATE_Q_MAX;
    if (q < -RATE_Q_MAX)
        q = -RATE_Q_MAX;
    return local + c5r_clock_ofs + (uint32_t)((q * rate) >> 12);
}

int16_t c5r_rate_get(void)
{
    return c5r_clock_synced && anchor - base_local >= RATE_KEEP_MS ? (int16_t)rate : 0;
}

void c5r_rate_set(int16_t r)
{
    if (r >= -RATE_MAX && r <= RATE_MAX)
        rate = r;
}

uint32_t c5r_clock(void)
{
    return c5r_clock_at(c5r_port_ms());
}

int c5r_link_time(void)
{
    c5r_hdr_t h;
    memset(&h, 0, sizeof h);
    h.type = C5R_TIME;              /* payload and length are set in build_tx */
    fill_src(&h, C5R_CALL_CQ, 0);
    time_done = 1;
    return queue(&h, 0);
}

/* Time of day in ms at shared time t, from the last one received (spec 4.1): received time of
 * day + (t - received shared time), the difference unsigned 32-bit */
static uint32_t tod_at(uint32_t t)
{
    return (t + tod_ofs) % TOD_DAY_MS;
}

void c5r_tod_set(uint32_t tod, uint32_t shared)
{
    tod_ofs = tod - shared;
    c5r_tod_valid = 1;
}

uint16_t c5r_tod_min(void)
{
    return c5r_tod_valid ? (uint16_t)(tod_at(c5r_clock()) / 60000u) : C5R_TOD_NONE;
}

#ifdef C5R_STRD
#define NAMED_MS 590000UL           /* a short TIME goes out only this soon after a frame with our callsign */
static uint32_t named_ms;
static uint8_t named, tx_short;
#endif

/* Build the frame being sent (tx_active) for a reference instant at local ms `ref`: its header
 * time and, for TIME, the payload carry the shared time receivers hear it at (through a
 * repeater D later). Returns the length with fill. */
static uint16_t build_tx(uint32_t ref)
{
    c5r_hdr_t *h = tx_active == TX_OUT ? &out.h : &resp.h;
    const uint8_t *p = tx_active == TX_OUT ? out.payload : 0;
    uint8_t tp[8];
    tx_ref = ref;
    if (h->type == C5R_TIME && !c5r_clock_synced) {
        /* sending a TIME synchronizes (spec 4.1); no rate yet, so shared = local + offset
         * holds at any instant and the rate can be measured from here */
        base_local = ref;
        base_shared = c5r_clock_at(ref);
        c5r_clock_synced = 1;
    }
    ref = c5r_clock_at(ref) + (c5r_rpt ? c5r_rpt_delay_ms : 0u);
    h->tvalid = c5r_clock_synced;
    h->time = c5r_clock_synced ? (uint16_t)ref : 0;
    if (h->type == C5R_TIME) {
        c5r_put32(tp, ref);
        h->len = 4;
        if (c5r_tod_valid) {            /* with the time of day (spec 4.1) */
            c5r_put32(tp + 4, tod_at(ref));
            h->len = 8;
        }
        p = tp;
    }
#ifdef C5R_LR
    if (c5r_tx_speed == C5R_SPD_LR)
        return c5r_lr_pack(h, p, txbuf);
#endif
#ifdef C5R_STRD
    if (tx_short)
        return c5r_strd_pack_time(ref, c5r_tod_valid ? tod_at(ref) : C5R_STRD_NO_TOD, c5r_my_ssid, txbuf);
    if (c5r_tx_speed == C5R_SPD_STRD)
        return c5r_strd_pack(h, p, txbuf);
#endif
    return c5r_tx_pad(txbuf, c5r_build(h, p, txbuf));
}

void c5r_link_tx_stamp(uint32_t ref)
{
    if (tx_active)
        build_tx(ref);
    else
        tx_ref = ref;
}

static void transmit(uint8_t which)
{
    uint16_t n;
    c5r_tl(2);
    tx_active = which;
    c5r_tx_answer = which == TX_RESP;
    tx_id = which == TX_OUT ? out.h.id : resp.h.id;
#ifdef C5R_FAST
    c5r_tx_speed = which == TX_OUT ? out.speed : resp.speed;
#endif
#ifdef C5R_STRD
    tx_short = which == TX_RESP && resp.h.type == C5R_TIME && c5r_tx_speed == C5R_SPD_STRD && named && now - named_ms < NAMED_MS;
#endif
    n = build_tx(c5r_port_ms() + c5r_txd_ms + C5R_PRE_SYNC_MS);
    if (which == TX_OUT)
        out.state = O_TX;
    else
        resp.pending = 0;
    c5r_port_tx(txbuf, n);
}

void c5r_link_tx_done(void)
{
    uint8_t which = tx_active;
    tx_active = TX_NONE;
    quiet_ms = 0;
#ifdef C5R_STRD
    if (!tx_short) {
        named = 1;
        named_ms = now;
    }
    tx_short = 0;
#endif
#ifdef C5R_FAST
    c5r_tx_speed = C5R_SPD_LEGACY;
#endif
    if (which != TX_OUT || out.state != O_TX)
        return;
    if (!out.h.ack_req && out.h.type != C5R_PING) {     /* TEXT to CQ, TIME */
        finish(C5R_ST_SENT, out.h.dst, out.h.dst_ssid);
        return;
    }
    out.state = O_WAIT;
    out.wait_start = now;
    out.t = now + (is_cq(out.h.dst) ? BCAST_WAIT_MS : ACK_WAIT_MS);
#ifdef C5R_FAST
#ifdef C5R_LR
    if (out.speed == C5R_SPD_LR)
        out.t = now + (is_cq(out.h.dst) ? (LR_SLOTS + 1u) * LR_SLOT_MS : LR_ACK_WAIT_MS);
    else
#endif
    if (out.speed && !is_cq(out.h.dst))
        out.t = now + FAST_ACK_WAIT_MS;
#ifdef C5R_STRD
    if (out.speed == C5R_SPD_STRD && !is_cq(out.h.dst))
        out.t = now + STRD_ACK_WAIT_MS;
#endif
#endif
}

static uint32_t busylim_ms(void)
{
    return (uint32_t)c5r_busylim_s[c5r_rpt] * 1000u;
}

/* On a channel that has been quiet for a while there is nobody to give way to. Not for TIME: stations switched
 * on together send it together. Legacy keeps the waits of section 4, for repeaters. */
static uint8_t at_once(void)
{
#ifdef C5R_FAST
    return c5r_trim && out.speed != C5R_SPD_LEGACY && out.h.type != C5R_TIME && quiet_ms >= QUIET_MS;
#else
    return 0;
#endif
}

static uint8_t retries(void)
{
#ifdef C5R_LR
    if (out.speed == C5R_SPD_LR)
        return LR_RETRIES;
#endif
#ifdef C5R_FAST
    if (out.speed != C5R_SPD_LEGACY)
        return FAST_RETRIES;
#endif
    return MAX_RETRIES;
}

/* Random, so that two stations that sent at the same time do not do it again. Stations in long range may
 * not hear each other's carrier, so there it spans half a message. */
static uint32_t backoff_ms(void)
{
#ifdef C5R_LR
    if (out.speed == C5R_SPD_LR)
        return 500u + c5r_port_rand() % 4001u;
#endif
#ifdef C5R_FAST
    if (out.speed != C5R_SPD_LEGACY)
        return 200u + c5r_port_rand() % 801u;
#endif
    return 500u + c5r_port_rand() % 1001u;
}

void c5r_link_tick(uint16_t ms)
{
    now += ms;
    if (tx_active)
        return;
    if (c5r_port_channel_busy())
        quiet_ms = 0;
    else if (quiet_ms < QUIET_MS)
        quiet_ms = (uint16_t)(quiet_ms + ms);
    if (!time_done && now >= TIME_BOOT_MS && out.state == O_IDLE)
        c5r_link_time();
    /* via a repeater a broadcast answer's window pauses while the channel is busy */
    if (resp.pending && resp.sense == S_BCAST && c5r_rpt && c5r_port_channel_busy() && !due(resp.cap))
        resp.limit += ms;
    if (resp.pending && due(resp.due)) {
        if (resp.sense == S_NONE) {
            transmit(TX_RESP);
            return;
        }
        if (due(resp.limit)) {
            resp.pending = 0;
        } else if (resp.sense == S_RPT) {   /* repeater tails and IDs: listen first (spec 4.2) */
            if (lbt_step(&resp.lbt, ms)) {
                transmit(TX_RESP);
                return;
            }
        } else if (c5r_port_channel_busy()) {   /* someone else is answering: try again after it */
            resp.due = now + CLEAR_MS + (c5r_port_rand() & 7) * SLOT_MS;
        } else {
            transmit(TX_RESP);
            return;
        }
    }
    switch (out.state) {
    case O_ACCESS:
        if ((uint32_t)(now - out.access_start) >= busylim_ms())
            finish(C5R_ST_FAIL_BUSY, out.h.dst, out.h.dst_ssid);
        else if (at_once() || lbt_step(&out.lbt, ms))
            transmit(TX_OUT);
        break;
    case O_WAIT:
        /* via a repeater the wait counts from the end of channel activity (tails, IDs) */
        if (c5r_rpt && c5r_port_channel_busy() && (uint32_t)(now - out.wait_start) < busylim_ms())
            out.t = now + (is_cq(out.h.dst) ? BCAST_WAIT_MS : ACK_WAIT_MS);
        if (due(out.t)) {
            if (out.h.type == C5R_TEXT && out.tries < retries()) {
                out.tries++;
                out.state = O_BACKOFF;
                out.t = now + backoff_ms();
            } else if (is_cq(out.h.dst)) {   /* broadcast PING: answers already reported */
                finish(C5R_ST_SENT, C5R_CALL_CQ, 0);
            } else {
                finish(C5R_ST_FAIL_NOACK, out.h.dst, out.h.dst_ssid);
            }
        }
        break;
    case O_BACKOFF:
        if (due(out.t))
            start_access();
        break;
    default:
        break;
    }
}

#ifdef C5R_FAST
#define RX_SPEED c5r_rx_speed       /* ACK and PONG go out in the speed of what they answer, TIME always in one */
#define TIME_SPEED SPD_FIRST
#else
#define RX_SPEED 0
#define TIME_SPEED 0
#endif

/* bcast: timed like a broadcast PING answer (every station that heard it may answer) */
static void respond(uint8_t type, const c5r_hdr_t *rx, uint8_t bcast, uint8_t speed)
{
    (void)speed;
    memset(&resp.h, 0, sizeof resp.h);
    resp.h.type = type;
    resp.h.id = rx->id;
    fill_src(&resp.h, rx->src, rx->src_ssid);
    resp.sense = bcast ? S_BCAST : c5r_rpt ? S_RPT : S_NONE;
    resp.due = now + ACK_DELAY_MS;
#ifdef C5R_FAST
    resp.speed = C5R_SPD_LEGACY;
#ifdef C5R_STRD
    if ((speed == C5R_SPD_FAST || speed == C5R_SPD_STRD) && !c5r_rpt) {
#else
    if (speed == C5R_SPD_FAST && !c5r_rpt) {
#endif
        resp.speed = speed;
        if (!bcast)
            resp.due = now + FAST_ACK_DELAY_MS;
    }
#endif
    resp.limit = now + BCAST_ANSWER_MS;
#ifdef C5R_LR
    if (speed == C5R_SPD_LR && !c5r_rpt) {
        resp.speed = C5R_SPD_LR;
        if (bcast) {
            resp.due += (uint32_t)((c5r_port_rand() >> 8) % LR_SLOTS) * LR_SLOT_MS;
            resp.limit = resp.due + LR_SLOT_MS / 4u;    /* not into the next slot */
        }
    }
#endif
    resp.cap = now + RPT_ANSWER_MS;
#ifdef C5R_LR
    if (resp.speed == C5R_SPD_LR && bcast)
        ;
    else
#endif
    if (resp.sense == S_BCAST)          /* every station answers: spread the starts */
        resp.due += (uint32_t)(c5r_port_rand() % BCAST_STEPS) * SLOT_MS;
    else
        resp.limit = resp.due + RPT_ANSWER_MS;
    lbt_reset(&resp.lbt);
    resp.pending = 1;
}

/* Our TIME to CQ, timed like a broadcast PING answer (spec 4.1); build_tx sets its length */
static void answer_time(const c5r_hdr_t *h)
{
    respond(C5R_TIME, h, 1, TIME_SPEED);
    resp.h.dst = C5R_CALL_CQ;
    resp.h.dst_ssid = 0;
}

/* Shared time t from a received frame (TIME payload, or header time placed near ours);
 * a sender behind by more than tol is answered with our TIME, timed like a broadcast PING
 * answer (spec 4.1) */
static void clock_rx(uint32_t t, const c5r_hdr_t *h, uint8_t tol)
{
    const uint32_t ref = c5r_rx_ref_ms, since = ref - anchor, span = ref - base_local;
    const int32_t d = (int32_t)(t - c5r_clock_at(ref));
    uint8_t rebase;
    /* measure from a new base at the first sync, after a step no drift explains (above
     * 7800 ppm since the last TIME, + 20 ms), or past the 32-bit span */
    rebase = !c5r_clock_synced || span > RATE_SPAN_MAX || (d > 0 && (uint32_t)d > (since >> 7) + 20);
    /* re-anchor at this reference instant (spec 4.1) */
    c5r_clock_ofs = c5r_clock_at(ref) - ref;
    anchor = ref;
    /* rate = the sender's time against our local clock since the base. A sender behind by
     * more than our own overshoot could explain (5 ms + 244 ppm since the last TIME) teaches
     * nothing: it may have restarted (spec 4.1) */
    if (!rebase && span >= RATE_MIN_MS && d >= -(int32_t)(TIME_TOL_MS + (since >> 12))) {
        const int32_t err = (int32_t)(t - base_shared) - (int32_t)span;
        const uint32_t e = (uint32_t)(err < 0 ? -err : err);
        /* e / span in units of 2^-20; unsigned division only (Cortex-M0 size) */
        rate = e > (span >> 7) ? RATE_MAX : (int32_t)((e << 13) / (span >> 7));
        if (rate > RATE_MAX)
            rate = RATE_MAX;
        if (err < 0)
            rate = -rate;
    }
    if (d > TIME_TOL_MS) {
        c5r_clock_ofs += (uint32_t)d;           /* sender is ahead: adopt */
    } else if (d < -(int32_t)tol) {
        answer_time(h);
    }
    if (rebase) {
        base_local = ref;
        base_shared = ref + c5r_clock_ofs;      /* shared time at ref, as adopted */
    }
    c5r_clock_synced = 1;
    time_done = 1;
}

/* Returns 1 if (call, ssid, id) was seen within 60 s; records it otherwise. */
static uint8_t dup_check(const c5r_hdr_t *h)
{
    uint8_t i;
    for (i = 0; i < DUP_N; i++)
        if (dups[i].used && c5r_call_eq(dups[i].call, h->src) && dups[i].ssid == h->src_ssid &&
            dups[i].id == h->id && (uint32_t)(now - dups[i].t) < DUP_MS)
            return 1;
    dups[dup_next].used = 1;
    dups[dup_next].call = h->src;
    dups[dup_next].ssid = h->src_ssid;
    dups[dup_next].id = h->id;
    dups[dup_next].t = now;
    dup_next = (uint8_t)((dup_next + 1) % DUP_N);
    return 0;
}

static uint8_t from_peer(const c5r_hdr_t *h)
{
    return c5r_call_eq(h->src, out.h.dst) && h->id == out.h.id &&
           (out.h.dst_ssid == C5R_SSID_ANY || h->src_ssid == out.h.dst_ssid);
}

#ifdef C5R_LR
static uint8_t *lr_msg;             /* the long-range or STRD message being handled instead of a frame */
static uint8_t lr_len;

static void on_message(uint8_t *msg, uint8_t n, uint8_t speed)
{
    c5r_rx_speed = speed;
    lr_msg = msg;
    lr_len = n;
    c5r_link_on_frame(0, 0);
    lr_msg = 0;
}

void c5r_link_on_lr(uint8_t *msg, uint8_t n)
{
    on_message(msg, n, C5R_SPD_LR);
}

#ifdef C5R_STRD
void c5r_link_on_strd(uint8_t *msg, uint8_t n)
{
    on_message(msg, n, C5R_SPD_STRD);
}
#endif
#endif

void c5r_link_on_frame(uint8_t *frame, uint16_t len)
{
    c5r_hdr_t h;
    uint8_t hb[C5R_HDR_BYTES];
    uint8_t directed;
    static uint16_t words[C5R_MAX_WORDS];
    static uint8_t fail[(C5R_MAX_WORDS + 7) / 8];
    static uint8_t payload[C5R_MAX_PAYLOAD];
    static char text[C5R_MAX_TEXT + 2];

#ifdef C5R_LR
    if (lr_msg) {
#ifdef C5R_STRD
        const uint8_t k = c5r_rx_speed == C5R_SPD_STRD ? c5r_strd_unpack(lr_msg, lr_len, &h) : c5r_lr_unpack(lr_msg, lr_len, &h);
#else
        const uint8_t k = c5r_lr_unpack(lr_msg, lr_len, &h);
#endif
        if (!k)
            return;
        memcpy(payload, lr_msg + k, h.len);
    } else
#endif
    if (len < C5R_HDR_SPAN || c5r_parse_header(frame, &h, hb))
        return;
#ifndef C5R_NO_TRACE
    if (c5r_trace)
        c5r_line_synct(&h);
#endif
    if (c5r_call_eq(h.src, c5r_my_call) && h.src_ssid == c5r_my_ssid) {
        /* our own frame back through a slow repeater: measure its delay (spec 4.2) */
        if (c5r_rpt && h.id == tx_id && c5r_rx_ref_ms - tx_ref < ECHO_MS)
            c5r_rpt_delay_ms = (uint16_t)(c5r_rx_ref_ms - tx_ref);
        return;
    }
    /* a synchronized sender's header time within +-2 s of ours counts like a TIME frame
     * (spec 4.1); TIME frames use their payload */
    if (h.tvalid && h.type != C5R_TIME) {
        const uint32_t s = c5r_clock_at(c5r_rx_ref_ms);
        const int16_t d = (int16_t)(h.time - (uint16_t)s);
        if (d >= -HDR_WIN_MS && d <= HDR_WIN_MS)
            clock_rx(s + (uint32_t)(int32_t)d, &h, HDR_TOL_MS);
    }
    directed = c5r_call_eq(h.dst, c5r_my_call) && (h.dst_ssid == c5r_my_ssid || h.dst_ssid == C5R_SSID_ANY);
    if (!directed && !is_cq(h.dst))
        return;

    switch (h.type) {
    case C5R_ACK:
        if (directed && out.h.type == C5R_TEXT && (out.state == O_WAIT || out.state == O_BACKOFF) && from_peer(&h))
            finish(C5R_ST_ACK, h.src, h.src_ssid);
        return;
    case C5R_PONG:
        if (!directed || out.h.type != C5R_PING || out.state != O_WAIT)
            return;
        if (is_cq(out.h.dst)) {             /* broadcast: report each answer, keep listening */
            if (h.id == out.h.id)
                c5r_port_on_status(C5R_ST_PONG, h.id, h.src, h.src_ssid);
        } else if (from_peer(&h)) {
            finish(C5R_ST_PONG, h.src, h.src_ssid);
        }
        return;
    case C5R_PING:                      /* directed, or CQ: everyone answers */
        respond(C5R_PONG, &h, is_cq(h.dst), RX_SPEED);
        return;
    case C5R_TEXT:
    case C5R_TIME:
        break;
    default:
        return;
    }

#ifdef C5R_LR
    if (lr_msg) {
        if (!h.len || (h.type != C5R_TEXT && c5r_rx_speed == C5R_SPD_LR))
            return;
    } else
#endif
    if (!h.len || len < c5r_frame_len(h.len))
        return;
    else if (c5r_payload_words(frame, h.len, words, fail) || c5r_payload_check(hb, h.len, words, payload)) {
        if (h.type != C5R_TEXT)
            return;
#ifdef C5R_COMBINE
        uint8_t w, W = (uint8_t)((c5r_frame_len(h.len) - C5R_HDR_SPAN) / 3), ok;
        if (comb.valid && c5r_call_eq(comb.call, h.src) && comb.ssid == h.src_ssid && comb.id == h.id &&
            comb.len == h.len) {
            for (w = 0; w < W; w++)
                if ((fail[w >> 3] >> (w & 7) & 1) && !(comb.fail[w >> 3] >> (w & 7) & 1)) {
                    words[w] = comb.words[w];
                    fail[w >> 3] &= (uint8_t)~(1 << (w & 7));
                }
            ok = 1;
            for (w = 0; w < (W + 7) / 8; w++)
                if (fail[w])
                    ok = 0;
            if (ok && !c5r_payload_check(hb, h.len, words, payload)) {
                comb.valid = 0;
                goto accepted;
            }
            /* keep the best copy of every word */
            for (w = 0; w < W; w++)
                if ((comb.fail[w >> 3] >> (w & 7) & 1) && !(fail[w >> 3] >> (w & 7) & 1)) {
                    comb.words[w] = words[w];
                    comb.fail[w >> 3] &= (uint8_t)~(1 << (w & 7));
                }
            return;
        }
        comb.valid = 1;
        comb.call = h.src;
        comb.ssid = h.src_ssid;
        comb.id = h.id;
        comb.len = h.len;
        memcpy(comb.words, words, sizeof comb.words);
        memcpy(comb.fail, fail, sizeof comb.fail);
#endif
        return;
    }
    if (h.type == C5R_TIME) {
        if (h.len == 4 || h.len == 8) {
            const uint32_t t = c5r_get32(payload);
            clock_rx(t, &h, TIME_TOL_MS);
            if (h.len == 8) {           /* learn the time of day (spec 4.1) */
                c5r_tod_set(c5r_get32(payload + 4), t);
            } else if (c5r_tod_valid && !resp.pending) {
                answer_time(&h);        /* teach it the time of day */
            }
        }
        return;
    }
#ifdef C5R_COMBINE
accepted:
#endif
    if (c5r_text_decode(h.enc, payload, h.len, text) < 0)
        return;
    if (directed && h.ack_req)
        respond(C5R_ACK, &h, 0, RX_SPEED);
    if (!dup_check(&h))
        c5r_port_on_msg(&h, text);
}
