"""How fast can two UV-K1 go with the processor as the receiver? Paper study of 2- to 4-level FM (spec/phy-measurements.md).

  python tools/fm_sim.py bw            99 % bandwidth against deviation and pulse
  python tools/fm_sim.py link [N]      C/N0 for 90 and 98 % of the messages, N trials a point
  python tools/fm_sim.py equal [N]     2, 3 and 4 levels and duobinary at the same bit rate and the same width
  python tools/fm_sim.py phase [N]     4 levels an eighth of a turn per step apart, above the channel's centre like STRD, phase followed

Sender: levels -> Nyquist pulse -> the radio chip's tone gain as a converter (REG_70, taken over 26 MHz / 1024 times a second and
held) -> low-pass -> FM. Receiver: IF filter, discriminator, high-pass of the coupling capacitor, low-pass, 38.4 kHz samples,
linear equaliser with two decisions fed back, K = 7 code, Viterbi with soft bits. Floating point, symbol instants known: the real receiver is
worse by what its synchronisation and its integers cost.
SPDX-License-Identifier: Apache-2.0 """
import sys

import numpy as np
from scipy.signal import butter, firwin, oaconvolve, sosfilt, sosfiltfilt

DAC = 26e6 / 1024
OS = 8
FS = DAC * OS
ADC = 38400.0
RNG = np.random.default_rng(1)


def pulse(t, a):
    """raised cosine, t in symbols, roll-off a"""
    d = 1 - (2 * a * t) ** 2
    s = np.abs(d) < 1e-6
    return np.where(s, np.pi / 4 * np.sinc(1 / (2 * a)), np.sinc(t) * np.cos(np.pi * a * t) / np.where(s, 1, d))


def frequency(sym, baud, dev, a, jitter=13e-6, cut=9000.0):
    """symbols (+-1 outermost) -> frequency in Hz at FS; the chip sees a value up to `jitter` old"""
    n = int((len(sym) + 16) / baud * DAC)
    t = np.arange(n) / DAC
    t = t - RNG.random(n) * jitter
    x = np.zeros(n)
    u = t * baud - 8
    k0 = np.floor(u).astype(int)
    for j in range(-5, 7):
        k = k0 + j
        ok = (k >= 0) & (k < len(sym))
        x += np.where(ok, sym[np.clip(k, 0, len(sym) - 1)], 0) * pulse(u - k, a)
    x = np.round(np.clip(x * 100, -127, 127)) / 100
    f = np.repeat(x, OS)
    return dev * sosfilt(butter(2, cut, fs=FS, output="sos"), f)


