#!/usr/bin/env bash
# Sync this checkout into ~/Chat5R (no spaces in the path; the K5 Makefile needs that) and build.
# Usage (from Windows): wsl -d Ubuntu-22.04 --exec bash -lc '"/path/to/Chat5R/tools/wsl-build.sh" k5|k1|core|all'
# Extra flags: K5_EXTRA="ENABLE_C5R_PROBE=1 TARGET=f4hwn.chat5r.probe"
#              K1_EXTRA="-DENABLE_C5R_PROBE=ON -DTARGET=f4hwn.chat5r.probe"
#              K5 register monitor ("!AF ..." every 100 ms; needs room, e.g. with
#              ENABLE_WIDE_RX=0 ENABLE_CUSTOM_MENU_LAYOUT=0 ENABLE_KEEP_MEM_NAME=0
#              ENABLE_FEAT_F4HWN_INV=0 ENABLE_FASTER_CHANNEL_SCAN=0 ENABLE_NO_CODE_SCAN_TIMEOUT=0
#              C5R_NO_HUFF_ENC=1): K5_EXTRA="ENABLE_C5R_AFMON=1 ... TARGET=f4hwn.chat5r.afmon"
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DST="$HOME/Chat5R"
# Operator callsign: untracked local.env (C5R_CALL=...), else the N0CALL placeholder.
[ -f "$SRC/local.env" ] && . "$SRC/local.env"
C5R_CALL="${C5R_CALL:-N0CALL}"
export PATH=/opt/toolchain/bin:$PATH

rsync -a --delete --exclude .git --exclude 'build/' --exclude '*.o' --exclude '*.d' \
  --exclude 'esp32/.pio/' "$SRC/" "$DST/"

K5_FLAGS=(ENABLE_CHAT5R=1 ENABLE_SPECTRUM=0 ENABLE_FMRADIO=0 ENABLE_VOX=0 ENABLE_AIRCOPY=0 ENABLE_NOAA=0
  ENABLE_FEAT_F4HWN_GAME=0 ENABLE_FEAT_F4HWN_SCREENSHOT=0 ENABLE_FEAT_F4HWN_PMR=0
  ENABLE_FEAT_F4HWN_GMRS_FRS_MURS=0 ENABLE_FEAT_F4HWN_RESCUE_OPS=0 ENABLE_FEAT_F4HWN_SPECTRUM=0
  ENABLE_AUDIO_BAR=0 ENABLE_TX1750=0 ENABLE_FLASHLIGHT=0 ENABLE_FEAT_F4HWN_RESUME_STATE=0
  ENABLE_SMALL_BOLD=0 ENABLE_FEAT_F4HWN_SLEEP=0
  ENABLE_FEAT_F4HWN_CA=0 ENABLE_FEAT_F4HWN_CTR=0 ENABLE_FEAT_F4HWN_RX_TX_TIMER=0
  ENABLE_FEAT_F4HWN_NARROWER=0 ENABLE_COPY_CHAN_TO_VFO=0
  ENABLE_AM_FIX=0 ENABLE_RSSI_BAR=0 ENABLE_SCAN_RANGES=0
  # time of day on the chat screen: wide RX, the more sensitive squelch table, the inverted
  # display option and the Huffman encoder (sends packed 7-bit text; still reads Huffman)
  ENABLE_WIDE_RX=0 ENABLE_SQUELCH_MORE_SENSITIVE=0 ENABLE_FEAT_F4HWN_INV=0 C5R_NO_HUFF_ENC=1
  # Release only: !CLOCK TRACE/!SYNCT left to test builds (C5R_NO_TRACE=0 in K5_EXTRA), and
  # compiler options for the Chat5R sources that measured smallest (same behaviour).
  C5R_NO_TRACE=1
  "C5R_CFLAGS=-fno-ipa-sra -fno-inline-small-functions -fno-ipa-pure-const -fno-tree-tail-merge"
  EDITION_STRING=Chat5R TARGET=f4hwn.chat5r)

build_core() {
  make -C "$DST/core/test" -s && "$DST/core/test/test_vectors" && "$DST/core/test/test_vectors_combine"
}

build_k5() {
  cd "$DST/fw-k5"
  # clean with the same flags, or the Chat5R objects are not in OBJS and survive
  make clean "${K5_FLAGS[@]}" ${K5_EXTRA:-} >/dev/null 2>&1 || true
  make -j"$(nproc)" "${K5_FLAGS[@]}" C5R_CALL="$C5R_CALL" ${K5_EXTRA:-}
  mkdir -p "$SRC/build"
  cp f4hwn.chat5r*.bin "$SRC/build/"
}

build_k1() {
  cd "$DST/fw-k1"
  cmake --preset Chat5R --fresh -DC5R_CALL="$C5R_CALL" ${K1_EXTRA:-} >/dev/null
  cmake --build --preset Chat5R
  mkdir -p "$SRC/build"
  find build/Chat5R -maxdepth 1 -name 'f4hwn.chat5r*.bin' -exec cp {} "$SRC/build/" \;
}

case "${1:-all}" in
  core) build_core ;;
  k5) build_k5 ;;
  k1) build_k1 ;;
  all) build_core; build_k5; build_k1 ;;
  *) echo "usage: $0 core|k5|k1|all" >&2; exit 2 ;;
esac
