/* Chat5R fast data, the computer's part: see c5r_wave_host.h. SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r_wave_host.h"

void c5r_wvh_init(c5r_wvh_t *h, uint8_t levels, uint32_t clock, uint16_t cycles)
{
    /* the radio's samples a second / ours = clock x 1000 / 65536 / cycles / 38400 */
    const int32_t step = (int32_t)((uint64_t)clock * 256000u / ((uint64_t)cycles * C5R_WVH_RATE));
    int8_t i;
    memset(h, 0, sizeof *h);
    h->end = C5R_WVH_LANES;
    c5r_rs_init(0);
    for (i = 0; i < C5R_WVH_LANES; i++) {
        c5r_wvh_lane_t *const l = &h->lane[i];
        c5r_wv_rx_init(&l->rx, levels, C5R_WV_FRAME);
        l->step = l->inc = (uint32_t)(step + step / (1000000 / C5R_WVH_LANE) * (i - C5R_WVH_LANES / 2));
    }
}

/* 32 of our samples are ready; 1: this lane has read its first block */
static uint8_t work(c5r_wvh_lane_t *l, uint8_t alone, c5r_wvh_got got, void *ctx)
{
    uint8_t good = 0;
    l->n = 0;
    c5r_wv_in(&l->rx, l->out, 32);
    for (;;) {
        const uint8_t e = c5r_wv_rx(&l->rx);
        if (e == C5R_WV_NONE)
            break;
        if (e == C5R_WV_GOT) {
            const int8_t fixed = c5r_rs_decode(l->rx.buf, C5R_WV_FRAME);
            good |= fixed >= 0;
            if (alone || good)
                got(ctx, l->rx.buf, fixed, l->rx.slips, (uint16_t)(l->rx.err >> 10));
        }
    }
    l->inc = l->step + (uint32_t)(c5r_wv_trim(&l->rx, 32) * 8);     /* 1/65536 sample spread over the next 32 */
    return good;
}

void c5r_wvh_in(c5r_wvh_t *h, const uint16_t *s, uint32_t n, c5r_wvh_got got, void *ctx)
{
    for (; n; n--, s++) {
        const int32_t x = *s & 0xFFFu;
        uint8_t i;
        for (i = h->first; i < h->end; i++) {
            c5r_wvh_lane_t *const l = &h->lane[i];
            const int32_t d = x - l->last;
            for (; l->pos < 1u << 24; l->pos += l->inc) {
                l->out[l->n++] = (uint16_t)(l->last + ((d * (int32_t)(l->pos >> 12) + 2048) >> 12));
                if (l->n == 32u && work(l, h->end - h->first == 1, got, ctx)) {
                    h->first = i;
                    h->end = (uint8_t)(i + 1u);
                }
            }
            l->pos -= 1u << 24;
            l->last = (uint16_t)x;
        }
    }
}

static uint32_t put(uint8_t *out, uint32_t at, uint8_t v)
{
    out[at >> 2] |= (uint8_t)(v << (6u - 2u * (at & 3u)));
    return at + 1u;
}

uint32_t c5r_wvh_head(uint8_t levels, uint8_t *out, uint32_t at)
{
    uint16_t i, s;
    for (i = 0; i < C5R_WV_HEAD; i++)
        at = put(out, at, c5r_wv_head(levels, i, &s));
    return at;
}

uint32_t c5r_wvh_frame(uint8_t levels, const uint8_t *data, uint8_t *out, uint32_t at)
{
    uint8_t b[C5R_WV_FRAME], sym[16], i;
    uint16_t k;
    memcpy(b, data, C5R_WVH_DATA);
    c5r_rs_encode(b, C5R_WVH_DATA);
    c5r_wv_scramble(b, C5R_WV_FRAME);
    for (k = 0; k < C5R_WV_FRAME;) {
        k = (uint16_t)(k + c5r_wv_group(levels, b + k, sym));
        for (i = 0; i < c5r_wv_group_symbols(levels); i++)
            at = put(out, at, sym[i]);
    }
    for (i = 0; i < C5R_WV_MARK; i++)
        at = put(out, at, c5r_wv_mark(levels, i));
    return at;
}
