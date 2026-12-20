set(CORE ${CMAKE_CURRENT_LIST_DIR}/../../core)
idf_component_register(
    SRCS main.c modem.c ble_nus.c
         ${CORE}/c5r_frame.c ${CORE}/c5r_golay.c ${CORE}/c5r_huff.c ${CORE}/c5r_link.c ${CORE}/c5r_line.c
    INCLUDE_DIRS . ${CORE}
    PRIV_REQUIRES bt nvs_flash esp_adc esp_driver_gpio esp_driver_gptimer esp_driver_ledc
                  esp_driver_usb_serial_jtag esp_timer)
target_compile_definitions(${COMPONENT_LIB} PRIVATE C5R_PLATFORM="ESP32" C5R_COMBINE)
