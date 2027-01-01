/* Host test: C core against spec/vectors.json (build and parse equality with Python),
 * Golay correction, and a link-layer scenario. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "../c5r.h"
#include "../c5r_lr.h"
#include "../c5r_strd.h"
#include "vectors.h"
/* At power-on, and always for TIME */
#ifdef C5R_STRD
#define FIRST C5R_SPD_STRD
#define FIRST_NAME "STRD"
#else
#define FIRST C5R_SPD_FAST
#define FIRST_NAME "FAST"
#endif

static int failures;
#define CHECK(c, ...) do { if (!(c)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* ---- port stubs: record what the core does ---- */
static uint8_t last_tx[C5R_MAX_FRAME + 6];
static uint8_t last_speed;              /* c5r_tx_speed during the last transmission */
static uint16_t last_tx_len;
#ifdef C5R_STRD
static uint8_t last_is_time;            /* c5r_tx_time then */
#endif
static int tx_count, msg_count, status_count, last_status, busy;
static char last_text[128];
static char host_out[4096];
static uint16_t rnd = 1;

static uint32_t local_ms;               /* test clock, advanced by ticks() */
static uint32_t tx_local, stamp_ref;    /* local ms at the last TX; re-stamp TIME at this if set */
void c5r_port_tx(const uint8_t *f, uint16_t n)
{
    tx_local = local_ms;
    if (stamp_ref)
        c5r_link_tx_stamp(stamp_ref);   /* rebuilds the frame f points to */
    last_speed = c5r_tx_speed;
#ifdef C5R_STRD
    last_is_time = c5r_tx_time;
#endif
    memcpy(last_tx, f, n); last_tx_len = n; tx_count++; c5r_link_tx_done();
}
uint8_t c5r_port_channel_busy(void) { return (uint8_t)busy; }
uint16_t c5r_port_rand(void) { rnd = (uint16_t)(rnd * 25173 + 13849); return rnd; }
void c5r_port_on_msg(const c5r_hdr_t *h, const char *t) { (void)h; msg_count++; strcpy(last_text, t); c5r_line_msg(h, t); }
void c5r_port_on_status(uint8_t st, uint8_t id, c5r_call_t call, uint8_t ssid) { status_count++; last_status = st; c5r_line_status(st, id, call, ssid); }
void c5r_port_host_write(const char *s, uint16_t n) { strncat(host_out, s, n); }
void c5r_port_config_changed(void) {}
uint8_t c5r_port_line_cmd(const char *c, const char *a) { (void)c; (void)a; return 0; }
uint32_t c5r_port_ms(void) { return local_ms; }
#ifdef C5R_STRD
static uint8_t time_ok = 1;
uint8_t c5r_port_time_ok(void) { return time_ok; }
static uint8_t time_low;
uint8_t c5r_port_time_low(void) { return time_low; }
#endif

/* Independent of the core's parser: 27-bit fields at header bit offset `at`, MSB first. */
static uint32_t bits27(const uint8_t *b, int at)
{
    uint32_t v = 0;
    int i;
    for (i = at; i < at + 27; i++)
        v = (v << 1) | ((b[i / 8] >> (7 - i % 8)) & 1);
    return v;
}

static void hdr_from_bytes(const uint8_t *b, c5r_hdr_t *h)
{
    memset(h, 0, sizeof *h);
    h->type = (b[0] >> 3) & 7; h->enc = (b[0] >> 1) & 3; h->ack_req = b[0] & 1; h->len = b[1]; h->id = b[2];
    h->src_ssid = b[3] >> 4; h->dst_ssid = b[3] & 15;
    h->src.hi = bits27(b, 32); h->src.lo = bits27(b, 59);
    h->dst.hi = bits27(b, 86); h->dst.lo = bits27(b, 113);
}

static int test_vectors(void)
{
    int i, ok = 0;
    for (i = 0; i < NVECTORS; i++) {
        const vec_t *v = &VECTORS[i];
        c5r_hdr_t h, hp;
        uint8_t out[C5R_MAX_FRAME + 6], frame[C5R_MAX_FRAME], hb[C5R_HDR_BYTES], payload[100], enc, pl[100], fail[9];
        uint16_t words[C5R_MAX_WORDS];
        char text[128];
        int good = 1;
        uint16_t n;

        hdr_from_bytes(v->header, &h);
        h.tvalid = v->tvalid;
        h.time = v->time;
        n = c5r_build(&h, v->payload, out);
        good &= n == v->flen && !memcmp(out, v->frame, n);
        good &= c5r_tx_pad(out, n) == v->txlen && !memcmp(out, v->tx, v->txlen);
        good &= c5r_frame_len(h.len) == v->flen;

        memcpy(frame, v->frame, v->flen);
        good &= c5r_parse_header(frame, &hp, hb) == 0 && !memcmp(hb, v->header, C5R_HDR_BYTES);
        good &= c5r_call_eq(hp.src, h.src) && c5r_call_eq(hp.dst, h.dst) && hp.src_ssid == h.src_ssid &&
                hp.dst_ssid == h.dst_ssid && hp.tvalid == v->tvalid && hp.time == v->time;
        if (h.len) {
            good &= c5r_payload_words(frame, h.len, words, fail) == 0;
            good &= c5r_payload_check(hb, h.len, words, payload) == 0 && !memcmp(payload, v->payload, h.len);
        }
        if (v->text) {
            good &= c5r_text_decode(h.enc, v->payload, h.len, text) == (int)strlen(v->text) && !strcmp(text, v->text);
            if (!v->forced)
                good &= c5r_text_encode(v->text, pl, &enc) == v->plen && enc == h.enc && !memcmp(pl, v->payload, v->plen);
        }
        if (good)
            ok++;
        else
            printf("vector %d mismatch\n", i);
    }
    printf("%d/%d frames match\n", ok, NVECTORS);
    return ok == NVECTORS;
}

static void test_golay(void)
{
    static const uint16_t d[5] = {0x001, 0x800, 0xABC, 0x4B4, 0xFFF};
    static const uint32_t cw[5] = {0x0018EB, 0x800C75, 0xABC23C, 0x4B4ADC, 0xFFFFFF};
    int i, a, b, c, k, bad = 0, four_ok = 0;
    uint16_t out;
    for (i = 0; i < 5; i++)
        CHECK(c5r_golay_enc(d[i]) == cw[i], "golay vector %d", i);
    srand(7);
    for (k = 0; k < 64; k++) {
        uint16_t x = (uint16_t)(rand() & 0xFFF);
        uint32_t w = c5r_golay_enc(x);
        for (a = 0; a < 24; a++) {
            bad += c5r_golay_dec(w ^ (1UL << a), &out) != 1 || out != x;
            for (b = a + 1; b < 24; b++) {
                bad += c5r_golay_dec(w ^ (1UL << a) ^ (1UL << b), &out) != 2 || out != x;
                for (c = b + 1; c < 24; c++)
                    bad += c5r_golay_dec(w ^ (1UL << a) ^ (1UL << b) ^ (1UL << c), &out) != 3 || out != x;
            }
        }
        /* weight-4 errors must be reported, never silently accepted as the original */
        four_ok += c5r_golay_dec(w ^ 0x00000FUL, &out) < 0;
        four_ok += c5r_golay_dec(w ^ 0x810204UL, &out) < 0;
    }
    CHECK(bad == 0, "golay: %d error patterns of weight <= 3 not corrected", bad);
    CHECK(four_ok == 128, "golay: %d/128 weight-4 patterns detected", four_ok);
}

static void test_text(void)
{
    char t[128], r[128];
    uint8_t p[100], enc, n;
    int k, i, bad = 0;
    srand(3);
    for (k = 0; k < 3000; k++) {
        int len = 1 + rand() % 100;
        for (i = 0; i < len; i++)
            t[i] = (char)(0x20 + rand() % 95);
        t[len] = 0;
        n = c5r_text_encode(t, p, &enc);
        bad += !n || c5r_text_decode(enc, p, n, r) != len || strcmp(r, t);
    }
    CHECK(bad == 0, "text round trip: %d failures", bad);
    t[0] = 0;
    CHECK(c5r_text_encode(t, p, &enc) == 0, "empty text accepted");
    CHECK(c5r_text_encode("tab\there", p, &enc) == 0, "control character accepted");
    memset(t, 'a', 101); t[101] = 0;
    CHECK(c5r_text_encode(t, p, &enc) == 0, "101 characters accepted");
}

static void test_addr(void)
{
    static const struct { const char *in, *name; uint8_t ssid; } ok[] = {
        {"N0CALL-5", "N0CALL", 5}, {"N0CALL", "N0CALL", 0}, {"n0call-pc", "N0CALL-PC", 0},
        {"N0CALL-PC-3", "N0CALL-PC", 3}, {"R2-D2", "R2-D2", 0}, {"BOB-12", "BOB", 12},
        {"BOB-12-0", "BOB-12", 0}, {"BOB-016", "BOB-016", 0}, {"ABCDEFGHIJ-15", "ABCDEFGHIJ", 15},
        {"CQ", "CQ", 0}, {"N0CALL-1 text", "N0CALL", 1},
    };
    static const char *const bad[] = {"ABCDEFGHIJK", "ABCDEFGHIJK-1", "BOB-16", "BAD!-1", ""};
    c5r_call_t c, back;
    uint8_t ssid, ssid2, used, i;
    char name[11], addr[C5R_ADDR_MAX];
    for (i = 0; i < sizeof ok / sizeof ok[0]; i++) {
        int r = c5r_addr_parse(ok[i].in, &c, &ssid, &used);
        c5r_call_dec(c, name);
        CHECK(!r && !strcmp(name, ok[i].name) && ssid == ok[i].ssid, "parse %s -> %s-%d", ok[i].in, name, ssid);
        c5r_addr_fmt(c, ssid, addr);   /* what devices display must read back the same */
        CHECK(!c5r_addr_parse(addr, &back, &ssid2, 0) && c5r_call_eq(back, c) && ssid2 == ssid, "round trip %s", addr);
    }
    CHECK(used == 8, "token length stops at the space");
    for (i = 0; i < sizeof bad / sizeof bad[0]; i++)
        CHECK(c5r_addr_parse(bad[i], &c, &ssid, 0) != 0, "accepted %s", bad[i]);
    CHECK(c5r_call_enc("CQ", &c) == 2 && c5r_call_eq(c, C5R_CALL_CQ), "CQ constant");
}

static void ticks(int ms) { while (ms > 0) { local_ms += 10; c5r_link_tick(10); ms -= 10; } }

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16); p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v;
}

/* TIME frame from src-ssid carrying shared time t and, unless ~0, time of day tod (ms);
 * synced: the sender is synchronized */
static uint16_t time_frame_tod(c5r_call_t src, uint8_t ssid, uint32_t t, uint32_t tod, uint8_t synced, uint8_t *f)
{
    c5r_hdr_t h;
    uint8_t p[8];
    put32(p, t);
    put32(p + 4, tod);
    memset(&h, 0, sizeof h);
    h.type = C5R_TIME; h.len = tod == ~0u ? 4 : 8; h.src = src; h.src_ssid = ssid; h.dst = C5R_CALL_CQ;
    h.tvalid = synced;
    h.time = synced ? (uint16_t)t : 0;
    return c5r_build(&h, p, f);
}

/* TIME frame from src-ssid carrying shared time t; synced: the sender is synchronized */
static uint16_t time_frame_s(c5r_call_t src, uint8_t ssid, uint32_t t, uint8_t synced, uint8_t *f)
{
    return time_frame_tod(src, ssid, t, ~0u, synced, f);
}

static uint16_t time_frame(c5r_call_t src, uint8_t ssid, uint32_t t, uint8_t *f)
{
    return time_frame_s(src, ssid, t, 1, f);
}

/* TEXT to CQ from src-ssid whose header carries time `t` (low 16 bits) */
static uint16_t text_frame(c5r_call_t src, uint8_t ssid, uint8_t synced, uint16_t t, uint8_t *f)
{
    c5r_hdr_t h;
    uint8_t p[C5R_MAX_PAYLOAD];
    memset(&h, 0, sizeof h);
    h.type = C5R_TEXT; h.src = src; h.src_ssid = ssid; h.dst = C5R_CALL_CQ; h.id = 77;
    h.len = c5r_text_encode("hi", p, &h.enc);
    h.tvalid = synced;
    h.time = synced ? t : 0;
    return c5r_build(&h, p, f);
}

static uint32_t sent_tod;   /* time of day in the last TIME sent, ~0 if none */

