/* Chat5R modem on an ESP32-C3: soundcard-style FFSK for any FM radio (Digirig-compatible
 * TRRS jack), host line protocol on USB (Serial/JTAG) and BLE (Nordic UART Service).
 * Wiring (spec in README): GPIO3 = radio audio in (ADC1 ch 3, biased to mid-rail),
 * GPIO5 = PWM audio out (RC filtered), GPIO6 = PTT transistor, GPIO8 = status LED.
 * SPDX-License-Identifier: Apache-2.0 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "driver/gpio.h"
#include "driver/gptimer.h"
#include "driver/ledc.h"
#include "driver/usb_serial_jtag.h"
#include "esp_adc/adc_continuous.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"
#include "freertos/task.h"
#include "hal/ledc_ll.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "soc/ledc_struct.h"

#include "ble_nus.h"
#include "c5r.h"
#include "modem.h"

#ifndef C5R_CALL
#define C5R_CALL "N0CALL"
#endif
#ifndef C5R_SSID
#define C5R_SSID 3
#endif

#define PIN_PWM 5
#define PIN_PTT 6
#define PIN_LED 8
#define ADC_CH ADC_CHANNEL_3            /* GPIO3 */
#define PWM_CH LEDC_CHANNEL_0

static c5r_rx_t rx;
static c5r_busy_t busy;
static c5r_tx_t tx;
static bool tx_on;
static uint8_t amp = 100;               /* tone amplitude, PWM steps (1-127); "!AMP" */
static uint16_t busy_level = 60;        /* mean |audio| in ADC counts; "!BUSY" */
static StreamBufferHandle_t ble_in;

/* ---- settings in NVS: !ME, !TXD, !BUSY, !AMP ---- */

static void cfg_load(void)
{
    nvs_handle_t h;
    c5r_call_t call;
    uint16_t v;
    uint8_t b;
    if (nvs_open("c5r", NVS_READONLY, &h) != ESP_OK)
        return;
    if (nvs_get_u32(h, "call_hi", &call.hi) == ESP_OK && nvs_get_u32(h, "call_lo", &call.lo) == ESP_OK)
        c5r_my_call = call;
    if (nvs_get_u8(h, "ssid", &b) == ESP_OK)
        c5r_my_ssid = b;
    if (nvs_get_u16(h, "txd", &v) == ESP_OK)
        c5r_txd_mode[0] = v;
    if (nvs_get_u16(h, "txdr", &v) == ESP_OK)
        c5r_txd_mode[1] = v;
    if (nvs_get_u16(h, "bl0", &v) == ESP_OK)
        c5r_busylim_s[0] = v;
    if (nvs_get_u16(h, "bl1", &v) == ESP_OK)
        c5r_busylim_s[1] = v;
    if (nvs_get_u16(h, "rptd", &v) == ESP_OK)
        c5r_rpt_delay_ms = v;
    if (nvs_get_u8(h, "rpt", &b) == ESP_OK)
        c5r_link_set_rpt(b);    /* also selects the lead-in for the mode */
    if (nvs_get_u16(h, "busy", &v) == ESP_OK)
        busy_level = v;
    if (nvs_get_u8(h, "amp", &b) == ESP_OK)
        amp = b;
    nvs_close(h);
}

static void cfg_save(void)
{
    nvs_handle_t h;
    if (nvs_open("c5r", NVS_READWRITE, &h) != ESP_OK)
        return;
    nvs_set_u32(h, "call_hi", c5r_my_call.hi);
    nvs_set_u32(h, "call_lo", c5r_my_call.lo);
    nvs_set_u8(h, "ssid", c5r_my_ssid);
    nvs_set_u16(h, "txd", c5r_txd_mode[0]);
    nvs_set_u16(h, "txdr", c5r_txd_mode[1]);
    nvs_set_u16(h, "bl0", c5r_busylim_s[0]);
    nvs_set_u16(h, "bl1", c5r_busylim_s[1]);
    nvs_set_u16(h, "rptd", c5r_rpt_delay_ms);
    nvs_set_u8(h, "rpt", c5r_rpt);
    busy.tail = c5r_rpt ? 100 : 0;  /* repeater mode: busy until 1 s after the audio (spec 4.2) */
    nvs_set_u16(h, "busy", busy_level);
    nvs_set_u8(h, "amp", amp);
    nvs_commit(h);
    nvs_close(h);
}

/* ---- Chat5R core callbacks ---- */

void c5r_port_tx(const uint8_t *frame, uint16_t len)
{
    gpio_set_level(PIN_PTT, 1);
    gpio_set_level(PIN_LED, 1);
    tx_on = true;
    c5r_tx_start(&tx, frame, len, c5r_txd_ms, amp);   /* the timer ISR plays it */
}

