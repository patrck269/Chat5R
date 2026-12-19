/* Chat5R frame: base-40, CRC, Golay blocks, interleaver, PN9 whitening.
 * SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r.h"

const uint32_t C5R_CALL_CQ = 0x14E79000UL;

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

uint32_t c5r_call_enc(const char *s, uint8_t *used)
{
    uint32_t v = 0;
    uint8_t i, n = 0;
    for (i = 0; i < 6; i++) {
        int8_t k = 0;
        if (n == i && s[i] && s[i] != '-' && s[i] != ' ') {
            k = alpha_index(s[i]);
            if (k < 0)
                return 0;
            n++;
        }
        v = v * 40 + (uint32_t)k;
    }
    if (n == 0 || (s[n] && s[n] != '-' && s[n] != ' '))
        return 0;
    if (used)
        *used = n;
    return v;
}

uint8_t c5r_call_dec(uint32_t v, char *out)
{
    int8_t i;
    uint8_t n = 6;
    for (i = 5; i >= 0; i--) {
        out[i] = ALPHA[v % 40];
        v /= 40;
    }
    while (n && out[n - 1] == ' ')
        n--;
    out[n] = 0;
    return n;
}

int c5r_addr_parse(const char *s, uint32_t *call, uint8_t *ssid, uint8_t *used)
{
    uint8_t n, k = 0;
    uint16_t v = 0;
    *call = c5r_call_enc(s, &n);
    if (!*call)
        return -1;
    if (s[n] == '-') {
        n++;
        while (s[n] >= '0' && s[n] <= '9' && k < 2) {
            v = (uint16_t)(v * 10 + (s[n++] - '0'));
            k++;
        }
        if (!k || v > 15)
            return -1;
    }
    if (s[n] && s[n] != ' ')
        return -1;
    *ssid = (uint8_t)v;
    if (used)
        *used = n;
    return 0;
}

uint8_t c5r_addr_fmt(uint32_t call, uint8_t ssid, char *out)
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

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}

static uint32_t get32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

void c5r_hdr_pack(const c5r_hdr_t *h, uint8_t hb[12])
{
    hb[0] = (uint8_t)((h->type << 3) | (h->enc << 1) | (h->ack_req ? 1 : 0));
    hb[1] = h->len;
    hb[2] = h->id;
    put32(hb + 3, h->src);
    hb[7] = (uint8_t)((h->src_ssid << 4) | (h->dst_ssid & 0xF));
    put32(hb + 8, h->dst);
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
    uint8_t hb[15];
    uint16_t chk, n = C5R_HDR_SPAN;

    c5r_hdr_pack(h, hb);
    chk = c5r_crc16(hb, 12, 0xFFFF) & 0xFFF;
    hb[12] = (uint8_t)(chk >> 4);
    hb[13] = (uint8_t)(chk << 4);
    hb[14] = 0;
    /* 9 words: 8 from the header bytes; word 8 (even) = (hb[12]<<4)|(hb[13]>>4) = check */
    encode_block(out, 9, hb);
    out[C5R_HDR_CODED] = 0;

    if (h->len) {
        uint8_t info[C5R_MAX_PAYLOAD + 2];
        uint16_t n3 = n3_of(h->len);
        uint16_t crc = c5r_crc16(payload, h->len, c5r_crc16(hb, 12, 0xFFFF));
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

int c5r_parse_header(const uint8_t *in, c5r_hdr_t *h, uint8_t hb[12])
{
    uint8_t raw[C5R_HDR_CODED], t[15], w;
    uint16_t d;
    memset(t, 0, sizeof t);
    memcpy(raw, in, C5R_HDR_CODED);
    whiten(raw, C5R_HDR_CODED, 0);
    for (w = 0; w < 9; w++) {
        if (c5r_golay_dec(take_cw(raw, 9, w), &d) < 0)
            return -1;
        word_put(t + (w >> 1) * 3, w & 1, d);
    }
    /* word 8 (even) landed in t[12] and the high nibble of t[13] */
    if ((c5r_crc16(t, 12, 0xFFFF) & 0xFFF) != (uint16_t)((t[12] << 4) | (t[13] >> 4)))
        return -1;
    if ((t[0] >> 6) || (t[1] & 0x80) || t[1] > C5R_MAX_PAYLOAD)
        return -1;
    memcpy(hb, t, 12);
    h->type = (t[0] >> 3) & 7;
    h->enc = (t[0] >> 1) & 3;
    h->ack_req = t[0] & 1;
    h->len = t[1];
    h->id = t[2];
    h->src = get32(t + 3);
    h->src_ssid = t[7] >> 4;
    h->dst_ssid = t[7] & 0xF;
    h->dst = get32(t + 8);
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

int c5r_payload_check(const uint8_t hb[12], uint8_t len, const uint16_t *words, uint8_t *payload)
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
    crc = c5r_crc16(payload, len, c5r_crc16(hb, 12, 0xFFFF));
    return crc == crc_rx ? 0 : -1;
}