def bandwidth(f, share=0.99, fs=FS):
    """width that holds `share` of the power"""
    x = np.exp(2j * np.pi * np.cumsum(f) / fs)
    N = 8192
    w = np.hanning(N)
    p = np.mean([np.abs(np.fft.fft(x[i:i + N] * w)) ** 2 for i in range(0, len(x) - N, N // 2)], axis=0)
    p = np.fft.fftshift(p)
    c = np.cumsum(p) / p.sum()
    fr = np.fft.fftshift(np.fft.fftfreq(N, 1 / fs))
    return np.interp(1 - (1 - share) / 2, c, fr) - np.interp((1 - share) / 2, c, fr)


# 3 levels: 3 bits in 2 symbols; neighbours on the 3 x 3 grid, the middle left out, differ in one bit
RING = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]
GRAY3 = [0, 1, 3, 2, 6, 7, 5, 4]
PAIR = np.array([RING[GRAY3.index(v)] for v in range(8)], float)


def levels(bits, m):
    """m = 2, 3 or 4 levels; "duo": duobinary, a 1 is the middle, 0s alternate by their number between: precoded"""
    if m == 2:
        return 2.0 * bits - 1
    if m == "duo":
        b = np.bitwise_xor.accumulate(bits)
        return b + np.concatenate([[0], b[:-1]]) - 1.0
    if m == 3:
        return PAIR[bits.reshape(-1, 3) @ [4, 2, 1]].reshape(-1)
    b = bits.reshape(-1, 2)
    return (2.0 * b[:, 0] - 1) * (3 - 2 * b[:, 1]) / 3       # Gray: sign, inner or outer


# --- code -------------------------------------------------------------------------------------------------------------
G = (0o171, 0o133)
PUNCT = {"1/2": [1, 1], "2/3": [1, 1, 0, 1], "3/4": [1, 1, 0, 1, 1, 0]}
_s = np.arange(64)
_PRED = np.stack([(_s << 1) & 63, ((_s << 1) & 63) | 1])
_OUT = np.array([[[bin(((n >> 5) << 6 | p) & g).count("1") & 1 for g in G] for n, p in enumerate(_PRED[q])] for q in range(2)])


def encode(bits, rate):
    b = np.concatenate([bits, np.zeros(6, int)])
    reg = np.concatenate([np.zeros(6, int), b])
    c = np.zeros((len(b), 2), int)
    for i in range(7):                      # newest bit on top: 0o100
        tap = reg[6 - i:len(reg) - i]
        for g in range(2):
            if G[g] >> (6 - i) & 1:
                c[:, g] ^= tap
    c = c.reshape(-1)
    keep = np.resize(np.array(PUNCT[rate], bool), len(c))
    return c[keep], keep


def viterbi(soft, keep):
    """soft (trials x coded bits, positive = 1) -> information bits"""
    T = soft.shape[0]
    L = np.zeros((T, len(keep)))
    L[:, keep] = soft
    n = len(keep) // 2
    pm = np.full((T, 64), -1e9)
    pm[:, 0] = 0
    dec = np.zeros((n, T, 64), bool)
    sg = 2.0 * _OUT - 1
    for t in range(n):
        l = L[:, 2 * t:2 * t + 2]
        m = [pm[:, _PRED[q]] + l @ sg[q].T for q in range(2)]
        dec[t] = m[1] > m[0]
        pm = np.maximum(*m)
        pm -= pm.max(1, keepdims=True)
    s = np.zeros(T, int)
    out = np.zeros((T, n), int)
    r = np.arange(T)
    for t in range(n - 1, -1, -1):
        out[:, t] = s >> 5
        s = ((s << 1) & 63) | dec[t, r, s]
    return out[:, :-6]


# --- receiver ---------------------------------------------------------------------------------------------------------
IF = firwin(129, 11000, fs=FS)


def received(f, cn0, hp=300.0, lp=9000.0, ppm=2000.0):
    """frequency -> samples of the audio output in Hz, at a converter `ppm` slow"""
    x = np.exp(2j * np.pi * np.cumsum(f) / FS)
    s = np.sqrt(FS / 10 ** (cn0 / 10) / 2)
    x = oaconvolve(x + s * (RNG.standard_normal(len(x)) + 1j * RNG.standard_normal(len(x))), IF, mode="same")
    d = np.angle(x[1:] * np.conj(x[:-1])) * FS / 2 / np.pi
    d = sosfilt(butter(3, lp, fs=FS, output="sos"), d)
    d = sosfilt(butter(1, hp, "high", fs=FS, output="sos"), d)
    rate = ADC * (1 - ppm * 1e-6)
    return np.interp(np.arange(int(len(d) / FS * rate)) / rate, np.arange(len(d)) / FS, d), rate


def windows(y, rate, n, baud, taps, delay):
    """taps samples (38.4 kHz) around every symbol instant"""
    t = (np.arange(n) + 8) / baud * rate + delay * rate
    k = np.floor(t).astype(int)
    fr = (t - k)[:, None]
    i = k[:, None] + np.arange(taps) - taps // 2
    i = np.clip(i, 0, len(y) - 2)
    return y[i] * (1 - fr) + y[i + 1] * fr


BITS = {2: 1, "duo": 1, 3: 1.5, 4: 2}
GRID = {2: [-1, 1], 3: [-1, 0, 1], "duo": [-1, 0, 1], 4: [-1, -1 / 3, 1 / 3, 1]}


def soft_bits(d, m):
    if m == 2:
        return d
    if m == "duo":
        return 0.5 - np.abs(d)
    if m == 4:
        return np.stack([d, 2 / 3 - np.abs(d)], 1).reshape(-1)
    e = ((d.reshape(-1, 1, 2) - PAIR) ** 2).sum(2)
    return np.stack([e[:, [v for v in range(8) if not v >> b & 1]].min(1) - e[:, [v for v in range(8) if v >> b & 1]].min(1) for b in (2, 1, 0)], 1).reshape(-1)


def train(baud, m, dev, a, hp, taps, fb, cn0=62):
    """least squares: filter and feedback of the last fb symbols, and the remaining error"""
    sym = levels(RNG.integers(0, 2, 6000 if BITS[m] == 1 else 12000), m)
    y, rate = received(frequency(sym, baud, dev, a), cn0, hp)
    best = None
    for delay in np.arange(0, 160e-6, 13e-6):
        W = windows(y, rate, len(sym), baud, taps, delay)
        A = np.concatenate([W] + [np.roll(sym, j + 1)[:, None] for j in range(fb)] + [np.ones((len(sym), 1))], 1)[20:-20]
        w = np.linalg.lstsq(A, sym[20:-20], rcond=None)[0]
        e = np.sqrt(np.mean((A @ w - sym[20:-20]) ** 2))
        if best is None or e < best[0]:
            best = (e, delay, w)
    return best


def trial(baud, m, dev, a, rate_code, nbytes, cn0, n, eq, hp, taps, fb):
    """share of messages of nbytes (+ CRC) received, symbol error rate"""
    _, delay, w = eq
    info = (nbytes + 2) * 8
    softs, infos, errs, tot = [], [], 0, 0
    unit = {1: 1, 1.5: 3, 2: 2}[BITS[m]]
    for _ in range(n):
        b = RNG.integers(0, 2, info)
        c, keep = encode(b, rate_code)
        pad = -len(c) % unit
        c = np.concatenate([c, np.zeros(pad, int)])
        mul = int(len(c) * 0.382)
        while np.gcd(mul, len(c)) > 1:
            mul += 1
        order = np.arange(len(c)) * mul % len(c)
        lead = RNG.integers(0, 2, round(32 * BITS[m]))
        grid = np.array(GRID[m])
        sym = levels(np.concatenate([lead, c[order]]), m)
        y, r = received(frequency(sym, baud, dev, a), cn0, hp)
        W = windows(y, r, len(sym), baud, taps, delay) @ w[:taps] + w[-1]
        d = np.zeros(len(sym))
        hist = list(sym[:fb][::-1]) if fb else []
        for i in range(len(sym)):
            v = W[i] + sum(w[taps + j] * hist[j] for j in range(fb))
            d[i] = v
            h = sym[i] if i < 32 else grid[np.argmin(np.abs(grid - v))]
            if fb:
                hist = [h] + hist[:-1]
            errs += i >= 32 and abs(h - sym[i]) > 1e-6
        tot += len(sym) - 32
        s = soft_bits(d[32:], m)
        o = np.zeros(len(c))
        o[order] = s
        softs.append(o[:len(c) - pad] if pad else o)
        infos.append(b)
    out = viterbi(np.array(softs), keep)
    return float(np.mean(np.all(out == np.array(infos), 1))), errs / tot


CAND = [(4800, 2), (7200, 2), (9600, 2), (4800, 4), (7200, 4), (9600, 4)]


def widest(baud, m, a, limit=16000.0):
    """largest outer deviation whose 99 % bandwidth stays within the limit"""
    sym = levels(RNG.integers(0, 2, 12000), m)
    top = 0
    for dev in np.arange(1000, 5600, 200):
        if bandwidth(frequency(sym, baud, dev, a)) <= limit:
            top = dev
    return top


def threshold(f, lo, hi):
    """first C/N0 with 90 and 98 %"""
    got, row = {}, []
    for cn0 in range(lo, hi):
        p, e = f(cn0)
        row.append(f"{cn0}:{p:.2f}/{e:.3f}")
        for q in (0.9, 0.98):
            if p >= q:
                got.setdefault(q, cn0)
        if len(got) == 2:
            break
    return got.get(0.9), got.get(0.98), " ".join(row[-5:])


# --- the carrier's phase, in STRD's place -----------------------------------------------------------------------------------
# 4 levels, 1/8 turn apart per symbol: the phase moves by +-45 or +-135 degrees, so that after every symbol it is one of four (turned by 45 degrees each time).
# The receiver hears the real part of the signal at its distance from the tuned frequency; noise of both sides falls on it.
# C/N0 here is that of this real signal (the scale of STRD's simulation): 3 dB less than that of the carrier.
STEP = np.array([-3, -1, 1, 3]) / 3.0


def qpsk_f(quad, baud, a, jitter, cut=9000.0):
    """quadrants 0-3, each the phase after a symbol (beyond the steady 45 degrees) -> frequency, deviation 3/8 of the symbol rate"""
    d = np.diff(np.concatenate([[0], quad])) % 4                     # 0..3 -> +45 (0), +135 (1), -135 (2), -45 (3)
    return frequency(np.array([1, 3, -3, -1])[d] / 3.0, baud, baud * 3 / 8, a, jitter, cut)


def real_part(f, center, cn0, lo, hi, fs_adc, ppm=2000.0):
    x = np.cos(2 * np.pi * np.cumsum(f + center) / FS)
    if cn0 is not None:
        x = x + RNG.standard_normal(len(x)) * np.sqrt(0.5 * FS / 2 / 10 ** (cn0 / 10))
    x = sosfilt(butter(2, [lo, hi], "band", fs=FS, output="sos"), x)
    rate = fs_adc * (1 - ppm * 1e-6)
    t = np.arange(int(len(x) / FS * rate)) / rate
    y = np.interp(t, np.arange(len(x)) / FS, sosfilt(butter(4, fs_adc * 0.46, fs=FS, output="sos"), x))
    return y * np.exp(-2j * np.pi * center * t), rate


def phase_link(baud, center, lo, hi, code, nbytes, n, a=0.5, fs_adc=20480.0, taps=13, jitter=12e-6):
    def one(cn0, info=None):
        if info is None:
            q = RNG.integers(0, 4, 3000)
            c = keep = order = None
        else:
            c, keep = encode(info, code)
            c = np.concatenate([c, np.zeros(len(c) % 2, int)])
            mul = int(len(c) * 0.382)
            while np.gcd(mul, len(c)) > 1:
                mul += 1
            order = np.arange(len(c)) * mul % len(c)
            b = np.concatenate([RNG.integers(0, 2, 64), c[order]]).reshape(-1, 2)
            q = np.array([0, 1, 3, 2])[b @ [2, 1]]                     # Gray
        y, rate = real_part(qpsk_f(q, baud, a, jitter), center, cn0, lo, hi, fs_adc)
        want = np.exp(1j * np.pi / 2 * q) * np.exp(1j * np.pi / 4 * (np.arange(len(q)) + 1))
        return q, y, rate, want, keep, order

    q, y, rate, want, _, _ = one(50)
    best = None
    for delay in np.arange(0, 1.5 / baud, 0.05 / baud):
        A = windows(y, rate, len(q), baud, taps, delay)[20:-20]
        w = np.linalg.lstsq(A, want[20:-20], rcond=None)[0]
        e = np.sqrt(np.mean(np.abs(A @ w - want[20:-20]) ** 2))
        if best is None or e < best[0]:
            best = (e, delay, w)
    _, delay, w = best

    def run(cn0):
        good, err, tot = 0, 0, 0
        softs, infos = [], []
        for _ in range(n):
            info = RNG.integers(0, 2, (nbytes + 2) * 8)
            q, y, rate, want, keep, order = one(cn0, info)
            z = windows(y, rate, len(q), baud, taps, delay) @ w * np.exp(-1j * np.pi / 4 * (np.arange(len(q)) + 1))
            ph = np.angle(np.sum(z[:32] * np.exp(-1j * np.pi / 2 * q[:32])))
            v = 0.0
            out = np.zeros(len(z), complex)
            for i in range(len(z)):
                u = z[i] * np.exp(-1j * ph)
                out[i] = u
                h = q[i] if i < 32 else int(np.round(np.angle(u) / (np.pi / 2))) % 4
                err += i >= 32 and h != q[i]
                e = np.angle(u * np.exp(-1j * np.pi / 2 * h))
                v += 0.004 * e
                ph += 0.12 * e + v
            tot += len(z) - 32
            u = out[32:]                                               # q: 0 = +1 (00), 1 = +j (01), 2 = -1 (11), 3 = -j (10)
            d = np.stack([np.abs(u - np.exp(1j * np.pi / 2 * k)) ** 2 for k in range(4)], 1)
            s = np.stack([np.minimum(d[:, 0], d[:, 1]) - np.minimum(d[:, 2], d[:, 3]), np.minimum(d[:, 0], d[:, 3]) - np.minimum(d[:, 1], d[:, 2])], 1).reshape(-1)
            o = np.zeros(len(order))
            o[order] = s
            softs.append(o[:int(keep.sum())])
            infos.append(info)
        got = viterbi(np.array(softs), keep)
        return float(np.mean(np.all(got == np.array(infos), 1))), err / tot
    return best[0], run


def main():
    if sys.argv[1] == "phase":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
        for baud, center, lo, hi, fs in ((2400, 3200, 500, 9000, 20480), (3000, 3200, 500, 9000, 20480), (3600, 3200, 500, 9000, 20480), (4200, 3400, 500, 9000, 20480),
                                         (4800, 3600, 500, 9000, 20480), (4800, 4500, 500, 12000, 38400), (7200, 5500, 500, 12000, 38400), (9600, 6500, 500, 12000, 38400)):
            f = qpsk_f(RNG.integers(0, 4, 8000), baud, 0.5, 12e-6)
            for code in ("1/2", "3/4"):
                e, run = phase_link(baud, center, lo, hi, code, 52, n, fs_adc=fs)
                p90, p98, row = threshold(run, 33, 62)
                print(f"{baud} Bd at {center} Hz, 99 % {bandwidth(f) / 1e3:.1f} kHz, code {code}: net {baud * 2 * eval(code):.0f} bit/s, 90 % at {p90}, 98 % at {p98}; left at 50 dB-Hz {e:.3f}; {row}", flush=True)
        return
    if sys.argv[1] == "equal":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
        for rate in (7200, 9600, 14400):
            for m in (2, "duo", 3, 4):
                baud = rate / BITS[m]
                if baud > 9600 and m != "duo":
                    continue
                for a in (0.3, 0.7):
                    dev = widest(baud, m, a)
                    eq = train(baud, m, dev, a, 300.0, 9, 2)
                    t = [threshold(lambda c: trial(baud, m, dev, a, code, 52, c, n, eq, 300.0, 9, 2), 44, 72) for code in ("1/2", "3/4")]
                    print(f"{rate} bit/s {m} levels {baud:.0f} Bd roll-off {a} +-{dev} Hz: code 1/2 90 % at {t[0][0]}, 98 % {t[0][1]}; code 3/4 {t[1][0]}, {t[1][1]}; left at 62 dB-Hz {eq[0]:.3f}", flush=True)
        return
    if sys.argv[1] == "bw":
        for baud, m in CAND:
            sym = levels(RNG.integers(0, 2, 16000), m)
            for a in (0.3, 0.5, 0.8):
                print(f"{baud} Bd {m} tones roll-off {a}: " + "  ".join(
                    f"{d}:{bandwidth(f := frequency(sym, baud, d, a)) / 1e3:.1f}/{bandwidth(f, 0.9975) / 1e3:.1f}" for d in (1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000)), flush=True)
        return
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    hp = float(sys.argv[3]) if len(sys.argv) > 3 else 300.0
    for baud, m in CAND:
        a = 0.5
        dev = widest(baud, m, a)
        eq = train(baud, m, dev, a, hp, 9, 2)
        bw = bandwidth(frequency(levels(RNG.integers(0, 2, 16000), m), baud, dev, a))
        for code in ("1/2", "3/4"):
            row, got = [], {}
            for cn0 in range(44, 76, 1):
                p, ser = trial(baud, m, dev, a, code, 52, cn0, n, eq, hp, 9, 2)
                row.append(f"{cn0}:{p:.2f}/{ser:.3f}")
                for q in (0.9, 0.98):
                    if p >= q:
                        got.setdefault(q, cn0)
                if p >= 1 and len(got) == 2:
                    break
            k = 1 if m == 2 else 2
            net = baud * k * eval(code)
            print(f"{baud} Bd {m} tones +-{dev:.0f} Hz {bw / 1e3:.1f} kHz code {code}: net {net:.0f} bit/s, 90 % at {got.get(0.9)}, 98 % at {got.get(0.98)} dB-Hz; "
                  f"error without noise limit {eq[0]:.3f}; " + " ".join(row[-6:]), flush=True)


if __name__ == "__main__":
    main()
