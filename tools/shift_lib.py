"""Shared parts of the carrier-shift experiment (spec/phy-measurements.md): the radios with the
ENABLE_C5R_SHIFT build, and I/Q recording with the RTL-SDR."""
import json
import os
import pathlib
import struct
import subprocess
import sys
import threading
import time

import numpy as np

import phy_probe as P
from chat5r.sdr import find_rtl

FREQ = 145_570_000          # C5R SEC, simplex
SDR_OFS = 60_000            # the SDR is tuned this far below, away from its DC spike
FS = 240_000
OUT = pathlib.Path(__file__).resolve().parents[1] / "build" / "shift"
_ports = OUT.parent / "ports.json"      # the test radios' ports, {"7": "COM21", "6": "COM22"}
PORTS = json.loads(_ports.read_text()) if _ports.is_file() else {}
P.FREQ = FREQ


_mine = 0.0


def take_turn(minutes=4):
    """Take turns on the air with other test programs: build/channel.txt gets a line "busy until HH:MM
    (name)" for every run. Waits while someone else's time is not over, then takes the next minutes."""
    global _mine
    f = OUT.parent / "channel.txt"
    if time.time() < _mine - 20:
        return
    told = None
    while True:
        t = time.localtime()
        busy = None
        for ln in (f.read_text().splitlines() if f.is_file() else []):
            w = ln.split()
            if ln.startswith("busy until ") and len(w) >= 3 and "(k1)" not in ln:
                left = (int(w[2][:2]) * 60 + int(w[2][3:5]) - t.tm_hour * 60 - t.tm_min) % 1440
                if 0 < left < 60:           # else over
                    busy = ln
            elif ln.startswith("free "):
                busy = None
        if not busy:
            break
        if told != busy:
            print(f"  waiting for the channel: {busy}", flush=True)
            told = busy
        time.sleep(5)
    if not _mine or told:
        time.sleep(5)                       # listen first; the radios also check the channel themselves
    _mine = time.time() + minutes * 60
    with f.open("a", newline="\n") as h:
        h.write(time.strftime("busy until %H:%M (k1)\n", time.localtime(_mine)))


def quiet():
    """Wait for our turn on the channel, and while the satellite tracker follows a high pass: its SDR runs at full gain and hears the
    radios on any frequency. C5R_TRACKER = the checkout it runs in."""
    take_turn()
    root = os.environ.get("C5R_TRACKER")
    told = False
    while root:
        try:
            cur = json.loads((pathlib.Path(root) / "build/sat/current.json").read_text())
            s = json.loads((pathlib.Path(cur["run_dir"]) / "state.json").read_text())
            running = s["start"] - 30 < time.time() < s["end"] + 5
        except (OSError, ValueError, KeyError):
            return
        if not running or s["max_el"] < 45:
            return
        if not told:
            print(f"  waiting: {s['sat']} pass, {s['max_el']} deg", flush=True)
            told = True
        time.sleep(5)


