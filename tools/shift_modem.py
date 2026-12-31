"""Slow carrier-shift modem (experiment, spec/phy-measurements.md): M-ary FSK of the carrier,
tone spacing = symbol rate, K=7 rate-1/2 convolutional code, block interleaver, CRC-16,
non-coherent soft detection. Offline: whole recordings in, messages out.

A burst is: sync, first half of the data, sync, second half, sync. The three sync blocks give the
start, the carrier offset and the sender's symbol clock (the K1's RC oscillator is up to
0.12 % off, i.e. most of a symbol over a long message).
"""
import dataclasses

import numpy as np

G = (0o171, 0o133)
K = 7
SYNC8 = np.array([0, 3, 1, 2, 3, 0, 2, 1, 1, 2, 0, 3])   # x (M-1)/3 for other M, below


def crc16(bits):
    r = 0xFFFF
    for b in bits:
        r = ((r << 1) ^ (0x1021 if ((r >> 15) ^ int(b)) & 1 else 0)) & 0xFFFF
    return np.array([(r >> i) & 1 for i in range(15, -1, -1)], np.uint8)


def _trellis():
    out = np.zeros((64, 2, 2), np.int8)
    for s in range(64):
        for b in range(2):
            reg = (b << 6) | s
            for g in range(2):
                out[s, b, g] = bin(reg & G[g]).count("1") & 1
    return out


OUT = _trellis()


def conv_encode(bits):
    s, r = 0, []
    for b in list(bits) + [0] * (K - 1):
        r += [OUT[s, b, 0], OUT[s, b, 1]]
        s = ((b << 6) | s) >> 1
    return np.array(r, np.uint8)


def viterbi(llr):
    """llr > 0 means bit 0. Returns the information bits (tail removed)."""
    n = len(llr) // 2
    pm = np.full(64, -1e9)
    pm[0] = 0
    ns = np.arange(64)
    b = ns >> 5                                   # the bit that leads into state ns
    p0 = (ns << 1) & 63                           # its two predecessors
    p1 = p0 | 1
    sg = 1.0 - 2.0 * OUT                          # +1 for bit 0
    dec = np.zeros((n, 64), np.uint8)
    for t in range(n):
        l0, l1 = llr[2 * t], llr[2 * t + 1]
        m0 = pm[p0] + sg[p0, b, 0] * l0 + sg[p0, b, 1] * l1
        m1 = pm[p1] + sg[p1, b, 0] * l0 + sg[p1, b, 1] * l1
        dec[t] = m1 > m0
        pm = np.maximum(m0, m1)
        pm -= pm.max()
    s, r = 0, np.zeros(n, np.uint8)
    for t in range(n - 1, -1, -1):
        r[t] = s >> 5
        s = ((s << 1) & 63) | dec[t, s]
    return r[: n - (K - 1)]


