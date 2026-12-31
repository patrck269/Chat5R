"""On-air PHY characterisation for Chat5R (plan step 4). Needs the probe firmware
(ENABLE_C5R_PROBE) on the radios and the Digirig + UV-5R/KT-8900D on the PC.

  python tools/phy_probe.py r2pc --radio K5 --count 5        radio !PTX -> PC recording
  python tools/phy_probe.py pc2r --count 50 --flip 0         PC soundcard -> both radios' !PRX
  python tools/phy_probe.py r2r --src K1 --dst K5 --count 50 radio -> radio
  python tools/phy_probe.py id                               Chat5R CQ ID from every transmitter

Every command that transmits ends with an identification: a Chat5R CQ frame
"DE <callsign>" from each transmitter it used (spec/PROTOCOL.md, callsign in the clear).
"""
import argparse
import pathlib
import queue
import sys
import threading
import time

import numpy as np
import serial

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "py"))
from chat5r import cli  # noqa: E402
from chat5r import frame as F  # noqa: E402
from chat5r import modem as M  # noqa: E402
from chat5r.config import callsign  # noqa: E402
from chat5r.links import find_audio_device, open_ptt  # noqa: E402

PATTERN = bytes.fromhex("00FF55AA0102040810204080")
PROBE32 = PATTERN + bytes(20)
RADIOS = {"K5": ("COM8", 38400), "K1": ("COM7", 115200)}
AUDIO = "USB Audio Device"
PTT = "COM9"
FREQ = 144_930_000      # C5R PRI


class Radio:
    def __init__(self, name):
        port, baud = RADIOS[name]
        self.name = name
        self.ser = serial.Serial()
        self.ser.port, self.ser.baudrate, self.ser.timeout = port, baud, 0.05
        self.ser.rts = False
        self.ser.dtr = True  # the K1 USB port only sends while DTR is set
        self.ser.open()
        self.lines = queue.Queue()
        self.held = []  # lines read by cmd() that were not its reply; drain() returns them
        self.running = True
        threading.Thread(target=self._reader, daemon=True).start()
        # every run starts from known settings: simplex FREQ, wide, lowest power, squelch 3
        print(f"{name}: {self.cmd(f'!RADIO {FREQ} W 1 3', ('!RADIO', '!ERR'))}")

    def _reader(self):
        buf = b""
        while self.running:
            buf += self.ser.read(256)
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                i = raw.find(b"!")
                if i >= 0:
                    self.lines.put(raw[i:].rstrip(b"\r").decode("ascii", "replace"))

    def cmd(self, line, expect=("!OK", "!ERR", "!QUEUED", "!INFO"), timeout=6.0):
        self.ser.write((line + "\n").encode())
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                r = self.lines.get(timeout=0.1)
            except queue.Empty:
                continue
            if r.startswith(expect):
                return r
            self.held.append(r)
        raise TimeoutError(f"{self.name}: no reply to {line}")

    def drain(self, prefix="!PRX"):
        out = [r for r in self.held if r.startswith(prefix)]
        self.held.clear()
        while True:
            try:
                r = self.lines.get_nowait()
            except queue.Empty:
                return out
            if r.startswith(prefix):
                out.append(r)

    def close(self):
        self.running = False
        time.sleep(0.1)
        self.ser.close()


class Recorder:
    """PC receive audio: the RTL-SDR on FREQ (default) or the Digirig input."""

    def __init__(self, rx="sdr"):
        self.chunks = []
        if rx == "sdr":
            from chat5r.sdr import SdrSource
            self.src = SdrSource(FREQ, self.chunks.append)
            time.sleep(1.5)  # tuner settles
            self.chunks.clear()
            self.stream = None
        else:
            import sounddevice as sd
            self.stream = sd.InputStream(device=find_audio_device(AUDIO, "input"), samplerate=M.FS,
                                         channels=1, dtype="float32", blocksize=4800,
                                         callback=lambda d, *_: self.chunks.append(d[:, 0].copy()))
            self.stream.start()

    def stop(self):
        if self.stream:
            self.stream.stop()
            self.stream.close()
        else:
            self.src.close()
        return np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)


class PcTx:
    def __init__(self, phy):
        import sounddevice as sd
        self.sd = sd
        self.phy = phy
        self.out = find_audio_device(AUDIO, "output")
        self.ptt = open_ptt(PTT)

    def send_audio(self, x):
        self.ptt.rts = True
        time.sleep(0.05)
        self.sd.play(x, M.FS, device=self.out, blocking=True)
        self.ptt.rts = False

    def raw(self, data, sync=F.SYNC, txd=300):
        self.send_audio(M.modulate(data, txd, self.phy, 0.5, raw_sync=sync))

    def ident(self):
        hdr, payload = F.make_text(callsign(), 0, "CQ", 0, 0, "DE " + callsign())
        self.send_audio(M.modulate(F.pad_tx(F.build(hdr, payload)), 300, self.phy, 0.5))

    def close(self):
        self.ptt.rts = False
        self.ptt.close()


def phy_from(a):
    zero = 1800.0 if a.one_hz == 1200.0 else 1200.0
    return M.PhyConfig(a.one_hz, zero, not a.lsb)


def ident(radios, pc):
    for r in radios:
        print(f"ID from {r.name}: {r.cmd('!CQ DE ' + callsign(), ('!QUEUED', '!ERR'))}")
        time.sleep(4)
    if pc:
        pc.ident()
        print("ID from PC sent")


