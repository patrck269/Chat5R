"""Flash Chat5R builds to the UV-K5 V1 without the PTT-at-power-on key combination.

  python tools/k5flash.py update   radio on normally, running a Chat5R build that has the
                                   bootloader reset (fw-k5 app/uart.c, RebootToBootloader):
                                   reset command, hold PTT through the cable, flash, check.
  python tools/k5flash.py enter    only put the radio in flash mode (the radio then stays
                                   there until flashed or switched off).
  python tools/k5flash.py dfu      radio already in flash mode (PTT held at power-on): flash.

How "hold PTT" works without a hand: on the K-plug the radio's serial RX contact is also its
external PTT, and a long low on it reads as PTT pressed. The adapter's TX idles high; a serial
break holds it low. The firmware's reset command (0x05DD) waits about 0.3 s with interrupts
off (so it does not key up on that PTT), clears the flash mask and resets; the bootloader then
runs, sees PTT held and stays in flash mode. A plain reset with the mask set skips the
bootloader, which is why builds without that change restart normally (measured: firmware
banner 0.37 s after the reset, break held throughout).

Default image build/f4hwn.chat5r.packed.bin; port COM8; K5TOOL in %TEMP%/k5tool. Needs the
quansheng_toolkit checkout in %TEMP%/k1 for the frame obfuscation.
"""
import argparse
import os
import pathlib
import subprocess
import sys
import time

import serial

TOOLKIT = pathlib.Path(os.environ.get("TEMP", "/tmp")) / "k1"
sys.path.insert(0, str(TOOLKIT))
from quansheng_toolkit.kradio import protocol  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
K5TOOL = pathlib.Path(os.environ.get("TEMP", "/tmp")) / "k5tool" / "K5TOOL.exe"


def bootloader_beacons(buf):
    """Count bootloader announcements (payload 18 05) among the frames in buf."""
    n = i = 0
    while True:
        i = buf.find(b"\xab\xcd", i)
        if i < 0 or i + 4 > len(buf):
            return n
        size = buf[i + 2] | buf[i + 3] << 8
        if protocol.xor_payload(buf[i + 4:i + 6])[:2] == b"\x18\x05":
            n += 1
        i += 4 + size


def listen(s, seconds):
    buf = b""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        buf += s.read(512)
    return buf


def enter(port):
    """Normal mode -> flash mode. Returns True when the bootloader announces itself."""
    with serial.Serial(port, 38400, timeout=0.05) as s:
        rp = protocol.RadioPort(s)
        print("firmware:", protocol.hello(rp))
        if bootloader_beacons(listen(s, 0.6)):
            return True                       # already in flash mode
        s.reset_input_buffer()
        s.write(protocol.build_frame(b"\xdd\x05\x00\x00"))
        s.flush()
        time.sleep(0.03)                      # the frame is out before the break starts
        s.break_condition = True              # "PTT held" through reset and bootloader start
        time.sleep(1.5)
        s.break_condition = False
        found = bootloader_beacons(listen(s, 2.5))
    print("bootloader:", "flash mode" if found else "not entered (radio restarted normally)")
    return bool(found)


def flash(port, image):
    r = subprocess.run([str(K5TOOL), "-port", port, "-wrflash", str(image)],
                       capture_output=True, text=True)
    print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr)
    return r.returncode == 0 and "Done" in r.stdout


def check(port):
    time.sleep(3)
    with serial.Serial(port, 38400, timeout=1) as s:
        s.write(b"!INFO\r\n")
        time.sleep(0.6)
        print(s.read(200).decode("ascii", "replace").strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["update", "enter", "dfu"])
    ap.add_argument("--port", default="COM8")
    ap.add_argument("--image", default=str(ROOT / "build" / "f4hwn.chat5r.packed.bin"))
    a = ap.parse_args()
    if a.cmd in ("update", "enter") and not enter(a.port):
        sys.exit("no flash mode: this firmware lacks the bootloader reset; use PTT at power-on")
    if a.cmd == "enter":
        return
    if not flash(a.port, a.image):
        sys.exit("flash failed; the radio stays in flash mode, run: k5flash.py dfu")
    check(a.port)


if __name__ == "__main__":
    main()
