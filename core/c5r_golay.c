/* Golay(24,12), generator 0xC75. Table-free decoder: cyclic error trapping on the
 * 23-bit code with single trial-bit flips, overall parity rejects weight-4 patterns.
 * SPDX-License-Identifier: Apache-2.0 */
#include "c5r.h"

#define GEN 0xC75UL
#define M23 0x7FFFFFUL

static uint16_t rem23(uint32_t v)
{
    int8_t i;
    for (i = 22; i >= 11; i--)
        if (v & (1UL << i))
            v ^= GEN << (i - 11);
    return (uint16_t)v;
}

static uint8_t weight(uint32_t v)
{
    uint8_t n = 0;
    while (v) {
        v &= v - 1;
        n++;
    }
    return n;
}

static uint32_t rotl23(uint32_t v, uint8_t n)
{
    n %= 23;
    return n ? (((v << n) | (v >> (23 - n))) & M23) : v;
}

uint32_t c5r_golay_enc(uint16_t d)
{
    uint32_t cw = ((uint32_t)(d & 0xFFF)) << 11;
    cw |= rem23(cw);
    return (cw << 1) | (weight(cw) & 1);
}

/* Decode a 23-bit word; returns the corrected word, *t = bits corrected (<= 3). */
static uint32_t dec23(uint32_t r, uint8_t *t)
{
    int8_t trial;
    uint8_t i, w, lim;

    if (rem23(r) == 0) {
        *t = 0;
        return r;
    }
    for (trial = -1; trial < 23; trial++) {
        uint32_t x = trial < 0 ? r : (r ^ (1UL << trial));
        lim = trial < 0 ? 3 : 2;
        for (i = 0; i < 23; i++) {
            uint32_t rot = rotl23(x, i);
            uint16_t s = rem23(rot);
            w = weight(s);
            if (w <= lim) {
                *t = w + (trial >= 0);
                return rotl23(rot ^ s, 23 - i);
            }
        }
    }
    *t = 4; /* unreachable for a perfect code */
    return r;
}

int c5r_golay_dec(uint32_t cw, uint16_t *d)
{
    uint8_t t;
    uint32_t c = dec23((cw >> 1) & M23, &t);
    if ((weight(c) & 1) != (cw & 1))
        t++;
    if (t > 3)
        return -1;
    *d = (uint16_t)(c >> 11);
    return t;
}
