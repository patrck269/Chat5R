/* Chat5R shared core: protocol per spec/PROTOCOL.md.
 * C99, no heap, integer only. SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_H
#define C5R_H

#include <stdint.h>

/* Buffers nobody needs while an overlay app of the UV-K1 runs: the linker script puts them next to the stack, which
 * grows into them under the larger apps. Nothing in them may be relied on afterwards. */
#ifdef ENABLE_FEAT_F4HWN_OVERLAY_APPS
#define C5R_SCRATCH __attribute__((section(".sbss.c5r")))
#else
#define C5R_SCRATCH
#endif

#define C5R_MAX_TEXT 100
#define C5R_MAX_PAYLOAD 100
#define C5R_NAME_LEN 10              /* station name: callsign or username, base-40 */
#define C5R_ADDR_MAX 14              /* "NAME-ssid" + NUL */
#define C5R_HDR_BYTES 18
#define C5R_HDR_CODED 42             /* 14 Golay words */
#define C5R_HDR_SPAN 42              /* the payload block follows the header block */
#define C5R_MAX_FRAME 246            /* bytes after sync */
#define C5R_MAX_WORDS 68             /* payload Golay words, max */
#define C5R_SSID_ANY 15

enum { C5R_TEXT = 0, C5R_ACK = 1, C5R_PING = 2, C5R_PONG = 3, C5R_TIME = 4, C5R_FILE = 5 /* about a file, between two computers */ };
enum { C5R_ENC_RAW = 0, C5R_ENC_PACK7 = 1, C5R_ENC_HUFF = 2 };

/* Station name as two base-40 halves: hi = characters 0-4, lo = characters 5-9 (each
 * < 40^5, so 27 bits). hi == 0 means "no name" (a name never starts with a space). */
typedef struct {
    uint32_t hi, lo;
} c5r_call_t;

static inline uint8_t c5r_call_eq(c5r_call_t a, c5r_call_t b)
{
    return a.hi == b.hi && a.lo == b.lo;
}

typedef struct {
    uint8_t type, enc, ack_req, len, id;
    uint8_t src_ssid, dst_ssid;
    uint8_t tvalid;                  /* sender synchronized: time is valid (spec 2.1) */
    uint16_t time;                   /* low 16 bits of the sender's shared time (0 if !tvalid) */
    c5r_call_t src, dst;
} c5r_hdr_t;

/* ---- Golay(24,12) ---- */
uint32_t c5r_golay_enc(uint16_t d);
/* Returns number of corrected bits (0-3), or -1 when uncorrectable. */
int c5r_golay_dec(uint32_t cw, uint16_t *d);

/* ---- frame ---- */
void c5r_put32(uint8_t *p, uint32_t v);    /* top byte first */
uint32_t c5r_get32(const uint8_t *p);
extern const c5r_call_t C5R_CALL_CQ;
uint16_t c5r_crc16(const uint8_t *p, uint16_t n, uint16_t crc);
/* Whole name up to '\0' or ' ' ("N0CALL", "N0CALL-PC"; '-' is a name character here).
 * Returns its length (1-10), or -1 if empty, too long or holding other characters. */
int c5r_call_enc(const char *s, c5r_call_t *out);
/* name -> string without padding; out needs 11 bytes. Returns length. */
uint8_t c5r_call_dec(c5r_call_t v, char *out);
/* "NAME-ssid" up to '\0' or ' ' -> name + ssid; returns 0 on success. A trailing '-' with
 * 1-2 digits is the SSID (0-15); otherwise the whole token is the name and the SSID is 0
 * ("R2-D2", "N0CALL-PC" -> SSID 0; "BOB-12" -> BOB, 12; "BOB-12-0" -> BOB-12, 0).
 * used = token length. */
int c5r_addr_parse(const char *s, c5r_call_t *call, uint8_t *ssid, uint8_t *used);
/* name+ssid -> "NAME-ssid"; out needs C5R_ADDR_MAX bytes. Returns length. */
uint8_t c5r_addr_fmt(c5r_call_t call, uint8_t ssid, char *out);

/* The 18 header bytes without the time (byte 1 bit 7 and the last 4 bits zero); the payload
 * CRC covers these. */
void c5r_hdr_pack(const c5r_hdr_t *h, uint8_t hb[C5R_HDR_BYTES]);
uint16_t c5r_frame_len(uint8_t payload_len);
/* Build bytes after sync into out (C5R_MAX_FRAME). Returns length. h->time must be 0 when
 * !h->tvalid. */
uint16_t c5r_build(const c5r_hdr_t *h, const uint8_t *payload, uint8_t *out);
/* Append the whitened tail fill (spec section 1) to a built frame of n bytes; buf must hold
 * the result (at most C5R_MAX_FRAME + 6). Returns the padded length m, with m + 2 a multiple of 8. */
uint16_t c5r_tx_pad(uint8_t *buf, uint16_t n);
/* Parse the first C5R_HDR_CODED bytes after sync (whitened). Returns 0 on success; hb gets
 * the C5R_HDR_BYTES header bytes without the time (as c5r_hdr_pack). */
