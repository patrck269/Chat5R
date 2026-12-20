/* Nordic UART Service (6E400001-...) peripheral on NimBLE, no pairing.
 * SPDX-License-Identifier: Apache-2.0 */
#include "ble_nus.h"

#include <string.h>

#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

static void (*rx_cb)(const uint8_t *, uint16_t);
static uint16_t conn = BLE_HS_CONN_HANDLE_NONE;
static uint16_t tx_handle;
static uint16_t mtu = 23;
static uint8_t notify_on;
static uint8_t own_addr_type;

/* 6E400001-B5A3-F393-E0A9-E50E24DCCA9E and its RX (...02) / TX (...03) characteristics */
static const ble_uuid128_t SVC = BLE_UUID128_INIT(0x9e, 0xca, 0xdc, 0x24, 0x0e, 0xe5, 0xa9, 0xe0,
                                                  0x93, 0xf3, 0xa3, 0xb5, 0x01, 0x00, 0x40, 0x6e);
static const ble_uuid128_t RX = BLE_UUID128_INIT(0x9e, 0xca, 0xdc, 0x24, 0x0e, 0xe5, 0xa9, 0xe0,
                                                 0x93, 0xf3, 0xa3, 0xb5, 0x02, 0x00, 0x40, 0x6e);
static const ble_uuid128_t TX = BLE_UUID128_INIT(0x9e, 0xca, 0xdc, 0x24, 0x0e, 0xe5, 0xa9, 0xe0,
                                                 0x93, 0xf3, 0xa3, 0xb5, 0x03, 0x00, 0x40, 0x6e);

static int chr_access(uint16_t c, uint16_t attr, struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    (void)c;
    (void)attr;
    (void)arg;
    if (ctxt->op == BLE_GATT_ACCESS_OP_WRITE_CHR) {
        uint8_t buf[256];
        uint16_t n = 0;
        if (ble_hs_mbuf_to_flat(ctxt->om, buf, sizeof buf, &n) == 0 && rx_cb)
            rx_cb(buf, n);
        return 0;
    }
    return BLE_ATT_ERR_UNLIKELY;
}

static const struct ble_gatt_svc_def SERVICES[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &SVC.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
            { .uuid = &RX.u, .access_cb = chr_access,
              .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP },
            { .uuid = &TX.u, .access_cb = chr_access, .val_handle = &tx_handle,
              .flags = BLE_GATT_CHR_F_NOTIFY },
            { 0 },
        },
    },
    { 0 },
};

static int gap_event(struct ble_gap_event *e, void *arg);

static void advertise(void)
{
    struct ble_hs_adv_fields f = { 0 }, rsp = { 0 };
    struct ble_gap_adv_params p = { 0 };
    const char *name = ble_svc_gap_device_name();

    f.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    f.name = (const uint8_t *)name;
    f.name_len = (uint8_t)strlen(name);
    f.name_is_complete = 1;
    ble_gap_adv_set_fields(&f);
    rsp.uuids128 = &SVC;            /* the 128-bit UUID doesn't fit next to the name */
    rsp.num_uuids128 = 1;
    rsp.uuids128_is_complete = 1;
    ble_gap_adv_rsp_set_fields(&rsp);

    p.conn_mode = BLE_GAP_CONN_MODE_UND;
    p.disc_mode = BLE_GAP_DISC_MODE_GEN;
    ble_gap_adv_start(own_addr_type, NULL, BLE_HS_FOREVER, &p, gap_event, NULL);
}

static int gap_event(struct ble_gap_event *e, void *arg)
{
    (void)arg;
    switch (e->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (e->connect.status == 0) {
            conn = e->connect.conn_handle;
        } else {
            advertise();
        }
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        conn = BLE_HS_CONN_HANDLE_NONE;
        notify_on = 0;
        mtu = 23;
        advertise();
        break;
    case BLE_GAP_EVENT_ADV_COMPLETE:
        advertise();
        break;
    case BLE_GAP_EVENT_SUBSCRIBE:
        if (e->subscribe.attr_handle == tx_handle)
            notify_on = e->subscribe.cur_notify;
        break;
    case BLE_GAP_EVENT_MTU:
        mtu = e->mtu.value;
        break;
    default:
        break;
    }
    return 0;
}

static void on_sync(void)
{
    ble_hs_util_ensure_addr(0);
    ble_hs_id_infer_auto(0, &own_addr_type);
    advertise();
}

static void host_task(void *param)
{
    (void)param;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

void ble_nus_start(const char *name, void (*on_rx)(const uint8_t *, uint16_t))
{
    rx_cb = on_rx;
    if (nimble_port_init() != ESP_OK)
        return;
    ble_hs_cfg.sync_cb = on_sync;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    ble_gatts_count_cfg(SERVICES);
    ble_gatts_add_svcs(SERVICES);
    ble_svc_gap_device_name_set(name);
    nimble_port_freertos_init(host_task);
}

void ble_nus_send(const char *s, uint16_t n)
{
    const uint16_t chunk = (uint16_t)(mtu - 3u);
    while (n && conn != BLE_HS_CONN_HANDLE_NONE && notify_on) {
        const uint16_t k = n < chunk ? n : chunk;
        struct os_mbuf *om = ble_hs_mbuf_from_flat(s, k);
        if (!om || ble_gatts_notify_custom(conn, tx_handle, om))
            return;
        s += k;
        n = (uint16_t)(n - k);
    }
}