class Radio(P.Radio):
    """phy_probe.Radio plus the binary !CSCAP stream."""

    def __init__(self, name):
        P.RADIOS[name] = (PORTS.get(name, name), 115200)
        self.raw = None
        super().__init__(name)
        self.cmd("!SPEED LEGACY", ("!SPEED", "!ERR"))   # tests choose fast mode themselves
        self.cmd("!AUTOTIME 0", ("!AUTOTIME", "!ERR"))  # no TIME in between

    def _reader(self):
        buf = b""
        while self.running:
            buf += self.ser.read(4096 if self.ser.in_waiting > 256 else max(1, self.ser.in_waiting))
            if self.raw is not None:
                self.raw += buf
                buf = b""
                continue
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                i = raw.find(b"!")
                if i >= 0:
                    self.lines.put(raw[i:].rstrip(b"\r").decode("ascii", "replace"))

    def cmd(self, line, *a, **kw):
        if line.startswith(("!SEND", "!CQ", "!PING", "!PTX", "!CSTX", "!CLOCK S")):
            quiet()
        return super().cmd(line, *a, **kw)

    def cs(self, line, timeout=40):
        r = self.cmd(line, ("!OK CS", "!ERR"), timeout)
        if r != "!OK CS":
            raise RuntimeError(f"{self.name}: {line[:60]} -> {r}")

    def seq(self, tones):
        h = "".join("%X" % t for t in tones)
        for i in range(0, len(h), 140):
            self.cs(("!CSQ+ " if i else "!CSQ ") + h[i:i + 140])

    def power(self, reg36=None, pa=1):
        self.cs("!CSPA -" if reg36 is None else f"!CSPA {reg36:04X} {pa}")

    def tx(self, mode, us, base, step, rep=1, ovr=""):
        self.cs(f"!CSTX {mode} {us} {base} {step} {rep} {ovr}".rstrip())

    def load_fsk(self, tones, m, spacing, center=0):
        """Load m-FSK symbols centred on the channel -> (base, step) for tx(). Tones are spread over
        the hex digits because the firmware checks base + 15 * step against the +-5 kHz limit."""
        u = round(spacing / 10)
        q = max(q for q in range(1, 15 // (m - 1) + 1) if u % q == 0)
        o = (15 - q * (m - 1)) // 2
        self.seq([o + q * t for t in tones])
        return FREQ // 10 + center - round(u / q * (o + q * (m - 1) / 2)), u // q

    def capture(self, us, count, src="A", ovr=""):
        """-> uint16 array (count x registers); chunks lost on USB are filled with zeros."""
        nreg = 1 if src == "A" else len(src) // 2
        self.raw = bytearray()
        time.sleep(0.06)
        self.ser.write(f"!CSCAP {us} {count} {src} {ovr}".rstrip().encode() + b"\n")
        end = time.monotonic() + us * count / 1e6 + 3
        while time.monotonic() < end and not (b"!OK CS" in self.raw[-40:] or b"!ERR CS" in self.raw[-40:]):
            time.sleep(0.02)
        raw, self.raw = bytes(self.raw), None
        if b"!CAP" not in raw:
            raise RuntimeError(f"{self.name}: capture failed: {raw[:80]!r}")
        i = raw.index(b"\n", raw.index(b"!CAP")) + 1
        out, want = [], 0
        self.lost = 0
        while i + 62 <= len(raw):
            if raw[i] != 0xA5 or (i + 62 < len(raw) and raw[i + 62] not in b"\xA5!"):
                i += 1
                continue
            while want != raw[i + 1]:
                out.append(np.zeros(30, np.uint16))
                want = (want + 1) & 255
                self.lost += 1
            out.append(np.frombuffer(raw[i + 2:i + 62], "<u2"))
            want = (want + 1) & 255
            i += 62
        x = np.concatenate(out) if out else np.zeros(0, np.uint16)
        return x[: len(x) // nreg * nreg].reshape(-1, nreg)


class Sdr:
    """rtl_sdr to memory between start and stop."""

    def __init__(self, gain, freq=FREQ - SDR_OFS, fs=FS):
        self.gain, self.freq, self.fs = gain, freq, fs
        self.p = subprocess.Popen([find_rtl("rtl_sdr"), "-f", str(freq), "-s", str(fs), "-g", str(gain),
                                   "-b", "16384", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        from chat5r.sdr import _kill_with_parent
        _kill_with_parent(self.p)
        self.buf = bytearray()
        self.on = True
        self.t = threading.Thread(target=self._pump, daemon=True)
        self.t.start()
        end = time.monotonic() + 6
        while len(self.buf) < fs and time.monotonic() < end:
            time.sleep(0.05)
        if len(self.buf) < fs:
            self.close()
            raise RuntimeError("SDR gives no samples (in use?)")
        self.mark()

    def _pump(self):
        while self.on:
            b = self.p.stdout.read(65536)
            if not b:
                break
            self.buf += b

    def mark(self):
        """Forget what was received so far."""
        n = len(self.buf) // 2 * 2
        del self.buf[:n]

    def take(self):
        """-> uint8 I/Q bytes since the last mark/take."""
        n = len(self.buf) // 2 * 2
        u = np.frombuffer(bytes(self.buf[:n]), np.uint8)
        del self.buf[:n]
        return u

    def close(self):
        self.on = False
        self.p.kill()
        self.p.wait()


def iq(u):
    return ((u.astype(np.float32) - 127.4) / 127.5).view(np.complex64)


def clip(u):
    return float(np.mean((u == 0) | (u == 255)))


def channel(x, fs=FS, ofs=SDR_OFS, decim=10, cut=0.8):
    """Mix ofs to 0 and decimate."""
    from scipy.signal import firwin, oaconvolve
    x = x * np.exp(-2j * np.pi * ofs / fs * np.arange(len(x)))
    if decim == 1:
        return x.astype(np.complex64)
    h = firwin(16 * decim + 1, cut / decim)
    return oaconvolve(x, h, mode="same")[::decim].astype(np.complex64)


def ident(*radios):
    P.ident(radios, None)