int c5r_parse_header(const uint8_t *in, c5r_hdr_t *h, uint8_t hb[C5R_HDR_BYTES]);
/* Decode the payload block of a complete received frame. Dewhitens frame[C5R_HDR_SPAN..] in place.
 * words gets 12-bit values; bit w of fail (9 bytes) set for failed words. Returns failed count. */
int c5r_payload_words(uint8_t *frame, uint8_t len, uint16_t *words, uint8_t *fail);
/* Words -> payload, checking the CRC. Returns 0 on success. */
int c5r_payload_check(const uint8_t hb[C5R_HDR_BYTES], uint8_t len, const uint16_t *words, uint8_t *payload);

/* ---- text ---- */
/* Encode printable ASCII (1-100 chars) with the shortest supported encoding.
 * Returns payload length (1-100) or 0 on error (empty, non-printable, too long). */
uint8_t c5r_text_encode(const char *text, uint8_t *out, uint8_t *enc);
/* Decode payload to NUL-terminated text (out needs 101+ bytes). Returns length or -1. */
int c5r_text_decode(uint8_t enc, const uint8_t *p, uint8_t n, char *out);

/* ---- link layer ---- */
enum {
    C5R_ST_ACK = 1, C5R_ST_SENT, C5R_ST_PONG, C5R_ST_FAIL_NOACK, C5R_ST_FAIL_BUSY
};
enum { C5R_ERR_BADCALL = -1, C5R_ERR_TOOLONG = -2, C5R_ERR_QFULL = -3 };

extern c5r_call_t c5r_my_call;
extern uint8_t c5r_my_ssid;
extern uint16_t c5r_txd_ms;          /* lead-in, 100-1000 ms, read by the port */

void c5r_link_init(c5r_call_t call, uint8_t ssid);
void c5r_link_tick(uint16_t ms);
/* A complete frame (bytes after sync, whitened; buffer may be modified). */
void c5r_link_scratch_lost(void);    /* C5R_SCRATCH was overwritten */
void c5r_link_on_frame(uint8_t *frame, uint16_t len);
#ifdef C5R_LR
/* A long-range message (bytes from c5r_lr_rx). Sets c5r_rx_speed. */
void c5r_link_on_lr(uint8_t *msg, uint8_t n);
#ifdef C5R_STRD
/* The same for a STRD message (bytes from c5r_strd_rx); set c5r_rx_ref_ms before. */
void c5r_link_on_strd(uint8_t *msg, uint8_t n);
#endif
#endif
/* Port calls this when the transmission handed to c5r_port_tx has ended. */
void c5r_link_tx_done(void);
/* Queue TEXT (dst_call == C5R_CALL_CQ -> broadcast). Returns id (0-255) or C5R_ERR_*. */
int c5r_link_send(c5r_call_t dst, uint8_t dst_ssid, const char *text);
int c5r_link_ping(c5r_call_t dst, uint8_t dst_ssid);
#ifdef C5R_FAST
/* How a station sends (spec sections 7 and 8) */
enum {
    C5R_SPD_LEGACY,                  /* FFSK 1200/1800, every station */
#ifdef C5R_STRD
    C5R_SPD_STRD,                    /* direct FSK of the carrier, 2400 baud (c5r_strd.h); at power-on.
                                      * c5r_port_tx gets the bytes of c5r_strd_pack() then, in a
                                      * buffer it may change. */
#endif
    C5R_SPD_FAST,                    /* direct FSK of the carrier, 4800 baud; at power-on without STRD */
#ifdef C5R_LR
    C5R_SPD_LR,                      /* 8-tone FSK, 40 symbols per second (c5r_lr.h); TIME goes in
                                      * legacy. c5r_port_tx gets the bytes of
                                      * c5r_lr_pack() then, in a buffer it may change. */
#endif
    C5R_SPD_N
};
extern const char *const C5R_SPD_NAMES[C5R_SPD_N];
extern uint8_t c5r_speed;            /* the user's choice; what is received does not depend on it */
uint8_t c5r_speed_now(void);         /* the speed in use: always legacy in repeater mode */
/* A fast answer may arrive: ACK, PONG, or the PONGs to a broadcast PING for 8 s. The port listens
 * for fast frames all that time. */
uint8_t c5r_link_fast_wait(void);
extern uint8_t c5r_tx_speed;         /* speed of the transmission handed to c5r_port_tx */
extern uint8_t c5r_rx_speed;         /* set by the port before c5r_link_on_frame */
#endif
uint8_t c5r_link_busy(void);         /* outgoing message in progress */

