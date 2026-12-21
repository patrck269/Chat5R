/* Chat5R host line protocol (spec section 5).
 * SPDX-License-Identifier: Apache-2.0 */
#include <string.h>
#include "c5r.h"

#define LINE_MAX 160

static char lbuf[LINE_MAX + 1];
static uint8_t llen;
static uint8_t state; /* 0 = outside a line, 1 = collecting, 2 = discarding an over-long line */

static char obuf[LINE_MAX + 40];
static uint8_t olen;

static void o_str(const char *s)
{
    while (*s && olen < sizeof obuf - 3)
        obuf[olen++] = *s++;
}

static void o_num(uint32_t v)
{
    char t[10];
    uint8_t n = 0;
    do {
        t[n++] = (char)('0' + v % 10);
        v /= 10;
    } while (v);
    while (n && olen < sizeof obuf - 3)
        obuf[olen++] = t[--n];
}

static void o_addr(c5r_call_t call, uint8_t ssid)
{
    char a[C5R_ADDR_MAX];
    c5r_addr_fmt(call, ssid, a);
    o_str(a);
}

static void o_begin(const char *s)
{
    olen = 0;
    o_str(s);
}

static void o_end(void)
{
    obuf[olen++] = '\r';
    obuf[olen++] = '\n';
    c5r_port_host_write(obuf, olen);
    olen = 0;
}

static void reply_err(const char *e)
{
    o_begin("!ERR ");
    o_str(e);
    o_end();
}

static void reply_queued(int r)
{
    if (r >= 0) {
        o_begin("!QUEUED ");
        o_num((uint16_t)r);
        o_end();
    } else {
        reply_err(r == C5R_ERR_BADCALL ? "BADCALL" : r == C5R_ERR_TOOLONG ? "TOOLONG" : "QFULL");
    }
}

/* Decimal number filling the whole string, or ~0u. */
static uint32_t num(const char *s)
{
    uint32_t v = 0;
    if (!*s)
        return ~0u;
    while (*s >= '0' && *s <= '9' && v < 100000u)
        v = v * 10u + (uint32_t)(*s++ - '0');
    return *s ? ~0u : v;
}

static uint8_t cmd_is(const char *cmd, const char *name)
{
    while (*name) {
        char c = *cmd++;
        if (c >= 'a' && c <= 'z')
            c = (char)(c - 32);
        if (c != *name++)
            return 0;
    }
    return *cmd == 0;
}

