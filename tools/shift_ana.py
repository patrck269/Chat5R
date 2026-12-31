"""Analysis of carrier-shift recordings made by shift_tx.py (build/shift/*.npy).

  python tools/shift_ana.py steps NAME US SEQHEX STEP10HZ   per-symbol frequency, settling, glitches
  python tools/shift_ana.py drift NAME                      frequency and level over a long key-down
  python tools/shift_ana.py width NAME                      occupied bandwidth and distant sidebands
"""
import sys

import numpy as np

import shift_lib as S
from shift_tx import spectrum


def load(name, decim=10):
    u = np.load(S.OUT / f"{name}.npy")
    return S.channel(S.iq(u), decim=decim), S.FS / decim, S.clip(u)


def keyed(c, fs, thr=10.0):
    """first/last index where the 1 ms power is within thr dB of its 90th percentile"""
    n = int(fs / 1000)
    p = 10 * np.log10(np.mean(np.abs(c[: len(c) // n * n].reshape(-1, n)) ** 2, axis=1) + 1e-20)
    on = np.nonzero(p > np.percentile(p, 90) - thr)[0]
    return on[0] * n, (on[-1] + 1) * n, p


def fine_freq(seg, fs):
    ph = np.unwrap(np.angle(seg))
    return np.polyfit(np.arange(len(seg)) / fs, ph, 1)[0] / 2 / np.pi


def steps(name, us, seq, step):
    c, fs, cl = load(name)
    a, b, p = keyed(c, fs)
    f = np.angle(c[1:] * np.conj(c[:-1])) * fs / 2 / np.pi
    m = max(3, int(fs * 0.0005))
    fsm = np.convolve(f, np.ones(m) / m, "same")
    n = us * 1e-6 * fs * 1.0008
    seq = [int(s, 16) for s in seq]
    # align the symbol grid: the best fit of the known pattern
    best = None
    pat = np.array(seq, float) * step * 10
    for t0 in np.arange(a - n, a + 0.12 * fs + n, max(1, n / 40)):
        idx = (t0 + n * (np.arange(len(seq)) + 0.75)).astype(int)
        if idx[0] < a or idx[-1] >= min(b, len(fsm)):
            continue
        v = fsm[idx]
        r = np.std(v - pat)
        if best is None or r < best[0]:
            best = (r, t0)
    if best is None:
        print("no fit", a / fs, b / fs)
        return
    t0 = best[1]
    print(f"{name}: clip {cl:.5f}, keyed {(b - a) / fs:.3f} s, level {np.percentile(p, 90):.1f} dBFS, fit rms {best[0]:.1f} Hz")
    fr = []
    for k in range(len(seq)):
        s = c[int(t0 + n * (k + 0.3)): int(t0 + n * (k + 0.95))]
        fr.append(fine_freq(s, fs))
    fr = np.array(fr)
    base = np.mean(fr - pat)
    print("  tone  :", " ".join(f"{s:6d}" for s in seq[:24]))
    print("  Hz    :", " ".join(f"{v - base:6.1f}" for v in fr[:24]))
    A = np.vstack([pat, np.ones(len(pat))]).T
    sl, ic = np.linalg.lstsq(A, fr, rcond=None)[0]
    print(f"  slope {sl:.4f} of nominal, residual rms {np.std(fr - A @ [sl, ic]):.2f} Hz, carrier at {ic:.1f} Hz from 145.570 (SDR scale)")
    # settling, amplitude and phase around the transitions
    st, dip, over, ph = [], [], [], []
    for k in range(1, len(seq)):
        d = (seq[k] - seq[k - 1]) * step * 10
        if not d:
            continue
        i = int(t0 + n * k)
        w = int(min(n * 0.45, fs * 0.012))
        seg = fsm[i - w: i + w] - fr[k]
        tol = max(0.1 * abs(d), 3.0)
        bad = np.nonzero(np.abs(seg) > tol)[0]
        good0 = np.nonzero(np.abs(fsm[i - w:i + w] - fr[k - 1]) > tol)[0]
        if len(bad) and len(good0):
            st.append((bad[-1] - good0[0]) / fs * 1e3)
        lv = np.abs(c[i - w: i + w])
        dip.append(20 * np.log10(lv.min() / np.median(lv)))
        over.append(np.max(np.sign(d) * seg) / abs(d))
        # phase continuity: extrapolate both neighbours to the boundary
        s0 = np.arange(int(t0 + n * (k - 0.6)), i - int(0.001 * fs))
        s1 = np.arange(i + int(0.003 * fs), int(t0 + n * (k + 0.6)))
        if len(s0) > 10 and len(s1) > 10:
            q0 = np.polyfit(s0 - i, np.unwrap(np.angle(c[s0])), 1)
            q1 = np.polyfit(s1 - i, np.unwrap(np.angle(c[s1])), 1)
            # the crossing time is unknown within the settling: report the jump at i
            ph.append(np.angle(np.exp(1j * (q1[1] - q0[1]))))
    if st:
        print(f"  10-90 settling ms: median {np.median(st):.2f} max {np.max(st):.2f}; amplitude minimum dB: median "
              f"{np.median(dip):.2f} worst {np.min(dip):.2f}; overshoot median {np.median(over):.2f} max {np.max(over):.2f}; "
              f"phase jump deg rms {np.degrees(np.std(ph)):.0f}")


def drift(name):
    c, fs, cl = load(name)
    a, b, p = keyed(c, fs)
    n = int(fs * 0.5)
    fr = [fine_freq(c[i:i + n], fs) for i in range(a + int(0.1 * fs), b - n, n)]
    lv = [10 * np.log10(np.mean(np.abs(c[i:i + n]) ** 2)) for i in range(a + int(0.1 * fs), b - n, n)]
    s = c[a:a + int(0.15 * fs)]
    m = int(0.01 * fs)
    print(f"{name}: clip {cl:.5f}, {(b - a) / fs:.1f} s, first {fr[0]:.1f} Hz, last {fr[-1]:.1f} Hz, "
          f"min {min(fr):.1f} max {max(fr):.1f}, largest change in 0.5 s {np.max(np.abs(np.diff(fr))):.2f} Hz, level {lv[0]:.2f} .. {lv[-1]:.2f} dBFS")
    print("  every 2.5 s:", " ".join(f"{v - fr[0]:+.1f}" for v in fr[::5]))
    print("  first 150 ms, 10 ms each:", " ".join(f"{fine_freq(s[i:i + m], fs) - fr[0]:+.0f}" for i in range(0, len(s) - m, m)))
    # carrier line width: phase noise after removing a slow polynomial
    seg = c[a + int(0.5 * fs): b - int(0.1 * fs)]
    seg = seg[: int(5 * fs)]
    ph = np.unwrap(np.angle(seg))
    t = np.linspace(-1, 1, len(ph))
    res = ph - np.polyval(np.polyfit(t, ph, 5), t)
    print(f"  phase noise over 5 s after a 5th-order fit: {np.std(res):.2f} rad rms")


def width(name):
    u = np.load(S.OUT / f"{name}.npy")
    x = S.channel(S.iq(u), decim=1)
    n = S.FS // 1000
    p = np.mean(np.abs(x[: len(x) // n * n].reshape(-1, n)) ** 2, axis=1)
    on = np.nonzero(p > np.percentile(p, 90) / 4)[0]
    x = x[(on[0] + 60) * n: (on[-1] - 40) * n]
    f, d = spectrum(x, S.FS, 16384)
    lin = 10 ** (d / 10)
    tot = lin[np.abs(f) < 20000].sum()
    c = np.cumsum(lin[np.abs(f) < 20000]) / tot
    fi = f[np.abs(f) < 20000]
    print(f"{name}: clip {S.clip(u):.5f}, 99 % power within {fi[np.searchsorted(c, .995)] - fi[np.searchsorted(c, .005)]:.0f} Hz, "
          f"99.9 % {fi[np.searchsorted(c, .9995)] - fi[np.searchsorted(c, .0005)]:.0f} Hz")
    f0 = fi[np.argmax(lin[np.abs(f) < 20000])]
    for lo, hi in ((250, 500), (500, 1000), (1000, 2500), (2500, 5000), (5000, 10000), (10000, 20000)):
        q = (np.abs(f - f0) >= lo) & (np.abs(f - f0) < hi)
        print(f"  {lo:5d}-{hi:5d} Hz off: {10 * np.log10(lin[q].sum() / tot):6.1f} dBc", end="")
    print()


if __name__ == "__main__":
    if sys.argv[1] == "steps":
        steps(sys.argv[2], int(sys.argv[3]), sys.argv[4], int(sys.argv[5]))
    else:
        for nm in sys.argv[2:]:
            globals()[sys.argv[1]](nm)
