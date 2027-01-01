/* Chat5R: milliseconds from the radio chip's crystal instead of the processor's RC oscillator (spec section 4.1).
 * The chip plays a steady tone into the processor's ADC now and then ("a look"). Its phase tells how far the crystal
 * got since the look before, as long as the forecast is less than half a period wrong.
 * SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_XTAL_H
#define C5R_XTAL_H

#include <stdint.h>

#define C5R_XTAL_WORD 5162u         /* the chip's tone register: x 26 MHz / 2^28 = 499.98 Hz */
#define C5R_XTAL_RING 64u           /* samples in the ADC's ring buffer */
#define C5R_XTAL_N 41u              /* samples for one look: one period at 48 MHz / 2343 */

/* Phase of the tone at the newest of the ring's samples, 1/65536 turn. Returns 0 if there is anything but the tone. */
uint8_t c5r_xtal_phase(const uint16_t *ring, uint8_t newest, uint16_t *ph);

typedef struct {
    uint32_t tick, raw;             /* processor time, 10 ms and microseconds, wrapping, at this moment: */
    uint32_t us, ms;                /* crystal microseconds, wrapping; the same in milliseconds */
    uint16_t frac;                  /* and what is left, microseconds */
    int16_t rate;                   /* crystal against processor, units of 2^-20 */
    uint32_t last;                  /* raw at the last good look */
    uint16_t ph0;
    uint8_t phased, good, bad;      /* the phase is known; good looks since then (up to 255), bad ones in a row */
#ifdef ENABLE_C5R_PROBE
    uint16_t looks, rejects, restarts, worst;
#endif
} c5r_xtal_t;

extern c5r_xtal_t c5r_xtal;

/* The tone may have been interrupted: take its phase anew. */
void c5r_xtal_lost(void);
/* A look at processor time raw (microseconds) = tick (10 ms, which takes days to wrap). */
void c5r_xtal_look(uint32_t raw, uint32_t tick, uint16_t ph);
/* Milliseconds at that time. Never goes back. */
uint32_t c5r_xtal_ms(uint32_t raw, uint32_t tick);
/* 10 ms ticks to the next look */
uint8_t c5r_xtal_next(void);

#endif
