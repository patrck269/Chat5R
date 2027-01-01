/* Chat5R fast data, experiment: see c5r_wave.h.
 * The receiver takes 4 samples a symbol. A filter over 6 symbols and the feedback of the last 3 decisions undo what the audio path does
 * (a high-pass near 1 kHz and a low-pass); both start from the values of two measured radios, learn on the known symbols at the start and go on with
 * the decisions. The sender's clock is followed by moving the converter's.
 * SPDX-License-Identifier: Apache-2.0 */
#include <stddef.h>
#include <string.h>
#include "c5r_wave.h"

/* ---- format ---- */

static uint8_t pn_bit(uint16_t *s)      /* x^15 + x^14 + 1 */
{
    const uint16_t b = (uint16_t)((*s >> 14 ^ *s >> 13) & 1u);
    *s = (uint16_t)(*s << 1 | b);
    return (uint8_t)b;
}

/* 64 ones and minus ones, balanced, small side lobes: top bit first */
static const uint8_t SYNC[8] = {0xF6, 0x0C, 0xD2, 0x4E, 0x8F, 0x8A, 0xD6, 0x70};
#define SYNC_BIT(k) (SYNC[(k) >> 3] >> (7u - ((k) & 7u)) & 1u)
static const uint16_t MARK = 0xD28B;

uint8_t c5r_wv_head(uint8_t m, uint16_t i)
{
    static uint16_t s;
    if (i < C5R_WV_LEAD)
        return i & 1u ? (uint8_t)(m - 1u) : 0;
    i = (uint16_t)(i - C5R_WV_LEAD);
    if (i < C5R_WV_SYNC)
        return SYNC_BIT(i) ? (uint8_t)(m - 1u) : 0;
    i = (uint16_t)(i - C5R_WV_SYNC);
    if (i == 0)
        s = 0x2A5B;
    {
        uint8_t v = 0, k;
        for (k = 0; k < 5; k++)
            v = (uint8_t)(v << 1 | pn_bit(&s));
        return (uint8_t)(v * m >> 5);
    }
}

uint8_t c5r_wv_mark(uint8_t m, uint16_t i)
{
    return MARK >> (15u - i) & 1u ? (uint8_t)(m - 1u) : 0;
}

uint8_t c5r_wv_group_symbols(uint8_t m)
{
    return m == 4 ? 4 : m == 6 ? 16 : 8;
}

uint16_t c5r_wv_symbols(uint8_t m, uint16_t n)
{
    return (uint16_t)(m == 2 ? n * 8u : m == 4 ? n * 4u : m == 6 ? n / 5u * 16u : n / 3u * 8u);
}

/* m = 6: 5 bits in 2 symbols, the 32 pairs without the four corners */
static uint8_t pair(uint8_t v)          /* 0..31 -> 0..35 */
{
    return (uint8_t)(v < 4 ? v + 1u : v < 28 ? v + 2u : v + 3u);
}

uint8_t c5r_wv_group(uint8_t m, const uint8_t *in, uint8_t *sym)
{
    uint8_t i;
    if (m == 2) {
        for (i = 0; i < 8; i++)
            sym[i] = in[0] >> (7u - i) & 1u;
        return 1;
    }
    if (m == 4) {
        for (i = 0; i < 4; i++) {
            const uint8_t v = in[0] >> (6u - 2u * i) & 3u;
            sym[i] = (uint8_t)(v ^ v >> 1);
        }
        return 1;
    }
    if (m == 8) {
        const uint32_t v = (uint32_t)in[0] << 16 | (uint32_t)in[1] << 8 | in[2];
        for (i = 0; i < 8; i++) {
            uint8_t x = v >> (21u - 3u * i) & 7u;
            x ^= x >> 1;
            sym[i] = (uint8_t)(x ^ x >> 2);         /* the level whose Gray code is the three bits */
        }
        return 3;
    }
    {
        uint64_t v = 0;
        for (i = 0; i < 5; i++)
            v = v << 8 | in[i];
        for (i = 0; i < 8; i++) {
            const uint8_t p = pair(v >> (35u - 5u * i) & 31u);
            sym[2u * i] = p / 6u;
            sym[2u * i + 1u] = p % 6u;
        }
        return 5;
    }
}

