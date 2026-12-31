"""Program the Chat5R memory channels into the radios over their serial port.

  python tools/channels.py list K5|K1            used memory channels (read only)
  python tools/channels.py program K5|K1         write CHANNELS into the first free slots
  python tools/channels.py program K1 --slots 1,2  ... or into these (1-based) slots
  --port COM12                                   a radio on another port than the usual one

Channel records are written the way the firmware's own SETTINGS_SaveChannel does: UV-K5 V1
(F4HWN v4.3, 8 KB EEPROM: records at 0x0000, attributes at 0x0D60, names at 0x0F50) and
UV-K1 (F4HWN Fusion, flash mapped at the same 16-bit offsets: records at 0x0000, names at
0x4000, 16-bit attributes at 0x8000). Simplex, FM, wide, high power, no tones. Occupied
slots are never overwritten. The radio restarts afterwards so it reloads its channel table.
Needs the quansheng_toolkit checkout in %TEMP%/k1 (serial protocol).
"""
import argparse
import os
import pathlib
import struct
import sys
import time

TOOLKIT = pathlib.Path(os.environ.get("TEMP", "/tmp")) / "k1"
sys.path.insert(0, str(TOOLKIT))
from quansheng_toolkit.kradio import protocol as P  # noqa: E402

# Chat5R channels (README "Channels"): T-MARC 2 m plan, Maryland
CHANNELS = [("C5R PRI", 144_930_000), ("C5R SEC", 145_570_000)]

RADIOS = {
    # port, channel count, name base, attribute base, attribute size
    "K5": ("COM8", 200, 0x0F50, 0x0D60, 1),
    "K1": ("COM7", 1024, 0x4000, 0x8000, 2),
}
BAND_137 = 2            # BAND3_137MHz: 137-174 MHz
POWER_HIGH = 7          # OUTPUT_POWER_HIGH
STEP_5K = 1             # STEP_5kHz


def read(rp, addr, n):
    out = b""
    while len(out) < n:
        k = min(0x40, n - len(out))
        out += P.read_mem(rp, addr + len(out), k)
    return out


def attrs(rp, radio):
    _, count, _, abase, asize = RADIOS[radio]
    raw = read(rp, abase, count * asize)
    return [raw[i * asize] for i in range(count)]  # low byte holds the band


def used(rp, radio):
    """(slot, Hz, name) of every channel in use (band field not 7)."""
    _, _, nbase, _, _ = RADIOS[radio]
    out = []
    for i, a in enumerate(attrs(rp, radio)):
        if (a & 7) != 7:
            rec = read(rp, i * 16, 16)
            name = read(rp, nbase + i * 16, 16).split(b"\0")[0].split(b"\xff")[0]
            out.append((i, struct.unpack_from("<I", rec)[0] * 10, name.decode(errors="replace")))
    return out


def record(hz):
    return struct.pack("<II8B", hz // 10, 0, 0, 0, 0, 0, POWER_HIGH << 2, 0, STEP_5K, 0)


def program(rp, radio, slots):
    _, count, nbase, abase, asize = RADIOS[radio]
    a = attrs(rp, radio)
    if slots is None:
        slots = [i for i in range(count) if (a[i] & 7) == 7][:len(CHANNELS)]
    if len(slots) < len(CHANNELS):
        sys.exit("not enough free channels")
    for i in slots:
        if (a[i] & 7) != 7:
            sys.exit(f"channel {i + 1} is in use; not overwriting it")
    for (name, hz), i in zip(CHANNELS, slots):
        P.write_mem(rp, i * 16, record(hz))
        P.write_mem(rp, nbase + i * 16, name.encode().ljust(16, b"\0")[:16])
        blk = abase + (i * asize & ~7)      # attributes are written in 8-byte blocks
        cur = bytearray(read(rp, blk, 8))
        off = i * asize - (blk - abase)
        cur[off:off + asize] = bytes([BAND_137]) + bytes(asize - 1)
        P.write_mem(rp, blk, bytes(cur))
        print(f"{radio} channel {i + 1}: {name} {hz / 1e6:.4f} MHz")
    return slots


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "program"])
    ap.add_argument("radio", choices=sorted(RADIOS))
    ap.add_argument("--slots", help="comma list of 1-based channel numbers")
    ap.add_argument("--port", help="serial port (default: K5 COM8, K1 COM7)")
    a = ap.parse_args()
    rp = P.open_radio(a.port or RADIOS[a.radio][0])
    try:
        print("firmware:", P.hello(rp))
        if a.cmd == "program":
            slots = [int(s) - 1 for s in a.slots.split(",")] if a.slots else None
            program(rp, a.radio, slots)
        for i, hz, name in used(rp, a.radio):
            print(f"  {i + 1:4d}  {hz / 1e6:10.5f}  {name}")
        if a.cmd == "program":
            P.reset_radio(rp)           # reload the channel table
            print("restarting the radio")
    finally:
        rp.port.close()


if __name__ == "__main__":
    main()
