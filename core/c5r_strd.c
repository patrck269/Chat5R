/* Chat5R STRD (2400 baud), received in software. Integer only, no divisions in the sample path.
 *
 * Tone spacing = half the baud rate, so every bit turns the carrier by a quarter turn up or down (MSK).
 * The sender transmits the change between two code bits: then the phase after bit k, turned back by
 * k quarter turns, is code bit k itself, and the receiver gets it as from two-phase keying.
 * SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r_strd.h"

#define RING C5R_STRD_RING
#define HIST C5R_STRD_HIST
#define SPAN 136u                   /* samples of the sync: 63 bits and the last phase step */

/* What the modem sends for the sync: 32 ones and zeros each, 8 in every 16; other alignments agree or disagree
 * in at most 8 bits more than half */
static const uint8_t SYNC[8] = {0xF6, 0x0C, 0xD2, 0x4E, 0x8F, 0x8A, 0xD6, 0x70};
#define SYNC_BIT(k) (SYNC[(k) >> 3] >> (7u - ((k) & 7u)) & 1u)

static uint8_t len_bit(uint8_t n, uint8_t i)
{
    return (uint8_t)(c5r_golay_enc((uint16_t)(n * 29u & 0xFFFu)) >> (23u - i) & 1u);
}

/* ---- message bytes ---- */

uint8_t c5r_strd_pack(const c5r_hdr_t *h, const uint8_t *payload, uint8_t *out)
{
    uint8_t n = c5r_lr_pack(h, payload, out);
    if (h->tvalid && (h->type == C5R_TEXT || h->type == C5R_PING) && n + 2u <= C5R_STRD_MAX) {
        out[0] |= 1u;
        out[n++] = (uint8_t)(h->time >> 8);
        out[n++] = (uint8_t)h->time;
    }
    return n;
}

/* 32 bits shared time, 27 time of day, 2 hops, 3 age, 4 source, 4 the sender's SSID */
void c5r_time_pack(const c5r_time_t *m, uint8_t ssid, uint8_t *out)
{
    c5r_put32(out, m->t);
    c5r_put32(out + 4, m->tod << 5 | (uint32_t)m->hops << 3 | m->age);
    out[8] = (uint8_t)(m->src << 4 | ssid);
}

void c5r_time_unpack(const uint8_t *in, c5r_time_t *m)
{
    const uint32_t v = c5r_get32(in + 4);
    m->t = c5r_get32(in);
    m->tod = v >> 5;
    m->hops = v >> 3 & 3u;
    m->age = v & 7u;
    m->src = in[8] >> 4;
    if (m->tod >= 86400000u) {
        m->tod = C5R_NO_TOD;
        m->age = C5R_NO_AUTH;
    }
}

static uint8_t unpack_time(uint8_t *in, c5r_hdr_t *h)
{
    memset(h, 0, sizeof *h);
    h->type = C5R_TIME;
    h->src = h->dst = C5R_CALL_CQ;
    h->src_ssid = in[8] & 15u;
    h->tvalid = 1;
    h->time = (uint16_t)c5r_get32(in);
    h->len = C5R_STRD_TIME;
    memmove(in + 1, in, C5R_STRD_TIME);
    return 1;
}

uint8_t c5r_strd_unpack(uint8_t *in, uint8_t n, c5r_hdr_t *h)
{
    const uint8_t timed = in[0] & 1u;
    uint8_t k;
    if (n == C5R_STRD_TIME)
        return unpack_time(in, h);
    if (timed) {
        if (n < C5R_STRD_MIN + 2u)
            return 0;
        in[0] ^= 1u;
        n = (uint8_t)(n - 2u);
    }
    k = c5r_lr_unpack(in, n, h);
    if (k && timed) {
        h->tvalid = 1;
        h->time = (uint16_t)(in[n] << 8 | in[n + 1u]);
    }
    return k;
}

/* ---- sending ---- */

static uint16_t coded_bits(uint8_t n)
{
    return (uint16_t)(((n + 2u) * 8u + 6u) * 2u);
}

