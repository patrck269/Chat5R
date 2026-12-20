/* Chat5R link layer: ACK/retry, PING/PONG, duplicate filter, channel access, retry combining.
 * SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r.h"

#define ACK_DELAY_MS 250
#define ACK_WAIT_MS 2500
#define MAX_RETRIES 3
#define CLEAR_MS 100
#define SLOT_MS 50
#define ACCESS_LIMIT_MS 10000
#define DUP_N 8
#define DUP_MS 60000UL
/* Broadcast PING: answers start at a random 50 ms step over 5.6 s so that a later starter
 * hears the earlier carrier and defers; an answer that cannot start within 7 s is dropped so
 * it ends inside the sender's 8 s window (a PONG is about 0.65 s on air). */
#define BCAST_STEPS 112
#define BCAST_ANSWER_MS 7000
#define BCAST_WAIT_MS 8000

enum { O_IDLE, O_ACCESS, O_TX, O_WAIT, O_BACKOFF };
enum { TX_NONE, TX_OUT, TX_RESP };

c5r_call_t c5r_my_call;
uint8_t c5r_my_ssid;
uint16_t c5r_txd_ms = 300;

static uint32_t now;
static uint8_t next_id;
static uint8_t tx_active;
static uint8_t txbuf[C5R_MAX_FRAME + 6 + 1]; /* frame + fill, + 1: radios load the FIFO in pairs of 16-bit words */

static struct {
    uint8_t state, tries;
    uint16_t clear_ms;
    int16_t slot_wait;
    uint32_t t, access_start;
    c5r_hdr_t h;
    uint8_t payload[C5R_MAX_PAYLOAD];
} out;

static struct {
    uint8_t pending, sense;     /* sense: listen before talk (broadcast PING answers) */
    uint32_t due, limit;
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
    next_id = (uint8_t)c5r_port_rand();
#ifdef C5R_COMBINE
    comb.valid = 0;
#endif
}

uint8_t c5r_link_busy(void)
{
    return out.state != O_IDLE;
}

static void start_access(void)
{
    out.state = O_ACCESS;
    out.access_start = now;
    out.clear_ms = 0;
    out.slot_wait = -1;
}

static void finish(uint8_t st, c5r_call_t call, uint8_t ssid)
{
    uint8_t id = out.h.id;
    out.state = O_IDLE;
    c5r_port_on_status(st, id, call, ssid);
}

static int queue(const c5r_hdr_t *h, const uint8_t *payload)
{
    if (out.state != O_IDLE)
        return C5R_ERR_QFULL;
    out.h = *h;
    out.h.id = next_id++;
    if (h->len)
        memcpy(out.payload, payload, h->len);
    out.tries = 0;
    start_access();
    return out.h.id;
}

