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
#ifndef TIME_EVERY_MS
#define TIME_EVERY_MS 180000UL      /* STRD: a TIME at least this often where others are (spec 4.1) */
#endif
#define TIME_PEER_MS 1800000UL      /* .. others: somebody heard on this channel within this */
#define AUTH_STEP_MS 90000UL        /* unit of the age of a host's time; it ends at C5R_NO_AUTH of them */
#define AUTH_SAME_MS 135000L        /* settings closer together than this count as one: ages are rounded */
#define FAR_MS 2000                 /* the shared clock is never put back further than this */
#define HOUR_MS 3600000L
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
#ifdef C5R_XTAL
static uint8_t crystal;             /* the port counts by a crystal */
#endif
static int32_t rate;                /* clock rate correction, units of 2^-20 (0.95 ppm) */
#ifdef C5R_STRD
static uint32_t rate_span;          /* following a computer's time: measured over this long, a shorter measurement does not replace it */
static uint32_t follow_at, follow_t;    /* the last TIME followed: our clock, its shared time */
#define RATE_SPAN rate_span
#else
#define RATE_SPAN RATE_MIN_MS
#endif
static uint32_t tod_ofs;            /* time of day = (shared + tod_ofs) mod 1 day (32-bit wrap) */
#ifdef C5R_STRD
/* The time a computer set, here (hops 0) or at another station. Local ms, as all times here. */
static struct {
    uint8_t on, src, hops;
    uint32_t since;
    c5r_call_t call;                /* the source's, when it is heard directly and known */
} auth;
static uint32_t doubt;              /* a time of day over an hour away from ours, less the local time; 0: none */
static uint32_t doubt_at;
static uint32_t time_at, time_gap;  /* last time sent or heard; ours goes out this long after it */
static uint32_t peer_at;            /* somebody was heard on this channel */
static uint8_t peers;               /* .. at all */
static c5r_call_t named_call;       /* the last callsign heard with a frame, for short TIMEs */
static uint8_t named_ssid;
uint8_t c5r_time_off;
#endif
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
} comb C5R_SCRATCH;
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
#ifdef C5R_XTAL
    crystal = 0;
#endif
#ifdef C5R_STRD
    memset(&auth, 0, sizeof auth);
    peers = 0;
    doubt = 0;
    rate_span = 0;
    named_call.hi = 0;
#endif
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
#ifdef C5R_DATA
    if (h->type == C5R_FILE)
        out.speed = C5R_SPD_STRD;
#endif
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

#ifdef C5R_DATA
static uint8_t nibble(char c)
{
    return (uint8_t)(c > '9' ? c - 'A' + 10 : c - '0') & 15u;
}

int c5r_link_data(c5r_call_t dst, uint8_t dst_ssid, const char *hex)
{
    c5r_hdr_t h;
    if (out.state != O_IDLE || c5r_rpt)
        return C5R_ERR_QFULL;
    memset(&h, 0, sizeof h);
    for (; hex[0] && hex[1]; hex += 2) {
        if (h.len == C5R_MAX_DATA)
            return C5R_ERR_TOOLONG;
        out.payload[h.len++] = (uint8_t)(nibble(hex[0]) << 4 | nibble(hex[1]));
    }
    h.type = C5R_FILE;
    fill_src(&h, dst, dst_ssid);
    return queue(&h, 0);
}
#endif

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

#ifdef C5R_XTAL
void c5r_clock_crystal(uint8_t on)
{
    const uint32_t local = c5r_port_ms();
    if (crystal == on)
        return;
    crystal = on;
    c5r_clock_ofs = c5r_clock_at(local) - local;    /* no step; what was learned belongs to the other clock */
    anchor = base_local = local;
    base_shared = local + c5r_clock_ofs;
    rate = 0;
#ifdef C5R_STRD
    rate_span = 0;
    follow_at = local - C5R_NO_AUTH * AUTH_STEP_MS;     /* the next one followed starts anew as well */
#endif
}
#endif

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
    tod_ofs = tod + TOD_DAY_MS - shared;        /* a day more: the shared clock may go back a little */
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
uint8_t c5r_tx_time;

static uint8_t auth_on(void)
{
    if (auth.on && c5r_port_ms() - auth.since >= C5R_NO_AUTH * AUTH_STEP_MS)
        auth.on = 0;
    return auth.on;
}

/* rounded up, so that it never grows younger on its way */
static uint8_t auth_age(void)
{
    const uint32_t a = (c5r_port_ms() - auth.since + AUTH_STEP_MS - 1u) / AUTH_STEP_MS;
    return !auth_on() || a >= C5R_NO_AUTH ? C5R_NO_AUTH : (uint8_t)a;
}