uint16_t c5r_strd_encode(uint8_t *data, uint8_t n, uint8_t *out)
{
    const uint16_t nbits = coded_bits(n), mul = c5r_interleaver(nbits), all = (uint16_t)(C5R_STRD_SYNC + C5R_STRD_LENBITS + nbits);
    uint16_t i, at = 0;
    uint8_t last = 1, b;
    (void)c5r_lr_prepare(data, n);          /* CRC and zero byte */
    memset(out, 0, (all + 7u) / 8u);
    for (i = 0; i < all; i++) {
        if (i < C5R_STRD_SYNC) {
            b = SYNC_BIT(i);
            last ^= (uint8_t)(b ^ 1u);      /* the code bit it stands for */
        } else {
            uint8_t c;
            if (i < C5R_STRD_SYNC + C5R_STRD_LENBITS) {
                c = len_bit(n, (uint8_t)(i - C5R_STRD_SYNC));
            } else {
                c = c5r_conv_bit(data, n, at);
                at = (uint16_t)(at + mul);
                if (at >= nbits)
                    at = (uint16_t)(at - nbits);
            }
            b = (uint8_t)(c == last);
            last = c;
        }
        out[i >> 3] |= (uint8_t)(b << (7u - (i & 7u)));
    }
    return all;
}

/* ---- numbers ---- */

/* cosine of a / 128 turns, x 127 */
static const int8_t COS[128] = {
    127, 127, 126, 126, 125, 123, 122, 120, 117, 115, 112, 109, 106, 102, 98, 94, 90, 85, 81, 76, 71, 65, 60, 54, 49, 43, 37, 31, 25, 19, 12, 6,
    0, -6, -12, -19, -25, -31, -37, -43, -49, -54, -60, -65, -71, -76, -81, -85, -90, -94, -98, -102, -106, -109, -112, -115, -117, -120, -122, -123, -125, -126, -126, -127,
    -127, -127, -126, -126, -125, -123, -122, -120, -117, -115, -112, -109, -106, -102, -98, -94, -90, -85, -81, -76, -71, -65, -60, -54, -49, -43, -37, -31, -25, -19, -12, -6,
    0, 6, 12, 19, 25, 31, 37, 43, 49, 54, 60, 65, 71, 76, 81, 85, 90, 94, 98, 102, 106, 109, 112, 115, 117, 120, 122, 123, 125, 126, 126, 127,
};
#define COS16(p) (COS[(uint16_t)(p) >> 9])
#define SIN16(p) (COS[(((uint16_t)(p) >> 9) + 96u) & 127u])          /* cos(a - 90 degrees) */

int8_t c5r_cos(uint16_t a)
{
    return COS16(a);
}

/* |re + j im| within 4 % */
static uint32_t mag(int32_t re, int32_t im)
{
    const uint32_t a = (uint32_t)(re < 0 ? -re : re), b = (uint32_t)(im < 0 ? -im : im);
    const uint32_t hi = a > b ? a : b, lo = a > b ? b : a, m = hi - (hi >> 3) + (lo >> 1);
    return m > hi ? m : hi;
}

/* angle in 1/65536 turn, within 0.3 degrees */
uint16_t c5r_angle(int32_t re, int32_t im)
{
    const int32_t a = re < 0 ? -re : re, b = im < 0 ? -im : im, hi = a > b ? a : b, lo = a > b ? b : a;
    int32_t q = hi ? (lo << 12) / hi : 0, v;            /* 0..4096 = 0..45 degrees */
    v = (q * 8192 + ((q * (4096 - q)) >> 12) * 2847) >> 12;         /* x (45 + 15.64 (1 - x)) degrees */
    if (b > a)
        v = 16384 - v;
    if (re < 0)
        v = 32768 - v;
    return (uint16_t)(im < 0 ? -v : v);
}

/* ---- input: mixer, decimation to 5120 Hz, 8 bits ---- */

