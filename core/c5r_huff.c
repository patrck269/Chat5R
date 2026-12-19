/* Chat5R text encodings: raw, packed 7-bit, canonical Huffman v1 (codes derived at call time).
 * SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r.h"

#define NSYM 96
#define SYM_END 95
#define MAXLEN 13

static const uint8_t LEN[NSYM] = {
    3, 8, 9, 11, 13, 13, 11, 8, 10, 9, 11, 10, 7, 8, 6, 8, 8, 8, 8, 7, 8, 8, 8, 7, 8, 8, 8, 11, 12, 11, 12, 7,
    10, 8, 9, 8, 8, 7, 9, 9, 8, 8, 9, 9, 8, 8, 8, 8, 9, 9, 8, 8, 7, 8, 9, 9, 9, 9, 9, 12, 12, 12, 12, 11,
    12, 4, 7, 6, 5, 4, 6, 6, 5, 4, 10, 8, 5, 6, 5, 4, 6, 11, 5, 5, 4, 6, 7, 6, 10, 6, 11, 12, 12, 12, 12, 5,
};

typedef struct {
    uint8_t *out;
    uint16_t nbits;
} bitw_t;

static void put_bits(bitw_t *w, uint16_t v, uint8_t n)
{
    while (n--) {
        uint16_t i = w->nbits++;
        if ((i & 7) == 0)
            w->out[i >> 3] = 0;
        if ((v >> n) & 1)
            w->out[i >> 3] |= (uint8_t)(0x80 >> (i & 7));
    }
}

#ifndef C5R_NO_HUFF_ENC
static void huff_codes(uint16_t *codes)
{
    uint16_t code = 0;
    uint8_t l, i;
    for (l = 1; l <= MAXLEN; l++) {
        for (i = 0; i < NSYM; i++)
            if (LEN[i] == l)
                codes[i] = code++;
        code <<= 1;
    }
}
#endif

uint8_t c5r_text_encode(const char *text, uint8_t *out, uint8_t *enc)
{
    uint16_t n = 0, i, best;
    bitw_t w;
#ifndef C5R_NO_HUFF_ENC
    uint16_t hbits = LEN[SYM_END], hbytes;
#endif
    for (n = 0; text[n]; n++) {
        if ((uint8_t)text[n] < 0x20 || (uint8_t)text[n] > 0x7E || n >= C5R_MAX_TEXT)
            return 0;
#ifndef C5R_NO_HUFF_ENC
        hbits += LEN[text[n] - 0x20];
#endif
    }
    if (!n)
        return 0;
    /* candidates in encoding order; ties keep the lower number */
    *enc = C5R_ENC_RAW;
    best = n;
    if ((n * 7 + 7) / 8 < best) {
        *enc = C5R_ENC_PACK7;
        best = (n * 7 + 7) / 8;
    }
#ifndef C5R_NO_HUFF_ENC
    hbytes = (hbits + 7) / 8;
    if (hbytes < best) {
        *enc = C5R_ENC_HUFF;
        best = hbytes;
    }
#endif
    if (best > C5R_MAX_PAYLOAD)
        return 0;
    w.out = out;
    w.nbits = 0;
    if (*enc == C5R_ENC_RAW) {
        memcpy(out, text, n);
        return (uint8_t)n;
    }
    if (*enc == C5R_ENC_PACK7) {
        for (i = 0; i < n; i++)
            put_bits(&w, (uint8_t)text[i], 7);
    }
#ifndef C5R_NO_HUFF_ENC
    else {
        uint16_t codes[NSYM];
        huff_codes(codes);
        for (i = 0; i < n; i++)
            put_bits(&w, codes[text[i] - 0x20], LEN[text[i] - 0x20]);
        put_bits(&w, codes[SYM_END], LEN[SYM_END]);
    }
#endif
    return (uint8_t)((w.nbits + 7) / 8);
}

/* Huffman: canonical decode one bit at a time, scanning the length table. Returns length or -1. */
int c5r_text_decode(uint8_t enc, const uint8_t *p, uint8_t n, char *out)
{
    uint16_t i, nbits = (uint16_t)n * 8, k = 0;
    if (enc == C5R_ENC_RAW) {
        for (i = 0; i < n; i++)
            out[i] = (char)p[i];
        out[n] = 0;
        return n;
    }
    if (enc == C5R_ENC_PACK7) {
        uint16_t chars = nbits / 7;
        if (chars > C5R_MAX_TEXT + 1)
            return -1;
        for (i = 0; i < chars; i++) {
            uint8_t c = 0, b;
            for (b = 0; b < 7; b++, k++)
                c = (uint8_t)((c << 1) | ((p[k >> 3] >> (7 - (k & 7))) & 1));
            out[i] = (char)c;
        }
        if (chars && out[chars - 1] == 0)
            chars--;
        out[chars] = 0;
        return chars;
    }
    if (enc == C5R_ENC_HUFF) {
        uint16_t code = 0, first = 0, o = 0;
        uint8_t l = 0;
        for (k = 0; k < nbits; k++) {
            uint8_t cnt = 0, s;
            code = (uint16_t)((code << 1) | ((p[k >> 3] >> (7 - (k & 7))) & 1));
            first = (uint16_t)(first << 1);
            l++;
            for (s = 0; s < NSYM; s++)
                if (LEN[s] == l)
                    cnt++;
            if ((uint16_t)(code - first) < cnt) {
                uint8_t want = (uint8_t)(code - first);
                for (s = 0; s < NSYM; s++)
                    if (LEN[s] == l && want-- == 0)
                        break;
                if (s == SYM_END) {
                    out[o] = 0;
                    return o;
                }
                if (o >= C5R_MAX_TEXT)
                    return -1;
                out[o++] = (char)(s + 0x20);
                code = first = 0;
                l = 0;
            } else {
                first = (uint16_t)(first + cnt);
                if (l >= MAXLEN)
                    return -1;
            }
        }
        return -1;
    }
    return -1;
}