/* A time was sent or heard. The next one of ours: a little less than TIME_EVERY_MS from now, with the up to 6 s
 * an answer's start is spread over; sooner from the station with the computer, which the others follow. Else chance
 * has to decide: in a chain of stations that hear only their neighbours everyone must send now and then. */
static void time_seen(void)
{
    time_at = c5r_port_ms();
    time_gap = TIME_EVERY_MS - 8000u - c5r_port_rand() % 10000u - (auth_on() && !auth.hops ? 15000u : 0u);
}

/* The radio was tuned to another channel: nobody has been heard here yet. */
void c5r_link_retuned(void)
{
    peers = 0;
    if (resp.h.type == C5R_TIME)
        resp.pending = 0;
}
#endif

/* Build the frame being sent (tx_active) for a reference instant at local ms `ref`: its header
 * time and, for TIME, the payload carry the shared time receivers hear it at (through a
 * repeater D later). Returns the length with fill. */
static uint16_t build_tx(uint32_t ref)
{
    c5r_hdr_t *h = tx_active == TX_OUT ? &out.h : &resp.h;
    const uint8_t *p = tx_active == TX_OUT ? out.payload : 0;
    uint8_t tp[9];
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
#ifdef C5R_STRD
    /* our TIMEs reach only those nearby: the others would follow a header time they cannot place */
    if (h->type != C5R_TIME && !c5r_rpt && c5r_port_time_low())
        h->tvalid = 0;
#endif
    h->time = h->tvalid ? (uint16_t)ref : 0;
#ifdef C5R_STRD
    if (h->type == C5R_TIME && c5r_tx_speed == C5R_SPD_STRD) {
        c5r_time_t m;
        m.t = ref;
        m.tod = c5r_tod_valid ? tod_at(ref) : C5R_NO_TOD;
        m.age = auth_age();
        m.src = auth.src;
        m.hops = auth.hops;
        h->len = C5R_STRD_TIME;
        c5r_time_pack(&m, c5r_my_ssid, tp);
        if (tx_short) {
            memcpy(txbuf, tp, C5R_STRD_TIME);
            return C5R_STRD_TIME;
        }
        p = tp;
    } else
#endif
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
    if (c5r_tx_speed == C5R_SPD_STRD)
        return c5r_strd_pack(h, p, txbuf);
#endif
    return c5r_tx_pad(txbuf, c5r_build(h, p, txbuf));
}

#ifdef C5R_TEST_BUILD
uint16_t c5r_test_build(uint32_t ref, uint8_t *o)
{
    const uint16_t n = build_tx(ref);
    memcpy(o, txbuf, n);
    return n;
}
#endif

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
    tx_id = which == TX_OUT ? out.h.id : resp.h.id;
#ifdef C5R_FAST
    c5r_tx_speed = which == TX_OUT ? out.speed : resp.speed;
#endif
#ifdef C5R_STRD
    c5r_tx_time = which == TX_RESP ? resp.h.type == C5R_TIME : out.h.type == C5R_TIME ? 2u : 0u;
    tx_short = c5r_tx_time == 1u && c5r_tx_speed == C5R_SPD_STRD && named && now - named_ms < NAMED_MS;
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
    c5r_tx_time = 0;
    if ((which == TX_OUT ? out.h.type : resp.h.type) == C5R_TIME ||
        (c5r_clock_synced && c5r_tx_speed != C5R_SPD_LR && (c5r_tx_speed != C5R_SPD_STRD || txbuf[0] & 1u)))
        time_seen();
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

#ifdef C5R_STRD
static void time_unasked(void);
#endif

static uint32_t busylim_ms(void)
{
    return (uint32_t)c5r_busylim_s[c5r_rpt] * 1000u;
}

/* On a channel that has been quiet for a while there is nobody to give way to. Not for TIME: stations switched
 * on together send it together. Legacy keeps the waits of section 4, for repeaters. */
static uint8_t at_once(void)
{
#ifdef C5R_DATA
    if (out.h.type == C5R_FILE && out.payload[0] & 0x80u)
        return !c5r_port_channel_busy();
#endif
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
#ifdef C5R_STRD
    if (c5r_port_ms() - time_at >= time_gap && !resp.pending && out.state == O_IDLE) {
        time_unasked();
        if (!resp.pending)
            time_seen();                /* not allowed now: this one is left out */
    }
#endif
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
#ifdef C5R_STRD
    /* an ACK or PONG in STRD carries no time: the TIME it replaces follows, as when one is due */
    if (type != C5R_TIME && speed == C5R_SPD_STRD && resp.pending && resp.h.type == C5R_TIME)
        time_gap = 0;
#endif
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
#ifdef C5R_STRD
    if (h->src.hi && !c5r_rpt && c5r_port_time_low()) {     /* not everybody hears ours: after those of the others */
        resp.due += BCAST_ANSWER_MS;
        resp.limit += BCAST_ANSWER_MS;
    }
#endif
}

