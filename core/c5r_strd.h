/* Chat5R STRD: 2400 baud, 2-tone FSK of the carrier 3.2 kHz above the channel's centre, received in
 * software from the same samples as long range (c5r_lr.h).
 * SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_STRD_H
#define C5R_STRD_H

#include <stdint.h>
#include "c5r_lr.h"

#define C5R_STRD_BAUD 2400
#define C5R_STRD_CENTER_HZ 3200     /* above the channel's centre */
#define C5R_STRD_SPACING 1200       /* Hz between the tones: a quarter turn per bit */
#define C5R_STRD_SYNC 64            /* bits */
#define C5R_STRD_LENBITS 24
#define C5R_STRD_MIN C5R_LR_MIN     /* message bytes as in long range (c5r_lr_pack), before the CRC */
#define C5R_STRD_MAX C5R_LR_MAX
#define C5R_STRD_TIME 9             /* bytes of a short TIME, without the callsign: the payload of every TIME in STRD */
#define C5R_STRD_BUF ((C5R_STRD_SYNC + C5R_STRD_LENBITS + ((C5R_STRD_MAX + 2) * 8 + 6) * 2 + 7) / 8)

/* ---- numbers, also for c5r_xtal.c ---- */
int8_t c5r_cos(uint16_t a);                     /* x 127, of a / 65536 turn */
uint16_t c5r_angle(int32_t re, int32_t im);     /* 1/65536 turn */

/* ---- message bytes ---- */
/* As c5r_lr_pack; a TEXT or PING of a synchronized station also carries the header time where it fits. */
uint8_t c5r_strd_pack(const c5r_hdr_t *h, const uint8_t *payload, uint8_t *out);
/* A TIME (spec 4.1, 9): shared time, time of day in ms, and whose that is */
#define C5R_NO_TOD 0x7FFFFFFu
#define C5R_NO_AUTH 7               /* age: set by nobody's computer, or too long ago */
typedef struct {
    uint32_t t, tod;
    uint8_t src, age, hops;         /* SSID of the station with the computer, 90 s since it set the time, stations between */
} c5r_time_t;
void c5r_time_pack(const c5r_time_t *m, uint8_t ssid, uint8_t *out);    /* C5R_STRD_TIME bytes */
void c5r_time_unpack(const uint8_t *in, c5r_time_t *m);
/* As c5r_lr_unpack; changes in, which has room for 10 bytes. A short TIME looks like a long one from "CQ". */
uint8_t c5r_strd_unpack(uint8_t *in, uint8_t n, c5r_hdr_t *h);

/* ---- sending ---- */
/* data as from c5r_lr_pack, with room for CRC and a zero byte: data[n + 3]. Writes the bits for the
 * chip's modem (1 = the higher tone, first bit = top bit) to out, returns their number. */
uint16_t c5r_strd_encode(uint8_t *data, uint8_t n, uint8_t *out);

/* ---- receiving ---- */
#define C5R_STRD_RING 400           /* complex samples at 5120 Hz: 78 ms, 27 of them the sync */
#define C5R_STRD_HIST 160           /* phase steps kept for the sync search */
#define C5R_STRD_SOFT (((C5R_STRD_MAX + 2) * 8 + 6) * 2)

/* The first part is all that searching needs; the second is used from a sync on. */
typedef struct {
    union {
        int8_t z[C5R_STRD_HIST][2];
        uint8_t msg[C5R_STRD_MAX + 2];          /* a message received, until the next call */
    } u;
    int8_t iq[C5R_STRD_RING][2];
    /* interrupt */
    int32_t dc;                     /* mean of the samples, x 1024 */
    int32_t i1, i2, q1, q2, ci1, ci2, cq1, cq2;    /* second-order CIC filter */
    uint8_t shift, quiet;           /* samples are scaled to 8 bits */
    volatile uint32_t wr;           /* complex samples written */
    uint16_t wi;                    /* the next one's place in iq */
    /* main loop */
    uint32_t base;                  /* number of the sample at iq[0] in the round of rd */
    uint32_t rd;                    /* next sample to search */
    uint8_t state, len, zi, age;
    int8_t last[2][2];              /* the two samples before rd */
    uint16_t best;
    uint32_t best_rd;               /* the sample that completes the sync, also after the message */
    int32_t rate;                   /* change of the bit length in the last message, 1/65536 sample: the clocks */
    int32_t msum;                   /* sum of |z| over the history */
    int16_t bestc[2];
} c5r_strd_t;

typedef struct {
    uint32_t t;                     /* bit instant: sample */
    uint32_t tf;                    /* its fraction, 1/65536 */
    int32_t rate;                   /* change of the bit length, 1/65536 sample */
    int32_t turn;                   /* carrier phase per bit, 1/65536 turn x 256 */
    uint16_t ph;
    uint16_t amp, inv, inv0;
    uint16_t k, nbits, mul, at;
    uint16_t env, low, gap;         /* signal strength, smoothed; the gap being passed */
    struct { uint16_t at, low; } gaps[3];
    uint8_t tries;
    int8_t len_soft[C5R_STRD_LENBITS];
    int8_t soft[C5R_STRD_SOFT];
    c5r_vit_t vit;
} c5r_strd_msg_t;

void c5r_strd_init(c5r_strd_t *r);
/* Search again after u and iq were used for something else; the rest was kept. */
void c5r_strd_resume(c5r_strd_t *r);
/* n raw ADC samples at C5R_LR_ADC_HZ; from the interrupt, always 32 at a time. */
void c5r_strd_in(c5r_strd_t *r, const uint16_t *adc, uint16_t n);
/* Work on what has arrived; call often. m is not touched while searching. Returns the bytes of a
 * message in r->u.msg, CRC checked, or 0. */
uint8_t c5r_strd_rx(c5r_strd_t *r, c5r_strd_msg_t *m);
/* 1 from the sync to the end of a message, false starts (about one an hour in noise) included */
uint8_t c5r_strd_receiving(const c5r_strd_t *r);
/* The squelch opened t x 10 ms ago: 1 while this is a STRD message, or may be the start of one. */
uint8_t c5r_strd_hold(const c5r_strd_t *r, uint8_t t);

#endif
