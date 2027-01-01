/* Chat5R fast data, experiment: 2 to 8 levels of the carrier's frequency at 9600 symbols per second, received by the processor from
 * the radio chip's FM output. Frames of up to 255 bytes with a Reed-Solomon code, any number of them in one transmission.
 * Measurements: spec/phy-measurements.md. Integer only. SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_WAVE_H
#define C5R_WAVE_H

#include <stdint.h>

/* ---- format ----
 * lead-in, LEAD symbols of the outer levels in turn, SYNC, TRAIN symbols of all levels, then frames: a frame's bytes, MARK symbols */
#define C5R_WV_LEAD 32
#define C5R_WV_SYNC 64
#define C5R_WV_TRAIN 256
#define C5R_WV_MARK 16
#define C5R_WV_HEAD (C5R_WV_LEAD + C5R_WV_SYNC + C5R_WV_TRAIN)
#define C5R_WV_FRAME 255            /* bytes, check bytes included */
#ifndef C5R_WV_PARITY
#define C5R_WV_PARITY 16            /* half as many wrong bytes are put right */
#endif

/* Level (0 to m - 1) of symbol i of the head (from the training part's first one on in their order), and of a mark */
uint8_t c5r_wv_head(uint8_t m, uint16_t i, uint16_t *s);      /* s: kept by the caller from one to the next */
uint8_t c5r_wv_mark(uint8_t m, uint16_t i);
/* Symbols that carry n bytes: n must fill whole groups (m = 2, 4: 1, 6: 5, 8: 3 bytes) */
uint16_t c5r_wv_symbols(uint8_t m, uint16_t n);
/* bytes of one group -> its symbols (8, 4, 16 or 8), and back; the number of bytes */
uint8_t c5r_wv_group(uint8_t m, const uint8_t *in, uint8_t *sym);
uint8_t c5r_wv_ungroup(uint8_t m, const uint8_t *sym, uint8_t *out);
uint8_t c5r_wv_group_symbols(uint8_t m);
/* Scrambling, the same for every frame */
void c5r_wv_scramble(uint8_t *p, uint16_t n);

/* ---- Reed-Solomon, GF(256), x^8 + x^4 + x^3 + x^2 + 1, roots a^0 .. a^(parity - 1) ---- */
void c5r_rs_init(uint8_t sending);                      /* before the others: the tables to encode, or those to decode */
void c5r_rs_encode(uint8_t *p, uint8_t n);              /* n data bytes, room for C5R_WV_PARITY more */
int8_t c5r_rs_decode(uint8_t *p, uint8_t n);            /* n with the check bytes -> wrong bytes put right, -1: too many */

/* ---- receiver ---- */
#define C5R_WV_SPS 4                /* samples per symbol */
#define C5R_WV_RING 1024            /* a power of 2 */
#define C5R_WV_PRE 3                /* the filter begins so many symbols before the one it decides, */
#define C5R_WV_POST 3               /* and ends so many after it; two values a symbol */
#define C5R_WV_FF (2 * (C5R_WV_PRE + C5R_WV_POST) + 1)
#define C5R_WV_FB 3
typedef struct {
    volatile uint16_t wr;           /* samples written */
    int16_t x[C5R_WV_RING];         /* minus 2048 */
    uint16_t rd;
    uint8_t m, state, raw;
    uint16_t k;                     /* symbols of this state done */
    uint16_t pn;                    /* for c5r_wv_head */
    uint16_t need;                  /* bytes a frame has */
    uint16_t bytes;                 /* of this frame */
    int32_t sum;                    /* of |x| over the sync's length */
    int16_t gain, best;             /* x16: brings the outer level to 4096 */
    int32_t corr;
    int32_t w[C5R_WV_FF];           /* x 2^24 */
    int32_t b[C5R_WV_FB];
    int32_t c;                      /* x 2^24 */
    int16_t hist[C5R_WV_FB];
    int32_t tau, rate;              /* time: to do, in 1/65536 sample, and per symbol, 1/64 of that */
    uint8_t sym[16];
    uint8_t slips;                  /* wrong symbols in the last mark */
    uint32_t err;                   /* mean size of the error, x 4096 x 256 */
    uint8_t buf[C5R_WV_FRAME];
} c5r_wv_rx_t;

enum { C5R_WV_NONE, C5R_WV_STARTED, C5R_WV_GOT, C5R_WV_LOST };
void c5r_wv_rx_init(c5r_wv_rx_t *r, uint8_t m, uint16_t need);
void c5r_wv_in(c5r_wv_rx_t *r, const uint16_t *adc, uint16_t n);
/* Work on what has arrived; call until it returns NONE. GOT: a frame is in r->buf, descrambled, not yet checked by the code. */
uint8_t c5r_wv_rx(c5r_wv_rx_t *r);
/* By how much the next samples should come later, in 1/65536 sample: to be asked for after every block of n of them */
int32_t c5r_wv_trim(c5r_wv_rx_t *r, uint16_t n);

#endif