#ifdef C5R_STRD
/* A TIME nobody on the air has asked for: every TIME_EVERY_MS and when our computer has set the time. Only where somebody
 * is, and where the radio may send by itself; else it is left out, not kept for later. */
static void time_unasked(void)
{
    c5r_hdr_t h;
    if (peers && c5r_port_ms() - peer_at >= TIME_PEER_MS)
        peers = 0;
    if (!peers || c5r_time_off || c5r_rpt || c5r_speed == C5R_SPD_LEGACY || out.state != O_IDLE || resp.pending ||
        !c5r_port_time_ok())
        return;
    memset(&h, 0, sizeof h);
    answer_time(&h);
}
#endif

/* err ms in span ms, in units of 2^-20; unsigned division only (Cortex-M0 size) */
static int32_t rate_of(int32_t err, uint32_t span)
{
    const uint32_t e = (uint32_t)(err < 0 ? -err : err);
    int32_t q = e > (span >> 7) ? RATE_MAX : (int32_t)((e << 13) / (span >> 7));
    if (q > RATE_MAX)
        q = RATE_MAX;
#ifdef C5R_XTAL
    /* another crystal, or a computer's clock with some ms of error on its way here. Further off (120 ppm) it is a station
     * without a crystal, which we have to learn like everybody else */
    if (crystal && e < 12u + (span >> 13))
        q = 0;
#endif
    return err < 0 ? -q : q;
}

/* Set the clock by shared time t at the reference instant. Only forward; with `follow` also back, by FAR_MS at
 * most; with `fresh` the rate is measured anew. Returns how far t is ahead of ours. */
static int32_t clock_set(uint32_t t, uint8_t follow, uint8_t fresh)
{
    const uint32_t ref = c5r_rx_ref_ms, since = ref - anchor, span = ref - base_local;
    const int32_t d = (int32_t)(t - c5r_clock_at(ref)), drift = (int32_t)(since >> (follow ? 6 : 7)) + 20;
    uint8_t rebase;
#ifdef C5R_STRD
    if (follow && ref - follow_at >= C5R_NO_AUTH * AUTH_STEP_MS)
        fresh = 1;                              /* not followed for long: its rate anew */
#endif
    /* measure from a new base at the first sync, after a step no drift explains (above
     * 7800 ppm since the last TIME, + 20 ms, and above 2 s however long ago that was; twice the 7800 where the clock followed may just have
     * been corrected), or past the 32-bit span */
    rebase = fresh || !c5r_clock_synced || span > RATE_SPAN_MAX || d > drift || d > FAR_MS || (follow && d < -drift);
    /* re-anchor at this reference instant (spec 4.1) */
    c5r_clock_ofs = c5r_clock_at(ref) - ref;
    anchor = ref;
#ifdef C5R_STRD
    if (follow) {
        const uint32_t s = ref - follow_at;
        const int32_t e = (int32_t)(t - follow_t - s);
        if (fresh) {
            rate_span = 0;
        } else if (s >= RATE_MIN_MS && (uint32_t)(d < 0 ? -d : d) > 20u + (s >> 10) && (uint32_t)(e < 0 ? -e : e) < 20u + (s >> 7)) {
            /* more than 1000 ppm off: our rate is not the one followed any more, its last two TIMEs show it. (Not our own clock since:
             * that may have gone by others.) */
            rate = rate_of(e, s);
            rate_span = s;
            rebase = 1;
        }
        follow_at = ref;
        follow_t = t;
    }
#endif
    /* rate = the sender's time against our local clock since the base. A sender behind by
     * more than our own overshoot could explain (5 ms + 244 ppm since the last TIME) teaches
     * nothing: it may have restarted (spec 4.1) */
    if (!rebase && span >= RATE_MIN_MS && (!follow || span >= RATE_SPAN) && (follow || d >= -(int32_t)(TIME_TOL_MS + (since >> 12)))) {
        rate = rate_of((int32_t)(t - base_shared) - (int32_t)span, span);
#ifdef C5R_STRD
        if (follow)
            rate_span = span < 600000u ? span : 600000u;
#endif
    }
    if (d > TIME_TOL_MS || follow)
        c5r_clock_ofs += (uint32_t)d;           /* adopt */
    if (rebase) {
        base_local = ref;
        base_shared = ref + c5r_clock_ofs;      /* shared time at ref, as adopted */
    }
    c5r_clock_synced = 1;
    time_done = 1;
#ifdef C5R_STRD
    time_seen();
#endif
    return d;
}

