"""STRD (core/c5r_strd.c) on simulated samples of the UV-K1's PA4: how weak a signal may be, false starts, and
whether STRD, long range and the other signals start each other's receivers. Nothing is transmitted.

  python tools/strd_sim.py [reach|noise|others|all] [COUNT]

C/N0 = carrier power over noise density of the real signal on PA4, in dB-Hz. Needs gcc, numpy.
"""
import ctypes as C
import multiprocessing
import os
import pathlib
import subprocess
import sys
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
from chat5r import longrange as LR  # noqa: E402

LIB = pathlib.Path(tempfile.gettempdir()) / f"c5r_strd_sim{'.dll' if os.name == 'nt' else '.so'}"
FS, UP, BAUD, CENTER = 20480, 4, 2400, 3200
# one bit's frequency, measured on the chip's modem at 2400 baud: from -1.5 to 2.4 bits in steps of 1/8
PULSE = np.array([8, 7, 0, 9, 14, 8, 3, 2, 35, 136, 317, 542, 808, 1033, 1204, 1293, 1284, 1185, 1000, 772, 504, 286, 116, 31,
                  -2, 3, 16, 15, 10, 6, 9, 8]) / 13255
_lib = None


def lib():
    global _lib
    if _lib is None:
        _lib = C.CDLL(str(LIB))
    return _lib


def build():
    c = ROOT / "core"
    subprocess.run(["gcc", "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", f"-I{c}", "-o", str(LIB), str(c / "test/strd_lib.c")] +
                   [str(c / f"c5r_{f}.c") for f in ("strd", "lr", "golay", "frame")], check=True)


def encode(data):
    out = (C.c_uint8 * 300)()
    n = lib().enc((C.c_uint8 * 120)(*data), len(data), out)
    return np.unpackbits(np.frombuffer(out, np.uint8))[:n]


def fsk_phase(bits, baud, spacing):
    """phase in radians at FS * UP; bit 1 = the higher tone"""
    sps = FS * UP / baud
    t = np.arange(-1.5 * sps, 2.5 * sps)
    p = np.interp(t / sps, np.arange(32) / 8 - 1.5, PULSE)
    p *= np.pi * spacing / baud / p.sum()
    f = np.zeros(int((len(bits) + 8) * sps))
    for k, b in enumerate(bits):
        a = int(round((k + 1.5) * sps))
        f[a:a + len(p)] += p if b else -p
    return np.cumsum(f)


def add_noise(x, cn, g, noise=50.0):
    """real signal of amplitude 1 -> ADC samples"""
    x = x * noise * np.sqrt(2 * 10 ** (cn / 10) / (FS / 2)) + 2048 + g.normal(0, noise, len(x))
    return np.ascontiguousarray(np.clip(np.round(x), 0, 4095).astype(np.uint16))


