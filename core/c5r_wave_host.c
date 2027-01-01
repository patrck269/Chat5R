/* Chat5R fast data, the computer's part: see c5r_wave_host.h. SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r_wave_host.h"

void c5r_wvh_init(c5r_wvh_t *h, uint8_t levels, uint32_t clock, uint16_t cycles)
{
    memset(h, 0, sizeof *h);
    c5r_rs_init(0);
    c5r_wv_rx_init(&h->rx, levels, C5R_WV_FRAME);
    /* the radio's samples a second / ours = clock x 1000 / 65536 / cycles / 38400 */
    h->step = h->inc = (uint32_t)((uint64_t)clock * 256000u / ((uint64_t)cycles * C5R_WVH_RATE));
}

void c5r_wvh_in(c5r_wvh_t *h, const uint16_t *s, uint32_t n, c5r_wvh_got got, void *ctx)
{
    h->in += n;
    for (; n; n--, s++) {
        const int32_t x = *s & 0xFFFu, d = x - h->last;
        for (; h->pos < 1u << 24; h->pos += h->inc) {
            h->out[h->n++] = (uint16_t)(h->last + ((d * (int32_t)(h->pos >> 12) + 2048) >> 12));
            if (h->n < 32u)
                continue;
            h->n = 0;
            c5r_wv_in(&h->rx, h->out, 32);
            for (;;) {
                const uint8_t e = c5r_wv_rx(&h->rx);
                if (e == C5R_WV_NONE)
                    break;
                if (e == C5R_WV_GOT) {
                    const int8_t fixed = c5r_rs_decode(h->rx.buf, C5R_WV_FRAME);
                    got(ctx, h->rx.buf, fixed, h->rx.slips, (uint16_t)(h->rx.err >> 10));
                }
            }
            h->inc = h->step + (uint32_t)(c5r_wv_trim(&h->rx, 32) * 8);     /* 1/65536 sample spread over the next 32 */
        }
        h->pos -= 1u << 24;
        h->last = (uint16_t)x;
    }
}

static uint32_t put(uint8_t *out, uint32_t at, uint8_t v)
{
    out[at >> 2] |= (uint8_t)(v << (6u - 2u * (at & 3u)));
    return at + 1u;
}

uint32_t c5r_wvh_head(uint8_t levels, uint8_t *out, uint32_t at)
{
    uint16_t i;
    for (i = 0; i < C5R_WV_HEAD; i++)
        at = put(out, at, c5r_wv_head(levels, i));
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
