/* Chat5R FFSK modem, integer only (see modem.h). Receiver after py/chat5r/modem.py: coherent
 * mix with 1200/1800 Hz references, one-bit moving sums, magnitude difference = soft bit; sync
 * hunt on all 8 sample phases with <= 4 of 32 bits wrong, best phase by soft correlation; bit
 * clock tracked once per byte by comparing the soft magnitude one sample early and late.
 * SPDX-License-Identifier: Apache-2.0 */
#include "modem.h"

#include <string.h>

#define SYNC32 0x1ACFFC1Du

enum { HUNT, READ };

/* cos(2 pi k / 16) * 127; 1200 Hz steps 2 entries per sample at 9600 Hz, 1800 Hz steps 3 */
static const int8_t COS16[16] = { 127, 117, 90, 49, 0, -49, -90, -117, -127, -117, -90, -49, 0, 49, 90, 117 };
#define SIN16(k) COS16[((k) + 12) & 15]

/* sin(2 pi k / 256) * 127 */
static const int8_t SIN256[256] = {
       0,    3,    6,    9,   12,   16,   19,   22,   25,   28,   31,   34,   37,   40,   43,   46,
      49,   51,   54,   57,   60,   63,   65,   68,   71,   73,   76,   78,   81,   83,   85,   88,
      90,   92,   94,   96,   98,  100,  102,  104,  106,  107,  109,  111,  112,  113,  115,  116,
     117,  118,  120,  121,  122,  122,  123,  124,  125,  125,  126,  126,  126,  127,  127,  127,
     127,  127,  127,  127,  126,  126,  126,  125,  125,  124,  123,  122,  122,  121,  120,  118,
     117,  116,  115,  113,  112,  111,  109,  107,  106,  104,  102,  100,   98,   96,   94,   92,
      90,   88,   85,   83,   81,   78,   76,   73,   71,   68,   65,   63,   60,   57,   54,   51,
      49,   46,   43,   40,   37,   34,   31,   28,   25,   22,   19,   16,   12,    9,    6,    3,
       0,   -3,   -6,   -9,  -12,  -16,  -19,  -22,  -25,  -28,  -31,  -34,  -37,  -40,  -43,  -46,
     -49,  -51,  -54,  -57,  -60,  -63,  -65,  -68,  -71,  -73,  -76,  -78,  -81,  -83,  -85,  -88,
     -90,  -92,  -94,  -96,  -98, -100, -102, -104, -106, -107, -109, -111, -112, -113, -115, -116,
    -117, -118, -120, -121, -122, -122, -123, -124, -125, -125, -126, -126, -126, -127, -127, -127,
    -127, -127, -127, -127, -126, -126, -126, -125, -125, -124, -123, -122, -122, -121, -120, -118,
    -117, -116, -115, -113, -112, -111, -109, -107, -106, -104, -102, -100,  -98,  -96,  -94,  -92,
     -90,  -88,  -85,  -83,  -81,  -78,  -76,  -73,  -71,  -68,  -65,  -63,  -60,  -57,  -54,  -51,
     -49,  -46,  -43,  -40,  -37,  -34,  -31,  -28,  -25,  -22,  -19,  -16,  -12,   -9,   -6,   -3,
};

static int32_t iabs(int32_t v) { return v < 0 ? -v : v; }

static int popcount32(uint32_t v)
{
    int c = 0;
    while (v) {
        v &= v - 1u;
        c++;
    }
    return c;
}

void c5r_rx_init(c5r_rx_t *r)
{
    memset(r, 0, sizeof *r);
    r->state = HUNT;
}

