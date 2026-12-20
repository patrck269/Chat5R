#!/bin/bash
# Build the ESP32-C3 modem with PlatformIO from a copy outside the repo (ESP-IDF rejects
# paths with spaces). Output: build/chat5r-esp32*.bin
#   tools/esp32-build.sh            build
#   tools/esp32-build.sh upload     build and flash over USB
set -e
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# Operator callsign: untracked local.env (C5R_CALL=...), else the firmware's N0CALL default.
[ -f "$REPO/local.env" ] && . "$REPO/local.env"
[ -n "$C5R_CALL" ] && export PLATFORMIO_BUILD_FLAGS="-DC5R_CALL=\\\"$C5R_CALL\\\""
WORK="${C5R_ESP32_WORK:-${TEMP:-/tmp}/c5r-esp32}"
mkdir -p "$WORK"
rsync -a --delete --exclude .pio "$REPO/esp32/" "$WORK/esp32/"
rsync -a --delete "$REPO/core/" "$WORK/core/"
cd "$WORK/esp32"
if [ "$1" = upload ]; then
    python -m platformio run -t upload
else
    python -m platformio run
fi
B=.pio/build/esp32-c3
mkdir -p "$REPO/build"
cp $B/firmware.bin "$REPO/build/chat5r-esp32.bin"
cp $B/bootloader.bin "$REPO/build/chat5r-esp32-bootloader.bin"
cp $B/partitions.bin "$REPO/build/chat5r-esp32-partitions.bin"