void c5r_strd_init(c5r_strd_t *r)
{
    memset(r, 0, sizeof *r);
    r->dc = 2048 * 1024;
    r->shift = 4;                           /* for weak signals: a strong one corrects it within 1 ms, the other way it takes 25 ms a step */
    r->wr = r->rd = RING;                   /* so that earlier samples have a number too */
}

/* 3200 Hz = 5 turns in 32 samples: cosine and sine, x 127 */
static const int8_t MIX[32][2] = {
    {127, 0}, {71, 106}, {-49, 117}, {-125, 25}, {-90, -90}, {25, -125}, {117, -49}, {106, 71},
    {0, 127}, {-106, 71}, {-117, -49}, {-25, -125}, {90, -90}, {125, 25}, {49, 117}, {-71, 106},
    {-127, 0}, {-71, -106}, {49, -117}, {125, -25}, {90, 90}, {-25, 125}, {-117, 49}, {-106, -71},
    {0, -127}, {106, -71}, {117, 49}, {25, 125}, {-90, 90}, {-125, -25}, {-49, -117}, {71, -106},
};

void c5r_strd_in(c5r_strd_t *r, const uint16_t *adc, uint16_t n)
{
    const int8_t *w = MIX[0];
    int32_t dc = r->dc, i1 = r->i1, i2 = r->i2, q1 = r->q1, q2 = r->q2;
    uint8_t k;
    for (; n; n = (uint16_t)(n - 4u)) {
        int32_t a, b, di, dq;
        uint32_t top;
        int8_t *o;
        for (k = 4; k; k--) {
            const int32_t v = (int32_t)*adc++ * 1024 - dc, s = v >> 10;
            dc += v >> 12;
            i1 += s * w[0];
            q1 -= s * w[1];
            w += 2;
            i2 += i1;
            q2 += q1;
        }
        di = i2 - r->ci1;
        dq = q2 - r->cq1;
        /* 12 bits x 7 bits x 16 / 2: 22 bits */
        a = (di - r->ci2) >> r->shift;
        b = (dq - r->cq2) >> r->shift;
        r->ci1 = i2;
        r->cq1 = q2;
        r->ci2 = di;
        r->cq2 = dq;
        top = (uint32_t)(a < 0 ? -a : a) | (uint32_t)(b < 0 ? -b : b);
        if (top > 127u) {                       /* too strong: clip this one, scale the next */
            a = a > 127 ? 127 : a < -127 ? -127 : a;
            b = b > 127 ? 127 : b < -127 ? -127 : b;
            r->shift++;
            r->quiet = 0;
        } else if (top > 55u) {
            r->quiet = 0;
        } else if (++r->quiet == 128u) {        /* 25 ms: there is room for one bit more */
            r->quiet = 0;
            if (r->shift > 2)
                r->shift--;
        }
        o = r->iq[r->wi];
        o[0] = (int8_t)a;
        o[1] = (int8_t)b;
        r->wi = r->wi + 1u == RING ? 0 : (uint16_t)(r->wi + 1u);
        r->wr = r->wr + 1u;
    }
    r->dc = dc;
    r->i1 = i1;
    r->i2 = i2;
    r->q1 = q1;
    r->q2 = q2;
}

/* ---- receiver ---- */

enum { SEARCH, LENGTH, DATA, RETRY };

static uint16_t place(const c5r_strd_t *r, uint32_t t)
{
    uint32_t i = t - r->base;
    while (i >= RING)
        i -= RING;
    return (uint16_t)i;
}

/* Filter matched to a bit's phase step, noise at 1 dB per bit; 16 fractions of a sample */
static const int8_t TAP[16][6] = {
    {24, 98, 127, 93, 21, -2}, {20, 94, 127, 97, 24, -2}, {17, 89, 127, 100, 28, -2}, {14, 85, 126, 104, 32, -2},
    {11, 80, 126, 107, 36, -1}, {8, 75, 125, 111, 41, -1}, {6, 71, 124, 113, 45, 0}, {4, 66, 122, 116, 50, 1},
    {3, 61, 120, 118, 55, 2}, {1, 56, 119, 120, 60, 3}, {0, 51, 116, 122, 65, 4}, {-1, 46, 114, 123, 70, 6},
    {-1, 42, 111, 125, 75, 8}, {-2, 37, 108, 126, 79, 11}, {-2, 33, 105, 126, 84, 13}, {-2, 29, 101, 127, 88, 16},
};
#define TAPS_BEFORE 2u              /* samples before the instant */
#define TAPS_AFTER 3u

