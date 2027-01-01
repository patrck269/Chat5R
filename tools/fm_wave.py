"""The processor draws the frequency (fw-k1, ENABLE_C5R_WAVE): what goes on the air, seen by the RTL-SDR, and what the other UV-K1 hears on PA4.
Results: spec/phy-measurements.md.

  python tools/fm_wave.py curve 7 [REG_40, hex]        gain of the tone generators against deviation -> build/wave/curve-7-*.json
  python tools/fm_wave.py tx 7 9600:4:4000[:0.5] ...   symbols/s, levels, outer deviation, roll-off, gains per step of the chip: width, levels, eye, symbol errors on the SDR
  python tools/fm_wave.py rx 7 9600:4:4000:0.5[:rr=vvvv,..] ...  7 sends, 6 samples PA4 at 48 kHz, with these registers
SPDX-License-Identifier: Apache-2.0 """
import json
import pathlib
import re
import subprocess
import sys
import threading
import time

import numpy as np
from scipy.signal import firwin, oaconvolve

import shift_lib as S

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "wave"
CPU = 48e6
CHIP = 26e6 / 1024   # so often a second the chip takes a new gain
TAPS, PHASES = 8, 32
TOP = 91            # the outer level in the radio's numbers: the pulse overshoots by up to 40 %
LEVELS = {m: np.round(np.linspace(-TOP, TOP, m)).astype(int) for m in range(2, 17)}


def pulse(t, a):
    """raised cosine, t in symbols, roll-off a"""
    t = np.asarray(t, float)
    d = 1 - (2 * a * t) ** 2
    s = np.abs(d) < 1e-6
    return np.where(s, np.pi / 4 * np.sinc(1 / (2 * a)), np.sinc(t) * np.cos(np.pi * a * t) / np.where(s, 1, d))


def passes():
    """[(start, end)] of the satellite passes of 45 degrees or more, in s, from tools/sat_track.py; kept for 3 hours"""
    f = OUT / "passes.json"
    if f.is_file() and time.time() - f.stat().st_mtime < 3 * 3600:
        return json.loads(f.read_text())
    t = subprocess.run([sys.executable, str(ROOT / "tools/sat_track.py"), "passes", "--hours", "14"], capture_output=True, text=True).stdout
    found = re.findall(r"^(\w{3}) (\d\d):(\d\d)-(\d\d):(\d\d)\s+\S+\s+(\d+) deg", t, re.M)
    if not found:
        raise SystemExit("no list of satellite passes: not transmitting")
    out = []
    for day, h0, m0, h1, m1, el in found:
        if int(el) < 45:
            continue
        for d in range(3):
            n = time.localtime(time.time() + 86400 * d)
            if time.strftime("%a", n) == day:
                a = time.mktime((n.tm_year, n.tm_mon, n.tm_mday, int(h0), int(m0), 0, 0, 0, -1))
                b = time.mktime((n.tm_year, n.tm_mon, n.tm_mday, int(h1), int(m1), 0, 0, 0, -1))
                out.append((a, b if b > a else b + 86400))
                break
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out))
    return out


def hold():
    """before every transmission: wait while a satellite is high"""
    told = False
    while any(a - 60 < time.time() < b + 60 for a, b in passes()):
        if not told:
            print(time.strftime("%H:%M"), "waiting for a satellite pass to end", flush=True)
            told = True
        time.sleep(10)


