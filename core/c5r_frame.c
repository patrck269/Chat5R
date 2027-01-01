/* Chat5R frame: base-40, CRC, Golay blocks, interleaver, PN9 whitening.
 * SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r.h"

#define HALF_LIMIT 102400000UL       /* 40^5 */

const c5r_call_t C5R_CALL_CQ = { 8768000UL, 0 };   /* "CQ" */

void c5r_put32(uint8_t *p, uint32_t v)
{
    uint8_t i;
    for (i = 0; i < 4; i++)
        p[i] = (uint8_t)(v >> (24 - 8 * i));
}

uint32_t c5r_get32(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static const char ALPHA[] = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/.";

uint16_t c5r_crc16(const uint8_t *p, uint16_t n, uint16_t crc)
{
    uint8_t i;
    while (n--) {
        crc ^= (uint16_t)(*p++) << 8;
        for (i = 0; i < 8; i++)
            crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
    return crc;
}

static int8_t alpha_index(char c)
{
    int8_t i;
    if (c >= 'a' && c <= 'z')
        c = (char)(c - 32);
    for (i = 1; i < 40; i++)   /* space is padding only */
        if (ALPHA[i] == c)
            return i;
    return -1;
}

/* The first n characters of s (1-10), right-padded with spaces. */
static int enc_name(const char *s, uint8_t n, c5r_call_t *out)
{
    uint8_t i;
    out->hi = out->lo = 0;
    if (n == 0 || n > C5R_NAME_LEN)
        return -1;
    for (i = 0; i < C5R_NAME_LEN; i++) {
        int8_t k = 0;
        uint32_t *half = i < 5 ? &out->hi : &out->lo;
        if (i < n && (k = alpha_index(s[i])) < 0)
            return -1;
        *half = *half * 40 + (uint32_t)k;
    }
    return 0;
}

static uint8_t token_len(const char *s)
{
    uint8_t t = 0;
    while (s[t] && s[t] != ' ' && t < 255)
        t++;
    return t;
}

int c5r_call_enc(const char *s, c5r_call_t *out)
{
    uint8_t n = token_len(s);
    return enc_name(s, n, out) ? -1 : n;
}

uint8_t c5r_call_dec(c5r_call_t v, char *out)
{
    int8_t i;
    uint8_t n = C5R_NAME_LEN;
    for (i = 9; i >= 0; i--) {
        uint32_t *half = i < 5 ? &v.hi : &v.lo;
        out[i] = ALPHA[*half % 40];
        *half /= 40;
    }
    while (n && out[n - 1] == ' ')
        n--;
    out[n] = 0;
    return n;
}

int c5r_addr_parse(const char *s, c5r_call_t *call, uint8_t *ssid, uint8_t *used)
{
    uint8_t t = token_len(s), n = t, d = 0, k;
    uint8_t v = 0;
    while (d < 3 && d < t && s[t - 1 - d] >= '0' && s[t - 1 - d] <= '9')
        d++;
    if (d >= 1 && d <= 2 && t > d + 1 && s[t - 1 - d] == '-') {   /* "-<1-2 digits>" */
        n = (uint8_t)(t - d - 1);
        for (k = (uint8_t)(n + 1); k < t; k++)
            v = (uint8_t)(v * 10 + (s[k] - '0'));
        if (v > 15)
            return -1;
    }
    if (enc_name(s, n, call))
        return -1;
    *ssid = v;
    if (used)
        *used = t;
    return 0;
}

uint8_t c5r_addr_fmt(c5r_call_t call, uint8_t ssid, char *out)
{
    uint8_t n = c5r_call_dec(call, out);
    out[n++] = '-';
    if (ssid >= 10) {
        out[n++] = '1';
        ssid -= 10;
    }
    out[n++] = (char)('0' + ssid);
    out[n] = 0;
    return n;
}

/* Names occupy header bits 32..139, MSB first: src hi, src lo, dst hi, dst lo (27 bits each);
 * bits 140..143 are zero. */
static void put27(uint8_t *b, uint8_t *pos, uint32_t v)
{
    uint8_t n = 27;
    while (n--) {
        if ((v >> n) & 1)
            b[*pos >> 3] |= (uint8_t)(0x80 >> (*pos & 7));
        (*pos)++;
    }
}

static uint32_t get27(const uint8_t *b, uint8_t *pos)
{
    uint32_t v = 0;
    uint8_t n = 27;
    while (n--) {
        v = (v << 1) | ((b[*pos >> 3] >> (7 - (*pos & 7))) & 1);
        (*pos)++;
    }
    return v;
}

void c5r_hdr_pack(const c5r_hdr_t *h, uint8_t hb[C5R_HDR_BYTES])
{
    uint8_t pos = 32;
    memset(hb, 0, C5R_HDR_BYTES);
    hb[0] = (uint8_t)(0x80 | (h->type << 3) | (h->enc << 1) | (h->ack_req ? 1 : 0));   /* version 2 */
    hb[1] = h->len;
    hb[2] = h->id;
    hb[3] = (uint8_t)((h->src_ssid << 4) | (h->dst_ssid & 0xF));
    put27(hb, &pos, h->src.hi);
    put27(hb, &pos, h->src.lo);
    put27(hb, &pos, h->dst.hi);
    put27(hb, &pos, h->dst.lo);
}

/* PN9 whitening of buf[0..n) where buf[0] is frame byte `offset`. */
static void whiten(uint8_t *buf, uint16_t n, uint16_t offset)
{
    uint16_t st = 0x1FF, i;
    uint8_t k;
    for (i = 0; i < offset + n; i++) {
        if (i >= offset)
            buf[i - offset] ^= (uint8_t)st;
        for (k = 0; k < 8; k++)
            st = (uint16_t)((st >> 1) | (((st ^ (st >> 5)) & 1) << 8));
    }
}

static uint16_t n3_of(uint8_t len)
{
    return (uint16_t)(((len + 2 + 2) / 3) * 3);
}

uint16_t c5r_frame_len(uint8_t len)
{
    return (uint16_t)(C5R_HDR_SPAN + (len ? 2 * n3_of(len) : 0));
}

/* Golay-encode the W words packed in info (3 bytes per 2 words) and interleave into out. */
static void encode_block(uint8_t *out, uint8_t W, const uint8_t *info)
{
    uint8_t w, b;
    memset(out, 0, (uint16_t)W * 3);
    for (w = 0; w < W; w++) {
        const uint8_t *t = info + (w >> 1) * 3;
        uint16_t d = (w & 1) ? (uint16_t)(((t[1] & 0xF) << 8) | t[2])
                             : (uint16_t)((t[0] << 4) | (t[1] >> 4));
        uint32_t cw = c5r_golay_enc(d);
        for (b = 0; b < 24; b++)
            if (cw & (1UL << (23 - b))) {
                uint16_t p = (uint16_t)b * W + w;
                out[p >> 3] |= (uint8_t)(0x80 >> (p & 7));
            }
    }
}

static uint32_t take_cw(const uint8_t *in, uint8_t W, uint8_t w)
{
    uint32_t cw = 0;
    uint8_t b;
    for (b = 0; b < 24; b++) {
        uint16_t p = (uint16_t)b * W + w;
        cw = (cw << 1) | ((in[p >> 3] >> (7 - (p & 7))) & 1);
    }
    return cw;
}

static void word_put(uint8_t *t, uint8_t odd, uint16_t d)
{
    if (odd) {
        t[1] = (uint8_t)((t[1] & 0xF0) | (d >> 8));
        t[2] = (uint8_t)d;
    } else {
        t[0] = (uint8_t)(d >> 4);
        t[1] = (uint8_t)((t[1] & 0x0F) | ((d & 0xF) << 4));
    }
}

uint16_t c5r_build(const c5r_hdr_t *h, const uint8_t *payload, uint8_t *out)
{
    uint8_t hx[C5R_HDR_BYTES + 3];
    uint16_t chk, hcrc, n = C5R_HDR_SPAN;

    /* 14 words: 12 from the header bytes, word 12 (even) = time bits 11-0, word 13 = check.
     * The time is 0 when not valid; the payload CRC starts from the header without it. */
    c5r_hdr_pack(h, hx);
    hcrc = c5r_crc16(hx, C5R_HDR_BYTES, 0xFFFF);
    if (h->tvalid)
        hx[1] |= 0x80;
    hx[C5R_HDR_BYTES - 1] |= (uint8_t)(h->time >> 12);
    hx[C5R_HDR_BYTES] = (uint8_t)(h->time >> 4);
    hx[C5R_HDR_BYTES + 1] = (uint8_t)(h->time << 4);
    chk = c5r_crc16(hx, C5R_HDR_BYTES + 2, 0xFFFF) & 0xFFF;
    hx[C5R_HDR_BYTES + 1] |= (uint8_t)(chk >> 8);
    hx[C5R_HDR_BYTES + 2] = (uint8_t)chk;
    encode_block(out, 14, hx);
    if (h->len) {
        uint8_t info[C5R_MAX_PAYLOAD + 2];
        uint16_t n3 = n3_of(h->len);
        uint16_t crc = c5r_crc16(payload, h->len, hcrc);
        memcpy(info, payload, h->len);
        info[h->len] = (uint8_t)(crc >> 8);
        info[h->len + 1] = (uint8_t)crc;
        memset(info + h->len + 2, 0, n3 - h->len - 2);
        encode_block(out + C5R_HDR_SPAN, (uint8_t)(2 * n3 / 3), info);
        n = (uint16_t)(n + 2 * n3);
    }
    whiten(out, n, 0);
    return n;
}

uint16_t c5r_tx_pad(uint8_t *buf, uint16_t n)
{
    uint16_t m = (uint16_t)(((n + 2u + 7u) & ~7u) - 2u);   /* 2 + frame + fill = 8k */
    memset(buf + n, 0, m - n);
    whiten(buf + n, m - n, n);
    return m;
}

int c5r_parse_header(const uint8_t *in, c5r_hdr_t *h, uint8_t hb[C5R_HDR_BYTES])
{
    uint8_t raw[C5R_HDR_CODED], t[C5R_HDR_BYTES + 3], w, pos = 32;
    uint16_t d, chk;
    memset(t, 0, sizeof t);
    memcpy(raw, in, C5R_HDR_CODED);
    whiten(raw, C5R_HDR_CODED, 0);
    for (w = 0; w < 14; w++) {
        if (c5r_golay_dec(take_cw(raw, 14, w), &d) < 0)
            return -1;
        word_put(t + (w >> 1) * 3, w & 1, d);
    }
    /* word 13 (odd), the check, is the low nibble of t[19] and t[20] */
    chk = (uint16_t)(((t[C5R_HDR_BYTES + 1] & 0xF) << 8) | t[C5R_HDR_BYTES + 2]);
    t[C5R_HDR_BYTES + 1] &= 0xF0;
    if ((c5r_crc16(t, C5R_HDR_BYTES + 2, 0xFFFF) & 0xFFF) != chk)
        return -1;
    h->tvalid = t[1] >> 7;
    h->time = (uint16_t)(((t[C5R_HDR_BYTES - 1] & 0xF) << 12) | (t[C5R_HDR_BYTES] << 4) |
                         (t[C5R_HDR_BYTES + 1] >> 4));
    t[1] &= 0x7F;
    t[C5R_HDR_BYTES - 1] &= 0xF0;
    if ((t[0] >> 6) != 2 || t[1] > C5R_MAX_PAYLOAD || (!h->tvalid && h->time))
        return -1;
    h->src.hi = get27(t, &pos);
    h->src.lo = get27(t, &pos);
    h->dst.hi = get27(t, &pos);
    h->dst.lo = get27(t, &pos);
    if (h->src.hi < 64000UL * 40 || h->dst.hi < 64000UL * 40 ||   /* empty name: first char space */
        h->src.hi >= HALF_LIMIT || h->src.lo >= HALF_LIMIT || h->dst.hi >= HALF_LIMIT || h->dst.lo >= HALF_LIMIT)
        return -1;
    memcpy(hb, t, C5R_HDR_BYTES);
    h->type = (t[0] >> 3) & 7;
    h->enc = (t[0] >> 1) & 3;
    h->ack_req = t[0] & 1;
    h->len = t[1];
    h->id = t[2];
    h->src_ssid = t[3] >> 4;
    h->dst_ssid = t[3] & 0xF;
    return 0;
}

int c5r_payload_words(uint8_t *frame, uint8_t len, uint16_t *words, uint8_t *fail)
{
    uint16_t n3 = n3_of(len);
    uint8_t W = (uint8_t)(2 * n3 / 3), w, nf = 0;
    uint8_t *blk = frame + C5R_HDR_SPAN;
    whiten(blk, 2 * n3, C5R_HDR_SPAN);
    memset(fail, 0, (C5R_MAX_WORDS + 7) / 8);
    for (w = 0; w < W; w++)
        if (c5r_golay_dec(take_cw(blk, W, w), &words[w]) < 0) {
            words[w] = 0;
            fail[w >> 3] |= (uint8_t)(1 << (w & 7));
            nf++;
        }
    return nf;
}

int c5r_payload_check(const uint8_t hb[C5R_HDR_BYTES], uint8_t len, const uint16_t *words, uint8_t *payload)
{
    uint8_t W = (uint8_t)(2 * n3_of(len) / 3), w, t[3] = {0, 0, 0};
    uint16_t i = 0, crc_rx = 0, crc;
    for (w = 0; w < W; w += 2) {
        uint8_t k;
        word_put(t, 0, words[w]);
        word_put(t, 1, words[w + 1]);
        for (k = 0; k < 3; k++, i++) {
            if (i < len)
                payload[i] = t[k];
            else if (i < (uint16_t)len + 2)
                crc_rx = (uint16_t)((crc_rx << 8) | t[k]);
        }
    }
    crc = c5r_crc16(payload, len, c5r_crc16(hb, C5R_HDR_BYTES, 0xFFFF));
    return crc == crc_rx ? 0 : -1;
}
