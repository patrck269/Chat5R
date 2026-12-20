/* Nordic UART Service over NimBLE: the Chat5R host line protocol for phones.
 * SPDX-License-Identifier: Apache-2.0 */
#ifndef C5R_BLE_NUS_H
#define C5R_BLE_NUS_H

#include <stdint.h>

/* Start BLE advertising as `name`; bytes written by the phone are passed to on_rx (BLE task). */
void ble_nus_start(const char *name, void (*on_rx)(const uint8_t *data, uint16_t len));
/* Notify the connected phone (dropped when none is connected and subscribed). */
void ble_nus_send(const char *s, uint16_t n);

#endif