uint8_t c5r_wv_ungroup(uint8_t m, const uint8_t *sym, uint8_t *out)
{
    uint8_t i;
    if (m == 2) {
        out[0] = 0;
        for (i = 0; i < 8; i++)
            out[0] = (uint8_t)(out[0] << 1 | sym[i]);
        return 1;
    }
    if (m == 4) {
        out[0] = 0;
        for (i = 0; i < 4; i++)
            out[0] = (uint8_t)(out[0] << 2 | (sym[i] ^ sym[i] >> 1));
        return 1;
    }
    if (m == 8) {
        uint32_t v = 0;
        for (i = 0; i < 8; i++)
            v = v << 3 | (sym[i] ^ sym[i] >> 1);
        out[0] = (uint8_t)(v >> 16);
        out[1] = (uint8_t)(v >> 8);
        out[2] = (uint8_t)v;
        return 3;
    }
    {
        uint64_t v = 0;
        for (i = 0; i < 8; i++) {
            const uint8_t p = (uint8_t)(sym[2u * i] * 6u + sym[2u * i + 1u]);
            v = v << 5 | (p < 1 ? 0 : p < 5 ? p - 1u : p < 6 ? 3u : p < 30 ? p - 2u : p < 31 ? 28u : p < 35 ? p - 3u : 31u);
        }
        for (i = 0; i < 5; i++)
            out[i] = (uint8_t)(v >> (32u - 8u * i));
        return 5;
    }
}

void c5r_wv_scramble(uint8_t *p, uint16_t n)
{
    uint16_t s = 0x1D0F;
    while (n--) {                       /* x^15 + x^14 + 1, 8 steps at once */
        s = (uint16_t)(s << 8 | ((s >> 7 ^ s >> 6) & 0xFFu));
        *p++ ^= (uint8_t)s;
    }
}

/* ---- Reed-Solomon ---- */

#define P C5R_WV_PARITY
_Static_assert(P % 4 == 0, "whole words");
/* One or the other: a station sends or receives */
static union {
    struct {
        uint8_t ex[256], lg[256];
    } d;
    uint32_t e[2][16][P / 4];           /* generator x the lower and the upper half of a byte */
} tab;
#define ex tab.d.ex
#define lg tab.d.lg

static uint8_t times(uint8_t a, uint8_t b)          /* without tables */
{
    uint8_t r = 0;
    for (; b; b >>= 1) {
        if (b & 1u)
            r ^= a;
        a = (uint8_t)(a << 1 ^ (a & 0x80u ? 0x1Du : 0));
    }
    return r;
}

static uint8_t mul(uint8_t a, uint8_t b)
{
    uint16_t s;
    if (!a || !b)
        return 0;
    s = (uint16_t)(lg[a] + lg[b]);
    return ex[s >= 255u ? s - 255u : s];
}

void c5r_rs_init(uint8_t sending)
{
    uint8_t v = 1;
    uint16_t i;
    if (sending) {
        uint8_t g[P + 1] = {1}, k;                  /* g[0] is the highest power */
        for (i = 0; i < P; i++) {                   /* times (x + a^i) */
            for (k = (uint8_t)(i + 1u); k; k--)
                g[k] ^= times(g[k - 1u], v);
            v = times(v, 2);
        }
        for (i = 0; i < 16; i++)
            for (k = 0; k < P; k++) {
                ((uint8_t *)tab.e[0][i])[k] = times(g[k + 1u], (uint8_t)i);
                ((uint8_t *)tab.e[1][i])[k] = times(g[k + 1u], (uint8_t)(i << 4));
            }
        return;
    }
    for (i = 0; i < 255; i++) {
        ex[i] = v;
        lg[v] = (uint8_t)i;
        v = times(v, 2);
    }
}

void c5r_rs_encode(uint8_t *p, uint8_t n)
{
    uint32_t c[P / 4] = {0};                        /* the remainder, its highest power first, in the processor's (little-endian) order */
    uint8_t i, k;
    for (i = 0; i < n; i++) {
        const uint8_t f = p[i] ^ (uint8_t)c[0];
        const uint32_t *const l = tab.e[0][f & 15u], *const h = tab.e[1][f >> 4];
        for (k = 0; k < P / 4 - 1u; k++)
            c[k] = (c[k] >> 8 | c[k + 1u] << 24) ^ l[k] ^ h[k];
        c[k] = c[k] >> 8 ^ l[k] ^ h[k];
    }
    memcpy(p + n, c, P);
}