@dataclasses.dataclass(frozen=True)
class Mode:
    m: int = 4                 # tones
    sym_us: int = 20000        # symbol time as the K1 is told to send it
    spacing: float = 50.0      # Hz, a multiple of 10
    info: int = 400            # information bits without CRC: 40 x 7 + 120 for addresses and ID

    @property
    def k(self):
        return self.m.bit_length() - 1

    @property
    def coded(self):
        return 2 * (self.info + 16 + K - 1)

    @property
    def ndata(self):
        return -(-self.coded // self.k)

    @property
    def sync(self):
        return SYNC8 % 2 if self.m == 2 else SYNC8 * ((self.m - 1) // 3) if self.m == 4 else \
            np.array([0, 7, 3, 5, 1, 6, 2, 4, 7, 0, 5, 3])

    @property
    def nsym(self):
        return self.ndata + 3 * len(self.sync)

    @property
    def seconds(self):
        return self.nsym * self.sym_us / 1e6

    def layout(self):
        """symbol index of the three sync blocks and of the data symbols"""
        h, s = self.ndata // 2, len(self.sync)
        sy = np.concatenate([np.arange(s), s + h + np.arange(s), 2 * s + self.ndata + np.arange(s)])
        return sy, np.concatenate([s + np.arange(h), 2 * s + h + np.arange(self.ndata - h)])

    def perm(self):
        n = self.ndata * self.k
        return np.random.default_rng(1).permutation(n)


def encode(bits, md):
    c = conv_encode(np.concatenate([bits, crc16(bits)]))
    c = np.concatenate([c, np.zeros(md.ndata * md.k - len(c), np.uint8)])[md.perm()]
    v = c.reshape(-1, md.k) @ (1 << np.arange(md.k - 1, -1, -1))
    v = v ^ (v >> 1)                              # Gray
    sy, da = md.layout()
    out = np.zeros(md.nsym, int)
    out[sy] = np.tile(md.sync, 3)
    out[da] = v
    return out


def energies(x, fs, t0, T, f0, md, drift=0.0):
    """|correlation|^2 of every symbol with every tone; t0, T in seconds. Shape nsym x m."""
    n = max(8, int(T * fs))
    starts = t0 + T * np.arange(md.nsym)
    i0 = np.round(starts * fs).astype(int)
    idx = i0[:, None] + np.arange(n)
    ok = (i0 >= 0) & (i0 + n <= len(x))
    seg = np.where(ok[:, None], x[np.clip(idx, 0, len(x) - 1)], 0)
    t = np.arange(n) / fs
    if drift:
        seg = seg * np.exp(-2j * np.pi * drift * (starts - t0)[:, None] * t)
    w = np.exp(-2j * np.pi * (f0 + md.spacing * np.arange(md.m))[:, None] * t)
    return np.abs(seg @ w.T) ** 2 / n


def acquire(x, fs, md, fspan=1500.0, ppm=(-400, 2000), t_max=None):
    """Search start, offset and clock rate with the sync blocks -> best (score, t0, T, f0)."""
    T = md.sym_us / 1e6
    hop = max(1, int(round(T * fs / 8)))
    n = int(round(T * fs))
    nfft = 2 * int(round(fs / md.spacing))        # bins of spacing / 2
    nw = (len(x) - n) // hop + 1
    if nw < 8 * md.nsym * 0.98:
        return None
    P = np.empty((nw, nfft), np.float32)
    for a in range(0, nw, 2048):
        b = min(nw, a + 2048)
        s = x[(np.arange(a, b) * hop)[:, None] + np.arange(n)]
        P[a:b] = np.abs(np.fft.fft(s, nfft, axis=1)) ** 2
    df = fs / nfft
    nb = int(fspan / df)
    bins = np.arange(-nb, nb + 2 * md.m)
    P = P[:, bins % nfft]
    P /= P.mean(axis=1, keepdims=True) + 1e-20     # clicks and strong signals must not win by power
    sy, _ = md.layout()
    want = np.tile(md.sync, 3)
    best = []
    for rate in np.arange(ppm[0], ppm[1] + 1, 200):
        off = np.round(sy * 8 * (1 + rate * 1e-6) * T * fs / 8 / hop).astype(int)
        nt = nw - off[-1]
        if t_max is not None:
            nt = min(nt, int(t_max * fs / hop))
        if nt <= 0:
            continue
        nf = 2 * nb
        sc = np.zeros((nt, nf), np.float32)
        for o, k in zip(off, want):
            on = P[o:o + nt, 2 * k:2 * k + nf]
            sc += on
            for j in range(md.m):
                if j != k:
                    sc -= P[o:o + nt, 2 * j:2 * j + nf] / (md.m - 1)
        i, j = np.unravel_index(np.argmax(sc), sc.shape)
        best.append((float(sc[i, j]), i * hop / fs, T * (1 + rate * 1e-6), float(bins[j] * df)))
    return max(best) if best else None


def refine(x, fs, md, t0, T, f0):
    sy, _ = md.layout()
    want = np.tile(md.sync, 3)

    def score(t, TT, f, d=0.0):
        e = energies(x, fs, t, TT, f, md, d)[sy]
        return e[np.arange(len(sy)), want].sum() - (e.sum() - e[np.arange(len(sy)), want].sum()) / (md.m - 1)
    p = [t0, T, f0]
    s = score(*p)
    for dt, dT, dfr in ((T / 8, 100e-6 * T, md.spacing / 4), (T / 16, 50e-6 * T, md.spacing / 8),
                        (T / 32, 25e-6 * T, md.spacing / 16)):
        for _ in range(4):
            moved = False
            mid = md.nsym / 2
            for q in ([p[0] + dt, p[1], p[2]], [p[0] - dt, p[1], p[2]],
                      # change the rate around the middle of the burst
                      [p[0] - mid * dT, p[1] + dT, p[2]], [p[0] + mid * dT, p[1] - dT, p[2]],
                      [p[0], p[1], p[2] + dfr], [p[0], p[1], p[2] - dfr]):
                v = score(*q)
                if v > s:
                    s, p, moved = v, q, True
            if not moved:
                break
    return p


def llrs(e, md):
    """max-log bit LLRs from tone energies, noise and signal estimated from the burst itself"""
    top = np.sort(e, axis=1)
    n0 = max(float(np.mean(top[:, : md.m - 1])) * 1.0, 1e-20)
    if md.m == 2:
        n0 = max(float(np.mean(top[:, 0])), 1e-20)
    es = max(float(np.mean(top[:, -1])) - n0, 0.1 * n0)
    a = 2 * np.sqrt(e * es) / n0
    met = np.where(a > 20, a - 0.5 * np.log(2 * np.pi * np.maximum(a, 1)), np.log(np.i0(np.minimum(a, 20))))
    g = np.arange(md.m)
    val = g.copy()                                # Gray decode: tone -> bits
    for s in range(1, md.k):
        val ^= g >> s
    out = np.zeros((len(e), md.k))
    for b in range(md.k):
        bit = (val >> (md.k - 1 - b)) & 1
        out[:, b] = np.max(met[:, bit == 0], axis=1) - np.max(met[:, bit == 1], axis=1)
    return out


def decode(x, fs, md, **kw):
    """-> dict(ok, bits, t0, T, f0, e) or None if no burst fits in x"""
    a = acquire(x, fs, md, **kw)
    if a is None:
        return None
    t0, T, f0 = refine(x, fs, md, *a[1:])
    e = energies(x, fs, t0, T, f0, md)
    _, da = md.layout()
    l = np.zeros(md.ndata * md.k)
    l[md.perm()] = llrs(e[da], md).reshape(-1)
    bits = viterbi(l[: md.coded])
    ok = bool(np.array_equal(crc16(bits[:-16]), bits[-16:]))
    return dict(ok=ok, bits=bits[:-16], t0=t0, T=T, f0=f0, e=e, score=a[0])


def snr(e, tones):
    """Energies of known symbols -> (Es, N0) in the units of e. Medians: a transmission starts
    with some ms at the normal level before a reduced drive (!CSPA) applies."""
    i = np.arange(len(tones))
    off = np.ones(e.shape, bool)
    off[i, tones] = False
    n0 = float(np.median(e[off]) / np.log(2))     # exponentially distributed
    return max(float(np.median(e[i, tones])) - n0, 1e-30), n0


def message(md, seed=0):
    return np.random.default_rng(1000 + seed).integers(0, 2, md.info).astype(np.uint8)


def synth(tones, md, fs, f0=0.0, T=None, pad=0.5):
    T = T or md.sym_us / 1e6
    n = int(T * len(tones) * fs)
    f = f0 + md.spacing * np.asarray(tones)[np.minimum((np.arange(n) / fs / T).astype(int), len(tones) - 1)]
    x = np.exp(2j * np.pi * np.cumsum(f) / fs)
    z = np.zeros(int(pad * fs), complex)
    return np.concatenate([z, x, z])


if __name__ == "__main__":     # simulated threshold in white noise
    fs = 4800
    for md in (Mode(2, 20000, 50.0), Mode(4, 20000, 50.0), Mode(8, 20000, 50.0), Mode(4, 40000, 30.0)):
        tones = encode(message(md), md)
        x = synth(tones, md, fs, 137.0, md.sym_us / 1e6 * 1.0009)
        row = []
        rng = np.random.default_rng(3)
        for cn0 in range(18, 30):
            s = np.sqrt(fs / 10 ** (cn0 / 10) / 2)
            good = 0
            for _ in range(10):
                y = x + s * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))
                r = decode(y, fs, md)
                good += r["ok"] and np.array_equal(r["bits"], message(md))
            row.append(f"{cn0}:{good}")
        print(f"M={md.m} {1e6 / md.sym_us:.0f} Bd {md.seconds:.1f} s  C/N0 dB-Hz : decoded of 10  " + " ".join(row), flush=True)