/* Shared time t from a received frame (TIME payload, or header time placed near ours);
 * a sender behind by more than tol is answered with our TIME, timed like a broadcast PING
 * answer (spec 4.1) */
static void clock_rx(uint32_t t, const c5r_hdr_t *h, uint8_t tol)
{
    const int32_t d = clock_set(t, 0, 0);
    if (d < -(int32_t)tol)
        answer_time(h);
#ifdef C5R_STRD
    else if (d > FAR_MS)
        answer_time(h);                         /* pass it on, to those who did not hear it */
    else if (resp.h.type == C5R_TIME)
        resp.pending = 0;                       /* somebody else has said it */
#endif
}

#ifdef C5R_STRD
/* ---- a computer's time (spec 4.1) ---- */

static int32_t tod_diff(uint32_t a, uint32_t b)
{
    const uint32_t d = (a + TOD_DAY_MS - b) % TOD_DAY_MS;
    return d >= TOD_DAY_MS / 2u ? (int32_t)d - (int32_t)TOD_DAY_MS : (int32_t)d;
}

/* We follow a computer's time and hear one that counts less: ours stays. Only a shared clock far ahead is taken,
 * as going back is not possible, and the time of day stays what it was. */
static void clock_keep(uint32_t t, const c5r_hdr_t *h, int32_t tol, uint8_t teach)
{
    const int32_t d = (int32_t)(t - c5r_clock_at(c5r_rx_ref_ms));
    time_seen();
    if (d > FAR_MS) {
        c5r_clock_ofs += (uint32_t)d;
        base_shared += (uint32_t)d;
        tod_ofs -= (uint32_t)d;
    }
    if (d > tol || d < -tol || teach)
        answer_time(h);
    else if (resp.h.type == C5R_TIME)
        resp.pending = 0;
}

static void time_rx(const c5r_time_t *m, const c5r_hdr_t *h)
{
    const uint32_t ref = c5r_rx_ref_ms, since = ref - m->age * AUTH_STEP_MS;
    const uint8_t theirs = m->age < C5R_NO_AUTH, mine = auth_on();
    const int32_t newer = (int32_t)(since - auth.since);
    uint8_t same = 0, follow = theirs;
    if (mine && theirs) {
        if (m->src != auth.src) {
            follow = m->src < auth.src;
        } else {
            same = newer > -AUTH_SAME_MS && newer < AUTH_SAME_MS;
            follow = same ? m->hops < auth.hops : newer > 0;
            same = same && m->hops == auth.hops;
        }
    }
    if (follow) {
        const int32_t d = (int32_t)(m->t - c5r_clock_at(ref));
        if (c5r_tod_valid) {                    /* over an hour off: only if it is said twice */
            const int32_t x = tod_diff(m->tod, tod_at(c5r_clock_at(ref)));
            if (x > HOUR_MS || x < -HOUR_MS) {
                const uint32_t o = (m->tod + TOD_DAY_MS - ref % TOD_DAY_MS) % TOD_DAY_MS | 1u;
                const int32_t y = tod_diff(o, doubt);
                if (!doubt || ref - doubt_at > 60000u || y > 1000 || y < -1000) {
                    doubt = o;
                    doubt_at = ref;
                    answer_time(h);             /* then the source says it again */
                    return;
                }
            }
        }
        doubt = 0;
        if (c5r_clock_synced && d < -FAR_MS) {  /* its shared clock has to come to ours */
            c5r_tod_set(m->tod, c5r_clock_at(ref));
            answer_time(h);
        } else {
            /* another clock to follow, or one not heard for long: its rate anew */
            clock_set(m->t, 1, !auth.since || m->src != auth.src);
            c5r_tod_set(m->tod, m->t);
            if (!mine || m->src != auth.src || d > FAR_MS)
                answer_time(h);                 /* pass it on */
            else if (resp.h.type == C5R_TIME)
                resp.pending = 0;
        }
        auth.on = 1;
        auth.src = m->src;
        auth.hops = m->hops < 3u ? (uint8_t)(m->hops + 1u) : 3u;
        auth.since = since;
        auth.call.hi = 0;
        if (!m->hops) {                         /* from the source itself: its header times count as well */
            if (!is_cq(h->src))
                auth.call = h->src;
            else if (named_ssid == m->src)
                auth.call = named_call;
        }
        time_seen();
    } else if (mine && !same) {
        clock_keep(m->t, h, TIME_TOL_MS, !theirs || m->src != auth.src || newer <= -AUTH_SAME_MS);
    } else {                                    /* nobody's computer, or the same one's at the same distance */
        clock_rx(m->t, h, TIME_TOL_MS);
        if (!mine && m->tod != C5R_NO_TOD)
            c5r_tod_set(m->tod, m->t);          /* learn the time of day */
        else if (!mine && c5r_tod_valid && !resp.pending)
            answer_time(h);                     /* teach it */
    }
}