class Radio(S.Radio):
    def __init__(self, name):
        super().__init__(name)
        a = self.cmd(f"!RADIO {S.FREQ} W 1 3", ("!RADIO", "!ERR"))
        if f"{S.FREQ} {S.FREQ} W 1 3" not in a:
            raise RuntimeError(f"{name}: {a}")
        self.loaded = {}
        self.ided = time.monotonic()

    def wv(self, line, timeout=15):
        """-> the answers before "!OK WV" """
        if line.startswith("!WVT"):
            hold()
        self.drain("!")
        got, ok = [], None
        self.ser.write(line.encode() + b"\n")
        end = time.monotonic() + timeout
        while time.monotonic() < end and ok is None:
            for m in self.drain("!"):
                if m.startswith(("!OK WV", "!ERR")):
                    ok = m
                elif m.startswith("!WV"):
                    got.append(m)
            time.sleep(0.002)
        if ok != "!OK WV":
            raise RuntimeError(f"{self.name}: {line[:70]} -> {ok}")
        return got

    def poke(self, at, data):
        if not isinstance(data, bytes):
            data = np.asarray(data).astype(np.int16).astype(np.uint8).tobytes()
        if self.loaded.get(at) == data:
            return
        for i in range(0, len(data), 68):
            self.wv(f"!WVP {at + i} {data[i:i + 68].hex().upper()}")
        self.loaded[at] = data

    def shape(self, gains, table, levels):
        self.poke(0, gains)
        self.poke(256, table.reshape(-1))
        self.poke(512, np.resize(levels, 16))

    def symbols(self, s):
        s = np.asarray(s, np.uint8)
        s = np.concatenate([s, np.zeros(len(s) % 2, np.uint8)]).reshape(-1, 2)
        self.poke(528, (s[:, 0] << 4 | s[:, 1]).tobytes())

    def clock(self):
        """the processor's real clock in Hz, against the USB frames"""
        c, f = [int(v) for v in self.wv("!WVK 400")[-1].split()[1:]]
        return c / f * 1000

    def go(self, baud, n, size=None, back=0, lead=350, turn=(115.3, 295.4), per=3, regs=""):
        """send n symbols: the first `size` loaded, then again from `back` on; a new gain `per` times for each the chip takes;
        turn: where the two generators stand, degrees"""
        period = self.clock() / (CHIP * per)
        t = [round(v / 360 / 0.016 * 10.32444) for v in turn]
        r = self.wv(f"!WVT {round(period * 65536)} {round(baud / (CHIP * per) * 2 ** 32)} {n} {size or n} {back} {lead} {t[0]} {t[1]} 16000 {regs}".rstrip(), 35)
        longest, late = [int(v) for v in r[-1].split()[1:]]
        if late or longest > period:
            print(f"   {self.name}: interrupt took up to {longest} of {period:.0f} cycles, {late} late", flush=True)
        return longest

    def ident(self, every=480):
        if time.monotonic() - self.ided > every:
            hold()
            S.ident(self)
            self.ided = time.monotonic()
            self.loaded = {}

    def samples(self, cycles, blocks, regs="", start=None):
        """-> samples of PA4, overruns. start() is called in another thread once the capture runs."""
        self.loaded = {}
        self.drain("!")
        self.raw = bytearray()
        time.sleep(0.06)
        self.ser.write(f"!WVC {cycles} {blocks} {regs}".rstrip().encode() + b"\n")
        th = None
        end = time.monotonic() + blocks * 256 * cycles / CPU + 3
        while time.monotonic() < end and not bytes(self.raw[-16:]).endswith((b"!OK WV\r\n", b"!ERR WV\r\n")):
            if start and th is None and len(self.raw) > 600:
                th = threading.Thread(target=start)
                th.start()
            time.sleep(0.003)
        if th:
            th.join()
        raw, self.raw = bytes(self.raw), None
        if b"!WVC" not in raw:
            raise RuntimeError(f"{self.name}: no capture: {raw[:80]!r}")
        i = raw.index(b"\n", raw.index(b"!WVC")) + 1
        x = np.frombuffer(raw[i:i + (len(raw) - i) // 512 * 512][:blocks * 512], "<u2").reshape(-1, 256)
        seq = (x[:, 0] >> 12).astype(int)
        return (x & 4095).reshape(-1).astype(float), int(np.sum(np.diff(seq) % 16 != 1))


def table(a):
    """pulse by phase and symbol, the newest last"""
    ph = (np.arange(PHASES) + 0.5) / PHASES
    return np.round(64 * pulse(ph[:, None] + (TAPS - 1 - np.arange(TAPS)) - TAPS / 2, a)).clip(-128, 127)


def steps():
    t = np.zeros((PHASES, TAPS))
    t[:, -1] = 64
    return t


def listen(sdr, sec=3):
    """nobody on the channel? -> strongest 50 ms against the median, dB"""
    sdr.mark()
    time.sleep(sec)
    x = S.iq(sdr.take())
    x = oaconvolve(x * np.exp(-2j * np.pi * S.SDR_OFS / S.FS * np.arange(len(x))), firwin(97, 8000, fs=S.FS), mode="same")
    p = np.mean(np.abs(x[:len(x) // 12000 * 12000].reshape(-1, 12000)) ** 2, 1)
    d = 10 * np.log10(p.max() / np.median(p))
    print(f"channel: strongest 50 ms {d:.1f} dB above the median", flush=True)
    if d > 8:
        raise SystemExit("somebody is on the channel")


def burst(u):
    """recorded I/Q bytes -> complex samples at 240 kHz while the carrier is on, centred"""
    x = S.iq(u)
    x = x * np.exp(-2j * np.pi * S.SDR_OFS / S.FS * np.arange(len(x)))
    x = oaconvolve(x, firwin(97, 30000, fs=S.FS), mode="same")
    p = oaconvolve(np.abs(x) ** 2, np.ones(240) / 240, mode="same")
    on = np.flatnonzero(p > p.max() / 4)
    return x[on[0]:on[-1] + 1]


def freq(x):
    return np.angle(x[1:] * np.conj(x[:-1])) * S.FS / 2 / np.pi


# lead-in 300 ms: the modulator's gain rises for about 250 ms after REG_30 starts the chip


def curve(r, sdr, r40):
    """distance from the carrier for each gain of the two generators"""
    pts = {}
    sp = S.FS / 500
    for g in [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 18, 22, 26, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 120, 127]:
        m = np.full(256, g)
        m[0] = m[255] = 90
        r.shape(m, steps(), [-64, 64, 127, -128])
        r.symbols([2, 3] * 3 + [0, 1] * 11)
        sdr.mark()
        r.go(500, 28, regs=f"40={0x3000 | r40:04X}")
        time.sleep(0.12)
        f = oaconvolve(freq(burst(sdr.take())), np.ones(48) / 48, mode="same")
        rest = np.median(f[int(0.1 * S.FS):int(0.25 * S.FS)])
        k = int(0.25 * S.FS) + np.argmax(np.abs(f[int(0.25 * S.FS):] - rest) > 300)       # the first symbol begins
        q = np.array([f[int(k + (j + 0.55) * sp) - 90:int(k + (j + 0.55) * sp) + 90].mean() for j in range(6, 28)]).reshape(-1, 2) - rest
        v = np.median(q, axis=0)
        if v[0] < 0:                    # began a symbol off
            v = v[::-1]
        pts[g] = (float(v[0]), float(v[1]))
        print(f"{g}: {v[0]:.0f} {v[1]:.0f} scatter {np.median(np.abs(q - v), axis=0).round(1)}", flush=True)
        r.ident()
    return pts


def scale40(r40):
    """REG_40: 4 bits exponent, 8 bits fraction (measured: limits of 4.1, 6.15 and 8.2 kHz at 600, 680 and 700)"""
    return 2.0 ** (r40 >> 8) * (1 + (r40 & 255) / 256)


def dev_gains(who, dev):
    """gains for the levels -128..127 so that TOP is dev Hz, and the REG_40 that puts level 127 at gain 113.
    The level's sign picks the generator; below zero is the one that raises the frequency: the signal is upside down."""
    c = json.loads((OUT / f"curve-{who}-680.json").read_text())
    h = [np.maximum.accumulate(np.abs(np.array(c[k]))) for k in ("neg", "pos")]
    want = scale40(0x680) * dev * 127 / TOP / min(np.interp(113, c["gain"], v) for v in h)
    e = int(np.floor(np.log2(want)))
    r40 = (e << 8) + int(round((want / 2.0 ** e - 1) * 256))
    full = [np.interp(np.arange(128), c["gain"], v) * scale40(r40) / scale40(0x680) for v in h]
    return np.array([int(np.argmin(np.abs(full[v >= 0] - abs(v) / TOP * dev))) for v in range(-128, 128)]), r40


def width(x, share=0.99, fs=S.FS):
    """-> width that holds the share of the power, and that outside +-8 and +-10 kHz in dB"""
    N = 4096
    w = np.hanning(N)
    p = np.mean([np.abs(np.fft.fft(x[i:i + N] * w)) ** 2 for i in range(0, len(x) - N, N // 2)], axis=0)
    p = np.fft.fftshift(p)
    fr = np.fft.fftshift(np.fft.fftfreq(N, 1 / fs))
    p = np.maximum(p - np.median(p[np.abs(fr) > 20000]), 0) * (np.abs(fr) < 20000)
    c = np.cumsum(p) / p.sum()
    mid = np.sum(p * fr) / p.sum()
    out = [10 * np.log10(p[np.abs(fr - mid) > k].sum() / p.sum() + 1e-9) for k in (8000, 10000)]
    return np.interp(1 - (1 - share) / 2, c, fr) - np.interp((1 - share) / 2, c, fr), out


def place(y, rate, v, baud, a=0.5, block=160, ppm=0.0045):
    """instants (in samples of y) of the symbols with the values v: found by correlation, then followed block by block"""
    up = 8
    def model(vv, r):
        n = int(len(vv) / baud * r)
        t = np.arange(n) / r * baud
        k = np.floor(t).astype(int)
        m = np.zeros(n)
        for j in range(-3, 5):
            i = k + j
            ok = (i >= 0) & (i < len(vv))
            m += np.where(ok, vv[np.clip(i, 0, len(vv) - 1)], 0) * pulse(t - i, a)
        return m
    y = y - np.convolve(y, np.ones(401) / 401, mode="same")
    best = None
    head = min(len(v), 400)
    for q in np.linspace(-ppm, ppm, 19):
        m = model(v[:head], rate * (1 + q))
        m = m - np.convolve(m, np.ones(401) / 401, mode="same")
        c = oaconvolve(y, m[::-1], mode="valid")
        i = int(np.argmax(np.abs(c)))
        if best is None or abs(c[i]) > abs(best[0]):
            best = (c[i], i, q)
    _, at, q = best
    sp = rate * (1 + q) / baud
    pts = []
    pos = float(at)
    drift = 0.0
    for b in range(0, len(v) - block // 2, block):
        vv = v[b:b + block]
        m = model(vv, sp * baud)
        m = m - np.convolve(m, np.ones(401) / 401, mode="same") if len(m) > 801 else m - m.mean()
        lo = int(round(pos)) - 3
        seg = y[lo:lo + len(m) + 6]
        if lo < 0 or len(seg) < len(m) + 6:
            break
        c = np.array([np.dot(seg[j:j + len(m)], m) for j in range(7)])
        j = int(np.clip(np.argmax(np.abs(c)), 1, 5))
        d = c[j - 1] - 2 * c[j] + c[j + 1]
        x = lo + j + (0.5 * (c[j - 1] - c[j + 1]) / d if d else 0)
        pts.append((b + block / 2, x + block / 2 * sp))
        drift = 0.5 * drift + 0.5 * (x - pos)
        pos = x + block * sp + 0.3 * drift
    k, x = np.array(pts).T
    t = np.arange(len(v))
    deg = 1 if len(k) < 4 else 2 if len(k) < 12 else 5
    f = np.polyfit((k - k.mean()) / len(v), x, deg)
    return np.polyval(f, (t - k.mean()) / len(v)), np.std(x - np.polyval(f, (k - k.mean()) / len(v))) / sp, (np.polyval(np.polyder(f), 0) / len(v) * baud / rate - 1) * 1e6


def pick(y, t, taps, step=1.0):
    """samples around each instant, step samples apart"""
    i = t[:, None] + (np.arange(taps) - taps // 2) * step
    k = np.clip(np.floor(i).astype(int), 0, len(y) - 2)
    f = i - k
    return y[k] * (1 - f) + y[k + 1] * f


def equalise(y, t, v, taps, fb, step=1.0, skip=40):
    """least squares on the first half, judged on the second: -> estimates of all symbols, rms error (1 = the outer level), symbol errors, their number"""
    best = None
    lv = np.unique(v)
    for d in np.arange(-1, 1.01, 0.25) * (1 if taps > 1 else 2):
        A = np.concatenate([pick(y, t + d, taps, step)] + [np.roll(v, j + 1)[:, None] for j in range(fb)] + [np.ones((len(v), 1))], 1)
        h = len(v) // 2
        w = np.linalg.lstsq(A[skip:h], v[skip:h], rcond=None)[0]
        e = A @ w
        r = np.sqrt(np.mean((e[h:-10] - v[h:-10]) ** 2))
        if best is None or r < best[1]:
            dec = lv[np.argmin(np.abs(e[:, None] - lv), 1)]
            best = (e, r, int(np.sum(dec[h:-10] != v[h:-10])), len(v) - 10 - h, w, d)
    return best


def sdr_test(r, sdr, who, specs, n=3000, plot=True):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rng = np.random.default_rng(5)
    for spec in specs:
        p = spec.split(":")
        baud, m, dev, a = float(p[0]), int(p[1]), float(p[2]), float(p[3]) if len(p) > 3 else 0.5
        g, r40 = dev_gains(who, dev)
        s = rng.integers(0, m, n)
        lv = np.array(LEVELS[m])
        r.shape(g, table(a), lv)
        r.symbols(s)
        sdr.mark()
        r.go(baud, n, per=int(p[4]) if len(p) > 4 else 3, regs=f"40={0x3000 | r40:04X}")
        time.sleep(0.2)
        u = sdr.take()
        x = burst(u)
        f = freq(x)
        f = oaconvolve(f, firwin(61, 12000, fs=S.FS), mode="same")
        cut = int((n + 8) / baud * S.FS)
        v = lv[s] / TOP
        t, jit, ppm = place(f, S.FS, v, baud, a)
        xs = x[int(t[20]):int(t[-20])]
        w, out = width(xs)
        raw = pick(f, t, 1)[:, 0]
        means = [raw[20:-20][v[20:-20] == q] for q in np.unique(v)]
        e1 = equalise(f, t, v, 1, 0)
        e9 = equalise(f, t, v, 9, 0, S.FS / 38400)
        ef = equalise(f, t, v, 9, 2, S.FS / 38400)
        print(f"{spec} REG_40 {r40:03X} clip {S.clip(u):.4f}: 99 % {w / 1e3:.1f} kHz, outside +-8 kHz {out[0]:.0f} dB, +-10 kHz {out[1]:.0f} dB; "
              f"clock {ppm:.0f} ppm, jitter {jit:.3f}; levels " + " ".join(f"{q.mean():.0f}+-{q.std():.0f}" for q in means) +
              f" Hz; error rms / symbols: plain {e1[1]:.3f} {e1[2]}/{e1[3]}, equalised {e9[1]:.3f} {e9[2]}, with feedback {ef[1]:.3f} {ef[2]}", flush=True)
        name = spec.replace(":", "-")
        np.savez_compressed(OUT / f"tx-{who}-{name}.npz", u=u, s=s)
        if plot:
            fig, ax = plt.subplots(1, 3, figsize=(15, 4))
            sp = S.FS / baud
            for k in range(50, 450):
                i = np.arange(-sp, sp + 1)
                ax[0].plot(i / sp, np.interp(t[k] + i, np.arange(len(f)), f), "b", alpha=0.08)
            ax[0].set_title(spec + " frequency")
            for q, c in zip(np.unique(v), "rgbk"):
                ax[1].hist(e9[0][v == q], 60, alpha=0.6, color=c)
            ax[1].set_title("after the equaliser")
            N = 4096
            pw = np.mean([np.abs(np.fft.fftshift(np.fft.fft(xs[i:i + N] * np.hanning(N)))) ** 2 for i in range(0, len(xs) - N, N // 2)], 0)
            ax[2].plot(np.fft.fftshift(np.fft.fftfreq(N, 1 / S.FS)) / 1e3, 10 * np.log10(pw / pw.max()))
            ax[2].set_xlim(-25, 25)
            ax[2].set_ylim(-70, 3)
            ax[2].grid()
            fig.savefig(OUT / f"tx-{who}-{name}.png", dpi=70)
            plt.close(fig)
        r.ident()


def rx_test(tx, rx, who, specs, n=7000, cycles=1000):
    """spec: symbols/s:levels:deviation:roll-off[:rr=vvvv,rr=vvvv] of the receiver"""
    rng = np.random.default_rng(5)
    rate = CPU / cycles
    for spec in specs:
        p = spec.split(":")
        baud, m, dev, a = float(p[0]), int(p[1]), float(p[2]), float(p[3])
        regs = p[4].replace(",", " ") if len(p) > 4 else ""
        g, r40 = dev_gains(who, dev)
        s = rng.integers(0, m, n)
        lv = np.array(LEVELS[m])
        tx.shape(g, table(a), lv)
        tx.symbols(s)
        sec = 1.3 + n / baud
        y, lost = rx.samples(cycles, int(sec * rate / 256) + 1, regs, start=lambda: tx.go(baud, n, regs=f"40={0x3000 | r40:04X}"))
        v = lv[s] / TOP
        np.savez_compressed(OUT / f"rx{who}-{spec.replace(':', '-').replace('=', '').replace(',', '-')}.npz", y=y, s=s, rate=rate)
        if lost:
            print(spec, "samples lost in", lost, "places")
            continue
        report(spec, y, rate, v, baud, a)
        tx.ident()


def report(spec, y, rate, v, baud, a):
    t, jit, ppm = place(y, rate, v, baud, a)
    quiet = y[:int(0.02 * rate)]
    at = y[int(t[0]):int(t[-1])]
    out = []
    for taps, fb in ((7, 2), (11, 3), (15, 4), (21, 8)):
        e = equalise(y, t, v, taps, fb, skip=60)
        out.append(f"{taps}+{fb}: {e[1]:.3f} {e[2]}")
    print(f"{spec}: peak to peak {np.percentile(at, 99.5) - np.percentile(at, 0.5):.0f}, clipped {np.mean((at < 5) | (at > 4090)):.3f}, mean {at.mean():.0f}; clock {ppm:.0f} ppm, jitter {jit:.3f}; "
          f"filter+feedback: error, wrong of {len(v) - 10 - len(v) // 2}: " + ", ".join(out), flush=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    w, who = sys.argv[1], sys.argv[2]
    r = Radio(who)
    sdr = S.Sdr(0.9)
    try:
        listen(sdr)
        if w == "curve":
            r40 = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x516
            p = curve(r, sdr, r40)
            (OUT / f"curve-{who}-{r40:03X}.json").write_text(json.dumps(dict(r40=r40, gain=[0] + list(p), neg=[0] + [-v[0] for v in p.values()], pos=[0] + [v[1] for v in p.values()])))
        if w == "tx":
            sdr_test(r, sdr, who, sys.argv[3:])
        if w == "rx":
            rx = Radio({"6": "7", "7": "6"}[who])
            try:
                rx_test(r, rx, who, sys.argv[3:])
            finally:
                rx.close()
    finally:
        S.ident(r)
        r.close()
        sdr.close()


if __name__ == "__main__":
    main()
