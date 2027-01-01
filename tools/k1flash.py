"""Flash Chat5R builds to the UV-K1 without UV Studio.

  python tools/k1flash.py update   normal mode, no buttons: image -> multiboot slot 4,
                                   asset pack -> asset zone 0, then the Chat5R install
                                   command (0x07C0) reflashes from the slot and reboots.
                                   Needs a running Chat5R build (it has 0x07C0).
  python tools/k1flash.py dfu      first install / recovery: radio off, hold PTT, power on,
                                   then run this. Writes the image through the bootloader,
                                   waits for the normal-mode port, then writes the assets.
  python tools/k1flash.py assets   asset pack only (normal mode).

Defaults: build/f4hwn.chat5r.image.bin and build/f4hwn.chat5r.assets.bin
(--probe selects the f4hwn.chat5r.probe.* pair). Needs the quansheng_toolkit
checkout in %TEMP%/k1 for the bootloader protocol and frame obfuscation.
"""
import argparse
import os
import pathlib
import struct
import sys
import time
import zlib

import serial
import serial.tools.list_ports

TOOLKIT = pathlib.Path(os.environ.get("TEMP", "/tmp")) / "k1"
sys.path.insert(0, str(TOOLKIT))
from quansheng_toolkit.kradio import dfu, protocol  # noqa: E402

BUILD = pathlib.Path(__file__).resolve().parents[1] / "build"
TS = protocol.SESSION_MAGIC                 # timestamp latched by the hello (0x0514)
CHUNK = 128
SLOT_IMG_OFFSET = 0x1000
MB_ERRORS = ["OK", "MAGIC", "VERSION", "NOT_COMMITTED", "SIZE", "CRC", "SPI", "SLOT", "AUTH",
             "RAM_LOAD", "PROTECTED", "MISMATCH"]


def k1_ports(pid="FFFF"):
    """Ports of the K1s plugged in: PID FFFF is F4HWN or Chat5R; "" also gives the others."""
    return {p.device for p in serial.tools.list_ports.comports()
            if f"VID:PID=36B7:{pid}" in (p.hwid or "").upper()}


def find_k1_port():
    ports = k1_ports()
    if len(ports) > 1:
        raise SystemExit(f"several K1s plugged in ({', '.join(sorted(ports))}): choose one with --port")
    return min(ports, default=None)