def strd_signal(bits, g, off=0.0, ppm=0.0, fade=0.0, lead=0.015, spacing=1200, quiet=0.06):
    """off: carrier error in Hz; ppm: the receiver's sampling clock is slow by this much; fade: Doppler spread in Hz.
    -> samples of amplitude 1, time of the signal's end in s"""
    ph = fsk_phase(np.concatenate([g.integers(0, 2, 8), bits, [0, 1, 0]]), BAUD, spacing)
    ph = np.concatenate([np.zeros(int(lead * FS * UP)), ph])
    t0 = np.arange(len(ph)) / FS / UP
    ph = ph + 2 * np.pi * (CENTER + off) * t0 + g.uniform(0, 2 * np.pi)
    dur = len(ph) / FS / UP
    t = np.arange(int((2 * quiet + dur) * FS) // 32 * 32) / (FS * (1 - ppm * 1e-6)) - quiet
    z = np.exp(1j * np.interp(t, t0, ph)) * ((t >= 0) & (t < dur))
    if fade:
        m = int((2 * quiet + dur) * 200) + 400
        k = np.exp(-0.5 * (np.arange(-200, 201) * 2 * np.pi * fade / 1.414 / 200) ** 2)
        e = np.convolve(g.normal(size=m) + 1j * g.normal(size=m), k, "same") / np.sqrt(2 * (k ** 2).sum())
        te = np.arange(m) / 200 - quiet - 1
        z = z * (np.interp(t, te, e.real) + 1j * np.interp(t, te, e.imag))
    return z.real, quiet + dur


def receive(adc, every=5, long_range=False):
    """-> [(sample, what, value)], message. what: 1 start, 2 message, 3 dropped, 4 length accepted (long range)"""
    ev, msg = (C.c_int * 3000)(), (C.c_uint8 * 200)()
    p = adc.ctypes.data_as(C.POINTER(C.c_uint16))
    n = lib().run_lr(p, len(adc), ev, 1000, msg) if long_range else lib().run(p, len(adc), every, ev, 1000, msg)
    return [tuple(ev[3 * i:3 * i + 3]) for i in range(n)], bytes(msg[1:1 + msg[0]])


def message(a):
    cn, seed, nbytes, every, kw = a
    g = np.random.default_rng(seed)
    data = g.integers(0, 256, nbytes).astype(np.uint8)
    x, _ = strd_signal(encode(data.tolist()), g, **kw)
    ev, m = receive(add_noise(x, cn, g), every)
    return m == data.tobytes(), any(e[1] == 1 for e in ev)


def reach(pool, count):
    cns = (33, 34, 35, 36, 37, 38, 40, 42, 44, 48, 52)
    print("messages received, % (sync found, %) at C/N0 =", *cns)
    for name, n, every, kw in (
            ("40 characters (52 bytes)", 52, 5, {}), ("300 Hz off, clock 0.45 % off", 52, 5, dict(off=300, ppm=4500)),
            ("main loop stalled for 40 ms", 52, 26, {}), ("fading 0.7 Hz, walking", 52, 5, dict(fade=0.7)),
            ("fading 6.5 Hz, driving", 52, 5, dict(fade=6.5)), ("ACK (17 bytes)", 17, 5, {}), ("88 characters (94 bytes)", 94, 5, {})):
        row = []
        for cn in cns:
            r = np.mean(pool.map(message, [(cn, i, n, every, kw) for i in range(count)], chunksize=8), 0) * 100
            row.append(f"{r[0]:3.0f} ({r[1]:3.0f})")
        print(f"{name:30s}", " ".join(row), flush=True)


def _noise(seed):
    g, c = np.random.default_rng(seed), (C.c_int * 3)()
    for k in range(360):
        y = np.clip(np.round(2048 + g.normal(0, 50 if seed & 1 else 12, 10 * FS)), 0, 4095).astype(np.uint16)
        lib().run_long(y.ctypes.data_as(C.POINTER(C.c_uint16)), len(y), k == 0, c)
    return list(c)


def noise(pool, hours):
    print(f"noise, {hours} h: false starts {{}}, length accepted {{}}, messages {{}}".format(*np.sum(pool.map(_noise, range(hours), 1), 0)),
          flush=True)


def _fm(f, off):
    return np.exp(2j * np.pi * np.cumsum(f + off) / FS)


SYNC_BITS = np.r_[[0, 1] * 64, [int(b) for b in f"{0x1ACFFC1D:032b}"]]


def other(a):
    kind, cn, seed = a
    g = np.random.default_rng(seed)
    off = g.uniform(-300, 300)
    data = g.integers(0, 256, 52).astype(np.uint8)
    if kind == "FAST":
        ph = fsk_phase(np.r_[SYNC_BITS, g.integers(0, 2, 900)], 4800, 4684)[::UP]
        z = np.exp(1j * ph) * _fm(np.zeros(len(ph)), off)
    elif kind == "LEGACY":
        b = np.r_[SYNC_BITS, g.integers(0, 2, 800)]
        tone = np.r_[np.zeros(int(0.3 * FS)), np.where(b[(np.arange(int(len(b) / 1200 * FS)) * 1200 // FS)], 1800, 1200)]
        z = _fm(3000 * np.sin(2 * np.pi * np.cumsum(tone) / FS) * (tone > 0), off)
    elif kind == "voice":
        n = 3 * FS
        ph = 2 * np.pi * np.cumsum(120 * np.exp(0.2 * np.cumsum(g.normal(size=n)) / 200)) / FS
        env = np.clip(np.interp(np.arange(n) / FS, np.arange(0, 3.2, 0.1), g.uniform(-0.3, 1, 32)), 0, 1)
        z = _fm(sum(g.uniform(0.2, 1) / h * np.sin(h * ph + g.uniform(0, 6)) for h in range(1, 25)) * env * 2500, off)
    elif kind == "carrier":
        z = _fm(np.zeros(3 * FS), g.uniform(-4500, 4500))
    elif kind == "LR":
        z = LR.modulate(data.tobytes(), fs=FS, offset_hz=off)
    else:
        z, _ = strd_signal(encode(data.tolist()), g, off)
    adc = add_noise(np.concatenate([np.zeros(2048), z.real, np.zeros(2048)]), cn, g)
    s, lr = receive(adc)[0], receive(adc, long_range=True)[0]
    return len(z) / FS, *(sum(e[1] == k for e in s) for k in (1, 2)), *(sum(e[1] == k for e in lr) for k in (1, 4, 2))


def others(pool, count):
    for kind in ("FAST", "LEGACY", "voice", "carrier", "LR", "STRD"):
        for cn in (40, 55, 75):
            r = np.sum(pool.map(other, [(kind, cn, i) for i in range(count if kind != "LR" else count // 5)], 2), 0)
            print("{:8s}{} dB-Hz, {:4.0f} s: STRD starts {:.0f}, messages {:.0f}; LR starts {:.0f}, lengths {:.0f}, messages {:.0f}".format(kind, cn, *r),
                  flush=True)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    build()
    with multiprocessing.Pool() as pool:
        for f in (reach, noise, others):
            if what in (f.__name__, "all"):
                f(pool, count)