/* The filter's output at sample t + tf / 65536, turned back by ph; 12 bits */
static void at_instant(const c5r_strd_t *r, uint32_t t, uint16_t tf, uint16_t ph, int32_t *re, int32_t *im)
{
    const int8_t *w = TAP[tf >> 12], *p;
    const int32_t c = COS16(ph), s = SIN16(ph);
    uint16_t i = place(r, t - TAPS_BEFORE);
    int32_t a = 0, b = 0;
    uint8_t k;
    for (k = 0; k < 6; k++) {
        p = r->iq[i];
        a += p[0] * w[k];
        b += p[1] * w[k];
        if (++i == RING)
            i = 0;
    }
    a >>= 5;
    b >>= 5;
    *re = (a * c + b * s) >> 7;
    *im = (b * c - a * s) >> 7;
}

#define BIT_INT 2u                  /* 5120 / 2400 samples per bit */
#define BIT_FRAC 8738u
/* Limits for the sync, in 1/32. First the sum of its 64 phase steps against the sum of all their sizes (noise: 5
 * on average), half of them before the rest; then the power of the bits added in phase against their whole power
 * (noise: 0.5). About 25 times a second noise gets as far as confirm(), and once an hour through it. */
#define THR_HALF 8u
#define THR_STEPS 10u
#define THR_EARLY 5u                /* at the middle one of five instants */
#define THR_PHASE 8u
#define LEN_MIN 10                  /* sixteenths: the best length against the sum of its bits */
#define T63 -12000                  /* instant of the sync's last bit after the sample that completes it, 1/65536 sample */
#define MAX_TURN 11469              /* 420 Hz per bit */
/* loops: carrier phase (1/65536 turn per 1/256 rad, x 256) and frequency, bit instant and its rate */
#define PH_GAIN 900
#define TURN_GAIN 12
#define T_GAIN 6
#define RATE_GAIN 20
#define START 3

/* Where the 32 ones and the 32 zeros of the sync lie before its last sample, in samples; every second one
 * first, for a check with half of them */
static const uint8_t ONES[32] = {
    9, 13, 21, 30, 36, 49, 53, 58, 70, 75, 87, 98, 107, 122, 128, 132,
    11, 19, 26, 32, 41, 51, 55, 66, 73, 81, 94, 100, 109, 124, 130, 134,
};
static const uint8_t ZEROS[32] = {
    0, 4, 15, 23, 34, 43, 47, 62, 68, 79, 85, 92, 102, 111, 115, 119,
    2, 6, 17, 28, 38, 45, 60, 64, 77, 83, 90, 96, 105, 113, 117, 126,
};

static void restart(c5r_strd_t *r)
{
    r->state = SEARCH;
    r->zi = 0;
    r->best = 0;
    r->msum = 0;
}

/* place of the peak between its neighbours l and h, a step apart */
static int32_t peak(uint32_t l, uint32_t mid, uint32_t h, int32_t step)
{
    const int32_t den = 2 * (2 * (int32_t)mid - (int32_t)l - (int32_t)h);
    return den > 0 ? ((int32_t)h - (int32_t)l) * step / den : 0;
}

/* The sync ended about at sample n; c = sum of its phase steps. Finds carrier, instant and phase with the
 * known bits. Returns 1 if they really are there. */
