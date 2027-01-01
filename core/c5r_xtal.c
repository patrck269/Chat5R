/* Chat5R: milliseconds from the radio chip's crystal, see c5r_xtal.h.
 * SPDX-License-Identifier: Apache-2.0 */
#include "c5r_xtal.h"
#include "c5r_strd.h"

/* One period lasts 2000.08 us. The RC oscillator's rate jumps by 100 ppm from second to second and by 500 at times:
 * a look each second is at most 0.3 ms off the forecast. */
#define LIMIT 23000                 /* 0.35 turn, 0.7 ms: a look further off is not believed */
#define GAP_US 5000000u             /* after this long the period can't be told any more */
#define RATE_LIMIT 12000            /* 1.1 %, more than the oscillator is off */
#define SETTLED 6u                  /* looks until the rate is good enough for one a second */

c5r_xtal_t c5r_xtal;

uint8_t c5r_xtal_phase(const uint16_t *ring, uint8_t newest, uint16_t *ph)
{
    int32_t re = 0, im = 0, p;
    uint32_t sum = 0, all = 0;
    uint16_t mean, a = 0;
    uint8_t i;
    for (i = 0; i < C5R_XTAL_N; i++)
        sum += ring[(uint8_t)(newest - i) % C5R_XTAL_RING];
    mean = (uint16_t)(sum / C5R_XTAL_N);
    for (i = 0; i < C5R_XTAL_N; i++, a += 65536u / C5R_XTAL_N) {
        const int16_t x = (int16_t)(ring[(uint8_t)(newest - i) % C5R_XTAL_RING] - mean);
        re += x * c5r_cos(a);
        im += x * c5r_cos((uint16_t)(a - 16384u));
        all += (uint32_t)((int32_t)x * x);
    }
    /* a tone of amplitude A: re^2 + im^2 = (127 A N / 2)^2, all = A^2 N / 2. At least 7/8 of the power, A 20 to 300 */
    if (all < 200u * C5R_XTAL_N || all > 45000u * C5R_XTAL_N)
        return 0;
    re /= 256;
    im /= 256;
    p = re * re + im * im;
    *ph = c5r_angle(re, im);
    return (uint32_t)p / C5R_XTAL_N * 8u > all / 8u * 7u;
}

void c5r_xtal_lost(void)
{
    c5r_xtal.phased = 0;
}

uint8_t c5r_xtal_next(void)
{
    return c5r_xtal.good < SETTLED ? (uint8_t)(6u << (c5r_xtal.good < 4u ? c5r_xtal.good : 4u)) : 100u;
}

static uint32_t since(uint32_t raw)
{
    const uint32_t d = raw - c5r_xtal.raw;
    return d + (uint32_t)(((int32_t)(d >> 8) * c5r_xtal.rate) >> 12);
}

static void advance(uint32_t raw)
{
    const uint32_t e = since(raw), f = c5r_xtal.frac + e;
    c5r_xtal.raw = raw;
    c5r_xtal.us += e;
    c5r_xtal.ms += f / 1000u;
    c5r_xtal.frac = (uint16_t)(f % 1000u);
}

void c5r_xtal_look(uint32_t raw, uint16_t ph)
{
    c5r_xtal_t *const x = &c5r_xtal;
    const uint32_t d = raw - x->last;
    int32_t c, us;
    advance(raw);
    /* 2^32 x turns per microsecond is a whole number: no rounding that adds up, and us may wrap */
    ph = (uint16_t)(ph - (uint16_t)((x->us * (C5R_XTAL_WORD * 416u)) >> 16));
#ifdef ENABLE_C5R_PROBE
    x->looks++;
#endif
    if (!x->phased || d > GAP_US) {
#ifdef ENABLE_C5R_PROBE
        x->restarts++;
#endif
        x->phased = 1;
        x->bad = 0;
        x->ph0 = ph;
        x->last = raw;
        return;
    }
    c = (int16_t)(ph - x->ph0);
    us = (c * 125) >> 12;
#ifdef ENABLE_C5R_PROBE
    if (x->good >= SETTLED && (us < 0 ? -us : us) > x->worst)
        x->worst = (uint16_t)(us < 0 ? -us : us);
#endif
    if (c > LIMIT || c < -LIMIT) {
#ifdef ENABLE_C5R_PROBE
        x->rejects++;
#endif
        if (++x->bad >= 3u) {       /* the tone or the rate is not what we think: start anew */
            x->phased = 0;
            x->good = 0;
        }
        return;
    }
    x->bad = 0;
    x->last = raw;
    x->us += (uint32_t)us;
    us += x->frac;
    while (us < 0) {
        us += 1000;
        x->ms--;
    }
    x->ms += (uint32_t)us / 1000u;
    x->frac = (uint16_t)((uint32_t)us % 1000u);
    /* the whole error at first, then half of it */
    c = (c * 125) >> 12;
    c = c * 4096 / (int32_t)(d >> 8);
    c = x->rate + (x->good < SETTLED ? c : c / 2);
    if (c > RATE_LIMIT || c < -RATE_LIMIT)
        x->good = 0;
    else
        x->rate = (int16_t)c;
    if (x->good < 255u)
        x->good++;
}

uint32_t c5r_xtal_ms(uint32_t raw)
{
    static uint32_t prev;
    uint32_t ms;
    if (raw - c5r_xtal.raw > 20000000u && raw - c5r_xtal.raw < 0x80000000u)
        advance(raw);
    ms = c5r_xtal.ms + (c5r_xtal.frac + since(raw)) / 1000u;
    if ((int32_t)(ms - prev) < 0 && prev - ms < 50u)
        return prev;                                /* a look has put the clock back by up to 0.7 ms */
    return prev = ms;
}