static void dispatch(char *line)
{
    char *args = line;
    c5r_call_t call;
    uint8_t ssid, used;

    while (*args && *args != ' ')
        args++;
    if (*args)
        *args++ = 0;

    if (cmd_is(line, "INFO")) {
        o_begin("!INFO Chat5R 1 " C5R_PLATFORM " " C5R_VERSION " ");
        o_addr(c5r_my_call, c5r_my_ssid);
        o_end();
    } else if (cmd_is(line, "ME")) {
        if (c5r_addr_parse(args, &call, &ssid, &used) || args[used] || ssid > 14 || c5r_call_eq(call, C5R_CALL_CQ)) {
            reply_err("BADCALL");
            return;
        }
        c5r_my_call = call;
        c5r_my_ssid = ssid;
        c5r_port_config_changed();
        o_begin("!OK");
        o_end();
    } else if (cmd_is(line, "TXD")) {
        uint16_t v = 0;
        uint8_t k = 0;
        while (args[k] >= '0' && args[k] <= '9' && k < 5)
            v = (uint16_t)(v * 10 + (args[k++] - '0'));
        if (!k || args[k] || v < 100 || v > 1000) {
            reply_err("BADCMD");
            return;
        }
        c5r_txd_ms = c5r_txd_mode[c5r_rpt] = v;
        c5r_port_config_changed();
        o_begin("!OK");
        o_end();
    } else if (cmd_is(line, "RPT")) {
        uint32_t v;
        if (!*args) {
            o_begin("!RPT ");
            o_num(c5r_rpt);
            o_str(" ");
            o_num(c5r_rpt_delay_ms);
            o_end();
            return;
        }
        if (!strncmp(args, "DELAY ", 6) && (v = num(args + 6)) <= 60000) {
            c5r_rpt_delay_ms = (uint16_t)v;
        } else if ((*args == '0' || *args == '1') && !args[1] && !c5r_rpt_auto) {
            c5r_link_set_rpt((uint8_t)(*args - '0'));
        } else {
            reply_err("BADCMD");
            return;
        }
        c5r_port_config_changed();
        o_begin("!OK");
        o_end();
    } else if (cmd_is(line, "BUSYLIM")) {
        const uint32_t v = num(args);
        if (v < 1 || v > 600) {
            reply_err("BADCMD");
            return;
        }
        c5r_busylim_s[c5r_rpt] = (uint16_t)v;
        c5r_port_config_changed();
        o_begin("!OK");
        o_end();
    } else if (cmd_is(line, "SEND")) {
        if (c5r_addr_parse(args, &call, &ssid, &used) || args[used] != ' ' || c5r_call_eq(call, C5R_CALL_CQ)) {
            reply_err("BADCALL");
            return;
        }
        if (strlen(args + used + 1) > C5R_MAX_TEXT) {
            reply_err("TOOLONG");
            return;
        }
        reply_queued(c5r_link_send(call, ssid, args + used + 1));
    } else if (cmd_is(line, "CQ")) {
        if (strlen(args) > C5R_MAX_TEXT) {
            reply_err("TOOLONG");
            return;
        }
        if (!*args) {
            reply_err("BADCMD");
            return;
        }
        reply_queued(c5r_link_send(C5R_CALL_CQ, 0, args));
    } else if (cmd_is(line, "PING")) {
        if (c5r_addr_parse(args, &call, &ssid, &used) || args[used]) {  /* CQ: everyone answers */
            reply_err("BADCALL");
            return;
        }
        reply_queued(c5r_link_ping(call, ssid));
    } else if (cmd_is(line, "CLOCK")) {
        char *v = args;
        while (*v && *v != ' ')
            v++;
        if (*v)
            *v++ = 0;
        if (!*args) {
            o_begin("!CLOCK ");
            o_num(c5r_clock());
            o_str(c5r_clock_synced ? " 1" : " 0");
            o_end();
        } else if (cmd_is(args, "SYNC") && !*v) {
            reply_queued(c5r_link_time());
        } else if (cmd_is(args, "TRACE") && (*v == '0' || *v == '1') && !v[1]) {
            c5r_trace = (uint8_t)(*v - '0');
            o_begin("!OK");
            o_end();
        } else {
            reply_err("BADCMD");
        }
    } else if (!c5r_port_line_cmd(line, args)) {
        reply_err("BADCMD");
    }
}

void c5r_line_rx(uint8_t c)
{
    if (c == '\r')
        return;
    if (state == 0) {
        if (c == '!') {
            state = 1;
            llen = 0;
        }
        return;
    }
    if (c == '\n') {
        if (state == 1) {
            lbuf[llen] = 0;
            dispatch(lbuf);
        } else {
            reply_err("TOOLONG");
        }
        state = 0;
        return;
    }
    if (c < 0x20 || c > 0x7E) { /* not a text line (e.g. binary programming traffic) */
        state = 0;
        return;
    }
    if (state == 1) {
        if (llen < LINE_MAX - 1)
            lbuf[llen++] = (char)c;
        else
            state = 2;
    }
}

void c5r_line_msg(const c5r_hdr_t *h, const char *text)
{
    o_begin("!MSG ");
    o_addr(h->src, h->src_ssid);
    o_str(" ");
    if (c5r_call_eq(h->dst, C5R_CALL_CQ))
        o_str("CQ");
    else
        o_addr(h->dst, h->dst_ssid);
    o_str(" ");
    o_num(h->id);
    o_str(" ");
    o_str(text);
    o_end();
}

void c5r_line_synct(const c5r_hdr_t *h)
{
    o_begin("!SYNCT ");
    o_num(c5r_clock_at(c5r_rx_ref_ms));
    o_str(" ");
    o_addr(h->src, h->src_ssid);
    o_str(" ");
    o_num(h->id);
    o_end();
}

void c5r_line_status(uint8_t st, uint8_t id, c5r_call_t call, uint8_t ssid)
{
    switch (st) {
    case C5R_ST_ACK: o_begin("!ACK "); break;
    case C5R_ST_SENT: o_begin("!SENT "); break;
    case C5R_ST_PONG: o_begin("!PONG "); break;
    default: o_begin("!FAIL "); break;
    }
    o_num(id);
    if (st == C5R_ST_PONG) {
        o_str(" ");
        o_addr(call, ssid);
    } else if (st == C5R_ST_FAIL_NOACK) {
        o_str(" NOACK");
    } else if (st == C5R_ST_FAIL_BUSY) {
        o_str(" BUSY");
    }
    o_end();
}