/* Shared time in a transmitted TIME frame (or ~0u if it is not one); sets sent_tod */
static uint32_t sent_time(void)
{
    uint8_t f[C5R_MAX_FRAME], hb[C5R_HDR_BYTES], fail[9], p[8];
    uint16_t words[C5R_MAX_WORDS];
    c5r_hdr_t h;
    memcpy(f, last_tx, last_tx_len);
    sent_tod = ~0u;
#ifdef C5R_STRD
    if (last_speed == C5R_SPD_STRD) {
        const uint8_t k = c5r_strd_unpack(f, (uint8_t)last_tx_len, &h);
        c5r_time_t t;
        if (!k || h.type != C5R_TIME || h.len != C5R_STRD_TIME || !c5r_call_eq(h.dst, C5R_CALL_CQ))
            return ~0u;
        c5r_time_unpack(f + k, &t);
        if (t.tod != C5R_NO_TOD)
            sent_tod = t.tod;
        return t.t;
    } else
#endif
    if (c5r_parse_header(f, &h, hb) || h.type != C5R_TIME || (h.len != 4 && h.len != 8) ||
        !c5r_call_eq(h.dst, C5R_CALL_CQ) ||
        c5r_payload_words(f, h.len, words, fail) || c5r_payload_check(hb, h.len, words, p))
        return ~0u;
    if (h.len == 8)
        sent_tod = (uint32_t)p[4] << 24 | (uint32_t)p[5] << 16 | (uint32_t)p[6] << 8 | p[7];
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static void test_clock(void)
{
    uint8_t f[C5R_MAX_FRAME];
    uint16_t n;
    c5r_call_t me, peer;

    c5r_call_enc("N0CALL", &me);
    c5r_call_enc("W1AW", &peer);
    c5r_link_init(me, 5);
    local_ms = 1000;
    tx_count = 0;
    host_out[0] = 0;

    /* sender 5 s ahead: adopt, transmit nothing */
    c5r_rx_ref_ms = 900;
    n = time_frame(peer, 1, 900 + 5000, f);
    c5r_link_on_frame(f, n);
    CHECK(c5r_clock_ofs == 5000 && c5r_clock_synced, "ahead: offset %u", c5r_clock_ofs);
    ticks(8000);
#ifdef C5R_STRD
    CHECK(tx_count == 1, "a jump is passed on");
    tx_count = 0;
#else
    CHECK(tx_count == 0, "answered a TIME that was ahead");
#endif

    /* within 5 ms either way: no change, no answer */
    c5r_rx_ref_ms = local_ms;
    n = time_frame(peer, 1, local_ms + 5000 + 5, f);
    c5r_link_on_frame(f, n);
    n = time_frame(peer, 1, local_ms + 5000 - 5, f);
    c5r_link_on_frame(f, n);
    ticks(8000);
    CHECK(c5r_clock_ofs == 5000 && tx_count == 0, "tolerance: offset %u, %d tx", c5r_clock_ofs, tx_count);

    /* sender 100 ms behind: answer with our TIME within 7 s, stamped for its own sync end */
    c5r_rx_ref_ms = local_ms;
    n = time_frame(peer, 1, local_ms + 5000 - 100, f);
    c5r_link_on_frame(f, n);
    CHECK(c5r_clock_ofs == 5000, "moved back to a slower clock");
    ticks(7500);
    CHECK(tx_count == 1 && sent_time() == tx_local + c5r_txd_ms + C5R_PRE_SYNC_MS + 5000,
          "answer: %d tx, time %u (tx at %u)", tx_count, sent_time(), tx_local);

    /* across the 32-bit wrap: a sender just past 0 is ahead of one just before it */
    c5r_clock_ofs = 0u - local_ms - 1000u;      /* shared time 1 s before the wrap */
    c5r_rx_ref_ms = local_ms;
    n = time_frame(peer, 1, 500, f);
    c5r_link_on_frame(f, n);
    CHECK(c5r_clock() == 500, "wrap: shared %u", c5r_clock());
    c5r_clock_ofs = 5000;

    /* !CLOCK SYNC: TIME to CQ; a late re-stamp by the port replaces the build-time stamp */
    tx_count = 0;
    stamp_ref = local_ms + 777;
    {
        const char *in = "!CLOCK\n!CLOCK SYNC\n!CLOCK TRACE 1\n!CLOCK FOO\n";
        while (*in)
            c5r_line_rx((uint8_t)*in++);
    }
    ticks(600);
    CHECK(tx_count == 1 && sent_time() == stamp_ref + 5000, "re-stamp: %d tx, time %u", tx_count, sent_time());
    stamp_ref = 0;
    CHECK(strstr(host_out, " 1\r\n!QUEUED ") && strstr(host_out, "!CLOCK ") == host_out, "CLOCK: %s", host_out);
    CHECK(strstr(host_out, "!SENT ") && strstr(host_out, "!OK\r\n!ERR BADCMD"), "CLOCK cmds: %s", host_out);

    /* trace: every received header gives !SYNCT <shared at its end of sync> <from> <id> */
    host_out[0] = 0;
    c5r_rx_ref_ms = 1234;
    n = time_frame(peer, 2, 1234 + 5000, f);
    c5r_link_on_frame(f, n);
    CHECK(!strcmp(host_out, "!SYNCT 6234 W1AW-2 0\r\n"), "SYNCT: %s", host_out);
    c5r_trace = 0;

    /* rate: a sender whose clock runs 1000 ppm faster; two TIMEs 60 s apart teach it */
    c5r_link_init(me, 5);
    c5r_clock_ofs = 0;
    local_ms = 100000;
    c5r_rx_ref_ms = local_ms;
    n = time_frame(peer, 1, 200000, f);             /* first: offset only */
    c5r_link_on_frame(f, n);
    CHECK(c5r_clock_at(local_ms) == 200000, "rate: first offset");
    c5r_rx_ref_ms = local_ms + 60000;
    n = time_frame(peer, 1, 200000 + 60060, f);     /* 60 ms ahead after 60 s */
    c5r_link_on_frame(f, n);
    {
        const uint32_t later = c5r_clock_at(local_ms + 60000 + 600000);
        const int32_t err = (int32_t)(later - (200000u + 60060u + 600600u));
        CHECK(err >= -2 && err <= 2, "rate: error after 10 min %d ms", err);
    }
    /* a sender 175 ms behind (restarted) 5 min later: answered, rate unchanged (learning
     * from it would change the next 10 min by about 350 ms; re-anchoring rounds by 1 ms) */
    {
        const uint32_t before = c5r_clock_at(local_ms + 60000 + 900000) - c5r_clock_at(local_ms + 60000 + 300000);
        int32_t diff;
        c5r_rx_ref_ms = local_ms + 60000 + 300000;
        n = time_frame(peer, 1, c5r_clock_at(c5r_rx_ref_ms) - 175, f);
        c5r_link_on_frame(f, n);
        diff = (int32_t)(c5r_clock_at(local_ms + 60000 + 900000) - c5r_clock_at(local_ms + 60000 + 300000) - before);
        CHECK(diff >= -1 && diff <= 1, "rate: changed by a sender behind, %d ms", diff);
    }
    /* rates up to 8000 ppm are learned as they are, more is cut there; after 5 minutes the rate can
     * be kept, and a station that starts with it is right from the first time on */
    {
        static const int32_t PPM[4] = {466, 4400, 7500, 8200};
        int k;
        for (k = 0; k < 4; k++) {
            const int32_t want = PPM[k] > 8000 ? 8000 : PPM[k];
            uint32_t t = 1000000u, s = 0;
            int32_t r, err;
            c5r_link_init(me, 5);
            c5r_clock_ofs = 0;
            for (s = 0; s <= 330000u; s += 30000u) {
                if (s == 300000u)
                    CHECK(!c5r_rate_get(), "rate offered too early");
                c5r_rx_ref_ms = t + s;
                n = time_frame(peer, 1, 5000000u + s + (uint32_t)((int64_t)s * PPM[k] / 1000000), f);
                c5r_link_on_frame(f, n);
            }
            r = c5r_rate_get();
            err = (int32_t)((int64_t)r * 1000000 / 1048576) - want;
            CHECK(err >= -40 && err <= 40, "rate %d ppm: learned %d ppm off", (int)PPM[k], (int)err);
            c5r_link_init(me, 5);
            c5r_rate_set((int16_t)r);
            CHECK(!c5r_rate_get(), "a rate from before is not a new one");
            c5r_rx_ref_ms = t;
            n = time_frame(peer, 1, 9000000u, f);
            c5r_link_on_frame(f, n);
            err = (int32_t)(c5r_clock_at(t + 100000u) - (9000000u + 100000u + (uint32_t)(want / 10)));
            CHECK(err >= -5 && err <= 5, "kept rate: %d ms off after 100 s", (int)err);
        }
        c5r_link_init(me, 5);
        c5r_rate_set(9000);
        CHECK(c5r_clock_at(200000u) - c5r_clock_at(100000u) == 100000u, "impossible rate refused");
    }
#ifdef C5R_XTAL
    /* the crystal is heard after 4400 ppm were learned: no step, the learned rate is over, and from then on a
     * sender moves the clock, but a small difference teaches no rate */
    {
        const uint16_t dice = rnd;      /* the later tests count on theirs */
        uint32_t a, s;
        int32_t err;
        c5r_link_init(me, 5);
        c5r_clock_ofs = 0;
        for (s = 0; s <= 60000u; s += 30000u) {
            c5r_rx_ref_ms = local_ms - 100000u + s;
            n = time_frame(peer, 1, 5000000u + s + s * 44u / 10000u, f);
            c5r_link_on_frame(f, n);
        }
        a = c5r_clock();
        err = (int32_t)(a - (5000000u + 100000u + 440u));
        CHECK(err >= -5 && err <= 5, "crystal: %d ms off before", (int)err);
        c5r_clock_crystal(1);
        CHECK(c5r_clock() == a, "crystal: a step of %d ms", (int)(c5r_clock() - a));
        CHECK(c5r_clock_at(local_ms + 600000u) == a + 600000u, "crystal: a learned rate is left");
        /* a sender 15 ms ahead after a minute (250 ppm: too much for a crystal, but it may be the stamps) moves the clock and
         * teaches nothing; an old station 4000 ppm fast does teach */
        c5r_rx_ref_ms = local_ms + 60000u;
        n = time_frame(peer, 1, a + 60015u, f);
        c5r_link_on_frame(f, n);
        err = (int32_t)(c5r_clock_at(c5r_rx_ref_ms) - (a + 60015u));
        CHECK(err == 0, "crystal: sender ahead not followed, %d ms", (int)err);
        err = (int32_t)(c5r_clock_at(c5r_rx_ref_ms + 1000000u) - (a + 60015u + 1000000u));
        CHECK(err == 0, "crystal: taught %d ppm", (int)err);
        c5r_link_init(me, 5);
        c5r_clock_ofs = 0;
        c5r_clock_crystal(1);
        for (s = 0; s <= 120000u; s += 30000u) {
            c5r_rx_ref_ms = local_ms + s;
            n = time_frame(peer, 1, 7000000u + s + s / 250u, f);
            c5r_link_on_frame(f, n);
        }
        err = (int32_t)(c5r_clock_at(local_ms + 1120000u) - (7000000u + 1120000u + 1120000u / 250u));
        CHECK(err >= -60 && err <= 60, "crystal: old fast station not learned, %d ms off after 1000 s", (int)err);
        c5r_link_init(me, 5);
        rnd = dice;
    }
#endif
    /* a clock 466 ppm slow, TIMEs 35 s apart stamped 3 ms early or late: measured from the
     * first sync the rate settles (from the previous TIME it stayed ~170 ppm off) */
    c5r_link_init(me, 5);
    c5r_clock_ofs = 0;
    {
        static const int8_t jit[5] = {3, -3, 3, -3, 3};
        uint32_t k, a, b;
        int32_t drift;
        for (k = 0; k < 5; k++) {
            const uint32_t local = 10000 + 35000 * k;
            c5r_rx_ref_ms = local + (uint32_t)(int32_t)jit[k];
            n = time_frame(peer, 1, 1000000 + local + (local * 466 + 500000) / 1000000, f);
            c5r_link_on_frame(f, n);
        }
        /* 80 s on, the shared clock has kept pace with the sender's within 3 ms */
        a = c5r_clock_at(150000);
        b = c5r_clock_at(230000);
        drift = (int32_t)((b - a) - (80000 + (230000u * 466 + 500000) / 1000000 - (150000u * 466 + 500000) / 1000000));
        CHECK(drift >= -3 && drift <= 3, "rate: jittered TIMEs, %d ms off after 80 s", drift);
    }

    /* header time (spec 4.1): a synchronized station follows the header time of any frame */
    c5r_link_init(me, 5);
    c5r_clock_ofs = 0;
    local_ms = 100000;
    c5r_rx_ref_ms = local_ms;
    n = time_frame(peer, 1, 500000, f);             /* synced to the network */
    c5r_link_on_frame(f, n);
    tx_count = 0;
    c5r_rx_ref_ms = local_ms + 1000;
    n = text_frame(peer, 1, 1, (uint16_t)(500000 + 1000 + 40), f);  /* sender 40 ms ahead */
    c5r_link_on_frame(f, n);
    CHECK(c5r_clock_at(local_ms + 1000) == 500000 + 1000 + 40, "header time ahead: %u",
          c5r_clock_at(local_ms + 1000));
    c5r_rx_ref_ms = local_ms + 2000;
    n = text_frame(peer, 1, 1, (uint16_t)(500000 + 2000 + 40 - 45), f); /* 45 ms behind: in tolerance */
    c5r_link_on_frame(f, n);
    ticks(8000);
    CHECK(tx_count == 0 && c5r_clock_at(local_ms - 8000 + 2000) == 500000 + 2040,
          "header time 45 ms behind: %d tx", tx_count);
    c5r_rx_ref_ms = local_ms;
    n = text_frame(peer, 1, 1, (uint16_t)(c5r_clock_at(local_ms) - 60), f);  /* 60 ms behind */
    c5r_link_on_frame(f, n);
    ticks(7500);
    CHECK(tx_count == 1 && sent_time() != ~0u, "header time 60 ms behind: %d tx, no TIME", tx_count);
    /* beyond +-2 s (16 bits wrap at 65.536 s) or from a sender not synchronized: ignored */
    tx_count = 0;
    {
        const uint32_t before = c5r_clock_at(local_ms);
        c5r_rx_ref_ms = local_ms;
        n = text_frame(peer, 1, 1, (uint16_t)(before + 9000), f);
        c5r_link_on_frame(f, n);
        n = text_frame(peer, 1, 0, 0, f);
        c5r_link_on_frame(f, n);
        ticks(7500);
        CHECK(c5r_clock_at(local_ms - 7500) == before && tx_count == 0,
              "header time 9 s off or unsynchronized: used, %d tx", tx_count);
    }
    /* our frames carry the header time: S set once synchronized, low 16 bits of shared time
     * at the (late re-stamped) reference instant */
    tx_count = 0;
    stamp_ref = local_ms + 555;
    c5r_link_send(peer, 1, "hi");
    ticks(600);
    stamp_ref = 0;
    {
        uint8_t g[C5R_MAX_FRAME], hb[C5R_HDR_BYTES];
        c5r_hdr_t q;
        memcpy(g, last_tx, last_tx_len);
        CHECK(tx_count == 1 && !c5r_parse_header(g, &q, hb) && q.tvalid &&
              q.time == (uint16_t)c5r_clock_at(local_ms - 600 + 555), "TX header time %u", q.time);
    }

    /* a station not yet synchronized takes a header time within +-2 s like a TIME frame */
    c5r_link_init(me, 5);
    c5r_clock_ofs = 0;
    local_ms = 5000;
    tx_count = 0;
    c5r_rx_ref_ms = local_ms;
    n = text_frame(peer, 1, 1, (uint16_t)(local_ms + 40), f);
    c5r_link_on_frame(f, n);
    CHECK(c5r_clock_synced && c5r_clock_at(local_ms) == local_ms + 40, "unsynced: header time");

    /* power-on: one TIME after 30 s if none heard, never again */
    c5r_link_init(me, 5);
    c5r_clock_ofs = 0;
    tx_count = 0;
    ticks(29900);
    CHECK(tx_count == 0, "start-up TIME too early");
    ticks(700);
    CHECK(tx_count == 1 && sent_time() != ~0u, "no start-up TIME");
    CHECK(c5r_clock_synced, "sending a TIME did not synchronize");
    CHECK(sent_tod == ~0u && c5r_tod_min() == C5R_TOD_NONE, "time of day without a source");
    ticks(60000);
    CHECK(tx_count == 1, "periodic TIME");

    /* time of day (spec 4.1): learned from an 8-byte TIME, runs with the shared clock, is
     * shown by !CLOCK and taught to a station that sends a 4-byte TIME */
    c5r_rx_ref_ms = local_ms;
    c5r_link_on_frame(f, time_frame_tod(peer, 0, c5r_clock(), 49530000u, 1, f));   /* 13:45:30 */
    CHECK(c5r_tod_min() == 825, "time of day %u", c5r_tod_min());
    ticks(30000);
    CHECK(c5r_tod_min() == 826, "time of day after 30 s %u", c5r_tod_min());
    host_out[0] = 0;
    {
        const char *in = "!CLOCK\n";
        while (*in)
            c5r_line_rx((uint8_t)*in++);
    }
    CHECK(strstr(host_out, " 1 826\r\n") != 0, "!CLOCK: %s", host_out);
    tx_count = 0;
    c5r_rx_ref_ms = local_ms;
    c5r_link_on_frame(f, time_frame_s(peer, 0, c5r_clock(), 1, f));    /* in step, no time of day */
    ticks(8000);
    CHECK(tx_count == 1 && sent_time() != ~0u && sent_tod / 1000 >= 49560 && sent_tod / 1000 <= 49570,
          "TIME answer with time of day: %u tx, tod %u", tx_count, sent_tod);
    tx_count = 0;
    c5r_rx_ref_ms = local_ms;
    c5r_link_on_frame(f, time_frame_tod(peer, 0, c5r_clock(), 1000u, 1, f));
    ticks(8000);
    CHECK(tx_count == 0 && c5r_tod_min() == 0, "8-byte TIME answered, or not adopted: %u", c5r_tod_min());
}

static void test_repeater(void)
{
    uint8_t f[C5R_MAX_FRAME];
    c5r_call_t me, peer;
    uint8_t pssid;
    int k;
    const vec_t *v = &VECTORS[0];   /* N0CALL-0 -> N0CALL-5 "hello" */

    c5r_call_enc("N0CALL", &me);
    c5r_addr_parse("N0CALL-1", &peer, &pssid, 0);
    c5r_link_init(me, 5);
    c5r_trace = 0;
    c5r_rx_ref_ms = local_ms;
    c5r_link_on_frame(f, time_frame(me, 9, c5r_clock(), f));    /* heard a TIME: no start-up TIME */

    /* simplex: the ACK goes at 250 ms even on a busy channel (spec 4) */
    c5r_link_set_rpt(0);
    CHECK(c5r_txd_ms == 300, "simplex lead-in %u", c5r_txd_ms);
    tx_count = 0;
    busy = 1;
    memcpy(f, v->frame, v->flen);
    c5r_link_on_frame(f, v->flen);
    ticks(260);
    CHECK(tx_count == 1, "simplex ACK not at 250 ms");
    busy = 0;

    /* repeater mode: the ACK waits for the repeater's tail/ID, then listens 100 ms + slot */
    c5r_link_set_rpt(1);
    CHECK(c5r_txd_ms == 700, "repeater lead-in %u", c5r_txd_ms);
    tx_count = 0;
    {   /* a new TEXT for us from N0CALL-0 with another id: rebuild vector 0 with id 77 */
        c5r_hdr_t h;
        uint8_t hb[C5R_HDR_BYTES], p[100], enc;
        memcpy(f, v->frame, v->flen);
        c5r_parse_header(f, &h, hb);
        h.id = 77;
        h.len = c5r_text_encode("rpt", p, &enc);
        h.enc = enc;
        k = c5r_build(&h, p, f);
    }
    busy = 1;
    c5r_link_on_frame(f, (uint16_t)k);
    ticks(5000);
    CHECK(tx_count == 0, "repeater: ACK sent while the channel was busy");
    busy = 0;
    ticks(100 + 7 * 50 + 20);
    CHECK(tx_count == 1, "repeater: no ACK after the channel cleared");

    /* repeater mode: a responder whose channel stays busy 30 s drops the answer */
    tx_count = 0;
    memcpy(f, v->frame, v->flen);
    {
        c5r_hdr_t h;
        uint8_t hb[C5R_HDR_BYTES], p[100], enc;
        c5r_parse_header(f, &h, hb);
        h.id = 78;
        h.len = c5r_text_encode("drop", p, &enc);
        h.enc = enc;
        k = c5r_build(&h, p, f);
    }
    busy = 1;
    c5r_link_on_frame(f, (uint16_t)k);
    ticks(31000);
    busy = 0;
    ticks(2000);
    CHECK(tx_count == 0, "repeater: answer not dropped after 30 s busy");

    /* repeater mode: the sender's ACK wait counts from the end of channel activity */
    tx_count = 0;
    CHECK(c5r_link_send(peer, pssid, "wait out the ID") >= 0, "repeater: send refused");
    ticks(600);
    CHECK(tx_count == 1, "repeater: first attempt missing");
    busy = 1;           /* a 15 s repeater ID right after our frame */
    ticks(15000);
    CHECK(tx_count == 1, "repeater: retried during the repeater ID");
    busy = 0;
    ticks(2400);
    CHECK(tx_count == 1, "repeater: retried before 2.5 s of quiet");
    ticks(2500);
    CHECK(tx_count == 2, "repeater: no retry after the quiet wait (%d)", tx_count);
    ticks(20000);       /* let it fail out */

    /* BUSY limit: 60 s in repeater mode (simplex: 10 s, test_link) */
    tx_count = 0;
    busy = 1;
    CHECK(c5r_link_send(C5R_CALL_CQ, 0, "after the chatter") >= 0, "repeater: CQ refused");
    ticks(30000);
    CHECK(last_status != C5R_ST_FAIL_BUSY || tx_count, "repeater: BUSY after 30 s");
    ticks(31000);
    CHECK(last_status == C5R_ST_FAIL_BUSY && tx_count == 0, "repeater: no BUSY after 60 s");
    busy = 0;

    /* D from our own frame heard back (slow repeater), then TIME carries +D */
    stamp_ref = local_ms + 5000;
    CHECK(c5r_link_send(C5R_CALL_CQ, 0, "echo") >= 0, "echo: refused");
    ticks(600);
    CHECK(tx_count == 1, "echo: not sent");
    memcpy(f, last_tx, last_tx_len);
    c5r_rx_ref_ms = stamp_ref + 812;
    c5r_link_on_frame(f, last_tx_len);
    CHECK(c5r_rpt_delay_ms == 812, "echo: D %u", c5r_rpt_delay_ms);
    stamp_ref = 0;
    tx_count = 0;
    c5r_link_time();
    ticks(600);
    CHECK(tx_count == 1 && sent_time() == c5r_clock_at(tx_local + c5r_txd_ms + C5R_PRE_SYNC_MS) + 812,
          "TIME +D: %u", sent_time());

    /* line commands */
    host_out[0] = 0;
    {
        const char *in = "!RPT\n!RPT DELAY 30\n!BUSYLIM 90\n!TXD 800\n!RPT 0\n!RPT\n!BUSYLIM 0\n";
        while (*in)
            c5r_line_rx((uint8_t)*in++);
    }
    CHECK(!strcmp(host_out, "!RPT 1 812\r\n!OK\r\n!OK\r\n!OK\r\n!OK\r\n!RPT 0 30\r\n!ERR BADCMD\r\n"),
          "RPT lines: %s", host_out);
    CHECK(c5r_busylim_s[1] == 90 && c5r_txd_mode[1] == 800 && c5r_txd_ms == 300, "RPT settings");
    c5r_rpt_auto = 1;
    host_out[0] = 0;
    c5r_line_rx('!'); c5r_line_rx('R'); c5r_line_rx('P'); c5r_line_rx('T'); c5r_line_rx(' ');
    c5r_line_rx('1'); c5r_line_rx('\n');
    CHECK(!strcmp(host_out, "!ERR BADCMD\r\n") && !c5r_rpt, "RPT 1 accepted on an auto port");
    c5r_rpt_auto = 0;
    c5r_busylim_s[1] = 60;
    c5r_txd_mode[1] = 700;
    c5r_rpt_delay_ms = 0;
    c5r_link_set_rpt(0);
}

static void test_link(void)
{
    uint8_t f[C5R_MAX_FRAME], hb[C5R_HDR_BYTES];
    c5r_hdr_t h;
    c5r_call_t me, peer;
    uint8_t pssid;
    int id;
    const vec_t *v = &VECTORS[0]; /* N0CALL-0 -> N0CALL-5 "hello" */

    c5r_call_enc("N0CALL", &me);
    c5r_link_init(me, 5);
    /* an in-tolerance TIME: counts as heard, so no start-up TIME disturbs this 36 s scenario */
    c5r_rx_ref_ms = local_ms;
    c5r_link_on_frame(f, time_frame(me, 9, local_ms + c5r_clock_ofs, f));
    memcpy(f, v->frame, v->flen);
    c5r_link_on_frame(f, v->flen);
    CHECK(msg_count == 1 && !strcmp(last_text, "hello"), "message not delivered");
    ticks(200);
    CHECK(tx_count == 0, "ACK sent before 250 ms");
    ticks(60);
    CHECK(tx_count == 1, "no ACK after 250 ms");
    CHECK(!c5r_parse_header(last_tx, &h, hb) && h.type == C5R_ACK && h.id == 1 && c5r_call_eq(h.dst, me) && h.dst_ssid == 0 &&
          h.src_ssid == 5, "bad ACK frame");
    memcpy(f, v->frame, v->flen);
    c5r_link_on_frame(f, v->flen);
    ticks(300);
    CHECK(msg_count == 1 && tx_count == 2, "duplicate: shown again or not re-acknowledged");

    /* frame for another SSID is ignored */
    memcpy(f, VECTORS[2].frame, VECTORS[2].flen); /* N0CALL-5 -> N0CALL-1 */
    c5r_link_on_frame(f, VECTORS[2].flen);
    CHECK(msg_count == 1, "accepted a frame for another SSID");

    /* outgoing with no ACK: 4 transmissions then FAIL NOACK */
    tx_count = 0;
    c5r_addr_parse("N0CALL-1", &peer, &pssid, 0);
    id = c5r_link_send(peer, pssid, "The quick brown fox jumps over the lazy dog.");
    CHECK(id >= 0, "send refused");
    CHECK(c5r_link_send(peer, pssid, "x") == C5R_ERR_QFULL, "second message not refused");
    ticks(20000);
    CHECK(tx_count == 4 && last_status == C5R_ST_FAIL_NOACK, "retries: %d tx, status %d", tx_count, last_status);

    /* outgoing with ACK on the second attempt */
    tx_count = 0;
    id = c5r_link_send(peer, pssid, "ack me");
    ticks(3000);
    CHECK(tx_count == 1, "first attempt missing");
    {
        c5r_hdr_t a;
        uint16_t n;
        memset(&a, 0, sizeof a);
        a.type = C5R_ACK; a.id = (uint8_t)id; a.src = peer; a.src_ssid = pssid; a.dst = me; a.dst_ssid = 5;
        ticks(2000);
        CHECK(tx_count == 2, "retry missing (%d)", tx_count);
        n = c5r_build(&a, 0, f);
        c5r_link_on_frame(f, n);
        CHECK(last_status == C5R_ST_ACK, "ACK not recognised");
    }

    /* busy channel: FAIL BUSY after 10 s */
    tx_count = 0;
    busy = 1;
    id = c5r_link_send(C5R_CALL_CQ, 0, "cq test");
    ticks(10100);
    CHECK(tx_count == 0 && last_status == C5R_ST_FAIL_BUSY, "busy handling");
    busy = 0;
    id = c5r_link_send(C5R_CALL_CQ, 0, "cq test");
    ticks(600);
    CHECK(tx_count == 1 && last_status == C5R_ST_SENT, "CQ not sent once");

    /* line protocol */
    host_out[0] = 0;
    {
        const char *in = "junk!INFO\r\n!SEND N0CALL-1 hi there\n!SEND BAD!CALL x\n!PING N0CALL-1\n!TXD 50\n!ME N0CALL-7\n";
        while (*in)
            c5r_line_rx((uint8_t)*in++);
    }
    CHECK(strstr(host_out, "!INFO Chat5R 2 PC 0.1.0 N0CALL-5\r\n") != 0, "INFO: %s", host_out);
    CHECK(strstr(host_out, "!QUEUED ") != 0, "QUEUED missing");
    CHECK(strstr(host_out, "!ERR BADCALL") != 0, "BADCALL missing");
    CHECK(strstr(host_out, "!ERR QFULL") != 0, "QFULL missing");
    CHECK(strstr(host_out, "!ERR BADCMD") != 0, "TXD range");
    CHECK(c5r_my_ssid == 7, "ME not applied");
}

#ifdef C5R_COMBINE
/* Flip 4 bits of payload codeword w (uncorrectable) in a whitened frame. */
static void kill_word(uint8_t *f, uint16_t flen, uint8_t w)
{
    uint8_t W = (uint8_t)((flen - C5R_HDR_SPAN) / 3), b;
    for (b = 0; b < 4; b++) {
        uint16_t p = (uint16_t)(b * 5) * W + w;
        f[C5R_HDR_SPAN + (p >> 3)] ^= (uint8_t)(0x80 >> (p & 7));
    }
}

static void test_combine(void)
{
    /* Two copies of the same TEXT, each with different words destroyed: neither decodes
     * alone, together they do. */
    const vec_t *v = &VECTORS[3]; /* N0CALL-0 -> N0CALL-1, 44 characters */
    uint8_t a[C5R_MAX_FRAME], b[C5R_MAX_FRAME];
    int before;
    uint8_t w;
    c5r_call_t me;
    c5r_call_enc("N0CALL", &me);
    c5r_link_init(me, 1);
    before = msg_count;
    memcpy(a, v->frame, v->flen);
    memcpy(b, v->frame, v->flen);
    for (w = 0; w < 6; w++) {
        kill_word(a, v->flen, w);
        kill_word(b, v->flen, (uint8_t)(w + 6));
    }
    c5r_link_on_frame(a, v->flen);
    CHECK(msg_count == before, "damaged copy A decoded alone");
    c5r_link_on_frame(b, v->flen);
    CHECK(msg_count == before + 1 && !strcmp(last_text, "The quick brown fox jumps over the lazy dog."),
          "combining failed");
}
#endif

static void host(const char *p)
{
    host_out[0] = 0;
    while (*p) c5r_line_rx((uint8_t)*p++);
}

static void reply(uint8_t type, c5r_call_t from, uint8_t id, uint8_t speed)
{
    c5r_hdr_t h;
    uint8_t f[C5R_MAX_FRAME];
    uint16_t n;
    memset(&h, 0, sizeof h);
    h.type = type; h.src = from; h.src_ssid = 5; h.dst = c5r_my_call; h.dst_ssid = c5r_my_ssid;
    h.id = id;
    n = c5r_build(&h, 0, f);
    c5r_rx_speed = speed;
    c5r_link_on_frame(f, n);
}

/* ADC samples of a message: tones above the channel centre, noise, carrier and clock error */
static uint8_t lr_air(c5r_lr_in_t *in, c5r_lr_rx_t *r, const char *tones, double amp, double hz, double ppm, uint8_t *out)
{
    const double sym = C5R_LR_ADC_HZ / 40.0 * (1 + ppm * 1e-6);
    const long n = (long)(strlen(tones) * sym);
    double ph = 0;
    uint16_t b[64];
    uint8_t got = 0, k;
    long i;
    int j;
    for (i = -9000; i < n + 9000; i += 64) {      /* 0.44 s of noise before and after */
        for (j = 0; j < 64; j++) {
            double x = 2070;
            if (i + j >= 0 && i + j < n) {
                ph += 6.283185307179586 * (C5R_LR_CENTER_HZ + hz + (tones[(long)((i + j) / sym)] - '0' - 3.5) * 40) / C5R_LR_ADC_HZ;
                x += amp * sin(ph);
            }
            for (k = 0; k < 6; k++)
                x += (rand() % 101 - 50) * 0.8;         /* sigma 57 */
            b[j] = (uint16_t)(x < 0 ? 0 : x > 4095 ? 4095 : x);
        }
        c5r_lr_in(in, b, 64);
        if ((k = c5r_lr_rx(r, in, out)) != 0)
            got = k;
    }
    return got;
}

/* Long range (spec 8): message bytes and tones equal Python's, and the receiver reads them */
static void test_lr_codec(void)
{
    static c5r_lr_in_t in;
    static c5r_lr_rx_t r;
    int i;
    srand(3);
    c5r_lr_in_init(&in);
    c5r_lr_rx_init(&r, &in);
    for (i = 0; i < NLRVECTORS; i++) {
        const lr_vec_t *v = &LR_VECTORS[i];
        c5r_hdr_t h, g;
        uint8_t pl[C5R_MAX_PAYLOAD], m[C5R_LR_MAX + 3], out[C5R_LR_MAX + 2], n;
        uint16_t k, bad = 0, ns;
        memset(&h, 0, sizeof h);
        h.type = v->type; h.id = v->id; h.src_ssid = v->src_ssid; h.dst_ssid = v->dst_ssid;
        c5r_call_enc(v->src, &h.src);
        c5r_call_enc(v->dst, &h.dst);
        if (v->text) {
            h.len = c5r_text_encode(v->text, pl, &h.enc);
            h.ack_req = !c5r_call_eq(h.dst, C5R_CALL_CQ);
        }
        n = c5r_lr_pack(&h, pl, m);
        CHECK(n == v->len && !memcmp(m, v->msg, n), "long-range message %d", i);
        k = c5r_lr_unpack(m, n, &g);
        CHECK(k == n - h.len && g.type == h.type && g.enc == h.enc && g.ack_req == h.ack_req && g.id == h.id && g.len == h.len &&
              g.src_ssid == h.src_ssid && g.dst_ssid == h.dst_ssid && c5r_call_eq(g.src, h.src) && c5r_call_eq(g.dst, h.dst),
              "long-range unpack %d", i);
        ns = c5r_lr_prepare(m, n);
        for (k = 0; k < ns; k++)
            bad += c5r_lr_tone(m, n, k) != v->tones[k] - '0';
        CHECK(ns == strlen(v->tones) && !bad, "long-range tones %d: %d wrong", i, bad);
        CHECK(lr_air(&in, &r, v->tones, 20, i * 60 - 200, i * 800 - 3000, out) == n && !memcmp(out, m, n), "weak, message %d", i);
        CHECK(lr_air(&in, &r, v->tones, 1500, 200 - i * 60, 0, out) == n && !memcmp(out, m, n), "strong, message %d", i);
    }
    /* a start whose message never comes: the receiver is free again before 3 s are over */
    {
        char part[C5R_LR_HEAD + 1];
        uint8_t out[C5R_LR_MAX + 2];
        int k;
        memcpy(part, LR_VECTORS[4].tones, C5R_LR_HEAD);         /* the longest message, 15 s */
        part[C5R_LR_HEAD] = 0;
        lr_air(&in, &r, part, 1500, 0, 0, out);
        CHECK(c5r_lr_receiving(&r), "waits for the message");
        for (k = 0; k < 7; k++)
            lr_air(&in, &r, "", 0, 0, 0, out);                  /* 0.88 s of noise each */
        CHECK(!c5r_lr_receiving(&r), "gives up");
        CHECK(lr_air(&in, &r, LR_VECTORS[1].tones, 20, 100, 1000, out) == LR_VECTORS[1].len, "hears the next one");
    }
}

/* A strong signal is told from voice and data within 50 ms, from a steady carrier beside the channel in 90 */
static void test_lr_hold(void)
{
    static c5r_lr_in_t in;
    static c5r_lr_rx_t r;
    int c, i, j, k;
    for (c = 0; c < 6; c++) {
        double ph = 0;
        uint16_t b[64];
        uint8_t s;
        c5r_lr_in_init(&in);
        c5r_lr_rx_init(&r, &in);
        for (i = 0; i < 40; i++) {              /* 125 ms */
            for (j = 0; j < 64; j++) {
                const double t = (i * 64 + j) / (double)C5R_LR_ADC_HZ;
                const double hz = c == 0 ? 1440 - 140 + 40 * ((int)(t * 40) * 3 % 8) : c == 1 ? 1440 + 140 + 250 : c == 2 ? 0 : c == 3 ? 300 :
                    c == 4 ? 800 * sin(6.2832 * 100 * t) : 3000 * sin(6.2832 * 700 * t);
                ph += 6.283185307179586 * hz / C5R_LR_ADC_HZ;
                b[j] = (uint16_t)(2060 + 800 * cos(ph) + rand() % 41);
            }
            c5r_lr_in(&in, b, 64);
        }
        CHECK(c5r_lr_hold(&r, &in, 5, &s) == (c < 2), "50 ms, signal %d: %u", c, s);
        CHECK(c < 2 ? s >= 60 : s < 24, "one tone, signal %d: %u", c, s);
        CHECK(c5r_lr_hold(&r, &in, 10, &s) == (c == 0), "100 ms, signal %d", c);
        CHECK(!c5r_lr_hold(&r, &in, 40, &s), "0.4 s without a start, signal %d", c);
    }
    /* Just strong enough to open the squelch, 32 dB-Hz: noise has more power than the message. The speaker must wait
     * at every tick until the message is recognized. */
    for (c = 0, k = 0; c < 40; c++) {
        double ph = 0;
        uint16_t b[32];
        uint8_t s, o[C5R_LR_MAX + 2], held = 1;
        int next = 1024;                        /* the squelch opens after 50 ms */
        c5r_lr_in_init(&in);
        c5r_lr_rx_init(&r, &in);
        for (i = -6144; i < 20480 && held && r.state != 2; i += 32) {      /* 0.3 s of noise first */
            for (j = 0; j < 32; j++) {
                double noise = -6;
                int q;
                for (q = 0; q < 12; q++)
                    noise += rand() / (double)RAND_MAX;
                if (i >= 0)
                    ph += 6.283185307179586 * (C5R_LR_CENTER_HZ - 140 + 40 * (LR_VECTORS[1].tones[(i + j) / 512] - '0')) / C5R_LR_ADC_HZ;
                b[j] = (uint16_t)(2060 + (i >= 0 ? 240 * cos(ph) : 0) + 432 * noise);
            }
            c5r_lr_in(&in, b, 32);
            c5r_lr_rx(&r, &in, o);
            if (i >= next) {
                held = c5r_lr_hold(&r, &in, (uint8_t)((next - 1024) / 205), &s);
                next += 205;
            }
        }
        k += held && r.state == 2;
    }
    CHECK(k >= 37, "weak message held %d times of 40", k);
    /* a steady strong carrier is not a message, and where one would hold the speaker not even its start */
    for (c = 900; c < 2000; c += 20) {
        double ph = 0;
        uint16_t b[64], got = 0;
        uint8_t o[C5R_LR_MAX + 2];
        c5r_lr_in_init(&in);
        c5r_lr_rx_init(&r, &in);
        for (i = 0; i < 640; i++) {             /* 2 s */
            for (j = 0; j < 64; j++) {
                ph += 6.283185307179586 * c / C5R_LR_ADC_HZ;
                b[j] = (uint16_t)(2060 + 800 * cos(ph) + rand() % 41);
            }
            c5r_lr_in(&in, b, 64);
            c5r_lr_rx(&r, &in, o);
            got |= c >= 1000 && c <= 1880 ? r.state : c5r_lr_receiving(&r);
        }
        CHECK(!got, "carrier %d Hz off", c);
    }
}

static void lr_reply(uint8_t type, c5r_call_t from, uint8_t id, c5r_call_t to, uint8_t ssid)
{
    c5r_hdr_t h;
    uint8_t m[C5R_LR_MAX + 3];
    memset(&h, 0, sizeof h);
    h.type = type; h.src = from; h.src_ssid = 5; h.dst = to; h.dst_ssid = ssid; h.id = id;
    c5r_link_on_lr(m, c5r_lr_pack(&h, 0, m));
}

static void test_long_range(void)
{
    c5r_call_t me, peer;
    c5r_hdr_t h;
    uint8_t m[C5R_LR_MAX + 3], pl[C5R_MAX_PAYLOAD];
    int id, k, slots = 0;

    c5r_call_enc("N0CALL", &me);
    c5r_call_enc("W1AW", &peer);
    c5r_link_set_rpt(0);
    c5r_link_init(me, 1);
    c5r_clock_synced = 1;
    tx_count = status_count = 0;
    host("!SPEED lr\n");
    CHECK(c5r_speed == C5R_SPD_LR && !strcmp(host_out, "!SPEED LR\r\n"), "!SPEED: %s", host_out);

    id = c5r_link_send(peer, 5, "far away");
    ticks(600);
    CHECK(tx_count == 1 && last_speed == C5R_SPD_LR && c5r_lr_unpack(last_tx, (uint8_t)last_tx_len, &h) && h.id == (uint8_t)id &&
          h.ack_req && !c5r_link_fast_wait(), "LR TEXT");
    ticks(4000);
    lr_reply(C5R_ACK, peer, (uint8_t)id, me, 1);
    CHECK(status_count == 1 && last_status == C5R_ST_ACK, "LR ACK");
    /* no answer: the same message once more in long range */
    c5r_link_init(me, 1);               /* or the TIME 30 s after the start comes in between */
    id = c5r_link_send(peer, 5, "nobody there");
    ticks(1000);
    CHECK(tx_count == 2 && last_speed == C5R_SPD_LR, "LR again");
    ticks(5500);
    CHECK(tx_count == 2, "it waits 6 s for the ACK: %d", tx_count);
    ticks(5500);
    CHECK(tx_count == 3 && last_speed == C5R_SPD_LR && c5r_lr_unpack(last_tx, (uint8_t)last_tx_len, &h) && h.id == (uint8_t)id,
          "long-range repeat: %d", tx_count);
    ticks(15000);
    CHECK(tx_count == 3 && last_status == C5R_ST_FAIL_NOACK, "then it gives up: %d", tx_count);
    c5r_link_init(me, 1);
    c5r_link_ping(peer, 5);
    ticks(15000);
    CHECK(tx_count == 4 && last_speed == C5R_SPD_LR && last_status == C5R_ST_FAIL_NOACK, "LR PING, once: %d", tx_count);
    tx_count = 3;
    c5r_link_send(C5R_CALL_CQ, 0, "far away");
    ticks(1000);
    CHECK(tx_count == 4 && last_speed == C5R_SPD_LR && last_status == C5R_ST_SENT, "LR CQ");
    c5r_link_time();
    ticks(1000);
    CHECK(tx_count == 5 && last_speed == FIRST, "TIME is always sent " FIRST_NAME);

    /* received: shown once, acknowledged in LR */
    memset(&h, 0, sizeof h);
    h.type = C5R_TEXT; h.ack_req = 1; h.src = peer; h.src_ssid = 5; h.dst = me; h.dst_ssid = 1; h.id = 9;
    h.len = c5r_text_encode("hello from afar", pl, &h.enc);
    c5r_speed = C5R_SPD_FAST;
    msg_count = 0;
    for (k = 0; k < 2; k++) {
        c5r_link_on_lr(m, c5r_lr_pack(&h, pl, m));
        ticks(300);
        CHECK(tx_count == 6 + k && last_speed == C5R_SPD_LR && msg_count == 1 && !strcmp(last_text, "hello from afar"), "LR in %d", k);
    }
    /* broadcast PING: slots of 4 s */
    for (k = 0; k < 60; k++) {
        uint32_t t = 0;
        c5r_link_init(me, 1);
        tx_count = 0;
        lr_reply(C5R_PING, peer, (uint8_t)k, C5R_CALL_CQ, 0);
        while (!tx_count && t < 40000) {
            ticks(10);
            t += 10;
        }
        CHECK(last_speed == C5R_SPD_LR && (t - 250) % 4000 <= 10 && t < 29000, "LR PONG after %u ms", (unsigned)t);
        slots |= 1 << (t - 250) / 4000;
    }
    CHECK(slots == 255, "all slots used: %x", slots);
    c5r_speed = C5R_SPD_LEGACY;
}

/* "!CLOCK TOD <ms>" (spec 4.1, 5): the time of day from the host; nothing else changes */
static void test_clock_tod(void)
{
    static const char *const BAD[] = {
#ifndef C5R_STRD
                                      "!CLOCK TOD\n", "!CLOCK TOD \n",
#endif
                                      "!CLOCK TOD 86400000\n", "!CLOCK TOD x\n",
                                      "!CLOCK TOD 12x\n", "!CLOCK TOD -1\n", "!CLOCK TOD 99999999999\n"};
    c5r_call_t me, peer;
    c5r_hdr_t h;
    uint8_t f[C5R_MAX_FRAME], tp[8];
    uint32_t before;
    unsigned i;

    c5r_call_enc("N0CALL", &me);
    c5r_call_enc("W1AW", &peer);
    c5r_link_init(me, 1);
    c5r_link_set_rpt(0);
    busy = 0;
    tx_count = 0;
    for (i = 0; i < sizeof BAD / sizeof *BAD; i++) {
        host(BAD[i]);
        CHECK(!strcmp(host_out, "!ERR BADCMD\r\n") && !c5r_tod_valid, "bad time of day %u: %s", i, host_out);
    }
    before = c5r_clock();
    host("!CLOCK TOD 0\n");
    CHECK(!strcmp(host_out, "!OK\r\n") && c5r_tod_min() == 0, "midnight: %s %u", host_out, c5r_tod_min());
    host("!clock tod 86399999\n");
    CHECK(!strcmp(host_out, "!OK\r\n") && c5r_tod_min() == 1439, "last ms of the day");
#ifdef C5R_STRD
    CHECK(c5r_clock() == before - 1u && c5r_clock_synced, "the shared clock follows a small correction");
#else
    CHECK(c5r_clock() == before && !c5r_clock_synced, "the shared clock stays");
#endif
    ticks(10);
    CHECK(c5r_tod_min() == 0, "past midnight");
    ticks(60000 - 20);
    CHECK(c5r_tod_min() == 0, "00:00:59.98");
    ticks(20);
    CHECK(c5r_tod_min() == 1, "00:01");
    CHECK(tx_count == 1 && last_tx_len == (FIRST == C5R_SPD_FAST ? 70 : 19), "only the power-on TIME, with the time of day: %d, %u bytes",
          tx_count, last_tx_len);

    /* a TIME frame with a time of day replaces it */
    memset(&h, 0, sizeof h);
    h.type = C5R_TIME; h.src = peer; h.src_ssid = 5; h.dst = C5R_CALL_CQ; h.len = 8; h.tvalid = 1;
    put32(tp, c5r_clock());
    put32(tp + 4, 3600000u);
    c5r_rx_ref_ms = c5r_port_ms();
    c5r_link_on_frame(f, c5r_build(&h, tp, f));
#ifdef C5R_STRD
    CHECK(c5r_tod_min() == 1, "not while our own computer's time counts");
    ticks(700000);
    put32(tp, c5r_clock());
    c5r_rx_ref_ms = c5r_port_ms();
    c5r_link_on_frame(f, c5r_build(&h, tp, f));
#endif
    CHECK(c5r_tod_min() == 60, "01:00 from the air");
}

static void next_tx(void)
{
    const int n = tx_count;
    int i;
    for (i = 0; i < 300 && tx_count == n; i++)
        ticks(10);
}

/* Fast mode (spec 7) */
static void test_fast(void)
{
    c5r_call_t me, peer;
    c5r_hdr_t h;
    uint8_t f[C5R_MAX_FRAME], hb[C5R_HDR_BYTES], pl[C5R_MAX_PAYLOAD];
    uint16_t n, fast_len;
    int id, k;

    c5r_call_enc("N0CALL", &me);
    c5r_call_enc("W1AW", &peer);
    c5r_link_init(me, 1);
    c5r_link_set_rpt(0);
    busy = 0;
    tx_count = status_count = 0;
    host("!SPEED legacy\n!SPEED normal\n!SPEED fast\n!SPEED\n");
    CHECK(!strcmp(host_out, "!SPEED LEGACY\r\n!ERR BADCMD\r\n!SPEED FAST\r\n!SPEED FAST\r\n"), "!SPEED: %s", host_out);

    /* answered: one transmission */
    id = c5r_link_send(peer, 5, "hello");
    next_tx();
    CHECK(tx_count == 1 && last_speed == C5R_SPD_FAST, "fast TEXT");
    reply(C5R_ACK, peer, (uint8_t)id, C5R_SPD_FAST);
    CHECK(status_count == 1 && last_status == C5R_ST_ACK, "fast ACK");
    ticks(5000);
    CHECK(tx_count == 1, "nothing after the ACK");

    /* no answer: the same message twice more, also fast, after a random wait */
    id = c5r_link_send(peer, 5, "hello");
    next_tx();
    CHECK(tx_count == 2 && last_speed == C5R_SPD_FAST, "second fast TEXT");
    fast_len = last_tx_len;
    ticks(550);
    CHECK(tx_count == 2, "0.4 s for the ACK and 0.2 s at least before the repeat: %d", tx_count);
    ticks(1500);
    CHECK(tx_count >= 3 && last_speed == C5R_SPD_FAST && last_tx_len == fast_len, "fast repeat: %d", tx_count);
    CHECK(!c5r_parse_header(last_tx, &h, hb) && h.id == (uint8_t)id && h.ack_req, "same message");
    ticks(15000);
    CHECK(tx_count == 4 && last_speed == C5R_SPD_FAST && last_status == C5R_ST_FAIL_NOACK, "two repeats: %d", tx_count);

    /* the ACK of a repeat ends it */
    c5r_link_init(me, 1);
    id = c5r_link_send(peer, 5, "hello");
    next_tx();
    next_tx();
    CHECK(tx_count == 6 && last_speed == C5R_SPD_FAST, "repeat: %d", tx_count);
    reply(C5R_ACK, peer, (uint8_t)id, C5R_SPD_FAST);
    CHECK(last_status == C5R_ST_ACK, "ACK of the repeat");
    ticks(5000);
    CHECK(tx_count == 6, "nothing after it: %d", tx_count);

    /* PING: once */
    id = c5r_link_ping(peer, 5);
    ticks(5000);
    CHECK(tx_count == 7 && last_speed == C5R_SPD_FAST && last_status == C5R_ST_FAIL_NOACK, "ping: %d", tx_count);

    /* broadcasts go out once in the chosen speed, the same frame in both */
    for (k = C5R_SPD_FAST; k >= 0; k -= C5R_SPD_FAST) {
        c5r_link_init(me, 1);
        c5r_speed = (uint8_t)k;
        tx_count = status_count = 0;
        id = c5r_link_send(C5R_CALL_CQ, 0, "to all");
        ticks(5000);
        CHECK(tx_count == 1 && last_speed == k && status_count == 1 && last_status == C5R_ST_SENT, "CQ, speed %d", k);
        CHECK(!c5r_parse_header(last_tx, &h, hb) && h.id == (uint8_t)id && !h.ack_req, "CQ header, speed %d", k);
        c5r_link_time();
        ticks(1000);
        CHECK(tx_count == 2 && last_speed == FIRST, "TIME is " FIRST_NAME ", chosen speed %d: %d", k, tx_count);
    }
    c5r_speed = C5R_SPD_FAST;

    /* broadcast PING: sent once, fast answers for 8 s, also close together; no legacy repeat */
    tx_count = status_count = 0;
    CHECK(!c5r_link_fast_wait(), "no wait yet");
    id = c5r_link_ping(C5R_CALL_CQ, 0);
    ticks(600);
    CHECK(tx_count == 1 && last_speed == C5R_SPD_FAST && c5r_link_fast_wait(), "fast PING CQ");
    ticks(400);
    for (k = 0; k < 4; k++) {
        c5r_call_t who;
        char name[] = "W1AW-A";
        name[5] = (char)('A' + k);
        c5r_call_enc(name, &who);
        reply(C5R_PONG, who, (uint8_t)id, C5R_SPD_FAST);
        CHECK(status_count == k + 1 && last_status == C5R_ST_PONG && c5r_link_fast_wait(), "answer %d", k);
        ticks(k & 1 ? 2900 : 10);
    }
    CHECK(c5r_link_fast_wait(), "still waiting");
    ticks(2500);
    CHECK(tx_count == 1 && status_count == 5 && last_status == C5R_ST_SENT && !c5r_link_fast_wait(), "PING CQ done: %d %d",
          tx_count, status_count);

    /* a broadcast PING is answered in its own speed, spread out in both */
    for (k = 0; k < 40; k++) {
        uint16_t t = 0;
        static uint16_t lo[2] = {9999, 9999}, hi[2];
        c5r_link_init(me, 1);
        tx_count = 0;
        c5r_speed = (uint8_t)(k >> 1 & 1);
        c5r_rx_speed = (uint8_t)(k & 1);
        memset(&h, 0, sizeof h);
        h.type = C5R_PING; h.src = peer; h.src_ssid = 5; h.dst = C5R_CALL_CQ; h.id = (uint8_t)k;
        c5r_link_on_frame(f, c5r_build(&h, 0, f));
        while (!tx_count && t < 7000) {
            ticks(10);
            t = (uint16_t)(t + 10);
        }
        CHECK(tx_count == 1 && last_speed == (k & 1) && t >= 250 && t <= 5810, "PONG %d: speed %d after %u ms", k, last_speed, t);
        if (t < lo[k & 1]) lo[k & 1] = t;
        if (t > hi[k & 1]) hi[k & 1] = t;
        if (k >= 38)
            CHECK(hi[k & 1] - lo[k & 1] > 3000, "answers spread: %u-%u ms", lo[k & 1], hi[k & 1]);
    }

    /* a repeater: legacy whatever was chosen, for all frames; the choice comes back after it */
    c5r_link_init(me, 1);
    c5r_speed = C5R_SPD_FAST;
    c5r_link_set_rpt(1);
    host("!SPEED\n");
    CHECK(!strcmp(host_out, "!SPEED LEGACY\r\n") && c5r_speed_now() == C5R_SPD_LEGACY, "repeater: %s", host_out);
    tx_count = 0;
    c5r_link_send(peer, 5, "x");
    ticks(600);
    CHECK(tx_count == 1 && last_speed == C5R_SPD_LEGACY && !c5r_link_fast_wait(), "TEXT on a repeater");
    c5r_link_init(me, 1);
    c5r_link_ping(C5R_CALL_CQ, 0);
    ticks(600);
    CHECK(tx_count == 2 && last_speed == C5R_SPD_LEGACY, "PING CQ on a repeater");
    c5r_link_set_rpt(0);
    host("!SPEED\n");
    CHECK(!strcmp(host_out, "!SPEED FAST\r\n"), "after the repeater: %s", host_out);

    /* receiving does not depend on the station's own speed: the answer comes at the frame's */
    for (k = 0; k < 4; k++) {
        c5r_link_init(me, 1);
        c5r_speed = (uint8_t)(k & 1);
        c5r_rx_speed = (uint8_t)(k >> 1);
        tx_count = 0;
        memset(&h, 0, sizeof h);
        h.type = C5R_TEXT; h.ack_req = 1; h.src = peer; h.src_ssid = 5; h.dst = me; h.dst_ssid = 1;
        h.len = c5r_text_encode("hi", pl, &h.enc);
        n = c5r_build(&h, pl, f);
        c5r_link_on_frame(f, n);
        ticks(k >> 1 ? 40 : 240);
        CHECK(tx_count == k >> 1, "ACK delay, case %d", k);
        ticks(20);
        CHECK(tx_count == 1 && last_speed == k >> 1, "ACK speed, case %d", k);
    }
    /* a TEXT whose ACK was lost comes again, here in legacy: acknowledged in that speed, shown once */
    n = c5r_build(&h, pl, f);
    msg_count = 0;
    c5r_rx_speed = C5R_SPD_LEGACY;
    c5r_link_on_frame(f, n);
    ticks(300);
    CHECK(tx_count == 2 && last_speed == C5R_SPD_LEGACY && msg_count == 0, "duplicate in legacy");
    c5r_speed = C5R_SPD_LEGACY;
}

/* ADC samples of a STRD message, noise as in lr_air(). The signal fades out for 12 bits around bit gap and comes
 * back half a turn off. Returns what the receiver found. */
static uint8_t strd_air(c5r_strd_t *r, c5r_strd_msg_t *m, const uint8_t *bits, uint16_t nbits, double amp, double hz, double ppm, int gap, uint8_t *out)
{
    const double bit = C5R_LR_ADC_HZ / (double)C5R_STRD_BAUD * (1 + ppm * 1e-6);
    const long n = (long)(nbits * bit), lead = 300;
    double ph = 1;
    uint16_t b[32];
    uint8_t got = 0, k;
    long i;
    int j;
    for (i = -2048; i < n + 1024; i += 32) {
        for (j = 0; j < 32; j++) {
            double x = 2070;
            if (i + j >= -lead && i + j < n) {
                long at = 0;
                int q;
                for (q = 0; q < 16; q++) {      /* a bit is 8.53 samples: whole ones would let the phase wander */
                    double d = 0;
                    at = i + j < 0 ? 0 : (long)((i + j + q / 16.0) / bit);
                    if (i + j >= 0 && at < nbits)
                        d = bits[at >> 3] >> (7 - (at & 7)) & 1 ? 1 : -1;
                    ph += 6.283185307179586 / 16 * (C5R_STRD_CENTER_HZ + hz + d * C5R_STRD_SPACING / 2) / C5R_LR_ADC_HZ;
                }
                if (!gap || labs(at - gap) > 6)
                    x += (gap && at > gap ? -amp : amp) * sin(ph);
            }
            for (k = 0; k < 6; k++)
                x += (rand() % 101 - 50) * 0.8;
            b[j] = (uint16_t)(x < 0 ? 0 : x > 4095 ? 4095 : x);
        }
        c5r_strd_in(r, b, 32);
        if ((k = c5r_strd_rx(r, m)) != 0) {
            got = k;
            memcpy(out, r->u.msg, k);
        }
    }
    return got;
}

static void test_strd(void)
{
    static c5r_strd_t r;
    static c5r_strd_msg_t m;
    static const uint8_t LEN[4] = {C5R_STRD_TIME, 17, 52, C5R_STRD_MAX};
    uint8_t msg[C5R_STRD_MAX + 3], bits[C5R_STRD_BUF], out[C5R_STRD_MAX + 2];
    uint16_t n;
    int i, k;
    CHECK(sizeof r + sizeof m <= 4096, "STRD state: %u bytes", (unsigned)(sizeof r + sizeof m));
    for (i = 0; i < NSTRDVECTORS; i++) {
        const strd_vec_t *v = &STRD_VECTORS[i];
        c5r_hdr_t h, g;
        uint8_t pl[C5R_MAX_PAYLOAD];
        memset(&h, 0, sizeof h);
        h.type = v->type; h.id = v->id; h.src_ssid = v->src_ssid; h.dst_ssid = v->dst_ssid;
        h.tvalid = v->tvalid || v->type == C5R_ACK;             /* an ACK never carries the time */
        h.time = v->time;
        c5r_call_enc(v->src, &h.src);
        c5r_call_enc(v->dst, &h.dst);
        if (v->text) {
            h.len = c5r_text_encode(v->text, pl, &h.enc);
            h.ack_req = !c5r_call_eq(h.dst, C5R_CALL_CQ);
        }
        k = c5r_strd_pack(&h, pl, msg);
        CHECK(k == v->len && !memcmp(msg, v->msg, v->len), "STRD message %d", i);
        n = c5r_strd_encode(msg, (uint8_t)k, bits);
        CHECK(n == v->nbits && !memcmp(bits, v->bits, (n + 7u) / 8u), "STRD bits of message %d", i);
        n = c5r_strd_unpack(msg, (uint8_t)k, &g);
        CHECK(n && !memcmp(msg + n, pl, h.len) && g.type == h.type && g.enc == h.enc && g.ack_req == h.ack_req && g.id == h.id && g.len == h.len &&
              g.src_ssid == h.src_ssid && g.dst_ssid == h.dst_ssid && c5r_call_eq(g.src, h.src) && c5r_call_eq(g.dst, h.dst) &&
              g.tvalid == v->tvalid && g.time == v->time, "STRD unpack %d", i);
    }
    for (i = 0; i < (int)(sizeof STRD_TIMES / sizeof *STRD_TIMES); i++) {
        c5r_time_t m2;
        c5r_time_pack(&STRD_TIMES[i].m, STRD_TIMES[i].ssid, msg);
        CHECK(!memcmp(msg, STRD_TIMES[i].msg, C5R_STRD_TIME), "short TIME %d", i);
        c5r_time_unpack(msg, &m2);
        CHECK(m2.t == STRD_TIMES[i].m.t && m2.tod == STRD_TIMES[i].m.tod && m2.src == STRD_TIMES[i].m.src && m2.age == STRD_TIMES[i].m.age &&
              m2.hops == STRD_TIMES[i].m.hops, "short TIME %d, unpacked", i);
        n = c5r_strd_encode(msg, C5R_STRD_TIME, bits);
        CHECK(n == STRD_TIMES[i].nbits && !memcmp(bits, STRD_TIMES[i].bits, (n + 7u) / 8u), "short TIME %d, bits", i);
    }
    c5r_strd_init(&r);
    for (i = 0; i < 4; i++) {
        for (k = 0; k < LEN[i]; k++)
            msg[k] = (uint8_t)rand();
        n = c5r_strd_encode(msg, LEN[i], bits);
        CHECK(n == 88 + ((LEN[i] + 2) * 8 + 6) * 2 && n <= 8 * C5R_STRD_BUF, "STRD bits %d: %u", i, n);
        CHECK(strd_air(&r, &m, bits, n, 70, i * 150 - 250, i * 2000 - 3000, 0, out) == LEN[i] && !memcmp(out, msg, LEN[i]), "STRD weak, message %d", i);
        CHECK(strd_air(&r, &m, bits, n, 1500, 250 - i * 150, 0, 0, out) == LEN[i] && !memcmp(out, msg, LEN[i]), "STRD strong, message %d", i);
    }
    CHECK(strd_air(&r, &m, bits, n, 400, 50, 0, 700, out) == C5R_STRD_MAX && !memcmp(out, msg, C5R_STRD_MAX), "STRD, signal gone for 5 ms");
    /* only the start of the longest message: free again when it should have ended */
    CHECK(!strd_air(&r, &m, bits, 200, 400, 0, 0, 0, out) && c5r_strd_receiving(&r), "STRD waits for the message");
    for (k = 0; k < 8; k++)
        CHECK(!strd_air(&r, &m, bits, 0, 0, 0, 0, 0, out), "STRD, no message");
    CHECK(!c5r_strd_receiving(&r), "STRD gives up");
}

/* What the speaker rule needs to know 0 to 40 ms after the squelch has opened */
static void test_strd_hold(void)
{
    static c5r_strd_t r;
    static c5r_strd_msg_t m;
    int c, i, j;
    for (c = 0; c < 8; c++) {
        double ph = 0;
        uint16_t b[32];
        uint8_t got = 0;
        c5r_strd_init(&r);
        for (i = 0; i < 1280; i++) {                /* 2 s */
            for (j = 0; j < 32; j++) {
                const double t = (i * 32 + j) / (double)C5R_LR_ADC_HZ;
                /* STRD lead-in, STRD data, carrier on the channel, voice there, hiss-like deviation, FAST, LR, voice 3 kHz off */
                const double hz = c == 0 ? 3000 : c == 1 ? 3400 + 600 * ((int)(t * 2400) * 7 % 11 & 1 ? 1 : -1) : c == 2 ? 200 :
                    c == 3 ? 2500 * sin(6.2832 * 300 * t) : c == 4 ? 3000 * sin(6.2832 * 1700 * t) :
                    c == 5 ? 2340 * ((int)(t * 4800) * 7 % 11 & 1 ? 1 : -1) : c == 6 ? 1300 + 40 * ((int)(t * 40) * 3 % 8) :
                    3000 + 2500 * sin(6.2832 * 300 * t);
                ph += 6.283185307179586 * hz / C5R_LR_ADC_HZ;
                b[j] = (uint16_t)(2060 + 800 * cos(ph) + rand() % 41);
            }
            c5r_strd_in(&r, b, 32);
            CHECK(!c5r_strd_rx(&r, &m), "no message, signal %d", c);
            got |= c5r_strd_receiving(&r);
            if (i == 40)                            /* 64 ms */
                CHECK(c5r_strd_hold(&r, 2) == (c < 2), "speaker, signal %d", c);
        }
        CHECK(!got && !c5r_strd_hold(&r, 8), "no start, signal %d", c);
    }
}

#ifdef C5R_STRD
static void strd_from(uint8_t type, c5r_call_t from, uint8_t id, c5r_call_t to, uint8_t ssid, const char *text, uint16_t time)
{
    c5r_hdr_t h;
    uint8_t m[C5R_STRD_MAX + 3], pl[C5R_MAX_PAYLOAD];
    memset(&h, 0, sizeof h);
    h.type = type; h.src = from; h.src_ssid = 5; h.dst = to; h.dst_ssid = ssid; h.id = id;
    if (time) { h.tvalid = 1; h.time = time; }
    if (text) {
        h.len = c5r_text_encode(text, pl, &h.enc);
        h.ack_req = !c5r_call_eq(to, C5R_CALL_CQ);
    }
    c5r_link_on_strd(m, c5r_strd_pack(&h, pl, m));
}

static void time_from(uint8_t ssid, uint32_t t, uint32_t tod, uint8_t src, uint8_t age, uint8_t hops)
{
    c5r_time_t v;
    uint8_t m[C5R_STRD_TIME + 3];
    v.t = t; v.tod = tod; v.src = src; v.age = age; v.hops = hops;
    c5r_time_pack(&v, ssid, m);
    c5r_rx_ref_ms = local_ms;
    c5r_link_on_strd(m, C5R_STRD_TIME);
}

static uint32_t tod_now(void)
{
    uint8_t a, b, c;
    return c5r_tod_ms(&a, &b, &c);
}

static void test_strd_link(void)
{
    c5r_call_t me, peer;
    c5r_hdr_t h;
    uint8_t m[C5R_MAX_FRAME + 6];
    int id, k;
    c5r_call_enc("N0CALL", &me);
    c5r_call_enc("W1AW", &peer);
    c5r_link_set_rpt(0);
    c5r_link_init(me, 1);
    c5r_speed = C5R_SPD_FAST;
    tx_count = status_count = msg_count = 0;
    host_out[0] = 0;
    host("!SPEED strd\n");
    CHECK(c5r_speed == C5R_SPD_STRD && !strcmp(host_out, "!SPEED STRD\r\n"), "!SPEED: %s", host_out);

    /* not synchronized: no header time */
    id = c5r_link_send(peer, 5, "hello");
    ticks(1000);
    memcpy(m, last_tx, last_tx_len);
    CHECK(tx_count == 1 && last_speed == C5R_SPD_STRD && c5r_strd_unpack(m, (uint8_t)last_tx_len, &h) == 17 && h.id == (uint8_t)id &&
          h.ack_req && !h.tvalid && c5r_call_eq(h.dst, peer), "STRD TEXT: %d", tx_count);
    strd_from(C5R_ACK, peer, (uint8_t)id, me, 1, 0, 0);
    CHECK(last_status == C5R_ST_ACK && status_count == 1, "STRD ACK");

    /* two repeats, all in STRD, then failure; synchronized: with the header time at the sync's end */
    c5r_clock_synced = 1;
    ticks(1000);
    tx_count = status_count = 0;
    stamp_ref = local_ms + 77;
    id = c5r_link_send(peer, 5, "hello");
    ticks(20);
    stamp_ref = 0;
    memcpy(m, last_tx, last_tx_len);
    CHECK(tx_count == 1 && c5r_strd_unpack(m, (uint8_t)last_tx_len, &h) && h.tvalid && h.time == (uint16_t)c5r_clock_at(local_ms - 20 + 77),
          "STRD on a quiet channel at once, time %u", h.time);
    ticks(650);
    CHECK(tx_count == 1, "waits for the ACK");
    ticks(6000);
    CHECK(tx_count == 3 && last_speed == C5R_SPD_STRD && last_status == C5R_ST_FAIL_NOACK && status_count == 1, "STRD repeats: %d", tx_count);

    /* received: shown once, acknowledged each time in STRD, whatever this station is set to; the time is used */
    c5r_speed = C5R_SPD_LEGACY;
    for (k = 0; k < 2; k++) {
        tx_count = 0;
        c5r_rx_ref_ms = local_ms;
        strd_from(C5R_TEXT, peer, 9, me, 1, "to you", (uint16_t)(c5r_clock_at(local_ms) + 40));
        ticks(20);
        CHECK(tx_count == 1 && last_speed == C5R_SPD_STRD && c5r_strd_unpack(last_tx, (uint8_t)last_tx_len, &h) && h.type == C5R_ACK && h.id == 9 &&
              !h.tvalid && last_tx_len == 17, "STRD ACK sent: %d", tx_count);
    }
    CHECK(msg_count == 1 && !strcmp(last_text, "to you"), "shown once: %d", msg_count);
    CHECK(c5r_clock_ofs != 0, "header time adopted");
    ticks(2000);

    /* PING, to one and to all; CQ without an ACK */
    tx_count = 0;
    strd_from(C5R_PING, peer, 10, me, 1, 0, 0);
    ticks(20);
    CHECK(tx_count == 1 && last_speed == C5R_SPD_STRD && c5r_strd_unpack(last_tx, (uint8_t)last_tx_len, &h) && h.type == C5R_PONG, "STRD PONG");
    strd_from(C5R_PING, peer, 11, C5R_CALL_CQ, 0, 0, 0);
    ticks(7000);
    CHECK(tx_count == 2 && last_speed == C5R_SPD_STRD, "STRD PONG to a CQ PING");
    strd_from(C5R_TEXT, peer, 12, C5R_CALL_CQ, 0, "to all", 0);
    ticks(1000);
    CHECK(tx_count == 2 && msg_count == 2, "STRD CQ received");

    /* a sender behind: a short TIME, but a long one when our callsign was last on the air long ago */
    c5r_time_off = 1;
    c5r_tod_set(43200000u, c5r_clock_at(local_ms));
    for (k = 0; k < 2; k++) {
        c5r_time_t t;
        if (k)
            ticks(600000);
        tx_count = 0;
        c5r_rx_ref_ms = local_ms;
        h.time = (uint16_t)c5r_clock_at(local_ms);
        strd_from(C5R_TEXT, peer, (uint8_t)(20 + k), C5R_CALL_CQ, 0, "late", (uint16_t)(h.time - 900u));
        ticks(7000);
        CHECK(tx_count == 1 && last_speed == C5R_SPD_STRD && last_tx_len == (k ? 19 : C5R_STRD_TIME), "answer to a sender behind: %d bytes", last_tx_len);
        if (k)
            continue;
        memcpy(m, last_tx, C5R_STRD_TIME);
        CHECK(c5r_strd_unpack(m, C5R_STRD_TIME, &h) == 1 && h.type == C5R_TIME && h.len == C5R_STRD_TIME && h.src_ssid == 1, "short TIME");
        c5r_time_unpack(m + 1, &t);
        CHECK(t.t - c5r_clock_at(local_ms - 7000) < 7100u && h.time == (uint16_t)t.t, "its shared time");
        CHECK(t.tod >= 43200000u && t.tod < 43210000u && t.age == C5R_NO_AUTH, "its time of day %u", (unsigned)t.tod);
    }
    /* the ACK takes the place of that answer, but in STRD it carries no time: a TIME follows it. None for a sender in step. */
    c5r_time_off = 0;
    c5r_speed = C5R_SPD_STRD;
    for (k = 0; k < 2; k++) {
        tx_count = 0;
        c5r_rx_ref_ms = local_ms;
        h.time = (uint16_t)c5r_clock_at(local_ms);
        strd_from(C5R_TEXT, peer, (uint8_t)(30 + k), me, 1, "late", (uint16_t)(h.time - (k ? 0u : 900u)));
        ticks(20);
        CHECK(tx_count == 1 && c5r_strd_unpack(last_tx, (uint8_t)last_tx_len, &h) && h.type == C5R_ACK, "ACK to a sender behind first");
        ticks(7000);
        CHECK(tx_count == (k ? 1 : 2) && (k || (last_speed == C5R_SPD_STRD && last_tx_len <= 19)), "then %d TIME", tx_count - 1);
    }
    c5r_time_off = 1;
    c5r_speed = C5R_SPD_LEGACY;

#ifdef C5R_XTAL
    /* a computer's time is followed, then the local clock goes 117 ms wrong in 30 s (3900 ppm) before the crystal is heard: the
     * step that the next TIME shows is no rate */
    {
        const uint16_t dice = rnd;
        uint32_t t0;
        int32_t err;
        c5r_link_init(me, 1);
        c5r_clock_ofs = 0;
        time_from(7, local_ms + 90000u, 49000000u, 7, 1, 0);
        t0 = c5r_clock_at(local_ms);
        local_ms += 30000u;
        c5r_clock_crystal(1);
        local_ms += 30000u;
        time_from(7, t0 + 60117u, 49060117u, 7, 1, 0);
        CHECK(c5r_clock_at(local_ms) == t0 + 60117u, "late crystal: followed");
        err = (int32_t)(c5r_clock_at(local_ms + 1000000u) - (t0 + 60117u + 1000000u));
        CHECK(err == 0, "late crystal: taught %d ppm", (int)err);
        /* and by our own computer */
        c5r_link_init(me, 1);
        c5r_clock_ofs = 0;
        host("!CLOCK TOD 50000000\n");
        local_ms += 30000u;
        c5r_clock_crystal(1);
        local_ms += 30000u;
        t0 = c5r_clock_at(local_ms);
        host("!CLOCK BY 117\n");
        err = (int32_t)(c5r_clock_at(local_ms + 1000000u) - (t0 + 117u + 1000000u));
        CHECK(err >= -1 && err <= 1, "late crystal, own computer: %d ms off after 1000 s", (int)err);
        c5r_link_init(me, 1);
        c5r_speed = C5R_SPD_STRD;
        rnd = dice;
    }
#endif

    /* A computer's time at station 7. It is taken although it lies 30 s back; the shared clock moves by what it is off. */
    {
        uint32_t was = c5r_clock_at(local_ms);
        c5r_tod_set(50000000u, was);
        time_from(7, was - 40u, 49970000u, 7, 1, 0);
        CHECK(c5r_clock_at(local_ms) == was - 40u && tod_now() == 49970000u, "follows: %d, %u", (int)(c5r_clock_at(local_ms) - was), (unsigned)tod_now());
        ticks(7000);
        /* a faster station knows nothing of it: it is told, not followed; by TIME and by header */
        was = c5r_clock_at(local_ms);
        tx_count = 0;
        time_from(3, was + 500u, C5R_NO_TOD, 0, C5R_NO_AUTH, 0);
        ticks(7000);
        CHECK(c5r_clock_at(local_ms) - was < 7100u && tx_count == 1 && last_tx_len <= 19, "not pulled forward by a TIME, %d answers", tx_count);
        was = c5r_clock_at(local_ms);
        tx_count = 0;
        c5r_rx_ref_ms = local_ms;
        strd_from(C5R_TEXT, peer, 30, C5R_CALL_CQ, 0, "fast", (uint16_t)(was + 300u));
        ticks(7000);
        CHECK(c5r_clock_at(local_ms) - was < 7100u && tx_count == 1, "nor by a header time, %d answers", tx_count);
        /* its shared clock is hours ahead: ours has to follow that, the time of day stays */
        was = tod_now();
        time_from(3, c5r_clock_at(local_ms) + 7200000u, 1000u, 0, C5R_NO_AUTH, 0);
        CHECK(tod_now() == was, "the time of day stays: %d", (int)(tod_now() - was));
        ticks(7000);
        /* another computer: the lower SSID counts, whatever comes later */
        was = c5r_clock_at(local_ms);
        time_from(9, was, 60000000u, 9, 0, 0);
        CHECK(tod_now() < 50000000u, "a higher SSID does not count");
        time_from(5, was, 49980000u, 5, 0, 0);
        CHECK(tod_now() == 49980000u, "a lower one does");
        time_from(7, was, 49970000u, 7, 0, 0);
        CHECK(tod_now() == 49980000u, "and stays");
        /* over an hour away: said twice */
        time_from(5, was, 70000000u, 5, 0, 0);
        CHECK(tod_now() == 49980000u, "a large jump, heard once");
        time_from(5, was + 9u, 70000009u, 5, 0, 0);
        CHECK(tod_now() == 70000009u, "heard twice: %u", (unsigned)tod_now());
        /* impossible values */
        was = tod_now();
        time_from(5, c5r_clock_at(local_ms), 86400000u, 5, 0, 0);
        CHECK(tod_now() == was, "no such time of day");
        /* it ends: then the fastest clock leads again */
        ticks(700000);
        was = c5r_clock_at(local_ms);
        time_from(3, was + 500u, C5R_NO_TOD, 0, C5R_NO_AUTH, 0);
        CHECK(c5r_clock_at(local_ms) - was == 500u, "too old to count");
    }

    /* our own computer */
    host("!CLOCK TOD 36000000\n");
    CHECK(!strcmp(host_out, "!OK\r\n"), "set: %s", host_out);
    host("!CLOCK TOD\n");
    CHECK(!strcmp(host_out, "!CLOCK TOD 36000000 0 1 0\r\n"), "asked: %s", host_out);
    host("!CLOCK BY -250\n");
    CHECK(!strcmp(host_out, "!OK\r\n") && tod_now() == 35999750u, "corrected: %s %u", host_out, (unsigned)tod_now());
    host("!CLOCK BY 1x\n");
    CHECK(!strcmp(host_out, "!ERR BADCMD\r\n"), "bad correction: %s", host_out);
    time_from(7, c5r_clock_at(local_ms) + 900u, 50000000u, 7, 0, 0);
    CHECK(tod_now() == 35999750u, "ours counts more than station 7's");
    ticks(7000);

    /* a TIME by itself: within 3 minutes of the last one, only where somebody is, in STRD whatever is chosen */
    c5r_time_off = 0;
    c5r_speed = C5R_SPD_FAST;
    c5r_rx_ref_ms = local_ms;
    strd_from(C5R_TEXT, peer, 40, C5R_CALL_CQ, 0, "here", (uint16_t)c5r_clock_at(local_ms));
    ticks(7000);
    tx_count = 0;
    ticks(130000);
    CHECK(tx_count == 0, "not yet");
    ticks(43000);
    CHECK(tx_count == 1 && last_speed == C5R_SPD_STRD && last_tx_len <= 19, "one within 3 minutes: %d", tx_count);
    c5r_link_retuned();
    tx_count = 0;
    ticks(1000000);
    CHECK(tx_count == 0, "nobody here: %d", tx_count);
    c5r_speed = C5R_SPD_LEGACY;
    strd_from(C5R_TEXT, peer, 41, C5R_CALL_CQ, 0, "here", (uint16_t)c5r_clock_at(local_ms));
    ticks(1000000);
    CHECK(tx_count == 0, "not with LEGACY chosen: %d", tx_count);
    ticks(7000);

    /* No TIME nobody has asked for, periodic or after the computer has set the time, where one is not allowed; and it does
     * not come later, when it is. 0: USB in use at high power (the port says so), 1: via a repeater, 2: LEGACY chosen,
     * 3: switched off, 4: allowed */
    for (k = 0; k < 5; k++) {
        c5r_speed = k == 2 ? C5R_SPD_LEGACY : C5R_SPD_FAST;
        time_ok = k != 0;
        c5r_time_off = k == 3;
        c5r_link_set_rpt(k == 1);
        c5r_rx_ref_ms = local_ms;
        strd_from(C5R_TEXT, peer, (uint8_t)(50 + k), C5R_CALL_CQ, 0, "here", (uint16_t)c5r_clock_at(local_ms));
        ticks(7000);
        tx_count = 0;
        host("!CLOCK TOD 20000000\n");
        CHECK(!strcmp(host_out, "!OK\r\n"), "case %d, set: %s", k, host_out);
        ticks(7000);
        CHECK(tx_count == (k == 4), "case %d, after !CLOCK TOD: %d", k, tx_count);
        tx_count = 0;
        host("!CLOCK BY 900\n");
        CHECK(!strcmp(host_out, "!OK\r\n"), "case %d, corrected: %s", k, host_out);
        ticks(7000);
        CHECK(tx_count == (k == 4), "case %d, after !CLOCK BY: %d", k, tx_count);
        if (k == 4)
            break;
        ticks(400000);
        CHECK(tx_count == 0, "case %d, periodic: %d", k, tx_count);
        /* somebody else's TIME is still answered, except with what a repeater or LEGACY would do with it */
        if (k == 0) {
            time_from(3, c5r_clock_at(local_ms) - 900u, C5R_NO_TOD, 0, C5R_NO_AUTH, 0);
            ticks(7000);
            CHECK(tx_count == 1 && last_speed == C5R_SPD_STRD, "answers are not affected: %d", tx_count);
            tx_count = 0;
        }
        host("!CLOCK BY 900\n");
        c5r_link_set_rpt(0);            /* allowed again at once */
        c5r_speed = C5R_SPD_FAST;
        time_ok = 1;
        c5r_time_off = 0;
        ticks(20000);
        CHECK(tx_count == 0, "case %d, kept for later: %d", k, tx_count);
    }
    /* an ACK on its way is not replaced by it */
    c5r_rx_ref_ms = local_ms;
    strd_from(C5R_TEXT, peer, 60, me, 1, "to you", (uint16_t)c5r_clock_at(local_ms));
    tx_count = 0;
    host("!CLOCK BY 900\n");
    ticks(300);
    CHECK(tx_count == 1 && c5r_strd_unpack((memcpy(m, last_tx, last_tx_len), m), (uint8_t)last_tx_len, &h) && h.type == C5R_ACK, "ACK: %d, type %d", tx_count, h.type);
    ticks(7000);

    /* TIMEs at low power: our texts carry no header time, our answers come after those of the others; via a repeater neither.
     * The port is told which transmissions are TIMEs. */
    for (k = 0; k < 2; k++) {
        time_low = (uint8_t)k;
        c5r_speed = C5R_SPD_STRD;
        tx_count = 0;
        c5r_link_send(C5R_CALL_CQ, 0, "text");
        ticks(1500);
        memcpy(m, last_tx, last_tx_len);
        CHECK(tx_count == 1 && !last_is_time && c5r_strd_unpack(m, (uint8_t)last_tx_len, &h) && h.tvalid == !k && (!k || !h.time), "low %d, header time %d", k, h.tvalid);
        ticks(7000);
        tx_count = 0;
        host("!CLOCK BY 900\n");
        ticks(7000);
        CHECK(tx_count == 1 && last_is_time == 1, "low %d, its own TIME is not delayed: %d", k, tx_count);
        tx_count = 0;
        time_from(3, c5r_clock_at(local_ms) - 900u, C5R_NO_TOD, 0, C5R_NO_AUTH, 0);
        ticks(k ? 6900 : 7000);
        CHECK(tx_count == !k, "low %d, answers within 7 s: %d", k, tx_count);
        ticks(7100);
        CHECK(tx_count == 1 && last_is_time == 1, "low %d, answers: %d", k, tx_count);
        /* unless somebody else, who follows us, has said it */
        tx_count = 0;
        time_from(3, c5r_clock_at(local_ms) - 900u, C5R_NO_TOD, 0, C5R_NO_AUTH, 0);
        if (k) {
            uint8_t age, src, hops;
            uint32_t tod = (ticks(3000), c5r_tod_ms(&age, &src, &hops));
            time_from(4, c5r_clock_at(local_ms), tod, src, age, 1);
            ticks(14000);
            CHECK(tx_count == 0, "another one has answered: %d", tx_count);
        }
        ticks(14000);
    }
    tx_count = 0;
    host("!CLOCK SYNC\n");
    ticks(7000);
    CHECK(tx_count == 1 && last_is_time == 2, "a TIME the host asked for: %d, %d", tx_count, last_is_time);
    c5r_link_set_rpt(1);
    c5r_link_send(C5R_CALL_CQ, 0, "text");
    ticks(3000);
    CHECK(!c5r_parse_header(last_tx, &h, m) && h.tvalid, "via a repeater with header time");
    c5r_link_set_rpt(0);
    time_low = 0;
    c5r_speed = C5R_SPD_FAST;
    c5r_time_off = 1;
    ticks(7000);

    /* a repeater passes audio only */
    c5r_speed = C5R_SPD_STRD;
    c5r_link_set_rpt(1);
    c5r_link_send(peer, 5, "via");
    ticks(1500);
    CHECK(last_speed == C5R_SPD_LEGACY, "legacy on a repeater");
    c5r_link_set_rpt(0);
    c5r_link_init(me, 1);
    c5r_speed = C5R_SPD_LEGACY;
}
#endif

int main(void)
{
    int vok = test_vectors();
    CHECK(c5r_speed == FIRST && !strcmp(C5R_SPD_NAMES[0], "LEGACY") && !strcmp(C5R_SPD_NAMES[1], FIRST_NAME), "speed at power-on");
    c5r_speed = C5R_SPD_LEGACY;         /* the tests of sections 4.1 and 4.2 are about legacy frames */
    test_golay();
    test_text();
    test_addr();
    test_link();
#ifdef C5R_COMBINE
    test_combine();
#endif
    test_clock();
    test_repeater();
    test_lr_codec();
    test_lr_hold();
    test_strd();
    test_strd_hold();
#ifdef C5R_STRD
    test_strd_link();
#endif
    test_long_range();
    test_fast();
    test_clock_tod();
    if (!vok || failures) {
        printf("%d check(s) failed\n", failures + !vok);
        return 1;
    }
    printf("all checks passed\n");
    return 0;
}
