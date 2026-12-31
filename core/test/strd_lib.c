/* The STRD and long-range receivers as a library for tools/strd_sim.py. SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r_strd.h"
#ifdef _WIN32
#define X __declspec(dllexport)
#else
#define X
#endif
/* feeds n samples in blocks of 32; the main loop runs every `every` blocks. events: [sample, kind, value] kind 1 sync, 2 message, 3 dropped */
X int run(const uint16_t *adc, int n, int every, int *ev, int maxev, uint8_t *msgs)
{
    static c5r_strd_t r; static c5r_strd_msg_t m; int i, ne = 0, st = 0, b = 0;
    memset(&m, 0, sizeof m); c5r_strd_init(&r);
    for (i = 0; i + 32 <= n; i += 32) {
        uint8_t k; int s;
        c5r_strd_in(&r, adc + i, 32);
        if (++b < every) continue;
        b = 0;
        k = c5r_strd_rx(&r, &m);
        s = r.state;
        if (ne < maxev && s != st && !(st && s)) { ev[3 * ne] = i + 32; ev[3 * ne + 1] = s ? 1 : k ? 2 : 3; ev[3 * ne + 2] = s ? (int)(m.turn >> 8) : r.len; ne++; }
        else if (k && ne < maxev) { ev[3 * ne] = i + 32; ev[3 * ne + 1] = 2; ev[3 * ne + 2] = k; ne++; }
        if (k) { msgs[0] = k; memcpy(msgs + 1, r.u.msg, k); }
        st = s;
    }
    return ne;
}
X int enc(uint8_t *data, int n, uint8_t *out) { return c5r_strd_encode(data, (uint8_t)n, out); }
X int sizes(int k) { return k == 0 ? (int)sizeof(c5r_strd_t) : k == 1 ? (int)sizeof(c5r_strd_msg_t) : (int)sizeof(c5r_lr_rx_t); }

/* the long-range receiver on the same samples: events as above, kind 1 = start recognized, 4 = length accepted, 2 message */
X int run_lr(const uint16_t *adc, int n, int *ev, int maxev, uint8_t *msgs)
{
    static c5r_lr_in_t in; static c5r_lr_rx_t r; uint8_t out[C5R_LR_MAX + 3]; int i, ne = 0, st = 0;
    c5r_lr_in_init(&in); c5r_lr_rx_init(&r, &in); msgs[0] = 0;
    for (i = 0; i + 32 <= n; i += 32) {
        uint8_t k; int s;
        c5r_lr_in(&in, adc + i, 32); k = c5r_lr_rx(&r, &in, out); s = r.state;
        if (ne < maxev && s != st && s) { ev[3 * ne] = i + 32; ev[3 * ne + 1] = s == 1 ? 1 : 4; ev[3 * ne + 2] = r.len; ne++; }
        if (k) { msgs[0] = k; memcpy(msgs + 1, out, k); if (ne < maxev) { ev[3 * ne] = i + 32; ev[3 * ne + 1] = 2; ev[3 * ne + 2] = k; ne++; } }
        st = s;
    }
    return ne;
}
/* false starts: confirm() passes and messages in n samples */
X int run_long(const uint16_t *adc, int n, int first, int *cnt)
{
    static c5r_strd_t r; static c5r_strd_msg_t m; static int st; int i;
    if (first) { c5r_strd_init(&r); st = 0; }
    for (i = 0; i + 32 <= n; i += 32) { uint8_t k; c5r_strd_in(&r, adc + i, 32); k = c5r_strd_rx(&r, &m); if (r.state && !st) cnt[0]++; if (r.state == 2 && st < 2) cnt[1]++; if (k) cnt[2]++; st = r.state; }
    return 0;
}
