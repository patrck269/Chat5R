/* One of the apps DATA TX (-DTX) and DATA RX, its source unchanged, with a fake radio and a fake computer: see fm_app_test.py.
 * Time goes on with everything the app does. Arguments: name of the fault, file with what the computer sends, file for the gains.
 * SPDX-License-Identifier: Apache-2.0 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "py32f0xx.h"

tim_t f_tim3;
gpio_t f_gpio[3];
scb_t f_scb;
rcc_t f_rcc;
dac_t f_dac;
syscfg_t f_syscfg;
dma_t f_dma;
adc_t f_adc;
int f_irq;
#include APP

static systick_t systick = {479999, 0};
static usb_t usb;
static dma_ch_t channel;
static uint32_t table[48];
static const char *fault;
static double us, key_down, key_up;
static int is_keyed, ended;
static uint8_t last[8];
static FILE *out;
#define FAULT(s) (!strcmp(fault, s))

static void stop(const char *what)
{
    printf("%s\n", what);
    exit(1);
}

static void tick(double d)
{
    static double timer, slow;
    us += d;
    if (is_keyed && us - key_down > 60e6)
        stop("STILL KEYED AFTER 60 s");
    if (us > 200e6)
        stop("DOES NOT END");
    if (!(f_tim3.CR1 & 1u)) {
        timer = 0;
        return;
    }
    slow = FAULT("slow timer") ? 4 : 1;
#ifdef TX
    for (timer += d; f_tim3.CR1 & 1u && timer >= (f_tim3.ARR + 1u) / 48.0 * slow;) {
        timer -= (f_tim3.ARR + 1u) / 48.0 * slow;
        if (f_irq && !(FAULT("interrupt stops") && tx.k > 9000u)) {
            tim3();
            fputc((tx.up ? tx.gain : -tx.gain) & 255, out);
        }
    }
#else
    for (timer += d; timer >= (f_tim3.ARR + 1u) / 48.0 && !(FAULT("converter stops") && us > 1.5e6); timer -= (f_tim3.ARR + 1u) / 48.0) {
        static uint32_t n;
        buf[n % (BLOCK * BLOCKS)] = (uint16_t)(n & 0xFFFu);
        n++;
        channel.CNDTR = BLOCK * BLOCKS - n % (BLOCK * BLOCKS);
    }
#endif
}

systick_t *f_systick(void)
{
    systick.VAL = 479999u - (uint32_t)((unsigned long long)(us * 48) % 480000u);
    return &systick;
}

usb_t *f_usb(void)
{
    tick(1);
    usb.FRAME = (uint32_t)(us / (FAULT("usb frames too fast") ? 400 : 1000));
    return &usb;
}

dma_ch_t *f_dma_channel(void)
{
    tick(1);
    return &channel;
}

static uint32_t ticks_ms(void) { tick(1); return (uint32_t)(us / 10000) * 10u; }
static void delay_ms(uint32_t ms) { while (ms--) tick(1000); }

/* ---- the computer ---- */
static uint8_t *in;
static long in_size, asked, taken;
static uint16_t serial_read(uint8_t port, void *b, uint16_t n)
{
    (void)port;
    tick(3);
#ifdef TX
    long can = asked * 64 <= (long)sizeof(par_t) ? asked * 64 : (long)sizeof(par_t) + (asked - (long)(sizeof(par_t) + 63) / 64) * 64;
    uint16_t i;
    if (FAULT("computer stops") && can > (long)sizeof(par_t) + 64 * 40)
        can = (long)sizeof(par_t) + 64 * 40;
    if (FAULT("no parameters") && can > 100)
        can = 100;
    if (FAULT("computer stops late") && is_keyed && us - key_down > 9.7e6)
        return 0;
    for (i = 0; i < n && i < 20u && taken < can; i++, taken++)      /* goes on for ever: the symbols again and again */
        ((uint8_t *)b)[i] = in[taken < in_size ? taken : (long)sizeof(par_t) + (taken - (long)sizeof(par_t)) % (in_size - (long)sizeof(par_t))];
    return i;
#else
    (void)b;
    (void)n;
    return FAULT("none") && us > 2e6;
#endif
}

