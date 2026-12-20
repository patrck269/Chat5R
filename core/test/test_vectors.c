/* Host test: C core against spec/vectors.json (build and parse equality with Python),
 * Golay correction, and a link-layer scenario. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../c5r.h"
#include "vectors.h"

static int failures;
#define CHECK(c, ...) do { if (!(c)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* ---- port stubs: record what the core does ---- */
static uint8_t last_tx[C5R_MAX_FRAME];
static uint16_t last_tx_len;
static int tx_count, msg_count, status_count, last_status, busy;
static char last_text[128];
static char host_out[4096];
static uint16_t rnd = 1;

void c5r_port_tx(const uint8_t *f, uint16_t n) { memcpy(last_tx, f, n); last_tx_len = n; tx_count++; c5r_link_tx_done(); }
uint8_t c5r_port_channel_busy(void) { return (uint8_t)busy; }
uint16_t c5r_port_rand(void) { rnd = (uint16_t)(rnd * 25173 + 13849); return rnd; }
void c5r_port_on_msg(const c5r_hdr_t *h, const char *t) { (void)h; msg_count++; strcpy(last_text, t); c5r_line_msg(h, t); }
void c5r_port_on_status(uint8_t st, uint8_t id, c5r_call_t call, uint8_t ssid) { status_count++; last_status = st; c5r_line_status(st, id, call, ssid); }
void c5r_port_host_write(const char *s, uint16_t n) { strncat(host_out, s, n); }
void c5r_port_config_changed(void) {}
uint8_t c5r_port_line_cmd(const char *c, const char *a) { (void)c; (void)a; return 0; }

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
        n = c5r_build(&h, v->payload, out);
        good &= n == v->flen && !memcmp(out, v->frame, n);
        good &= c5r_tx_pad(out, n) == v->txlen && !memcmp(out, v->tx, v->txlen);
        good &= c5r_frame_len(h.len) == v->flen;

        memcpy(frame, v->frame, v->flen);
        good &= c5r_parse_header(frame, &hp, hb) == 0 && !memcmp(hb, v->header, C5R_HDR_BYTES);
        good &= c5r_call_eq(hp.src, h.src) && c5r_call_eq(hp.dst, h.dst) && hp.src_ssid == h.src_ssid &&
                hp.dst_ssid == h.dst_ssid;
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

static void ticks(int ms) { while (ms > 0) { c5r_link_tick(10); ms -= 10; } }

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
    CHECK(strstr(host_out, "!INFO Chat5R 1 PC 0.1.0 N0CALL-5\r\n") != 0, "INFO: %s", host_out);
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

int main(void)
{
    int vok = test_vectors();
    test_golay();
    test_text();
    test_addr();
    test_link();
#ifdef C5R_COMBINE
    test_combine();
#endif
    if (!vok || failures) {
        printf("%d check(s) failed\n", failures + !vok);
        return 1;
    }
    printf("all checks passed\n");
    return 0;
}
