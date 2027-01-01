/* Chat5R long range (spec section 8): 8-tone FSK of the carrier, received in software.
 * Integer only, no divisions in the sample path.
 * SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r.h"
#include "c5r_lr.h"

/* ---- message bytes ---- */

static void put_name(uint8_t *p, c5r_call_t c)          /* 54 bits, then 2 zero bits */
{
    const uint32_t a = c.hi << 5 | c.lo >> 22, b = c.lo << 2;
    p[0] = (uint8_t)(a >> 24);
    p[1] = (uint8_t)(a >> 16);
    p[2] = (uint8_t)(a >> 8);
    p[3] = (uint8_t)a;
    p[4] = (uint8_t)(b >> 16);
    p[5] = (uint8_t)(b >> 8);
    p[6] = (uint8_t)b;
}

static uint8_t get_name(const uint8_t *p, c5r_call_t *c)        /* 1 = a possible name */
{
    const uint32_t a = (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
    c->hi = a >> 5;
    c->lo = (a & 31u) << 22 | (uint32_t)p[4] << 14 | (uint32_t)p[5] << 6 | p[6] >> 2;
    return c->hi >= 2560000u && c->hi < 102400000u && c->lo < 102400000u;       /* 40^4, 40^5 */
}

uint8_t c5r_lr_pack(const c5r_hdr_t *h, const uint8_t *payload, uint8_t *out)
{
    const uint8_t cq = c5r_call_eq(h->dst, C5R_CALL_CQ);
    uint8_t n = 10;
    out[0] = (uint8_t)(h->type << 5 | h->enc << 3 | h->ack_req << 2 | cq << 1);
    out[1] = h->id;
    out[2] = (uint8_t)(h->src_ssid << 4 | h->dst_ssid);
    put_name(out + 3, h->src);
    if (!cq) {
        put_name(out + n, h->dst);
        n = 17;
    }
    if (h->len)
        memcpy(out + n, payload, h->len);
    return (uint8_t)(n + h->len);
}

uint8_t c5r_lr_unpack(const uint8_t *in, uint8_t n, c5r_hdr_t *h)
{
    const uint8_t cq = in[0] >> 1 & 1u, k = cq ? 10 : 17;
    if (n < k || in[0] & 1u || !get_name(in + 3, &h->src))
        return 0;
    h->type = in[0] >> 5;
    h->enc = in[0] >> 3 & 3u;
    h->ack_req = in[0] >> 2 & 1u;
    h->id = in[1];
    h->src_ssid = in[2] >> 4;
    h->dst_ssid = in[2] & 15u;
    h->tvalid = 0;
    h->time = 0;
    h->len = (uint8_t)(n - k);
    if (cq)
        h->dst = C5R_CALL_CQ;
    else if (!get_name(in + 10, &h->dst))
        return 0;
    return k;
}

/* ---- format ---- */

static const uint8_t SYNC[C5R_LR_SYNC] = {0, 7, 3, 5, 1, 6, 2, 4, 7, 0, 5, 3};

static uint8_t parity(uint32_t v)
{
    v ^= v >> 16;
    v ^= v >> 8;
    v ^= v >> 4;
    return (uint8_t)(0x6996u >> (v & 15u) & 1u);
}

/* Coded bits of the rest: n bytes, CRC and 6 zero bits at rate 1/2, filled up to whole symbols */
static uint16_t coded_bits(uint8_t n)
{
    return (uint16_t)(((n + 2u) * 8u + 6u) * 2u + 2u) / 3u * 3u;
}

/* Interleaver: channel bit p carries coded bit p * mul mod nbits. mul is near nbits * 0.382,
 * so that neighbours on the air are far apart in the code and the other way round. */
uint16_t c5r_interleaver(uint16_t nbits)
{
    uint16_t m = (uint16_t)((uint32_t)nbits * 25033u >> 16);
    for (;; m++) {
        uint16_t a = nbits, b = m;
        while (b) {
            const uint16_t t = (uint16_t)(a % b);
            a = b;
            b = t;
        }
        if (a == 1)
            return m;
    }
}

/* 48 bits for the length: Golay twice, the second time inverted and other data in front */
static uint32_t len_word(uint8_t n, uint8_t second)
{
    return second ? ~c5r_golay_enc((uint16_t)((n * 37u ^ 0x5A5u) & 0xFFFu)) : c5r_golay_enc((uint16_t)(n * 29u & 0xFFFu));
}

static uint8_t len_bit(uint8_t n, uint8_t i)
{
    return (uint8_t)(len_word(n, i >= 24) >> (23u - i % 24u) & 1u);
}

uint16_t c5r_lr_prepare(uint8_t *data, uint8_t n)
{
    const uint16_t crc = c5r_crc16(data, n, 0xFFFF);
    data[n] = (uint8_t)(crc >> 8);
    data[n + 1] = (uint8_t)crc;
    data[n + 2] = 0;
    return (uint16_t)(C5R_LR_HEAD + coded_bits(n) / 3u);
}

/* K = 7, polynomials 171 and 133 octal; coded bit c of the message */
uint8_t c5r_conv_bit(const uint8_t *data, uint8_t n, uint16_t c)
{
    const uint16_t last = (uint16_t)((n + 2u) * 8u + 6u);
    uint16_t t = c >> 1;
    uint8_t reg = 0, k;
    if (t >= last)
        return 0;                       /* fill */
    for (k = 0; k < 7; k++, t--) {      /* the newest bit on top */
        if ((data[t >> 3] >> (7u - (t & 7u))) & 1u)
            reg |= (uint8_t)(0x40u >> k);
        if (!t)
            break;
    }
    return parity(reg & (c & 1u ? 0133u : 0171u));
}

uint8_t c5r_lr_tone(const uint8_t *data, uint8_t n, uint16_t i)
{
    uint8_t v = 0, k;
    if (i < C5R_LR_SYNC)
        return SYNC[i];
    i = (uint16_t)(i - C5R_LR_SYNC);
    if (i < C5R_LR_LENSYM) {
        for (k = 0; k < 3; k++)
            v = (uint8_t)(v << 1 | len_bit(n, (uint8_t)(i + k * C5R_LR_LENSYM)));
    } else {
        static uint16_t nbits, mul;
        const uint32_t p = (i - (uint32_t)C5R_LR_LENSYM) * 3u;
        if (nbits != coded_bits(n)) {
            nbits = coded_bits(n);
            mul = c5r_interleaver(nbits);
        }
        for (k = 0; k < 3; k++)
            v = (uint8_t)(v << 1 | c5r_conv_bit(data, n, (uint16_t)((p + k) * mul % nbits)));
    }
    return (uint8_t)(v ^ v >> 1);       /* Gray: neighbouring tones differ in one bit */
}

/* ---- numbers ---- */

/* quarter wave, 32 steps to 90 degrees */
static const uint8_t SIN_Q[33] = {
    0, 13, 25, 37, 50, 62, 74, 86, 98, 109, 120, 131, 142, 152, 162, 171, 180, 189, 197, 205, 212, 219, 225, 231,
    236, 240, 244, 247, 250, 252, 254, 255, 255
};

/* sine of a / 128 turns, +-255 */
static int16_t sin128(uint8_t a)
{
    const uint8_t q = a >> 5 & 3u, r = a & 31u;
    const int16_t v = SIN_Q[q & 1u ? 32u - r : r];
    return q & 2u ? (int16_t)-v : v;
}

static int16_t cos128(uint8_t a)
{
    return sin128((uint8_t)(a + 32u));
}

/* |re + j im| within 4 % */
static uint16_t mag(int16_t re, int16_t im)
{
    uint16_t a = (uint16_t)(re < 0 ? -re : re), b = (uint16_t)(im < 0 ? -im : im);
    if (a < b) {
        const uint16_t t = a;
        a = b;
        b = t;
    }
    return b <= a >> 2 ? (uint16_t)(a + (b >> 3)) : (uint16_t)(a - (a >> 3) + (b >> 1));
}

/* ---- input: mixer and decimation ---- */

void c5r_lr_in_init(c5r_lr_in_t *in)
{
    memset(in, 0, sizeof *in);
    in->dc = 2048 * 1024;
    in->step = (uint16_t)((uint32_t)C5R_LR_CENTER_HZ * 65536u / C5R_LR_ADC_HZ);
}

void c5r_lr_in(c5r_lr_in_t *in, const uint16_t *adc, uint16_t n)
{
    while (n--) {
        const int32_t v = (int32_t)*adc++ * 1024 - in->dc, s = v >> 10;
        const uint8_t a = (uint8_t)(in->phase >> 9);
        in->phase = (uint16_t)(in->phase + in->step);
        in->dc += v >> 12;
        in->i1 += s * cos128(a);
        in->q1 -= s * sin128(a);
        in->i2 += in->i1;
        in->q2 += in->q1;
        if (++in->n == C5R_LR_DECIM) {
            const int32_t di = in->i2 - in->ci1, dq = in->q2 - in->cq1;
            const uint16_t w = in->wr;
            int16_t *const o = in->iq[w % C5R_LR_RING];
            in->n = 0;
            in->ci1 = in->i2;
            in->cq1 = in->q2;
            /* 12 bits x 8 bits x 64: 26 bits */
            o[0] = (int16_t)((di - in->ci2) >> 11);
            o[1] = (int16_t)((dq - in->cq2) >> 11);
            in->ci2 = di;
            in->cq2 = dq;
            in->wr = (uint16_t)(w + 1u);
        }
    }
}

/* ---- spectrum ---- */

/* 64 samples from index rd, turned by -turn per sample, as amplitudes at 20 Hz steps: the result of
 * bin b (-64..63) is x[b & 127] */
static void spectrum(int16_t x[128][2], const c5r_lr_in_t *in, uint16_t rd, int16_t turn)
{
    uint16_t top = 0, i, half;
    uint16_t ph = 0;
    int8_t sh = 0;
    for (i = 0; i < C5R_LR_N; i++) {
        const int16_t *p = in->iq[(uint16_t)(rd + i) % C5R_LR_RING];
        const uint16_t a = (uint16_t)(p[0] < 0 ? -p[0] : p[0]), b = (uint16_t)(p[1] < 0 ? -p[1] : p[1]);
        top |= a | b;
    }
    while (top && top < 0x1000u) {
        top <<= 1;
        sh++;
    }
    while (top >= 0x2000u) {
        top >>= 1;
        sh--;
    }
    for (i = 0; i < C5R_LR_N; i++) {
        const int16_t *p = in->iq[(uint16_t)(rd + i) % C5R_LR_RING];
        const int32_t re = sh < 0 ? p[0] >> -sh : p[0] * (1 << sh), im = sh < 0 ? p[1] >> -sh : p[1] * (1 << sh);
        const int16_t c = cos128((uint8_t)(ph >> 9)), s = sin128((uint8_t)(ph >> 9));
        uint8_t j = (uint8_t)i, r = 0, k;       /* bit-reversed position; the upper half is zero */
        for (k = 0; k < 7; k++, j >>= 1)
            r = (uint8_t)(r << 1 | (j & 1u));
        x[r][0] = (int16_t)((re * c + im * s) >> 9);
        x[r][1] = (int16_t)((im * c - re * s) >> 9);
        x[r | 1u][0] = x[r][0];                 /* first stage: the partner is zero */
        x[r | 1u][1] = x[r][1];
        ph = (uint16_t)(ph + (uint16_t)turn);
    }
    for (half = 2; half < 128; half <<= 1) {
        const uint8_t st = (uint8_t)(64u / half);
        uint16_t k, g;
        for (k = 0; k < half; k++) {
            const int16_t c = cos128((uint8_t)(k * st)), s = sin128((uint8_t)(k * st));
            for (g = k; g < 128; g = (uint16_t)(g + 2u * half)) {
                int16_t *const a = x[g], *const b = x[g + half];
                const int32_t tr = (b[0] * c + b[1] * s) >> 8, ti = (b[1] * c - b[0] * s) >> 8;
                b[0] = (int16_t)((a[0] - tr) >> 1);
                b[1] = (int16_t)((a[1] - ti) >> 1);
                a[0] = (int16_t)((a[0] + tr) >> 1);
                a[1] = (int16_t)((a[1] + ti) >> 1);
            }
        }
    }
}

static uint16_t amp(int16_t x[128][2], int8_t bin)
{
    const int16_t *p = x[bin & 127];
    return mag(p[0], p[1]);
}

/* ---- receiver ---- */

enum { SEARCH, LENGTH, DATA };
#define STEP (C5R_LR_N / 4)
#define LATE 110u                   /* samples waiting for the search; C5R_LR_RING holds 256 */
#define SCORE_MIN 380u              /* noise: 12 x 16, sigma about 30 */
#define CLEAR_TONE 66u              /* 8.5 times the mean of the line; a steady carrier has 74 */
/* Give up when 2 s of a message look like noise, or a false start would make the receiver deaf for up to
 * 15 s. The strongest of 8 amplitudes is 1.84 times the mean in noise, at least 2.08 at the limit. */
#define CHECK 80u
#define CLEAR_MIN (CHECK * 61u)     /* 1.9 x 32 */
#define TONE_BIN(t) ((int8_t)(2 * (t) - 7))

static void search(c5r_lr_rx_t *r)
{
    memset(r->u.hist, 0, sizeof r->u.hist);
    r->state = SEARCH;
    r->slot = 0;
    r->best = 0;
}

void c5r_lr_rx_init(c5r_lr_rx_t *r, const c5r_lr_in_t *in)
{
    memset(r, 0, C5R_LR_SEARCH_SIZE);
    r->srd = in->wr;
}

uint8_t c5r_lr_idle(const c5r_lr_rx_t *r)
{
    return r->state == SEARCH && !r->best;
}

uint8_t c5r_lr_receiving(const c5r_lr_rx_t *r)
{
    return r->state == DATA;
}

/* How far the power of the last n x 12.5 ms stands in one tone within 440 Hz of the centre: the part of it that the
 * strongest 20 Hz and their neighbours have, in 1/200, mean of the n - 1 windows of 25 ms. A window with the strongest one
 * outside counts as 0; two of them, or the only one, make it 0 altogether. And how far it moved, in 20 Hz. n = 2 to 7. */
static uint8_t one_tone(c5r_lr_rx_t *r, const c5r_lr_in_t *in, uint8_t n, uint8_t *moved)
{
    const uint8_t windows = (uint8_t)(n - 1u);
    uint8_t stray = windows > 1u;
    uint16_t sum = 0, at = (uint16_t)(in->wr - n * (C5R_LR_N / 2u));
    int8_t lo = 127, hi = -128;
    while (--n) {
        uint32_t all = 0, tone = 0, last = 0;
        uint16_t top = 0;
        int8_t b, at_top = -128;
        spectrum(r->x, in, at, 0);
        for (b = -64; b < 63; b++) {
            const uint32_t a = amp(r->x, b), sq = a * a >> 2;   /* 13 bits at most: the sum of 127 squares fits */
            if (b >= 52 && b <= 60)
                continue;                       /* 0 Hz (folded): what is left of the converter's mean */
            all += sq;
            if (a > top) {
                top = (uint16_t)a;
                at_top = b;
                tone = last + sq;
            } else if (b == at_top + 1) {
                tone += sq;
            }
            last = sq;
        }
        at = (uint16_t)(at + C5R_LR_N / 2u);
        if (at_top < -22 || at_top > 22) {
            if (!stray--)
                return 0;
            continue;
        }
        sum = (uint16_t)(sum + tone / (all / 200u + 1u));
        if (at_top < lo)
            lo = at_top;
        if (at_top > hi)
            hi = at_top;
    }
    *moved = (uint8_t)(hi - lo);
    return (uint8_t)(sum / windows);
}

uint8_t c5r_lr_behind(const c5r_lr_rx_t *r, const c5r_lr_in_t *in)
{
    return r->state != DATA && ((uint16_t)(in->wr - r->srd) > LATE || (r->state != SEARCH && (uint16_t)(in->wr - r->rd) > LATE + 48u));
}

/* A long-range message is one tone in that range, even where noise has most of the power, and its sync jumps by
 * 80 to 280 Hz every 25 ms. Carriers with voice or data are centred on the channel: what lies here is spread. A
 * carrier that is 1 to 1.8 kHz off lies here too, but it stays where it is, and speech moves it further. */
uint8_t c5r_lr_hold(c5r_lr_rx_t *r, const c5r_lr_in_t *in, uint8_t t, uint8_t *tone)
{
    uint8_t moved = 0;
    if (r->state == DATA)                       /* the length field fits: a message */
        return 1;
    if (t >= (r->state == SEARCH ? 40 : 75))    /* a start is recognized after 0.4 s at most, the length 0.3 s later */
        return 0;
    *tone = one_tone(r, in, t < 3 ? 2 : t < 9 ? 4 : 7, &moved);
    if (t < 9)
        r->jumped = 200;
    else if (moved >= 7)
        r->jumped = t;
    if (*tone < (t < 3 ? 24 : 30) || moved > 17)
        return 0;
    /* the last tones of the sync and the length field after it may lie close together */
    return t < 9 || (uint8_t)(t - r->jumped) <= 4u || r->state != SEARCH;
}

/* offset of the peak between its neighbours a and c, in 1/64 of their distance */
static int8_t peak(uint16_t a, uint16_t b, uint16_t c)
{
    const int32_t den = 2 * (2 * (int32_t)b - a - c);
    int32_t v = den > 0 ? ((int32_t)c - a) * 64 / den : 0;
    return (int8_t)(v > 32 ? 32 : v < -32 ? -32 : v);
}

static uint16_t score(const c5r_lr_rx_t *r, uint8_t off)
{
    uint16_t s = 0;
    uint8_t k, l = r->slot;
    for (k = C5R_LR_SYNC; k--;) {
        s = (uint16_t)(s + r->u.hist[l][2u * SYNC[k] + off]);
        l = l >= 4 ? (uint8_t)(l - 4u) : (uint8_t)(l + C5R_LR_HIST - 4u);
    }
    return s;
}

/* Where one tone clearly stands out it must be the one the sync has there: the side lobes of a steady
 * carrier, or speech on a carrier that is off, reach the score too. */
static uint8_t fits(const c5r_lr_rx_t *r, uint8_t off)
{
    uint8_t k, b, bad = 0, l = r->slot;
    for (k = C5R_LR_SYNC; k--;) {
        const uint8_t *const line = r->u.hist[l];
        uint8_t top = 0;
        for (b = 0; b < C5R_LR_BINS; b++)
            if (line[b] > top)
                top = line[b];
        if (top >= CLEAR_TONE && line[2u * SYNC[k] + off] + 12u < top)
            bad++;
        l = l >= 4 ? (uint8_t)(l - 4u) : (uint8_t)(l + C5R_LR_HIST - 4u);
    }
    return bad < 3;
}

static void search_step(c5r_lr_rx_t *r, const c5r_lr_in_t *in)
{
    uint8_t *line, b, o, top = 0;
    uint32_t sum = 0, inv;
    uint16_t s = 0;

    spectrum(r->x, in, r->srd, 0);
    for (b = 0; b < C5R_LR_BINS; b++)
        sum += amp(r->x, (int8_t)(b - C5R_LR_BINS / 2));
    inv = ((uint32_t)C5R_LR_BINS * 16u << 14) / (sum + 1u);
    r->slot = r->slot + 1u == C5R_LR_HIST ? 0 : (uint8_t)(r->slot + 1u);
    line = r->u.hist[r->slot];
    for (b = 0; b < C5R_LR_BINS; b++) {
        /* flat above 3.5 times the mean: a few strong tones must not look like a sync */
        const uint32_t v = amp(r->x, (int8_t)(b - C5R_LR_BINS / 2)) * inv >> 14;
        line[b] = (uint8_t)(v > 56u ? 56u + ((v - 56u) >> 3) : v);
    }
    /* Lines not there yet count 0: a message may begin just before the search does */
    for (o = 0; o < C5R_LR_OFFS; o++) {
        const uint16_t v = score(r, o);
        if (v > s) {
            s = v;
            top = o;
        }
    }
    if (r->best && r->best_age == 0)
        r->side[3] = score(r, r->best_off);
    if (s >= SCORE_MIN && s > r->best && fits(r, top)) {
        r->side[2] = r->side[3];
        r->best = s;
        r->best_off = top;
        r->best_age = 0;
        r->best_rd = r->srd;
        r->side[0] = top ? score(r, (uint8_t)(top - 1u)) : 0;
        r->side[1] = top + 1u < C5R_LR_OFFS ? score(r, (uint8_t)(top + 1u)) : 0;
        r->side[3] = 0;
    } else if (r->best && r->best_age < 6 && ++r->best_age == 6) {
        /* 1/64 of 20 Hz = 65536 * 20 / 64 / 2560 = 8 */
        r->turn = (int16_t)(((int16_t)(r->best_off - C5R_LR_OFFS / 2) * 64 + peak(r->side[0], r->best, r->side[1])) * 8);
        r->frac = 0;
        r->rate = 0;
        r->rd = (uint16_t)(r->best_rd + C5R_LR_N);
        r->state = LENGTH;
        r->sym = 0;
    }
    r->srd = (uint16_t)(r->srd + STEP);
}

/* The next symbol: soft bits into s[3] (positive = 1), then follow the sender's clock */
static void symbol(c5r_lr_rx_t *r, const c5r_lr_in_t *in, int8_t s[3])
{
    uint16_t a[8], best = 0, sum = 0, e, l;
    uint8_t t, k, top = 0;
    int32_t err;

    spectrum(r->x, in, r->rd, r->turn);
    for (t = 0; t < 8; t++) {
        a[t] = amp(r->x, TONE_BIN(t));
        sum = (uint16_t)(sum + a[t]);
        if (a[t] > best) {
            best = a[t];
            top = t;
        }
    }
    r->clear = (uint16_t)(r->clear + (uint32_t)best * 256u / (sum + 1u));
    for (k = 0; k < 3; k++) {
        uint16_t m[2] = {0, 0};
        int32_t v;
        for (t = 0; t < 8; t++) {
            const uint8_t val = (uint8_t)(t ^ t >> 1 ^ t >> 2), bit = val >> (2u - k) & 1u;
            if (a[t] > m[bit])
                m[bit] = a[t];
        }
        v = ((int32_t)m[1] - m[0]) * 128 / (sum + 1);
        s[k] = (int8_t)(v > 100 ? 100 : v < -100 ? -100 : v);
    }
    spectrum(r->x, in, (uint16_t)(r->rd - 8u), r->turn);
    e = amp(r->x, TONE_BIN(top));
    spectrum(r->x, in, (uint16_t)(r->rd + 8u), r->turn);
    l = amp(r->x, TONE_BIN(top));
    err = ((int32_t)l - e) * (56 * 64) / (l + e + 1);       /* 1/64 sample */
    r->rate = (int16_t)(r->rate + err / 32);
    r->frac = (int16_t)(r->frac + err / 16 + r->rate / 16);
    t = 0;
    while (r->frac >= 32) {
        r->frac -= 64;
        r->rd++;
    }
    while (r->frac < -32) {
        r->frac += 64;
        r->rd--;
    }
    r->rd = (uint16_t)(r->rd + C5R_LR_N);
}

/* The length whose 48 bits fit best, or 0 if none fits well */
static uint8_t find_len(const int8_t *soft)
{
    int32_t best = 0, all = 0;
    uint8_t n, i, len = 0;
    for (i = 0; i < 48; i++)
        all += soft[i] < 0 ? -soft[i] : soft[i];
    for (n = C5R_LR_MIN; n <= C5R_LR_MAX; n++) {
        uint32_t cw = 0;
        int32_t s = 0;
        for (i = 0; i < 48; i++) {
            if (i % 24u == 0)
                cw = len_word(n, i != 0);       /* once: computed for every bit this took 45 ms, half of what the ring holds */
            s += cw >> (23u - i % 24u) & 1u ? soft[i] : -soft[i];
        }
        if (s > best) {
            best = s;
            len = n;
        }
    }
    return best * 20 > all * 13 ? len : 0;      /* measured: a real start at the limit has 0.71, noise 0.64 at most */
}

/* Viterbi over the soft bits, 48 bits out at a time. Returns 1 if the CRC fits. */
uint8_t c5r_viterbi(const int8_t *soft, c5r_vit_t *v, uint8_t n, uint8_t *out)
{
    /* new state = bit << 5 | old >> 1. From the old states 2s and 2s + 1 to s and s + 32; both polynomials take the
     * newest and the oldest bit, so changing either one inverts both coded bits. The s with the coded bits 00, 01,
     * 10, 11 on the way from 2s to s: */
    static const uint8_t FLY[4][8] = {
        {0, 2, 12, 14, 21, 23, 25, 27}, {1, 3, 13, 15, 20, 22, 24, 26},
        {5, 7, 9, 11, 16, 18, 28, 30}, {4, 6, 8, 10, 17, 19, 29, 31},
    };
    const uint16_t steps = (uint16_t)((n + 2u) * 8u + 6u), bytes = (uint16_t)(n + 2u);
    uint16_t t, done = 0, i;
    uint8_t cur = 0, s;

    memset(out, 0, bytes);
    for (s = 0; s < 64; s++)
        v->pm[0][s] = s ? 20000 : 0;        /* costs: smaller is better */
    for (t = 0; t < steps; t++) {
        const int32_t l0 = *soft++, l1 = *soft++;
        const uint16_t *const p = v->pm[cur];
        uint16_t *const q = v->pm[cur ^ 1u];
        uint32_t d0 = 0, d1 = 0;
        uint8_t g, k;
        for (g = 0; g < 4; g++) {
            const uint32_t m = (uint32_t)(200 + (g & 2u ? -l0 : l0) + (g & 1u ? -l1 : l1)), w = 400u - m;
            const uint8_t *f = FLY[g];
            for (k = 8; k; k--) {
                const uint32_t a = p[2u * *f], b = p[2u * *f + 1u];
                uint32_t x = a + m, y = b + w;
                s = *f++;
                if (y < x) {
                    x = y;
                    d0 |= 1ul << s;
                }
                q[s] = (uint16_t)x;
                x = a + w;
                y = b + m;
                if (y < x) {
                    x = y;
                    d1 |= 1ul << s;
                }
                q[s + 32u] = (uint16_t)x;
            }
        }
        cur ^= 1u;
        v->dec[t % C5R_VIT_TB][0] = d0;
        v->dec[t % C5R_VIT_TB][1] = d1;
        if (!(~t & 15u)) {                      /* costs grow by 400 per step at most */
            uint16_t low = 65535;
            for (s = 0; s < 64; s++)
                if (q[s] < low)
                    low = q[s];
            for (s = 0; s < 64; s++)
                q[s] = (uint16_t)(q[s] - low);
        }
        if ((t + 1u) - done == C5R_VIT_TB || t + 1u == steps) {
            uint8_t st = 0;
            const uint16_t keep = t + 1u == steps ? steps : (uint16_t)(done + C5R_VIT_TB / 2u);
            if (t + 1u != steps)
                for (s = 1; s < 64; s++)
                    if (q[s] < q[st])
                        st = s;
            for (i = (uint16_t)(t + 1u); i-- > done;) {
                if (i < keep && (i >> 3) < bytes && st >> 5)
                    out[i >> 3] |= (uint8_t)(0x80u >> (i & 7u));
                st = (uint8_t)((st << 1 & 63u) | (v->dec[i % C5R_VIT_TB][st >> 5] >> (st & 31u) & 1u));
            }
            done = keep;
        }
    }
    return c5r_crc16(out, n, 0xFFFF) == (uint16_t)(out[n] << 8 | out[n + 1]);
}

uint8_t c5r_lr_rx(c5r_lr_rx_t *r, const c5r_lr_in_t *in, uint8_t *out)
{
    for (;;) {
        const uint16_t wr = in->wr;
        int8_t s[3];
        uint8_t k;
        if (r->state != DATA) {
            /* also while the length arrives: part of a strong sync may match first */
            const uint16_t have = (uint16_t)(wr - r->srd);
            if (have > C5R_LR_RING - 24u) {     /* the ring ran over */
                search(r);
                r->srd = wr;
                return 0;
            }
            if (have >= C5R_LR_N) {
                search_step(r, in);
                continue;
            }
        }
        if (r->state == SEARCH || (int16_t)(wr - r->rd) < C5R_LR_N + 8)
            return 0;
        if ((uint16_t)(wr - r->rd) > C5R_LR_RING - 24u) {
            search(r);
            r->srd = wr;
            return 0;
        }
        symbol(r, in, s);
        if (r->state == LENGTH) {
            for (k = 0; k < 3; k++)
                r->len_soft[r->sym + k * C5R_LR_LENSYM] = s[k];
            if (++r->sym < C5R_LR_LENSYM)
                continue;
            r->len = find_len(r->len_soft);
            if (!r->len) {
                r->state = SEARCH;
                r->best = 0;
                continue;
            }
            r->nbits = coded_bits(r->len);
            r->mul = c5r_interleaver(r->nbits);
            r->nsym = r->nbits / 3u;
            r->sym = r->at = 0;
            r->clear = 0;
            r->state = DATA;
            continue;
        }
        for (k = 0; k < 3; k++) {
            r->u.v.soft[r->at] = s[k];
            r->at = (uint16_t)(r->at + r->mul);
            if (r->at >= r->nbits)
                r->at = (uint16_t)(r->at - r->nbits);
        }
        if (++r->sym % CHECK == 0) {
            if (r->clear < CLEAR_MIN) {
                search(r);
                r->srd = r->rd;
                continue;
            }
            r->last_clear = r->clear;
            r->clear = 0;
        }
        if (r->sym == r->nsym) {
            const uint8_t n = c5r_viterbi(r->u.v.soft, &r->u.v.vit, r->len, out) ? r->len : 0;
            search(r);
            r->srd = r->rd;
            if (n)
                return n;
        }
    }
}