def measure_baud(x):
    """Mean bit rate of the probe frames in a recording (least-squares fit of bit transitions)."""
    soft = M.Demodulator()._soft(x)
    periods = []
    for d, start in M.decode_audio(x, raw=True, raw_len=12):
        if d[2:14] != PATTERN:
            continue
        # whole burst: 16-byte preamble, sync, 32 data bytes (about 400 bits)
        seg = soft[max(0, start - 16 * 8 * M.SPB): start + (32 + 32 * 8) * M.SPB]
        z = np.nonzero(np.diff(np.sign(seg)))[0].astype(float)
        k = np.round((z - z[0]) / M.SPB)
        periods.append(np.polyfit(k, z, 1)[0])
    return (M.FS / np.mean(periods), len(periods)) if periods else (float("nan"), 0)


def matches(hexline, want=PATTERN):
    """!PRX from a chip receiver: FC 1D (<= 2 bit errors, the chip syncs on 1A CF) then data."""
    try:
        got = bytes.fromhex(hexline.split()[1])
    except (IndexError, ValueError):
        return False
    errs = bin(int.from_bytes(got[:2], "big") ^ 0xFC1D).count("1")
    return errs <= 2 and got[2:2 + len(want)] == want


def cmd_r2pc(a):
    radio = Radio(a.radio)
    rec = Recorder(a.rx)
    try:
        time.sleep(0.5)
        payload = PATTERN if a.exact else PROBE32
        for i in range(a.count):
            print(f"{a.radio} !PTX #{i + 1}: {radio.cmd('!PTX ' + payload.hex().upper())}")
            time.sleep(a.gap)
    finally:
        x = rec.stop()
    if a.save:
        cli.wav_write(a.save, x)
    print(f"recorded {len(x) / M.FS:.1f} s, peak {np.max(np.abs(x)) if len(x) else 0:.3f}")
    for name, phy in cli.PROBE_MAPPINGS:
        found = M.decode_audio(x, phy=phy, raw=True, raw_len=16)
        ok = sum(d[2:14] == PATTERN for d, _ in found)
        print(f"{name}: {len(found)} syncs, {ok}/{a.count} pattern intact")
        for d, start in found[:3]:
            print(f"    pre {d[:2].hex().upper()} after {d[2:].hex(' ').upper()}")
    if a.ident:
        ident([radio], None)
    radio.close()


def cmd_pc2r(a):
    radios = [Radio(n) for n in a.radios]
    pc = PcTx(phy_from(a))
    rng = np.random.default_rng(a.seed)
    hits = {r.name: 0 for r in radios}
    try:
        for r in radios:
            r.drain()
        for i in range(a.count):
            s = bytearray(F.SYNC)
            for b in (rng.choice(32, a.flip, replace=False) if a.flip else []):
                s[b // 8] ^= 0x80 >> (b % 8)
            pc.raw(PROBE32, bytes(s))
            time.sleep(a.gap)
            for r in radios:
                got = r.drain()
                ok = any(matches(g) for g in got)
                hits[r.name] += ok
                if i < 3 or not ok:
                    print(f"  #{i + 1} {r.name}: {got or 'nothing'}")
        for n, h in hits.items():
            print(f"PC->{n}: {h}/{a.count} intact, sync bits flipped {a.flip}")
        if a.ident:
            pc.ident()
            print("ID from PC sent")
    finally:
        pc.close()
        for r in radios:
            r.close()


def cmd_r2r(a):
    src, dst = Radio(a.src), Radio(a.dst)
    hits = 0
    try:
        dst.drain()
        for i in range(a.count):
            src.cmd("!PTX " + PROBE32.hex().upper())
            time.sleep(a.gap)
            got = dst.drain()
            ok = any(matches(g) for g in got)
            hits += ok
            if i < 3 or not ok:
                print(f"  #{i + 1} {a.dst}: {got or 'nothing'}")
        print(f"{a.src}->{a.dst}: {hits}/{a.count} intact")
        if a.ident:
            ident([src], None)
    finally:
        src.close()
        dst.close()


def cmd_id(a):
    radios = [Radio(n) for n in a.radios]
    pc = PcTx(phy_from(a)) if a.pc else None
    try:
        ident(radios, pc)
    finally:
        if pc:
            pc.close()
        for r in radios:
            r.close()


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--count", type=int, default=5)
    common.add_argument("--gap", type=float, default=1.5)
    common.add_argument("--one-hz", type=float, default=1200.0, help="tone for bit 1 (PC TX)")
    common.add_argument("--lsb", action="store_true", help="LSB first (PC TX)")
    common.add_argument("--no-ident", dest="ident", action="store_false")

    p = sub.add_parser("r2pc", parents=[common])
    p.add_argument("--radio", choices=RADIOS, required=True)
    p.add_argument("--exact", action="store_true", help="send exactly the 12-byte pattern (REG_5D length test)")
    p.add_argument("--save", help="save the recording as WAV")
    p.add_argument("--rx", choices=["sdr", "digirig"], default="sdr")
    p.set_defaults(fn=cmd_r2pc)

    p = sub.add_parser("pc2r", parents=[common])
    p.add_argument("--radios", nargs="+", default=["K5", "K1"], choices=RADIOS)
    p.add_argument("--flip", type=int, default=0)
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(fn=cmd_pc2r)

    p = sub.add_parser("r2r", parents=[common])
    p.add_argument("--src", choices=RADIOS, required=True)
    p.add_argument("--dst", choices=RADIOS, required=True)
    p.set_defaults(fn=cmd_r2r)

    p = sub.add_parser("id", parents=[common])
    p.add_argument("--radios", nargs="*", default=["K5", "K1"], choices=RADIOS)
    p.add_argument("--pc", action="store_true")
    p.set_defaults(fn=cmd_id)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
