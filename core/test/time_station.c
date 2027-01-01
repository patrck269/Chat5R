/* One station for time_sim.c: the link layer with its own statics, as a shared library loaded once per station. */
#include <stdio.h>
#include <string.h>
#include "../c5r.h"
#include "../c5r_lr.h"
#include "../c5r_strd.h"

static uint32_t ms;
static uint8_t busy, allowed = 1, frame[300];
static uint16_t flen, rnd;
static char said[400];

void c5r_port_tx(const uint8_t *f, uint16_t n)
{
    (void)f;
    (void)n;
    flen = 1;
}
uint8_t c5r_port_channel_busy(void) { return busy; }
uint16_t c5r_port_rand(void) { rnd = (uint16_t)(rnd * 25173u + 13849u); return rnd; }
void c5r_port_on_msg(const c5r_hdr_t *h, const char *t) { (void)h; (void)t; }
void c5r_port_on_status(uint8_t st, uint8_t id, c5r_call_t call, uint8_t ssid) { (void)st; (void)id; (void)call; (void)ssid; }
void c5r_port_host_write(const char *s, uint16_t n) { if (strlen(said) + n < sizeof said) strncat(said, s, n); }
void c5r_port_config_changed(void) {}
uint8_t c5r_port_line_cmd(const char *c, const char *a) { (void)c; (void)a; return 0; }
uint32_t c5r_port_ms(void) { return ms; }
uint8_t c5r_port_time_ok(void) { return allowed; }
static uint8_t low;
uint8_t c5r_port_time_low(void) { return low; }
void st_low(uint8_t yes) { low = yes; }

void st_init(uint8_t ssid, uint32_t local, uint16_t seed)
{
    c5r_call_t me;
    ms = local;
    rnd = seed;
    c5r_call_enc("N0CALL", &me);
    c5r_link_init(me, ssid);
}

/* 1: a transmission starts now; its bytes are ready in st_frame, for a sync that ends at local time ref */
int st_tick(uint32_t local, uint8_t channel_busy)
{
    ms = local;
    busy = channel_busy;
    flen = 0;
    c5r_link_tick(10);
    return flen;
}

/* the frame as the radio sends it, stamped like there */
extern uint16_t c5r_test_build(uint32_t ref, uint8_t *out);
int st_frame(uint32_t ref, uint8_t *out, int *speed)
{
    *speed = c5r_tx_speed;
    flen = c5r_test_build(ref, frame);
    memcpy(out, frame, flen);
    return flen;
}
void st_done(uint32_t local) { ms = local; c5r_link_tx_done(); }

void st_rx(const uint8_t *f, int n, int speed, uint32_t ref, uint32_t local)
{
    static uint8_t b[300];
    ms = local;
    memcpy(b, f, (size_t)n);
    c5r_rx_ref_ms = ref;
    if (speed == C5R_SPD_STRD) {
        c5r_link_on_strd(b, (uint8_t)n);
    } else {
        c5r_rx_speed = (uint8_t)speed;
        c5r_link_on_frame(b, (uint16_t)n);
    }
}

const char *st_cmd(uint32_t local, const char *line)
{
    ms = local;
    said[0] = 0;
    while (*line)
        c5r_line_rx((uint8_t)*line++);
    c5r_line_rx('\n');
    return said;
}

/* 0 shared clock, 1 time of day, 2 age, 3 source, 4 hops, 5 a TIME is being sent */
uint32_t st_get(uint32_t local, int what)
{
    uint8_t a, s, h;
    uint32_t t;
    ms = local;
    t = c5r_tod_ms(&a, &s, &h);
    return what == 5 ? c5r_tx_time : what == 0 ? c5r_clock() : what == 1 ? t : what == 2 ? a : what == 3 ? s : h;
}
void st_crystal(uint32_t local, uint8_t on) { ms = local; c5r_clock_crystal(on); }
void st_allow(uint8_t yes) { allowed = yes; }
void st_retune(void) { c5r_link_retuned(); }
