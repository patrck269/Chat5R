/* Messages about a file (C5R_DATA): from the host line of one station to that of the other, and when they go out.
 * SPDX-License-Identifier: Apache-2.0 */
#include <stdio.h>
#include <string.h>
#include "../c5r.h"
#include "../c5r_lr.h"
#include "../c5r_strd.h"

static uint32_t ms;
static uint8_t busy, frame[300], status;
static uint16_t flen, rnd;
static char said[600];
static int bad;

void c5r_port_tx(const uint8_t *f, uint16_t n) { memcpy(frame, f, n); flen = n; }
uint8_t c5r_port_channel_busy(void) { return busy; }
uint16_t c5r_port_rand(void) { rnd = (uint16_t)(rnd * 25173u + 13849u); return rnd; }
void c5r_port_on_msg(const c5r_hdr_t *h, const char *t) { c5r_line_msg(h, t); }
void c5r_port_on_status(uint8_t st, uint8_t id, c5r_call_t call, uint8_t ssid) { status = st; c5r_line_status(st, id, call, ssid); }
void c5r_port_host_write(const char *s, uint16_t n) { strncat(said, s, n); }
void c5r_port_config_changed(void) {}
uint8_t c5r_port_line_cmd(const char *c, const char *a) { (void)c; (void)a; return 0; }
uint32_t c5r_port_ms(void) { return ms; }
uint8_t c5r_port_time_ok(void) { return 0; }
uint8_t c5r_port_time_low(void) { return 0; }

static void check(int ok, const char *what)
{
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    bad |= !ok;
}

static void host(const char *s)
{
    said[0] = 0;
    while (*s)
        c5r_line_rx((uint8_t)*s++);
}

/* -> ms until it sends; the channel is busy for the first of them */
static int until_tx(int noisy)
{
    int t;
    for (t = 0; t < 3000; t += 10) {
        ms += 10;
        busy = t < noisy;
        flen = 0;
        c5r_link_tick(10);
        if (flen)
            return t;
    }
    return -1;
}

/* so long on a clear channel -> transmissions of its own accord (one TIME after power-on) */
static int rest(int t)
{
    int n = 0;
    flen = 0;
    for (busy = 0; t > 0; t -= 10) {
        ms += 10;
        c5r_link_tick(10);
        if (flen) {
            n++;
            flen = 0;
            c5r_link_tx_done();
        }
    }
    return n;
}

int main(void)
{
    c5r_call_t me;
    uint8_t msg[128], n, k;
    int t, early = 9999, late = 0;
    char line[400] = "!DATA N0CALL-6 ", *p;
    c5r_call_enc("N0CALL", &me);
    c5r_link_init(me, 7);
    c5r_speed = C5R_SPD_LEGACY;             /* whatever the user's choice */
    rest(40000);

    host("!DATA N0CALL-6 0A0420FF\n");
    check(!strncmp(said, "!QUEUED ", 8), "HEAD queued");
    check(until_tx(0) == 0, "HEAD at once on a channel that was clear");
    check(c5r_tx_speed == C5R_SPD_STRD, "in STRD");
    n = (uint8_t)flen;
    memcpy(msg, frame, n);
    check(n == 17 + 4, "17 bytes and the payload");
    said[0] = 0;
    c5r_link_tx_done();
    check(status == C5R_ST_SENT && !strncmp(said, "!SENT ", 6), "sent, no ACK expected");

    for (k = 0; k < 100; k++) {             /* shortly after something else: HEAD waits, REPORT does not */
        host("!DATA N0CALL-6 0A04\n");
        t = until_tx(50);
        c5r_link_tx_done();
        early = t < early ? t : early;
        late = t > late ? t : late;
    }
    printf("     HEAD after a busy channel: %d to %d ms\n", early - 50, late - 50);
    check(early >= 150 && late <= 550, "HEAD as any other message");
    host("!DATA N0CALL-6 8A04\n");
    check(until_tx(50) == 50, "REPORT as soon as the channel is clear");
    host("!DATA N0CALL-6 01\n");
    check(strstr(said, "!ERR QFULL") != 0, "one at a time");
    c5r_link_tx_done();

    for (p = line + strlen(line), t = 0; t < C5R_MAX_DATA; t++)
        p += sprintf(p, "%02X", t * 7 & 255);
    strcpy(p, "\n");
    host(line);
    check(!strncmp(said, "!QUEUED ", 8) && until_tx(0) >= 0, "72 bytes");
    n = (uint8_t)flen;
    memcpy(msg, frame, n);
    c5r_link_tx_done();
    strcpy(p, "00\n");
    host(line);
    check(strstr(said, "TOOLONG") != 0, "73 are too many");
    host("!DATA N0CALL-66 00\n");
    check(strstr(said, "!ERR BADCALL") != 0, "bad address");

    c5r_link_init(me, 5);                   /* somebody else */
    memcpy(frame, msg, n);
    said[0] = 0;
    c5r_link_on_strd(frame, n);
    check(!said[0], "not for others");
    c5r_link_init(me, 6);                   /* the one it is for */
    memcpy(frame, msg, n);
    c5r_link_on_strd(frame, n);
    strcpy(p, "\r\n");
    check(!strncmp(said, "!DATA N0CALL-7 ", 15) && !strcmp(said + 15, line + 15), "arrives as it was");
    memcpy(frame, msg, n);
    said[0] = 0;
    c5r_link_on_lr(frame, n);
    c5r_link_on_strd(frame, 12);
    c5r_link_on_strd(frame, 3);
    check(!strstr(said, "!MSG"), "cut ones do no harm");
    check(!rest(3000), "no answer by itself");
    return bad;
}