static long blocks, wrong;
static bool serial_write(uint8_t port, const void *b, uint16_t n)
{
    const uint8_t *c = b;
    (void)port;
    tick(n);
    if (FAULT("usb takes nothing") && us > 1.5e6) {
        tick(50000);
        return false;
    }
#ifdef TX
    if (n == 1 && *c == 'F')
        asked++;
    if (n == 6) {
        memcpy(last, c, 6);
        ended = 1;
    }
#else
    if (n == 2u * BLOCK) {
        const uint16_t *s = b;
        if (s[0] == ('W' | 'E' << 8) && s[1] == 0xFFFFu) {
            last[1] = (uint8_t)s[2];
            ended = 1;
        } else {
            wrong += s[0] >> 12 != (blocks & 15) || s[1] != ((blocks * BLOCK + 1) & 0xFFF);
            blocks++;
        }
    }
#endif
    return true;
}

/* ---- the rest of the radio ---- */
static uint8_t get_key(void)
{
    static double since;
    tick(300);
    if (strncmp(fault, "exit", 4) || us < 1.2e6)
        return 0xFF;
    since = since ? since : us;
    return FAULT("exit held") || us - since < 400000 ? APP_KEY_EXIT : 0xFF;
}
static void nothing(void) {}
static void print(const char *s, uint8_t a, uint8_t b, uint8_t c) { (void)s; (void)a; (void)b; (void)c; tick(500); }
static void blit(uint8_t page) { (void)page; tick(1000); }
static uint16_t bk_read(uint8_t r) { (void)r; tick(5); return 0; }
static void bk_write(uint8_t r, uint16_t v) { (void)r; (void)v; tick(5); }
static uint8_t tx_state(void) { return FAULT("not allowed"); }
static void tx_prepare(void) { is_keyed = 1; key_down = us; }
static void tx_carrier(bool on) { (void)on; }
static void tx_end(void) { is_keyed = 0; key_up = us; }
static uint64_t divide(uint32_t n, uint32_t d) { return d ? (uint64_t)(n % d) << 32 | n / d : (uint64_t)n << 32; }

int main(int c, char **v)
{
    static const uint16_t battery10mV = 790;
    app_api_t a;
    FILE *f;
    if (c != 4 || !(f = fopen(v[2], "rb")) || !(out = fopen(v[3], "wb")))
        return 2;
    fault = v[1];
    in = malloc(4000000);
    in_size = (long)fread(in, 1, 4000000, f);
    memset(&a, 0, sizeof a);
    a.ticks_ms = ticks_ms;
    a.delay_ms = delay_ms;
    a.serial_read = serial_read;
    a.serial_write = serial_write;
    a.get_key = get_key;
    a.display_clear = nothing;
    a.battery_sample = nothing;
    a.sys_battery_voltage = &battery10mV;
    a.print_bold = print;
    a.print_normal = print;
    a.blit_page = blit;
    a.bk_read = bk_read;
    a.bk_write = bk_write;
    a.tx_state = tx_state;
    a.tx_prepare = tx_prepare;
    a.tx_carrier = tx_carrier;
    a.tx_end = tx_end;
    a.uidivmod = divide;
    f_scb.VTOR = (uint32_t)(uintptr_t)table;
    app_main(&a);
    fclose(out);
    /* seconds, seconds keyed, reason or -1, 1: everything as before, blocks of samples, wrong ones */
    printf("%.2f %.2f %d %d %ld %ld\n", us / 1e6, (key_up - key_down) / 1e6, ended ? last[1] : -1,
           !is_keyed && !(f_tim3.CR1 & 1u) && !f_irq && f_scb.VTOR == (uint32_t)(uintptr_t)table, blocks, wrong);
    return 0;
}