static uint8_t confirm(c5r_strd_t *r, c5r_strd_msg_t *m, uint32_t n, const int16_t c[2])
{
    /* a phase step over 2 samples is 15/16 bit; without a carrier error the sum points to +90 degrees */
    const int16_t a = (int16_t)(c5r_angle(c[0], c[1]) - 16384u);
    int32_t turn = (int32_t)a * 16 / 15, top = -1;
    uint32_t side[5] = {0, 0, 0, 0, 0}, before = 0, after = 0;
    uint32_t beste = 0;
    int8_t tb = 0, fb = 0;
    uint16_t phb = 0;
    static const uint8_t ORDER[5] = {2, 1, 3, 0, 4};
    uint8_t d, o;
    if (turn > MAX_TURN || turn < -MAX_TURN)
        return 0;
    for (o = 0; o < 5; o++) {
        d = ORDER[o];
        /* bit instant 63, in 1/65536 sample; then back by 63 bits */
        int32_t t = T63 + ((int32_t)d - 2) * 26214 - 63 * (int32_t)(BIT_INT * 65536u + BIT_FRAC);
        int32_t p[16][2], re, im;
        uint32_t e = 0, st, prev = 0;
        uint16_t ph = 0, k;
        int32_t s = 1;
        int8_t f;
        for (k = 0; k < 64; k++) {
            if (!SYNC_BIT(k))
                s = -s;
            ph = (uint16_t)(ph + 16384u + (uint16_t)turn);
            at_instant(r, n + (uint32_t)(t >> 16), (uint16_t)t, ph, &re, &im);
            re >>= 2;
            im >>= 2;
            e += (uint32_t)(re * re + im * im);
            if (!(k & 3u))
                p[k >> 2][0] = p[k >> 2][1] = 0;
            p[k >> 2][0] += s * re;
            p[k >> 2][1] += s * im;
            t += (int32_t)(BIT_INT * 65536u + BIT_FRAC);
        }
        for (f = -10; f <= 10; f++) {           /* steps of 18.75 Hz */
            int32_t x = 0, y = 0;
            uint16_t q = 0;
            for (k = 0; k < 16; k++) {
                x += (p[k][0] * COS16(q) + p[k][1] * SIN16(q)) >> 7;
                y += (p[k][1] * COS16(q) - p[k][0] * SIN16(q)) >> 7;
                q = (uint16_t)(q + (uint16_t)(f * 2048));
            }
            st = mag(x, y);
            if (st > side[d])
                side[d] = st;
            if (tb == (int8_t)d && fb + 1 == f && top >= 0)
                after = st;
            if ((int32_t)st > top) {
                before = prev;
                after = 0;
                top = (int32_t)st;
                tb = (int8_t)d;
                fb = f;
                phb = c5r_angle(x, y);
                beste = e;
            }
            prev = st;
        }
        /* noise ends here: the middle instant alone shows most of a real sync */
        if (!o && (top >= 65535 || ((uint32_t)top * (uint32_t)top) >> 6 < (beste >> 5) * THR_EARLY))
            return 0;
    }
    /* |sum|^2 >= THR_PHASE / 32 x 64 x e */
    if ((uint32_t)top >= 65535u || ((uint32_t)top * (uint32_t)top) >> 6 < (beste >> 5) * THR_PHASE)
        return 0;
    {
        const int32_t fine = tb > 0 && tb < 4 ? peak(side[tb - 1], side[tb], side[tb + 1], 26214) : 0;
        /* turn per bit beyond the coarse one: 2048 per 4 bits and step */
        const int32_t more = fb * 512 + (before && after ? peak(before, (uint32_t)top, after, 512) : 0);
        /* phb belongs to the middle of the first group, bit 1.5, for the step fb; between two steps the middle of
         * the sync, group 7.5, stays where it is */
        m->ph = (uint16_t)((uint32_t)phb + 64u * 16384u + (uint32_t)(64 * turn) + (uint32_t)(fb * 512 * 30) + (uint32_t)(more * 65 / 2));
        turn += more;
        m->turn = turn * 256;
        {
            const int32_t t = T63 + ((int32_t)tb - 2) * 26214 + fine;
            m->t = n + (uint32_t)(t >> 16);
            m->tf = (uint32_t)t & 0xFFFFu;
        }
    }
    m->rate = r->rate;
    m->amp = (uint16_t)((uint32_t)top >> 4);        /* of one bit, x 4 as it was before the shift by 2 */
    if (m->amp < 8)
        m->amp = 8;
    m->inv = m->inv0 = (uint16_t)(65535u / m->amp);
    m->k = 0;
    m->env = 200u * 16u;
    m->gap = 0;
    for (d = 0; d < 3; d++) {
        m->gaps[d].at = 0;
        m->gaps[d].low = 0xFFFFu;
    }
    return 1;
}