static uint8_t is_cq(c5r_call_t c)
{
    return c5r_call_eq(c, C5R_CALL_CQ);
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
    uint8_t payload[C5R_MAX_PAYLOAD];
    if (!dst.hi || dst_ssid > 15)
        return C5R_ERR_BADCALL;
    if (out.state != O_IDLE)
        return C5R_ERR_QFULL;
    memset(&h, 0, sizeof h);
    h.len = c5r_text_encode(text, payload, &h.enc);
    if (!h.len)
        return C5R_ERR_TOOLONG;
    h.type = C5R_TEXT;
    if (is_cq(dst))
        dst_ssid = 0;
    h.ack_req = !is_cq(dst);
    fill_src(&h, dst, dst_ssid);
    return queue(&h, payload);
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

static void transmit(uint8_t which, const c5r_hdr_t *h, const uint8_t *payload)
{
    uint16_t n = c5r_tx_pad(txbuf, c5r_build(h, payload, txbuf));
    tx_active = which;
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
    if (which != TX_OUT || out.state != O_TX)
        return;
    if (out.h.type == C5R_TEXT && !out.h.ack_req) {
        finish(C5R_ST_SENT, out.h.dst, out.h.dst_ssid);
        return;
    }
    out.state = O_WAIT;
    out.t = now + (is_cq(out.h.dst) ? BCAST_WAIT_MS : ACK_WAIT_MS);
}

void c5r_link_tick(uint16_t ms)
{
    now += ms;
    if (tx_active)
        return;
    if (resp.pending && due(resp.due)) {
        if (!resp.sense) {
            transmit(TX_RESP, &resp.h, 0);
            return;
        }
        if (due(resp.limit))
            resp.pending = 0;
        else if (c5r_port_channel_busy())   /* someone else is answering: try again after it */
            resp.due = now + CLEAR_MS + (c5r_port_rand() & 7) * SLOT_MS;
        else {
            transmit(TX_RESP, &resp.h, 0);
            return;
        }
    }
    switch (out.state) {
    case O_ACCESS:
        if ((uint32_t)(now - out.access_start) >= ACCESS_LIMIT_MS) {
            finish(C5R_ST_FAIL_BUSY, out.h.dst, out.h.dst_ssid);
        } else if (c5r_port_channel_busy()) {
            out.clear_ms = 0;
            out.slot_wait = -1;
        } else if (out.slot_wait < 0) {
            out.clear_ms = (uint16_t)(out.clear_ms + ms);
            if (out.clear_ms >= CLEAR_MS)
                out.slot_wait = (int16_t)((c5r_port_rand() & 7) * SLOT_MS);
        } else if (out.slot_wait <= (int16_t)ms) {
            transmit(TX_OUT, &out.h, out.payload);
        } else {
            out.slot_wait = (int16_t)(out.slot_wait - ms);
        }
        break;
    case O_WAIT:
        if (due(out.t)) {
            if (out.h.type == C5R_TEXT && out.tries < MAX_RETRIES) {
                out.tries++;
                out.state = O_BACKOFF;
                out.t = now + 500 + c5r_port_rand() % 1001;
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

static void respond(uint8_t type, const c5r_hdr_t *rx)
{
    memset(&resp.h, 0, sizeof resp.h);
    resp.h.type = type;
    resp.h.id = rx->id;
    fill_src(&resp.h, rx->src, rx->src_ssid);
    resp.sense = is_cq(rx->dst);
    resp.due = now + ACK_DELAY_MS;
    if (resp.sense)                     /* every station answers: spread the starts */
        resp.due += (uint32_t)(c5r_port_rand() % BCAST_STEPS) * SLOT_MS;
    resp.limit = now + BCAST_ANSWER_MS;
    resp.pending = 1;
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

void c5r_link_on_frame(uint8_t *frame, uint16_t len)
{
    c5r_hdr_t h;
    uint8_t hb[C5R_HDR_BYTES];
    uint8_t directed;
    static uint16_t words[C5R_MAX_WORDS];
    static uint8_t fail[(C5R_MAX_WORDS + 7) / 8];
    static uint8_t payload[C5R_MAX_PAYLOAD];
    static char text[C5R_MAX_TEXT + 2];

    if (len < C5R_HDR_SPAN || c5r_parse_header(frame, &h, hb))
        return;
    if (c5r_call_eq(h.src, c5r_my_call) && h.src_ssid == c5r_my_ssid)
        return;
    directed = c5r_call_eq(h.dst, c5r_my_call) && (h.dst_ssid == c5r_my_ssid || h.dst_ssid == C5R_SSID_ANY);
    if (!directed && !is_cq(h.dst))
        return;

    switch (h.type) {
    case C5R_ACK:
        if (directed && out.h.type == C5R_TEXT && (out.state == O_WAIT || out.state == O_BACKOFF) &&
            from_peer(&h))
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
        respond(C5R_PONG, &h);
        return;
    case C5R_TEXT:
        break;
    default:
        return;
    }

    if (!h.len || len < c5r_frame_len(h.len))
        return;
    if (c5r_payload_words(frame, h.len, words, fail) || c5r_payload_check(hb, h.len, words, payload)) {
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
#ifdef C5R_COMBINE
accepted:
#endif
    if (c5r_text_decode(h.enc, payload, h.len, text) < 0)
        return;
    if (directed && h.ack_req)
        respond(C5R_ACK, &h);
    if (!dup_check(&h))
        c5r_port_on_msg(&h, text);
}
