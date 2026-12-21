/* Chat5R FFSK modem for the ESP32-C3, integer only and platform independent (also built on
 * the PC by esp32/test to check it against the Python modem).
 * RX: 9,600 samples/s (8 per bit). TX: 19,200 samples/s of 8-bit PWM levels.
 * SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_MODEM_H
#define C5R_MODEM_H

#include <stdint.h>

#include "c5r.h"

#define C5R_RX_FS 9600
#define C5R_TX_FS 19200
#define C5R_RX_SPB 8
#define C5R_TX_SPB 16
#define C5R_SYNC_TOL 4      /* sync bits allowed wrong, of 32 (spec section 1) */

typedef struct {
    int32_t dc;                     /* DC estimate, Q8 */
    uint8_t p1, p0;                 /* reference phases, 16 steps per cycle */
    int32_t ri1[8], rq1[8], ri0[8], rq0[8];
    int32_t si1, sq1, si0, sq0;     /* one-bit moving sums */
    int32_t prev_s;
    uint32_t n;                     /* samples fed */
    uint32_t sync_n;                /* n when the sync word ended (shared clock, spec 4.1) */
    uint32_t pll;                   /* bit clock phase, one wrap per bit */
    uint32_t bits;                  /* last 32 bits */
    uint8_t state, nbits;
    uint16_t len, need;
    uint8_t frame[C5R_MAX_FRAME];
} c5r_rx_t;

void c5r_rx_init(c5r_rx_t *r);
/* Feed one sample (any DC offset, about +-2048 full scale). Returns 1 when a complete frame
 * (bytes after sync, header checked) is in r->frame[0..r->len). */
int c5r_rx_sample(c5r_rx_t *r, int16_t x);

/* Channel busy: mean absolute deviation above `level` for 50 ms (10 ms blocks), then for
 * `tail` more blocks after the audio stops (repeater mode: 100, spec 4.2). */
typedef struct {
    int32_t dc;
    uint32_t acc;
    uint16_t cnt, level, last;
    uint8_t run, busy, tail, left;
} c5r_busy_t;

void c5r_busy_init(c5r_busy_t *b, uint16_t level);
void c5r_busy_sample(c5r_busy_t *b, int16_t x);

typedef struct {
    uint8_t data[20 + C5R_MAX_FRAME + 6 + 2];   /* preamble, sync, frame + fill, tail */
    uint16_t nbits, bit;
    uint32_t lead, silence;         /* samples of unmodulated carrier before and after */
    uint32_t phase;
    uint8_t sub, amp;
    volatile uint8_t state;         /* 0 idle, 1 lead-in, 2 data, 3 trailing silence */
} c5r_tx_t;

/* Prepare a transmission: lead_ms of carrier, 16 preamble bytes 55, sync, frame, a 10 ms tail
 * of alternating bits and 20 ms of carrier. amp = tone amplitude in PWM steps (1-127). */
void c5r_tx_start(c5r_tx_t *t, const uint8_t *frame, uint16_t len, uint16_t lead_ms, uint8_t amp);
/* Next PWM level (128 = silence). Call at C5R_TX_FS. */
uint8_t c5r_tx_sample(c5r_tx_t *t);
static inline int c5r_tx_busy(const c5r_tx_t *t) { return t->state != 0; }

#endif
