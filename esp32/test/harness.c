/* PC harness for esp32/src/modem.c, driven by check_modem.py.
 *   harness rx <in.s16>                  decode 9,600 Hz int16 samples, one frame (hex) per line
 *   harness tx <hex> <lead_ms> <out.u8>  write the 19,200 Hz PWM levels of one transmission
 * SPDX-License-Identifier: Apache-2.0 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "modem.h"

/* the core's port callbacks, unused here */
void c5r_port_tx(const uint8_t *f, uint16_t n) { (void)f; (void)n; }
uint8_t c5r_port_channel_busy(void) { return 0; }
uint16_t c5r_port_rand(void) { return 0; }
void c5r_port_on_msg(const c5r_hdr_t *h, const char *t) { (void)h; (void)t; }
void c5r_port_on_status(uint8_t s, uint8_t i, c5r_call_t c, uint8_t ss) { (void)s; (void)i; (void)c; (void)ss; }
uint32_t c5r_port_ms(void) { return 0; }
void c5r_port_host_write(const char *s, uint16_t n) { (void)s; (void)n; }
void c5r_port_config_changed(void) {}
uint8_t c5r_port_line_cmd(const char *c, const char *a) { (void)c; (void)a; return 0; }

static c5r_rx_t rx;
static c5r_tx_t tx;

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "rx")) {
        FILE *f = fopen(argv[2], "rb");
        int16_t x;
        if (!f)
            return 2;
        c5r_rx_init(&rx);
        while (fread(&x, 2, 1, f) == 1) {
            if (c5r_rx_sample(&rx, x)) {
                uint16_t i;
                for (i = 0; i < rx.len; i++)
                    printf("%02x", rx.frame[i]);
                printf("\n");
            }
        }
        fclose(f);
        return 0;
    }
    if (argc == 5 && !strcmp(argv[1], "tx")) {
        uint8_t buf[C5R_MAX_FRAME + 6];
        size_t n = strlen(argv[2]) / 2, i;
        FILE *f = fopen(argv[4], "wb");
        if (!f || n > sizeof buf)
            return 2;
        for (i = 0; i < n; i++) {
            unsigned v;
            sscanf(argv[2] + 2 * i, "%2x", &v);
            buf[i] = (uint8_t)v;
        }
        c5r_tx_start(&tx, buf, (uint16_t)n, (uint16_t)atoi(argv[3]), 100);
        while (c5r_tx_busy(&tx)) {
            const uint8_t v = c5r_tx_sample(&tx);
            fwrite(&v, 1, 1, f);
        }
        fclose(f);
        return 0;
    }
    fprintf(stderr, "usage: harness rx <in.s16> | tx <hex> <lead_ms> <out.u8>\n");
    return 1;
}