int8_t c5r_rs_decode(uint8_t *p, uint8_t n)
{
    uint8_t syn[P], lam[P / 2 + 2] = {1}, old[P / 2 + 2] = {1}, om[P], any = 0, len = 0, gap = 1, last = 1, i, k, found = 0;
    for (i = 0; i < P; i++) {
        uint8_t s = 0;
        for (k = 0; k < n; k++) {                   /* s x a^i + the next byte */
            if (s) {
                const uint16_t e = (uint16_t)(lg[s] + i);
                s = ex[e >= 255u ? e - 255u : e];
            }
            s ^= p[k];
        }
        syn[i] = s;
        any |= s;
    }
    if (!any)
        return 0;
    for (i = 0; i < P; i++) {                       /* Berlekamp and Massey */
        uint8_t d = syn[i];
        for (k = 1; k <= len; k++)
            d ^= mul(lam[k], syn[i - k]);
        if (!d) {
            gap++;
        } else {
            uint8_t t[P / 2 + 2];
            const uint8_t f = mul(d, ex[(255u - lg[last]) % 255u]);
            memcpy(t, lam, sizeof t);
            for (k = gap; k < sizeof t; k++)
                lam[k] ^= mul(f, old[k - gap]);
            if (2u * len <= i) {
                len = (uint8_t)(i + 1u - len);
                if (len > P / 2u)
                    return -1;
                memcpy(old, t, sizeof t);
                last = d;
                gap = 1;
            } else {
                gap++;
            }
        }
    }
    for (i = 0; i < len; i++) {                     /* omega = syndromes x lambda */
        om[i] = 0;
        for (k = 0; k <= i; k++)
            om[i] ^= mul(syn[i - k], lam[k]);
    }
    for (i = 0; i <= len; i++)                      /* from here on logarithms, 255: zero */
        lam[i] = lam[i] ? lg[lam[i]] : 255u;
    for (i = 0; i < len; i++)
        om[i] = om[i] ? lg[om[i]] : 255u;
    for (i = 0; i < n; i++) {                       /* byte i has the power n - 1 - i: x^-1 = a^-(n - 1 - i) */
        const uint8_t inv = (uint8_t)((255u - (n - 1u - i)) % 255u);
        uint8_t v = 0, dv = 0, o = 0;
        uint16_t e = 0, q;
        for (k = 0; k <= len; k++) {
            if (lam[k] != 255u) {
                q = (uint16_t)(lam[k] + e);
                q = ex[q >= 255u ? q - 255u : q];
                v ^= (uint8_t)q;
                if (k & 1u)
                    dv ^= (uint8_t)q;
            }
            if (k < len && om[k] != 255u) {
                q = (uint16_t)(om[k] + e);
                o ^= ex[q >= 255u ? q - 255u : q];
            }
            e = (uint16_t)(e + inv);
            if (e >= 255u)
                e = (uint16_t)(e - 255u);
        }
        if (v)
            continue;
        if (!dv)
            return -1;
        /* roots from a^0 on: error = x omega(x^-1) / (x lambda'(x^-1)), dv = x^-1 lambda'(x^-1) */
        if (o)
            p[i] ^= ex[(lg[o] + 255u - lg[dv]) % 255u];
        found++;
    }
    return found == len ? (int8_t)found : -1;
}

/* ---- receiver ---- */

enum { SEARCH, PEAK, TRAIN, DATA, MARKS };
#define AT(r, i) ((r)->x[(uint16_t)(i) % C5R_WV_RING])
#define ONE 4096
#define SPAN (C5R_WV_SPS * (C5R_WV_SYNC - 1))
/* To begin with: what the two radios of the measurements learned, x 4096 */
#include "c5r_wave_taps.h"
/* learning: error x sample / 2^.. */
#ifndef MU_TRAIN
#define MU_TRAIN 6
#endif
#ifndef MU_DATA
#define MU_DATA 8
#endif
/* following the sender's clock: how much of (error x slope) moves the instant, / 256, and the rate, / 1024 */
#ifndef TAU_TRAIN
#define TAU_TRAIN 20
#define RATE_TRAIN 16
#define TAU_DATA 28
#define RATE_DATA 12
#endif

void c5r_wv_rx_init(c5r_wv_rx_t *r, uint8_t m, uint16_t need)
{
    const uint16_t wr = r->wr;
    memset(r, 0, offsetof(c5r_wv_rx_t, buf));
    r->wr = wr;
    r->rd = wr;
    r->m = m;
    r->need = need;
}

