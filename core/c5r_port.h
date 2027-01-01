/* Platform callbacks the Chat5R core calls; every port implements all of them.
 * Included from c5r.h (needs c5r_hdr_t). SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_PORT_H
#define C5R_PORT_H

#include <stdint.h>

/* Transmit bytes after sync (lead-in, preamble and sync are added by the port).
 * The port calls c5r_link_tx_done() when the transmission has ended; a blocking port may
 * call it before returning. */
void c5r_port_tx(const uint8_t *frame, uint16_t len);
uint8_t c5r_port_channel_busy(void);
uint16_t c5r_port_rand(void);
/* Accepted TEXT (not a duplicate). */
void c5r_port_on_msg(const c5r_hdr_t *h, const char *text);
/* Outcome of an outgoing message: C5R_ST_*. call/ssid = peer (for PONG). */
void c5r_port_on_status(uint8_t status, uint8_t id, c5r_call_t call, uint8_t ssid);
void c5r_port_host_write(const char *s, uint16_t n);
/* !ME or !TXD changed c5r_my_call / c5r_my_ssid / c5r_txd_ms (persist if the port can). */
void c5r_port_config_changed(void);
/* Line command not known to the core (e.g. probe commands). Return 1 if handled. */
uint8_t c5r_port_line_cmd(const char *cmd, const char *args);
#ifdef C5R_STRD
/* 1 if the station may send its TIME by itself now (spec 4.1). */
uint8_t c5r_port_time_ok(void);
/* STRD: TIMEs go out at low power now, whatever the user chose. */
uint8_t c5r_port_time_low(void);
#endif
/* Free-running local clock in ms since power-on (wraps at 2^32). */
uint32_t c5r_port_ms(void);

#endif