uint32_t c5r_port_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

uint8_t c5r_port_channel_busy(void)
{
    return busy.busy || tx_on;
}

uint16_t c5r_port_rand(void)
{
    return (uint16_t)esp_random();
}

void c5r_port_on_msg(const c5r_hdr_t *h, const char *text)
{
    c5r_line_msg(h, text);
}

void c5r_port_on_status(uint8_t status, uint8_t id, c5r_call_t call, uint8_t ssid)
{
    c5r_line_status(status, id, call, ssid);
}

void c5r_port_host_write(const char *s, uint16_t n)
{
    if (usb_serial_jtag_is_connected())
        usb_serial_jtag_write_bytes(s, n, 0);
    ble_nus_send(s, n);
}

void c5r_port_config_changed(void)
{
    cfg_save();
}

static void reply(const char *s)
{
    c5r_port_host_write(s, (uint16_t)strlen(s));
}

/* "!LEVEL" -> "!LEVEL <audio> <busy threshold> <amp>" (set the radio's volume so speech or
 * data reads well above the threshold and silence below it); "!BUSY <1-4095>"; "!AMP <1-127>". */
uint8_t c5r_port_line_cmd(const char *cmd, const char *args)
{
    char out[40];
    long v;
    if (!strcasecmp(cmd, "LEVEL")) {
        snprintf(out, sizeof out, "!LEVEL %u %u %u\n", busy.last, busy_level, amp);
        reply(out);
        return 1;
    }
    if (strcasecmp(cmd, "BUSY") && strcasecmp(cmd, "AMP"))
        return 0;
    v = strtol(args, NULL, 10);
    if (!strcasecmp(cmd, "BUSY") && v >= 1 && v <= 4095) {
        busy_level = (uint16_t)v;
        busy.level = busy_level;
    } else if (!strcasecmp(cmd, "AMP") && v >= 1 && v <= 127) {
        amp = (uint8_t)v;
    } else {
        reply("!ERR BADCMD\n");
        return 1;
    }
    cfg_save();
    reply("!OK\n");
    return 1;
}

/* ---- audio ---- */

/* 19,200 Hz: next transmit sample into the PWM duty register (128 = silence) */
static bool on_tick(gptimer_handle_t t, const gptimer_alarm_event_data_t *e, void *u)
{
    (void)t;
    (void)e;
    (void)u;
    ledc_ll_set_duty_int_part(&LEDC, LEDC_LOW_SPEED_MODE, PWM_CH, c5r_tx_sample(&tx));
    ledc_ll_set_duty_start(&LEDC, LEDC_LOW_SPEED_MODE, PWM_CH, true);
    ledc_ll_ls_channel_update(&LEDC, LEDC_LOW_SPEED_MODE, PWM_CH);
    return false;
}

static void audio_out_init(void)
{
    const ledc_timer_config_t tc = {
        .speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_8_BIT,
        .timer_num = LEDC_TIMER_0, .freq_hz = 312500, .clk_cfg = LEDC_AUTO_CLK,
    };
    const ledc_channel_config_t cc = {
        .gpio_num = PIN_PWM, .speed_mode = LEDC_LOW_SPEED_MODE, .channel = PWM_CH,
        .timer_sel = LEDC_TIMER_0, .duty = 128, .hpoint = 0,
    };
    const gptimer_config_t gc = {
        .clk_src = GPTIMER_CLK_SRC_DEFAULT, .direction = GPTIMER_COUNT_UP,
        .resolution_hz = 40000000,          /* 2083 counts = 19,203 Hz (+0.02%) */
    };
    const gptimer_alarm_config_t ac = {
        .alarm_count = 40000000 / C5R_TX_FS, .reload_count = 0,
        .flags.auto_reload_on_alarm = true,
    };
    const gptimer_event_callbacks_t cbs = { .on_alarm = on_tick };
    gptimer_handle_t timer;

    ESP_ERROR_CHECK(ledc_timer_config(&tc));
    ESP_ERROR_CHECK(ledc_channel_config(&cc));
    ESP_ERROR_CHECK(gptimer_new_timer(&gc, &timer));
    ESP_ERROR_CHECK(gptimer_register_event_callbacks(timer, &cbs, NULL));
    ESP_ERROR_CHECK(gptimer_set_alarm_action(timer, &ac));
    ESP_ERROR_CHECK(gptimer_enable(timer));
    ESP_ERROR_CHECK(gptimer_start(timer));
}