void c5r_wv_in(c5r_wv_rx_t *r, const uint16_t *adc, uint16_t n)
{
    uint16_t w = r->wr;
    while (n--)
        r->x[w++ % C5R_WV_RING] = (int16_t)(*adc++ - 2048);
    r->wr = w;
}

static int32_t correlate(const c5r_wv_rx_t *r, uint16_t at)     /* the sync's last symbol at sample at */
{
    int32_t c = 0;
    uint8_t k;
    uint16_t i = (uint16_t)(at - SPAN);
    for (k = 0; k < C5R_WV_SYNC; k++, i = (uint16_t)(i + C5R_WV_SPS)) {
        const int16_t v = AT(r, i);
        c += SYNC_BIT(k) ? v : -v;
    }
    return c;
}

static int16_t level(uint8_t m, uint8_t v)
{
    return (int16_t)(2 * ONE * v / (m - 1) - ONE);
}

/* The symbol at sample at. known: its level, or -1. Returns the level. */
static uint8_t symbol(c5r_wv_rx_t *r, uint16_t at, int8_t known)
{
    int32_t z = r->c >> 12, e, g = 0;
    uint16_t i = (uint16_t)(at - C5R_WV_SPS * C5R_WV_PRE);
    int16_t v[C5R_WV_FF];
    const uint8_t sh = known >= 0 && r->state == TRAIN ? MU_TRAIN : MU_DATA;
    uint8_t k, d;
    int16_t want;
    for (k = 0; k < C5R_WV_FF; k++, i = (uint16_t)(i + 2u)) {
        const int32_t w = r->w[k] >> 12;
        v[k] = (int16_t)(AT(r, i) * r->gain >> 4);
        z += (w * v[k]) >> 12;
        g += w * (AT(r, i + 1u) - AT(r, i - 1u));
    }
    for (k = 0; k < C5R_WV_FB; k++)
        z += ((r->b[k] >> 12) * r->hist[k]) >> 12;
    {
        int32_t q = ((z + ONE) * (r->m - 1) + ONE) >> 13;
        d = (uint8_t)(q < 0 ? 0 : q > r->m - 1 ? r->m - 1 : q);
    }
    r->raw = d;
    if (known >= 0)
        d = (uint8_t)known;
    want = level(r->m, d);
    e = z - want;
    r->err += (uint32_t)(((e < 0 ? -e : e) * 256 - (int32_t)r->err) >> 6);
    if (e > ONE / 8) e = ONE / 8;
    if (e < -ONE / 8) e = -ONE / 8;
    for (k = 0; k < C5R_WV_FF; k++)
        r->w[k] -= (e * v[k]) >> sh;
    for (k = 0; k < C5R_WV_FB; k++)
        r->b[k] -= (e * r->hist[k]) >> (sh + 2u);
    r->c -= (e << 12) >> (sh + 2u);
    /* error x slope: positive = sampled too late where the signal rises too far */
    {
        const int32_t slope = (g >> 8) * r->gain >> 8;                 /* x 4096 in two samples */
        const int32_t t = -((e * slope) >> 8);                      /* x 65536 */
        /* slow enough for the converter's answer, which comes 8 to 20 symbols later */
        r->tau += (t * (sh == MU_TRAIN ? TAU_TRAIN : TAU_DATA) + 128) >> 8;
        r->rate += (t * (sh == MU_TRAIN ? RATE_TRAIN : RATE_DATA) + 512) >> 10;
    }
    for (k = C5R_WV_FB - 1; k; k--)
        r->hist[k] = r->hist[k - 1u];
    r->hist[0] = want;
    return d;
}

static uint8_t lose(c5r_wv_rx_t *r)
{
    r->state = SEARCH;
    r->k = 0;
    r->sum = r->tau = r->rate = 0;
    return C5R_WV_LOST;
}

