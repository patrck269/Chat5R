/* Chat5R long range (spec section 8): 8-tone FSK of the carrier, received in software.
 * SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_LR_H
#define C5R_LR_H

#include <stddef.h>
#include <stdint.h>
#include "c5r.h"

#define C5R_LR_SYNC 12              /* known symbols at the start */
#define C5R_LR_LENSYM 16            /* the length of the rest, protected on its own */
#define C5R_LR_HEAD (C5R_LR_SYNC + C5R_LR_LENSYM)
#define C5R_LR_MIN 10               /* bytes before the CRC: header to CQ */
#define C5R_LR_MAX 105              /* header to a station and 88 bytes of text */
#define C5R_LR_SPACING 40           /* Hz between tones = symbols per second */

/* ---- message bytes ---- */
/* Header without length and time, without the destination if it is CQ, then the payload. out needs
 * C5R_LR_MAX + 3 bytes. Returns the number of bytes. */
uint8_t c5r_lr_pack(const c5r_hdr_t *h, const uint8_t *payload, uint8_t *out);
/* Returns the position of the payload (h->len bytes), or 0 if this is not a message. */
uint8_t c5r_lr_unpack(const uint8_t *in, uint8_t n, c5r_hdr_t *h);

/* ---- sending ---- */
/* data[n] gets its CRC appended (2 bytes) and one zero byte. Returns the number of symbols. */
uint16_t c5r_lr_prepare(uint8_t *data, uint8_t n);
/* Tone 0-7 of symbol i of the message prepared in data (n bytes before the CRC). */
uint8_t c5r_lr_tone(const uint8_t *data, uint8_t n, uint16_t i);

/* ---- the code, also used by STRD (c5r_strd.c) ---- */
#define C5R_VIT_TB 96               /* Viterbi steps kept */
typedef struct {
    uint16_t pm[2][64];
    uint32_t dec[C5R_VIT_TB][2];
} c5r_vit_t;
/* Channel bit p carries coded bit p * m mod nbits; returns m. */
uint16_t c5r_interleaver(uint16_t nbits);
/* Coded bit c of n bytes, CRC and a zero byte. K = 7, rate 1/2. */
uint8_t c5r_conv_bit(const uint8_t *data, uint8_t n, uint16_t c);
/* Soft bits (positive = 1, +-100) in the order of the code -> n bytes and CRC. Returns 1 if the CRC fits. */
uint8_t c5r_viterbi(const int8_t *soft, c5r_vit_t *v, uint8_t n, uint8_t *out);

/* ---- receiving ---- */
#define C5R_LR_ADC_HZ 20480         /* real samples in, the channel centre at 0 Hz */
#define C5R_LR_CENTER_HZ 1440       /* the middle of the 8 tones above the channel centre */
#define C5R_LR_DECIM 8
#define C5R_LR_N 64                 /* complex samples per symbol after decimation */
#define C5R_LR_RING 256             /* a power of 2; the main loop may stall for about 65 ms */

/* small part, always there: filled by the ADC interrupt */
typedef struct {
    int32_t dc;                     /* mean of the samples, x 1024 */
    int32_t i1, i2, q1, q2, ci1, ci2, cq1, cq2;    /* second-order CIC filter */
    uint16_t phase, step;
    uint8_t n;
    volatile uint16_t wr;           /* complex samples written, modulo 65536 */
    int16_t iq[C5R_LR_RING][2];
} c5r_lr_in_t;

/* large part, may live in shared memory while receiving (under 4 KB) */
#define C5R_LR_OFFS 31              /* carrier offsets searched: +-300 Hz in steps of 20 */
#define C5R_LR_BINS (C5R_LR_OFFS + 14)
#define C5R_LR_HIST (C5R_LR_SYNC * 4)
#define C5R_LR_SOFT (((C5R_LR_MAX + 3) * 16 + 2) / 3 * 3)
typedef struct {
    uint8_t state, len;
    uint8_t jumped;                 /* c5r_lr_hold: when the tone last moved like a message's, 10 ms */
    uint8_t slot;                   /* sync search: newest line of hist */
    uint8_t best_age, best_off;
    uint16_t rd, srd;               /* first sample of the next symbol, of the next search window */
    uint16_t best, side[4];         /* best sync score; offset -1, +1, one line before, after */
    uint16_t best_rd;
    uint16_t sym, nsym, nbits, mul, at;
    uint16_t clear;                 /* how far the strongest tone stands out, summed over CHECK symbols */
    uint16_t last_clear;            /* the last whole sum, a measure of the signal-to-noise ratio */
    int16_t turn;                   /* carrier offset, 1/65536 turn per sample */
    int16_t frac, rate;             /* timing: 1/64 sample; its change per symbol, 1/1024 sample */
    int8_t len_soft[3 * C5R_LR_LENSYM];
    int16_t x[128][2];              /* FFT work */
    union {
        uint8_t hist[C5R_LR_HIST][C5R_LR_BINS];     /* amplitudes, 16 = mean of the line */
        struct {
            int8_t soft[C5R_LR_SOFT];
            c5r_vit_t vit;
        } v;
    } u;
} c5r_lr_rx_t;
/* What the search uses; the rest only from the decoding of a whole message on */
#define C5R_LR_SEARCH_SIZE (offsetof(c5r_lr_rx_t, u) + C5R_LR_HIST * C5R_LR_BINS)

void c5r_lr_in_init(c5r_lr_in_t *in);
void c5r_lr_in(c5r_lr_in_t *in, const uint16_t *adc, uint16_t n);
void c5r_lr_rx_init(c5r_lr_rx_t *r, const c5r_lr_in_t *in);
/* Work on what has arrived; call often. Returns the bytes of a message put into out, CRC
 * checked, or 0. out needs C5R_LR_MAX + 2 bytes. */
uint8_t c5r_lr_rx(c5r_lr_rx_t *r, const c5r_lr_in_t *in, uint8_t *out);
uint8_t c5r_lr_idle(const c5r_lr_rx_t *r);       /* 1 while there is no sign of a message */
uint8_t c5r_lr_receiving(const c5r_lr_rx_t *r);
/* 1: much is waiting to be searched, after a screen for instance. Then no c5r_lr_hold: it takes time the search needs. */
uint8_t c5r_lr_behind(const c5r_lr_rx_t *r, const c5r_lr_in_t *in);
/* The squelch opened t x 10 ms ago: 1 = this may be a long-range message, wait; 0 = it is something else.
 * *tone: the part of the power in one tone within the long-range tones' range, in 1/200, for tests. */
uint8_t c5r_lr_hold(c5r_lr_rx_t *r, const c5r_lr_in_t *in, uint8_t t, uint8_t *tone);

#endif