void c5r_strd_resume(c5r_strd_t *r)
{
    restart(r);
    r->rd = r->wr;
}

uint8_t c5r_strd_hold(const c5r_strd_t *r, uint8_t t)
{
    /* The sync ends 45 ms after the carrier starts, about when the squelch opens. Until it is found: does the phase
     * of the last 10 ms turn steadily (3/8 of the strength, half of it noise then), within 480 Hz of the centre?
     * Plain carrier and data do; noise, speech and signals centred on the channel do not. */
    int32_t re = 0, im = 0, sq = 0;
    uint32_t i = r->wr;
    int8_t x0 = 0, x1 = 0;
    uint8_t k;
    if (r->state != SEARCH)
        return 1;
    if (t >= 8u)
        return 0;
    for (k = 52; k; k--) {
        const int8_t *const p = r->iq[place(r, --i)];
        re += x0 * p[0] + x1 * p[1];
        im += x1 * p[0] - x0 * p[1];
        x0 = p[0];
        x1 = p[1];
        sq += x0 * x0 + x1 * x1;
    }
    return re * 8 > sq * 3 && im * 3 < re * 2 && im * 3 > -re * 2;
}

/* The sum over 16 ones and 16 zeros of the phase steps that end at z */
static void add_up(const int8_t *z, const uint8_t *ones, const uint8_t *zeros, int32_t c[2])
{
    int32_t re = c[0], im = c[1];
    uint8_t k;
    for (k = 16; k; k--) {
        const int8_t *p = z - 2u * *ones++;
        re += p[0];
        im += p[1];
        p = z - 2u * *zeros++;
        re -= p[0];
        im -= p[1];
    }
    c[0] = re;
    c[1] = im;
}

static void search_step(c5r_strd_t *r, c5r_strd_msg_t *m)
{
    const int8_t *const x = r->iq[place(r, r->rd)];
    const int32_t x0 = x[0], x1 = x[1], y0 = r->last[1][0], y1 = r->last[1][1];
    int32_t a = (x0 * y0 + x1 * y1) >> 7, b = (x1 * y0 - x0 * y1) >> 7;
    int8_t *z;

    r->last[1][0] = r->last[0][0];
    r->last[1][1] = r->last[0][1];
    r->last[0][0] = (int8_t)x0;
    r->last[0][1] = (int8_t)x1;
    if (r->zi == HIST) {                        /* keep the newest SPAN */
        memmove(r->u.z[0], r->u.z[HIST - SPAN], 2u * SPAN);
        r->zi = SPAN;
    }
    z = r->u.z[r->zi++];
    z[0] = (int8_t)(a = a > 127 ? 127 : a < -127 ? -127 : a);
    z[1] = (int8_t)(b = b > 127 ? 127 : b < -127 ? -127 : b);
    r->msum += (int32_t)mag(a, b);

    if (r->zi > SPAN) {
        int32_t c[2] = {0, 0};
        uint32_t v = 0;
        const int8_t *const old = z - 2u * SPAN;
        r->msum -= (int32_t)mag(old[0], old[1]);
        /* half of the bits first: noise mostly ends here. Sum / bits against msum / SPAN. */
        add_up(z, ONES, ZEROS, c);
        if (mag(c[0], c[1]) * (SPAN / 8u) * 8u >= (uint32_t)r->msum * THR_HALF) {
            add_up(z, ONES + 16, ZEROS + 16, c);
            v = mag(c[0], c[1]);
            if (v * (SPAN / 8u) * 4u < (uint32_t)r->msum * THR_STEPS)
                v = 0;
        }
        if (v > r->best) {
            r->best = (uint16_t)v;
            r->best_rd = r->rd;
            r->bestc[0] = (int16_t)c[0];
            r->bestc[1] = (int16_t)c[1];
            r->age = 0;
        } else if (r->best && ++r->age == 4) {
            if (confirm(r, m, r->best_rd, r->bestc)) {
                r->state = LENGTH;
                return;
            }
            r->best = 0;
        }
    }
    r->rd++;
}