uint8_t c5r_tod_host(uint32_t tod)
{
    const uint32_t t = c5r_clock();
    const int32_t e = c5r_tod_valid ? tod_diff(tod, tod_at(t)) : HOUR_MS;
    const uint8_t mine = auth_on(), done = time_done;
    if (mine && auth.src < c5r_my_ssid)
        return 0;                               /* another computer's time counts more */
    c5r_rx_ref_ms = c5r_port_ms();
    if (mine && !auth.hops && e <= FAR_MS && e >= -FAR_MS) {
        clock_set(t + (uint32_t)e, 1, 0);       /* a correction: of the shared clock, and its rate */
        /* the others have to learn this clock's rate as we do: at once in the first minutes */
        if (e > 20 || e < -20 || c5r_rx_ref_ms - base_local < 200000u)
            time_unasked();
    } else {
        c5r_tod_set(tod, t);
        clock_set(t, 1, 1);
        time_unasked();
    }
    auth.on = 1;
    auth.src = c5r_my_ssid;
    auth.hops = 0;
    auth.since = c5r_rx_ref_ms;
    time_done = done;                           /* the TIME after power-on is still to come */
    return 1;
}

uint32_t c5r_tod_ms(uint8_t *age, uint8_t *src, uint8_t *hops)
{
    *age = auth_age();
    *src = auth.src;
    *hops = auth.hops;
    return c5r_tod_valid ? tod_at(c5r_clock()) : C5R_NO_TOD;
}
#endif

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

void c5r_link_scratch_lost(void)
{
#ifdef C5R_COMBINE
    comb.valid = 0;
#endif
}

void c5r_link_on_frame(uint8_t *frame, uint16_t len)
{
    c5r_hdr_t h;
    uint8_t hb[C5R_HDR_BYTES];
    uint8_t directed;
    static uint16_t words[C5R_MAX_WORDS] C5R_SCRATCH;
    static uint8_t fail[(C5R_MAX_WORDS + 7) / 8] C5R_SCRATCH;
    static uint8_t payload[C5R_MAX_PAYLOAD] C5R_SCRATCH;
    static char text[C5R_MAX_TEXT + 2] C5R_SCRATCH;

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
#ifdef C5R_STRD
    peers = 1;
    peer_at = c5r_port_ms();
    if (!is_cq(h.src)) {
        named_call = h.src;
        named_ssid = h.src_ssid;
    }
#endif
    /* a synchronized sender's header time within +-2 s of ours counts like a TIME frame
     * (spec 4.1); TIME frames use their payload */
    if (h.tvalid && h.type != C5R_TIME) {
        const uint32_t s = c5r_clock_at(c5r_rx_ref_ms);
        const int16_t d = (int16_t)(h.time - (uint16_t)s);
        if (d >= -HDR_WIN_MS && d <= HDR_WIN_MS) {
            const uint32_t t = s + (uint32_t)(int32_t)d;
#ifdef C5R_STRD
            if (auth_on()) {
                if (auth.hops == 1 && h.src_ssid == auth.src && c5r_call_eq(h.src, auth.call))
                    clock_set(t, 1, 0);         /* the source itself */
                else
                    clock_keep(t, &h, HDR_TOL_MS, 0);
            } else
#endif
            clock_rx(t, &h, HDR_TOL_MS);
        }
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
#ifdef C5R_DATA
    case C5R_FILE:
        if (directed && lr_msg && h.len <= C5R_MAX_DATA)
            c5r_line_data(&h, payload);
        return;
#endif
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
#ifdef C5R_STRD
        if (h.len == C5R_STRD_TIME) {
            c5r_time_t m;
            c5r_time_unpack(payload, &m);
            time_rx(&m, &h);
            return;
        }
        if (auth_on() && (h.len == 4 || h.len == 8)) {     /* from a station that knows nothing of computers' times */
            clock_keep(c5r_get32(payload), &h, TIME_TOL_MS, 0);
            return;
        }
#endif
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