int c5r_rx_sample(c5r_rx_t *r, int16_t x)
{
    const uint8_t k = (uint8_t)(r->n++ & 7u);
    const uint32_t prev = r->pll;
    int32_t y, v, s;

    r->dc += (((int32_t)x << 8) - r->dc) >> 7;
    y = x - (r->dc >> 8);

    v = y * COS16[r->p1]; r->si1 += v - r->ri1[k]; r->ri1[k] = v;
    v = y * SIN16(r->p1); r->sq1 += v - r->rq1[k]; r->rq1[k] = v;
    v = y * COS16[r->p0]; r->si0 += v - r->ri0[k]; r->ri0[k] = v;
    v = y * SIN16(r->p0); r->sq0 += v - r->rq0[k]; r->rq0[k] = v;
    r->p1 = (uint8_t)((r->p1 + 2u) & 15u);
    r->p0 = (uint8_t)((r->p0 + 3u) & 15u);

    {   /* tone energies; only the sign of the difference is used. > 0: 1200 Hz = bit 1 */
        const int64_t e1 = (int64_t)r->si1 * r->si1 + (int64_t)r->sq1 * r->sq1;
        const int64_t e0 = (int64_t)r->si0 * r->si0 + (int64_t)r->sq0 * r->sq0;
        s = e1 > e0 ? 1 : -1;
    }

    /* Bit clock: a phase counter wrapping once per bit. The one-bit moving sum crosses zero
     * half a bit before the best sampling point, so transitions pull the phase toward 0 and
     * bits are taken where it passes the half-way point (signed overflow). A transition is
     * seen up to one sample after the crossing, so the bit comes from the previous sample,
     * whose window holds the whole bit. */
    r->pll += 0x20000000u;
    if (s != r->prev_s)
        r->pll = (uint32_t)(((int64_t)(int32_t)r->pll * (r->state == HUNT ? 166 : 205)) >> 8);
    v = r->prev_s;
    r->prev_s = s;
    if (!((int32_t)prev > 0 && (int32_t)r->pll < 0))
        return 0;
    r->bits = (r->bits << 1) | (v > 0);

    if (r->state == HUNT) {
        if (popcount32(r->bits ^ SYNC32) <= C5R_SYNC_TOL) {
            r->sync_n = r->n;
            r->state = READ;
            r->nbits = 0;
            r->len = r->need = 0;
        }
        return 0;
    }
    if (++r->nbits < 8)
        return 0;
    r->nbits = 0;
    r->frame[r->len++] = (uint8_t)r->bits;

    if (!r->need && r->len == C5R_HDR_SPAN) {
        c5r_hdr_t h;
        uint8_t hb[C5R_HDR_BYTES];
        if (c5r_parse_header(r->frame, &h, hb)) {
            r->state = HUNT;
            return 0;
        }
        r->need = c5r_frame_len(h.len);
    }
    if (r->need && r->len >= r->need) {
        r->state = HUNT;
        r->bits = 0;
        return 1;
    }
    return 0;
}

void c5r_busy_init(c5r_busy_t *b, uint16_t level)
{
    memset(b, 0, sizeof *b);
    b->level = level;
}

void c5r_busy_sample(c5r_busy_t *b, int16_t x)
{
    const uint16_t block = C5R_RX_FS / 100;     /* 10 ms */
    b->dc += (((int32_t)x << 8) - b->dc) >> 7;
    b->acc += (uint32_t)iabs(x - (b->dc >> 8));
    if (++b->cnt < block)
        return;
    b->last = (uint16_t)(b->acc / block);
    b->acc = 0;
    b->cnt = 0;
    if (b->last > b->level) {
        if (b->run < 5)
            b->run++;
    } else {
        b->run = 0;
    }
    if (b->run >= 5)
        b->left = b->tail;
    else if (b->left)
        b->left--;
    b->busy = b->run >= 5 || b->left;
}

void c5r_tx_start(c5r_tx_t *t, const uint8_t *frame, uint16_t len, uint16_t lead_ms, uint8_t amp)
{
    static const uint8_t SYNC[4] = { 0x1A, 0xCF, 0xFC, 0x1D };
    uint16_t n = 0;
    if (len > C5R_MAX_FRAME + 6u)
        len = C5R_MAX_FRAME + 6u;
    t->state = 0;
    memset(t->data, 0x55, 16);
    n = 16;
    memcpy(t->data + n, SYNC, 4);
    n += 4;
    memcpy(t->data + n, frame, len);
    n = (uint16_t)(n + len);
    t->data[n++] = 0x55;                        /* 10 ms tail of alternating bits */
    t->data[n++] = 0x55;
    t->nbits = (uint16_t)((n - 2u) * 8u + C5R_TX_FS / 1600u);   /* + 12 bits */
    t->bit = 0;
    t->sub = 0;
    t->phase = 0;
    t->amp = amp > 127 ? 127 : amp;
    t->lead = (uint32_t)lead_ms * C5R_TX_FS / 1000u;
    t->silence = C5R_TX_FS / 50u;               /* 20 ms of carrier before unkeying */
    t->state = t->lead ? 1 : 2;
}

uint8_t c5r_tx_sample(c5r_tx_t *t)
{
    uint8_t b;
    switch (t->state) {
    case 1:
        if (--t->lead == 0)
            t->state = 2;
        return 128;
    case 2:
        b = (uint8_t)((t->data[t->bit >> 3] >> (7u - (t->bit & 7u))) & 1u);
        t->phase += b ? 268435456u : 402653184u;    /* 1200 / 1800 Hz at 19,200 samples/s */
        if (++t->sub == C5R_TX_SPB) {
            t->sub = 0;
            if (++t->bit == t->nbits)
                t->state = 3;
        }
        return (uint8_t)(128 + ((t->amp * SIN256[t->phase >> 24]) >> 7));
    case 3:
        if (--t->silence == 0)
            t->state = 0;
        return 128;
    default:
        return 128;
    }
}