/* ---- shared clock (spec section 4.1) ---- */
#define C5R_PRE_SYNC_MS 133          /* preamble + sync: 20 bytes at 1200 baud (133.3 ms) */
/* test builds stamp where the time goes */
#ifdef C5R_TIMELINE
void c5r_tl(uint8_t what);
extern uint8_t c5r_trim;            /* 0: the waits of before */
#else
#define c5r_tl(what) ((void)0)
#define c5r_trim 1
#endif
#define C5R_PRE_SYNC_FAST_MS 33      /* the same at 4800 baud */
extern uint32_t c5r_clock_ofs;       /* shared time = c5r_port_ms() + c5r_clock_ofs */
extern uint8_t c5r_clock_synced;
/* Set by the port before c5r_link_on_frame: local ms at the frame's reference instant
 * (end of the sync word on air). */
extern uint32_t c5r_rx_ref_ms;
extern uint8_t c5r_trace;            /* print !SYNCT for every received header */
uint32_t c5r_clock(void);
/* Shared time at local ms `local` (offset plus the learned rate correction). */
uint32_t c5r_clock_at(uint32_t local);
/* The learned rate correction, units of 2^-20, for ports that keep it while switched off: 0 until it
 * was measured over 5 minutes; set it after c5r_link_init. */
int16_t c5r_rate_get(void);
void c5r_rate_set(int16_t rate);
/* c5r_port_ms() counts by a crystal from now on (1), or no longer (0): rates are learned anew, and differences as small as
 * between crystals are not. May be called again. */
void c5r_clock_crystal(uint8_t on);
/* Time of day (spec 4.1), learned from TIME frames: minute of the day 0-1439, or C5R_TOD_NONE */
#define C5R_TOD_NONE 0xFFFFu
extern uint8_t c5r_tod_valid;
uint16_t c5r_tod_min(void);
/* The time of day is tod ms since midnight at shared time `shared`. */
void c5r_tod_set(uint32_t tod, uint32_t shared);
#ifdef C5R_STRD
/* A computer or phone on this station says it is tod now; 0: another station's computer counts more, nothing done. */
uint8_t c5r_tod_host(uint32_t tod);
/* The time of day in ms, or C5R_NO_TOD; whose computer set it and when: see c5r_time_t */
uint32_t c5r_tod_ms(uint8_t *age, uint8_t *src, uint8_t *hops);
void c5r_link_retuned(void);            /* call when the channel has changed */
extern uint8_t c5r_time_off;            /* 1: no TIME every 3 minutes, for measurements */
extern uint8_t c5r_tx_time;             /* what is being sent is a TIME: 1 nobody here asked for it, no light, no sound; 2 the host did, or the one after power-on */
#endif
/* Queue a TIME frame to CQ. Returns id or C5R_ERR_QFULL. */
int c5r_link_time(void);
/* Ports call this during c5r_port_tx, as late as possible before the first bit leaves: the
 * frame being sent is rebuilt in place (same length) with its header time (and a TIME frame's
 * payload) for a reference instant at local ms `ref` (end of sync on air). Without the call a
 * frame carries now + lead-in + C5R_PRE_SYNC_MS, taken when it was built. */
void c5r_link_tx_stamp(uint32_t ref);

/* ---- repeater mode (spec section 4.2) ---- */
extern uint8_t c5r_rpt;              /* in repeater mode (read only: use c5r_link_set_rpt) */
extern uint8_t c5r_rpt_auto;         /* the port decides (radios: split channel); !RPT 0|1 refused */
extern uint16_t c5r_rpt_delay_ms;    /* repeater delay D */
extern uint16_t c5r_busylim_s[2];    /* BUSY limit in s: simplex, repeater */
extern uint16_t c5r_txd_mode[2];     /* lead-in in ms: simplex, repeater (c5r_txd_ms = current) */
void c5r_link_set_rpt(uint8_t on);

/* ---- host line protocol ---- */
void c5r_line_rx(uint8_t byte);
void c5r_line_msg(const c5r_hdr_t *h, const char *text);
#ifdef C5R_DATA
/* Messages about a file (C5R_FILE), made and read by the computers: hex from and to the host, STRD only, no ACK.
 * Top bit of the first byte: an answer, goes out at once on a clear channel. */
#define C5R_MAX_DATA 72
int c5r_link_data(c5r_call_t dst, uint8_t dst_ssid, const char *hex);
void c5r_line_data(const c5r_hdr_t *h, const uint8_t *payload);
#endif
void c5r_line_status(uint8_t status, uint8_t id, c5r_call_t call, uint8_t ssid);
void c5r_line_synct(const c5r_hdr_t *h);
/* Build a reply line for the host: begin with a prefix, add text and decimal numbers, end
 * (adds CR LF and writes it with c5r_port_host_write). */
void c5r_o_begin(const char *s);
void c5r_o_str(const char *s);
void c5r_o_num(uint32_t v);
void c5r_o_end(void);
/* Decimal digits at s into *v (saturating at ~0u); returns the end, or 0 if none. */
const char *c5r_parse_u32(const char *s, uint32_t *v);

#include "c5r_port.h"

#ifndef C5R_PLATFORM
#define C5R_PLATFORM "PC"
#endif
#ifndef C5R_VERSION
#define C5R_VERSION "0.1.0"
#endif

#endif
