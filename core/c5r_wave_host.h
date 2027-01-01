/* Chat5R fast data, the computer's or phone's part (spec: experiment): raw samples of a radio -> blocks, and blocks -> symbols for a
 * radio. The radio's part are the apps DATA RX and DATA TX (fw-k1/App/apps). Integers only, no tables but those of c5r_wave.c, about
 * 8 KB of state. One direction at a time. SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_WAVE_HOST_H
#define C5R_WAVE_HOST_H

#include "c5r_wave.h"

#define C5R_WVH_DATA (C5R_WV_FRAME - C5R_WV_PARITY)
#define C5R_WVH_RATE 38400u             /* samples a second that the receiver of c5r_wave.c wants */
/* The two radios' clocks wander by some hundred ppm within a second, and a receiver follows up to about 700: so there are three, set for clocks
 * LANE ppm apart. The first one that reads a block goes on alone. */
#define C5R_WVH_LANES 3
#define C5R_WVH_LANE 1000
typedef struct {
    c5r_wv_rx_t rx;
    uint32_t step, inc, pos;            /* samples of the radio for one of ours, x 2^24: nominal, now; where the next one lies */
    uint16_t last, out[32];
    uint8_t n;
} c5r_wvh_lane_t;
typedef struct {
    c5r_wvh_lane_t lane[C5R_WVH_LANES];
    uint8_t first, end;                 /* the lanes at work */
} c5r_wvh_t;

/* data: C5R_WVH_DATA bytes; fixed: wrong bytes put right, -1: too many, data is worthless; slips: wrong ones of the 16 symbols after it;
 * err: mean error of a symbol, 1/1024 of the outer level. Blocks before the first readable one are not told. */
typedef void (*c5r_wvh_got)(void *ctx, const uint8_t *data, int8_t fixed, uint8_t slips, uint16_t err);

/* clock: processor cycles in 1 ms x 2^16, as the app says; cycles of them from one sample to the next */
void c5r_wvh_init(c5r_wvh_t *h, uint8_t levels, uint32_t clock, uint16_t cycles);
/* samples as they come; calls got for every block */
void c5r_wvh_in(c5r_wvh_t *h, const uint16_t *s, uint32_t n, c5r_wvh_got got, void *ctx);

/* Two bits for each symbol, the first in the top bits, whatever the levels (2 or 4). out holds symbols / 4 + 1 bytes, zeroed by the
 * caller; at: number of the first symbol. Both return the number of the next symbol. c5r_rs_init(1) before. */
uint32_t c5r_wvh_head(uint8_t levels, uint8_t *out, uint32_t at);
uint32_t c5r_wvh_frame(uint8_t levels, const uint8_t *data, uint8_t *out, uint32_t at);

#endif