/* The next bit, soft: positive = 1. Follows the carrier's phase and the sender's clock. */
static int8_t next_bit(c5r_strd_t *r, c5r_strd_msg_t *m)
{
    int32_t re, im, e1, e2, x, u, v, w;
    const uint16_t half = (uint16_t)((m->turn >> 8) * 15 / 32);     /* carrier offset in one sample */

    m->tf += BIT_FRAC + (uint32_t)(m->rate + 65536);
    m->t += BIT_INT - 1u + (m->tf >> 16);
    m->tf &= 0xFFFFu;
    m->ph = (uint16_t)(m->ph + 16384u + (uint16_t)(m->turn >> 8));
    at_instant(r, m->t, (uint16_t)m->tf, m->ph, &re, &im);
    at_instant(r, m->t - 1u, (uint16_t)m->tf, (uint16_t)(m->ph - half), &e1, &x);
    at_instant(r, m->t + 1u, (uint16_t)m->tf, (uint16_t)(m->ph + half), &e2, &x);

    u = (re * m->inv) >> 8;                     /* 256 = the usual amplitude */
    u = u > 256 ? 256 : u < -256 ? -256 : u;
    v = (im * m->inv) >> 8;
    v = v > 512 ? 512 : v < -512 ? -512 : v;
    v = (u * v) >> 8;                           /* phase error, 1/256 rad */
    m->ph = (uint16_t)(m->ph + (uint16_t)(v * PH_GAIN / 256));
    m->turn += v * TURN_GAIN;

    w = ((e2 - e1) * m->inv) >> 8;              /* later minus earlier */
    w = w > 512 ? 512 : w < -512 ? -512 : w;
    w = (u * w) >> 8;
    if (r->state == LENGTH || m->k < 80u)
        w *= START;                             /* find the sender's clock quickly, then stay calm */
    m->rate += w * RATE_GAIN / 256;
    {
        const int32_t t = (int32_t)m->tf + w * T_GAIN;
        m->t += (uint32_t)(t >> 16);
        m->tf = (uint32_t)t & 0xFFFFu;
    }
    x = re < 0 ? -re : re;
    /* remember the deepest gaps of the signal: the phase may come out of them half a turn off */
    m->env = (uint16_t)(m->env + ((u < 0 ? -u : u) * 16 - m->env) / 8);
    if (r->state == DATA && m->k > 8u) {
        if (m->gap && (uint16_t)(m->k - m->gap) > 20u)
            m->gap = 0;                         /* a new one */
        if (m->env < 160u * 16u && (!m->gap || m->env < m->low)) {
            uint8_t i, j = 0;
            if (m->gap)
                while (m->gaps[j].at != m->gap && j < 2)
                    j++;
            else
                for (i = 1; i < 3; i++)
                    if (m->gaps[i].low > m->gaps[j].low)
                        j = i;
            if (m->gap || m->env < m->gaps[j].low) {
                m->gap = m->gaps[j].at = m->k;
                m->low = m->gaps[j].low = m->env;
            }
        }
    }
    m->amp = (uint16_t)(m->amp + ((x - (int32_t)m->amp) >> 5));
    if (!(m->k & 15u))
        m->inv = (uint16_t)(65535u / (m->amp < 8 ? 8u : m->amp));

    x = (re * m->inv0) >> 11;                   /* 32 = the amplitude in the sync */
    return (int8_t)(x > 100 ? 100 : x < -100 ? -100 : x);
}