def find_dfu_port(timeout=30):
    """The K1 port on which a bootloader announces itself; radios running normally stay silent."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for port in sorted(k1_ports("")):
            try:
                rp = dfu.open_dfu(port)
            except serial.SerialException:
                continue
            try:
                dfu.wait_for_dev_info(rp, timeout=1)
                return port
            except (dfu.DfuError, serial.SerialException):
                pass
            finally:
                rp.port.close()
        time.sleep(0.5)
    return None


class K1:
    """Framed binary protocol over the K1's USB port, tolerant of interleaved Chat5R text."""

    def __init__(self, port):
        self.ser = serial.Serial()
        self.ser.port, self.ser.baudrate, self.ser.timeout = port, 38400, 0.2
        self.ser.rts, self.ser.dtr = False, True
        self.ser.open()
        self.buf = bytearray()

    def send(self, cmd_id, data=b""):
        self.ser.write(protocol.build_frame(struct.pack("<HH", cmd_id, len(data)) + data))

    def recv(self, want_id, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.buf += self.ser.read(512)
            while True:
                i = self.buf.find(b"\xAB\xCD")
                if i < 0:
                    del self.buf[:-1]
                    break
                del self.buf[:i]
                if len(self.buf) < 4:
                    break
                n = self.buf[2] | (self.buf[3] << 8)
                if len(self.buf) < 4 + n + 4:
                    break
                body = protocol.xor_payload(bytes(self.buf[4:4 + n + 2]))[:n]
                del self.buf[:4 + n + 4]
                if len(body) >= 4 and struct.unpack_from("<H", body)[0] == want_id:
                    return body[4:]
        raise TimeoutError(f"no reply 0x{want_id:04X}")

    def hello(self):
        self.send(0x0514, TS)
        rep = self.recv(0x0515)
        return rep[:16].split(b"\0")[0].decode("ascii", "replace")

    def _status(self, rep, what):
        st = rep[1]
        if st:
            raise RuntimeError(f"{what}: {MB_ERRORS[st] if st < len(MB_ERRORS) else st}")

    def write_region(self, cmd, slot, data, base=0, label=""):
        for off in range(0, len(data), CHUNK):
            part = data[off:off + CHUNK]
            payload = struct.pack("<BBIH", slot, 0, base + off, len(part)) + TS + part
            for attempt in range(3):
                self.send(cmd, payload)
                try:
                    self._status(self.recv(cmd + 1), f"write 0x{base + off:05X}")
                    break
                except TimeoutError:
                    if attempt == 2:
                        raise
            if off % (CHUNK * 64) == 0:
                print(f"\r  {label} {off + len(part)}/{len(data)}", end="", flush=True)
        print(f"\r  {label} {len(data)}/{len(data)}")

    def close(self):
        self.ser.close()


def write_assets(k1, assets, zone):
    hlen = struct.unpack_from("<H", assets, 6)[0]
    if assets[:4] != b"FWA1":
        raise SystemExit("not an asset pack (magic FWA1)")
    k1.send(0x0752, struct.pack("<BB", zone, 0) + TS)
    k1._status(k1.recv(0x0753, 15), "asset erase")
    k1.write_region(0x0754, zone, assets[hlen:], hlen, "assets")
    k1.write_region(0x0754, zone, assets[:hlen], 0, "asset header")


def slot_header(image, name, version):
    return struct.pack("<IHHII16s16s16s", 0x31424D46, 1, 1, len(image), zlib.crc32(image),
                       name.encode()[:15], version.encode()[:15], b"")


def cmd_update(a):
    image, assets = a.image.read_bytes(), a.assets.read_bytes()
    port = a.port or find_k1_port()
    others, own = k1_ports() - {port}, usb_serial(port)
    k1 = K1(port)
    try:
        print("radio:", k1.hello())
        k1.send(0x0722, struct.pack("<BB", a.slot, 0) + TS)
        k1._status(k1.recv(0x0723, 20), "slot erase")
        k1.write_region(0x0724, a.slot, image, SLOT_IMG_OFFSET, f"slot {a.slot} image")
        k1.write_region(0x0724, a.slot, slot_header(image, "Chat5R", a.image.stem[:15]), 0, "slot header")
        k1.send(0x0726, bytes([a.slot]))
        rep = k1.recv(0x0727, 20)
        crc, st = struct.unpack_from("<I", rep)[0], rep[5]
        if st or crc != zlib.crc32(image):
            raise SystemExit(f"slot validate failed: status {st}, crc {crc:08X}")
        print(f"  slot {a.slot} valid, CRC {crc:08X}")
        write_assets(k1, assets, 0)
        k1.send(0x07C0, struct.pack("<BB", a.slot, 0) + TS)
        try:
            k1._status(k1.recv(0x07C1, 10), "install")
        except TimeoutError:
            raise SystemExit("no reply to 0x07C0: the running firmware predates it, use 'dfu' once")
        print("  installing; the radio reflashes from the slot and reboots")
    finally:
        k1.close()
    a.port = port
    wait_and_check(a, others, own)


def usb_serial(port):
    """The radio's own USB serial number, or None: older firmware reports the same one everywhere"""
    sn = next((p.serial_number for p in serial.tools.list_ports.comports() if p.device == port), None)
    return sn if sn != "2022123456" else None


def wait_and_check(a, others=None, own=None, timeout=90):
    """own: the radio's USB serial number, if it has one of its own: only that radio is asked.
    Otherwise others: the K1s that were there before besides this one. A radio updated to a firmware
    with another serial number comes back on another port; it is then the one that is new."""
    end = time.monotonic() + timeout
    time.sleep(5)
    while time.monotonic() < end:
        port = a.port or find_k1_port()
        if own:
            port = next((p for p in k1_ports() if usb_serial(p) == own), None)
        elif others is not None and port not in (now := k1_ports()):
            new = now - others
            port = new.pop() if len(new) == 1 else None
        if port:
            try:
                k1 = K1(port)
                try:
                    ver = k1.hello()
                    k1.send(0x0750, bytes([0xFF]))
                    rep = k1.recv(0x0751)
                    print(f"{port} running: {ver}; assets {'loaded' if rep[3] else 'NOT loaded'} "
                          f"(zone status {MB_ERRORS[rep[1]]})")
                    return
                finally:
                    k1.close()
            except (serial.SerialException, TimeoutError, OSError):
                pass
        time.sleep(2)
    raise SystemExit("radio did not come back in normal mode")


def cmd_dfu(a):
    port = a.dfu_port or find_dfu_port()
    if not port:
        raise SystemExit("no DFU port: radio off, hold PTT, power on")
    others = k1_ports() - {port}
    rp = dfu.open_dfu(port)
    try:
        bl = dfu.wait_for_dev_info(rp, timeout=20)
        print(f"bootloader {bl.bl_version} ({dfu.identify_model(bl.bl_version)})")
        dfu.assert_safe_to_flash(bl.bl_version, "k1")
        dfu.perform_dfu_handshake(rp, bl.bl_version)
        dfu.flash_firmware(rp, a.image.read_bytes(),
                           on_progress=lambda d, t: (d % 64 == 0 or d == t) and print(f"  page {d}/{t}"))
    finally:
        rp.port.close()
    time.sleep(6)
    end = time.monotonic() + 60
    while not (new := k1_ports() - others):
        if time.monotonic() > end:
            raise SystemExit("normal-mode port did not appear")
        time.sleep(1)
    if len(new) > 1:
        raise SystemExit(f"several new K1 ports ({', '.join(sorted(new))}): "
                         "run 'assets' with --port for the flashed radio")
    a.port = new.pop()
    print("normal-mode port:", a.port)
    time.sleep(3)
    cmd_assets(a)
    wait_and_check(a)


def cmd_assets(a):
    k1 = K1(a.port or find_k1_port())
    try:
        print("radio:", k1.hello())
        write_assets(k1, a.assets.read_bytes(), 0xFF)
        k1.send(0x0756, bytes([0xFF]))
        k1._status(k1.recv(0x0757, 10), "asset validate")
        print("  assets valid and loaded")
    finally:
        k1.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["update", "dfu", "assets"])
    ap.add_argument("--probe", action="store_true", help="use the probe build")
    ap.add_argument("--image", type=pathlib.Path)
    ap.add_argument("--assets", type=pathlib.Path)
    ap.add_argument("--slot", type=int, default=4)
    ap.add_argument("--port", help="normal-mode port (default: auto, VID 36B7:FFFF; needed for "
                                   "update and assets with several K1s plugged in)")
    ap.add_argument("--dfu-port")
    a = ap.parse_args()
    stem = "f4hwn.chat5r.probe" if a.probe else "f4hwn.chat5r"
    a.image = a.image or BUILD / f"{stem}.image.bin"
    a.assets = a.assets or BUILD / f"{stem}.assets.bin"
    {"update": cmd_update, "dfu": cmd_dfu, "assets": cmd_assets}[a.cmd](a)


if __name__ == "__main__":
    main()