static adc_continuous_handle_t audio_in_init(void)
{
    adc_continuous_handle_t adc;
    const adc_continuous_handle_cfg_t hc = { .max_store_buf_size = 4096, .conv_frame_size = 256 };
    adc_digi_pattern_config_t pat = {
        .atten = ADC_ATTEN_DB_12, .channel = ADC_CH, .unit = ADC_UNIT_1,
        .bit_width = SOC_ADC_DIGI_MAX_BITWIDTH,
    };
    const adc_continuous_config_t cfg = {
        .pattern_num = 1, .adc_pattern = &pat, .sample_freq_hz = C5R_RX_FS,
        .conv_mode = ADC_CONV_SINGLE_UNIT_1, .format = ADC_DIGI_OUTPUT_FORMAT_TYPE2,
    };
    ESP_ERROR_CHECK(adc_continuous_new_handle(&hc, &adc));
    ESP_ERROR_CHECK(adc_continuous_config(adc, &cfg));
    ESP_ERROR_CHECK(adc_continuous_start(adc));
    return adc;
}

static void on_ble_rx(const uint8_t *data, uint16_t len)
{
    xStreamBufferSend(ble_in, data, len, 0);
}

void app_main(void)
{
    const gpio_config_t out = {
        .pin_bit_mask = (1ULL << PIN_PTT) | (1ULL << PIN_LED), .mode = GPIO_MODE_OUTPUT,
    };
    usb_serial_jtag_driver_config_t uc = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    adc_continuous_handle_t adc;
    char addr[C5R_ADDR_MAX], name[8 + C5R_ADDR_MAX];   /* "Chat5R-NAME-ssid", fits the 31-byte advert */
    c5r_call_t me;
    uint8_t buf[256];
    int64_t last_ms;
    esp_err_t err;

    ESP_ERROR_CHECK(gpio_config(&out));
    gpio_set_level(PIN_PTT, 0);
    gpio_set_level(PIN_LED, 0);

    err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    c5r_call_enc(C5R_CALL, &me);
    c5r_link_init(me, C5R_SSID);
    cfg_load();
    c5r_rx_init(&rx);
    c5r_busy_init(&busy, busy_level);
    busy.tail = c5r_rpt ? 100 : 0;      /* repeater mode: busy until 1 s after the audio */

    audio_out_init();
    adc = audio_in_init();
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&uc));

    ble_in = xStreamBufferCreate(512, 1);
    c5r_addr_fmt(c5r_my_call, c5r_my_ssid, addr);
    snprintf(name, sizeof name, "Chat5R-%s", addr);
    ble_nus_start(name, on_ble_rx);

    last_ms = esp_timer_get_time() / 1000;
    for (;;) {
        uint32_t got, i;
        int n;
        int64_t now;

        while (adc_continuous_read(adc, buf, sizeof buf, &got, 0) == ESP_OK) {
            /* the last sample of this block was taken about now (one channel: every result is ours) */
            const uint32_t t_ms = c5r_port_ms(), n_end = rx.n + got / SOC_ADC_DIGI_RESULT_BYTES;
            for (i = 0; i + SOC_ADC_DIGI_RESULT_BYTES <= got; i += SOC_ADC_DIGI_RESULT_BYTES) {
                const adc_digi_output_data_t *d = (const adc_digi_output_data_t *)&buf[i];
                const int16_t x = (int16_t)d->type2.data;
                if (d->type2.channel != ADC_CH)
                    continue;
                c5r_busy_sample(&busy, x);
                if (!tx_on && c5r_rx_sample(&rx, x)) {
                    c5r_rx_ref_ms = t_ms - (n_end - rx.sync_n) * 1000u / C5R_RX_FS;
                    c5r_link_on_frame(rx.frame, rx.len);
                }
            }
        }

        n = usb_serial_jtag_read_bytes(buf, sizeof buf, 0);
        for (i = 0; n > 0 && i < (uint32_t)n; i++)
            c5r_line_rx(buf[i]);
        n = (int)xStreamBufferReceive(ble_in, buf, sizeof buf, 0);
        for (i = 0; i < (uint32_t)n; i++)
            c5r_line_rx(buf[i]);

        if (tx_on && !c5r_tx_busy(&tx)) {       /* transmission played out */
            gpio_set_level(PIN_PTT, 0);
            gpio_set_level(PIN_LED, 0);
            tx_on = false;
            c5r_rx_init(&rx);
            c5r_link_tx_done();
        }

        now = esp_timer_get_time() / 1000;
        if (now != last_ms) {
            c5r_link_tick((uint16_t)(now - last_ms));
            last_ms = now;
        }
        vTaskDelay(1);
    }
}