/* Inverts all bits from the i-th gap on. */
static void turn_over(c5r_strd_msg_t *m, uint8_t i)
{
    uint16_t k, at = 0;
    for (k = 0; k < m->nbits; k++) {
        if (k >= m->gaps[i].at)
            m->soft[at] = (int8_t)-m->soft[at];
        at = (uint16_t)(at + m->mul);
        if (at >= m->nbits)
            at = (uint16_t)(at - m->nbits);
    }
}

static uint8_t find_len(const int8_t *soft)
{
    int32_t best = 0, all = 0;
    uint8_t n, i, len = 0;
    for (i = 0; i < C5R_STRD_LENBITS; i++)
        all += soft[i] < 0 ? -soft[i] : soft[i];
    for (n = C5R_STRD_TIME; n <= C5R_STRD_MAX; n++) {
        const uint32_t cw = c5r_golay_enc((uint16_t)(n * 29u & 0xFFFu));
        int32_t s = 0;
        for (i = 0; i < C5R_STRD_LENBITS; i++)
            s += cw >> (23u - i) & 1u ? soft[i] : -soft[i];
        if (s > best) {
            best = s;
            len = n;
        }
    }
    return best * 16 > all * LEN_MIN ? len : 0;
}

uint8_t c5r_strd_receiving(const c5r_strd_t *r)
{
    return r->state != SEARCH;
}

uint8_t c5r_strd_rx(c5r_strd_t *r, c5r_strd_msg_t *m)
{
    for (;;) {
        const uint32_t wr = r->wr;
        while (r->rd - r->base >= 2u * RING - 8u)       /* keep the numbers small */
            r->base += RING;
        if (r->state == SEARCH) {
            const uint32_t have = wr - r->rd;
            if (have > RING - 8u) {                     /* the ring ran over */
                restart(r);
                r->rd = wr;
                return 0;
            }
            if (have < 1u + TAPS_AFTER)
                return 0;
            search_step(r, m);
            continue;
        }
        if (r->state == RETRY) {                        /* one try per call */
            uint8_t n = 0;
            while (++m->tries < 8u) {
                uint8_t i, todo = (uint8_t)(m->tries ^ m->tries >> 1), was = (uint8_t)((m->tries - 1u) ^ (m->tries - 1u) >> 1);
                for (i = 0; !((todo ^ was) >> i & 1u); i++)
                    ;                                   /* all combinations, one change at a time */
                if (!m->gaps[i].at)
                    break;                              /* gaps are filled from the first on */
                turn_over(m, i);
                n = c5r_viterbi(m->soft, &m->vit, r->len, r->u.msg) ? r->len : 0;
                break;
            }
            if (!n && m->tries < 8u && m->gaps[0].at)
                return 0;
            restart(r);
            return n;
        }
        if (wr - m->t > RING - 8u && (int32_t)(wr - m->t) > 0) {
            restart(r);
            r->rd = wr;
            return 0;
        }
        if ((int32_t)(wr - m->t) < (int32_t)(BIT_INT + 3u + TAPS_AFTER))
            return 0;
        {
            const int8_t s = next_bit(r, m);
            r->rd = m->t;
            if (r->state == LENGTH) {
                m->len_soft[m->k] = s;
                if (++m->k < C5R_STRD_LENBITS)
                    continue;
                r->len = find_len(m->len_soft);
                if (!r->len) {
                    restart(r);
                    continue;
                }
                m->nbits = coded_bits(r->len);
                m->mul = c5r_interleaver(m->nbits);
                m->k = m->at = 0;
                r->state = DATA;
                continue;
            }
            m->soft[m->at] = s;
            m->at = (uint16_t)(m->at + m->mul);
            if (m->at >= m->nbits)
                m->at = (uint16_t)(m->at - m->nbits);
            if (++m->k == m->nbits) {
                const uint8_t n = c5r_viterbi(m->soft, &m->vit, r->len, r->u.msg) ? r->len : 0;
                if (!n && m->gaps[0].at) {
                    m->tries = 0;
                    r->state = RETRY;
                    return 0;
                }
                restart(r);
                if (n) {
                    r->rate = m->rate;                  /* mostly this radio's own clock */
                    return n;
                }
            }
        }
    }
}