uint8_t c5r_wv_rx(c5r_wv_rx_t *r)
{
    for (;;) {
        const uint16_t have = (uint16_t)(r->wr - r->rd);
        if (have > C5R_WV_RING - 32u) {                         /* too slow */
            r->rd = r->wr;
            return lose(r);
        }
        if (r->state == SEARCH) {
            int32_t c;
            if (have < 2)
                return C5R_WV_NONE;
            r->rd = (uint16_t)(r->rd + 2u);
            {
                const int16_t a = AT(r, r->rd), b = AT(r, r->rd - (SPAN + 2u));
                r->sum += a < 0 ? -a : a;
                if (++r->k <= (SPAN + 2u) / 2u)                 /* of the whole length first */
                    continue;
                r->k--;
                r->sum -= b < 0 ? -b : b;
            }
            /* sum: 127 values, the correlation has 64 */
            if (r->sum < 127 * 20)
                continue;
            c = correlate(r, r->rd);
            if (c * 32 > r->sum * 11) {
                r->corr = c;
                r->best = 0;
                r->state = PEAK;
            }
        } else if (r->state == PEAK) {                          /* within the next 4 samples */
            int32_t c[7], top = 0;
            uint8_t k, at = 0;
            if (have < 6)
                return C5R_WV_NONE;
            for (k = 0; k < 7; k++) {
                c[k] = correlate(r, (uint16_t)(r->rd + k - 1u));
                if (c[k] > top) {
                    top = c[k];
                    at = k;
                }
            }
            if (at > 0 && at < 6) {
                const int32_t d = 2 * (2 * c[at] - c[at - 1u] - c[at + 1u]);
                r->tau = d > 0 ? (c[at + 1u] - c[at - 1u]) * 64 / d * 1024 : 0;      /* the peak is so much later */
            }
            r->rd = (uint16_t)(r->rd + at - 1u);
            r->gain = (int16_t)(top > 64 * 16 ? (int32_t)C5R_WV_SYNC * ONE * 16 / 64 * 64 / top * SYNC_PART / 256 : 1024);
            for (k = 0; k < C5R_WV_FF; k++)
                r->w[k] = (int32_t)START_W[k] * 4096;
            for (k = 0; k < C5R_WV_FB; k++) {
                r->b[k] = (int32_t)START_B[k] * 4096;
                r->hist[k] = SYNC_BIT(C5R_WV_SYNC - 1u - k) ? ONE : -ONE;
            }
            r->c = 0;
            r->k = 0;
            r->err = ONE / 16 * 256;
            r->state = TRAIN;
            return C5R_WV_STARTED;
        } else {
            uint16_t at;
            if (have < C5R_WV_SPS * (C5R_WV_POST + 1) + 1u)
                return C5R_WV_NONE;
            at = (uint16_t)(r->rd + C5R_WV_SPS);
            r->rd = at;
            if (r->state == TRAIN) {
                {
                    const int8_t v = (int8_t)c5r_wv_head(r->m, (uint16_t)(C5R_WV_LEAD + C5R_WV_SYNC + r->k));
#ifdef TRAIN_KNOWN                                              /* test: would fewer do? */
                    symbol(r, at, r->k < TRAIN_KNOWN ? v : -1);
#else
                    symbol(r, at, v);
#endif
                }
                if (++r->k == C5R_WV_TRAIN) {
                    r->k = r->bytes = 0;
                    r->state = DATA;
                    if (r->err > ONE / 4 * 256)
                        return lose(r);
                }
            } else if (r->state == DATA) {
                r->sym[r->k] = symbol(r, at, -1);
                if (++r->k == c5r_wv_group_symbols(r->m)) {
                    uint8_t o[5];
                    const uint8_t n = c5r_wv_ungroup(r->m, r->sym, o);
                    uint8_t i;
                    for (i = 0; i < n && r->bytes < C5R_WV_FRAME; i++)
                        r->buf[r->bytes++] = o[i];
                    r->k = 0;
                    if (r->bytes >= r->need) {
                        r->state = MARKS;
                        r->slips = 0;
                    }
                }
            } else {
                const uint8_t want = c5r_wv_mark(r->m, r->k);
                symbol(r, at, (int8_t)want);
                if (r->raw != want)
                    r->slips++;
                if (++r->k == C5R_WV_MARK) {
                    r->k = r->bytes = 0;
                    r->state = DATA;
                    c5r_wv_scramble(r->buf, r->need);
                    if (r->err > ONE / 4 * 256)
                        lose(r);
                    return C5R_WV_GOT;
                }
            }
        }
    }
}

int32_t c5r_wv_trim(c5r_wv_rx_t *r, uint16_t n)
{
    int32_t t = r->tau + (r->rate * (int32_t)(n / C5R_WV_SPS) >> 6);
    const int32_t most = (int32_t)n * 400;                      /* 0.6 % */
    if (r->state < TRAIN)
        return 0;
    r->tau = 0;
    if (t > most) {
        r->tau = t - most;
        t = most;
    } else if (t < -most) {
        r->tau = t + most;
        t = -most;
    }
    return t;
}
