"""Speed sweep of the carrier-shift transmitter, SDR side.

  python tools/shift_speed.py rec RADIO [TXMODE]     record every rate at the normal lowest power
  python tools/shift_speed.py rec5 RADIO BAUD:SPACING:REG_40:REG_70 ...   the chip's own FSK modem
  python tools/shift_speed.py ana [TXMODE]           symbol errors, bandwidth, threshold with added noise
"""
import sys
import time

import numpy as np

import shift_lib as S
import shift_modem as M
from shift_tx import record, spectrum

RATES = (25, 50, 100, 200, 300, 600, 1200, 2400, 4800)
CLOCK = {"7": 3400, "6": 2100}      # ppm the K1's clock is slow (measured); only the search window


def mode(m, rate):
    sp = max(30, rate) if m * rate <= 9600 else 9600 / m
    return M.Mode(m, round(1e6 / rate), float(round(sp / 10) * 10))


def rec5(radio, specs):
    """2-FSK by the chip's own modem. specs: baud:spacing:REG_40:REG_70 (hex), from the deviation table"""
    r = S.Radio(radio)
    sdr = S.Sdr(0.9)
    try:
        for sp in specs:
            baud, spacing, r40, r70 = sp.split(":")
            baud = int(baud)
            md = M.Mode(2, round(1e6 / baud), float(spacing), 300)
            tones = M.encode(M.message(md), md)
            bits = np.concatenate([tones, np.zeros(-len(tones) % 8, int)])
            r.seq([int(v) for v in np.packbits(bits.astype(np.uint8)).repeat(2) >> np.tile([4, 0], len(bits) // 8) & 15])
            u = record(r, sdr, lambda: r.tx(5, int(5.3e6 / baud) + 400, round(baud * 10.324), 1, int(r70, 16), f"2B=0007 40={r40}"))
            np.save(S.OUT / f"speed_5_{baud}_{spacing}.npy", u)
            print(sp, f"{len(u) / 2 / S.FS:.2f} s clip {S.clip(u):.5f}", flush=True)
            time.sleep(max(1.0, 860 / baud))
        S.ident(r)
    finally:
        sdr.close()
        r.close()


def rec(radio, txmode):
    r = S.Radio(radio)
    sdr = S.Sdr(0.9)
    out = []
    try:
        last = time.monotonic()
        for m in (2, 4):
            for rate in RATES:
                md = mode(m, rate)
                if md.seconds > 29:
                    continue
                tones = M.encode(M.message(md), md)
                if len(tones) > 720:    # 2 tones: longer than the radio's sequence buffer
                    md = M.Mode(m, md.sym_us, md.spacing, 300)
                    tones = M.encode(M.message(md), md)
                base, step = r.load_fsk(tones, m, md.spacing)
                rep = max(1, int(1.0 / md.seconds))
                u = record(r, sdr, lambda: r.tx(txmode, md.sym_us, base, step, rep))
                t = [x for x in r.held if x.startswith("!CSTIME")]
                r.held.clear()
                np.save(S.OUT / f"speed_{txmode}_{m}_{rate}.npy", u)
                out.append((m, rate, md.info, rep, t[-1] if t else "?"))
                print(out[-1], f"clip {S.clip(u):.5f}", flush=True)
                time.sleep(max(1.0, md.seconds * rep))
                if time.monotonic() - last > 420:
                    S.ident(r)
                    last = time.monotonic()
        S.ident(r)
    finally:
        sdr.close()
        r.close()


def chan(x, md):
    """decimate to at least 4 samples per tone-span and symbol"""
    need = max(4800, 4 * md.m * md.spacing, 8e6 / md.sym_us)
    dec = max(1, int(S.FS // need))
    while S.FS % dec:
        dec -= 1
    return S.channel(x, decim=dec), S.FS / dec


def bandwidth(x, md):
    c = S.channel(x, decim=4, cut=0.8)
    fs = S.FS / 4
    p = np.abs(c) ** 2
    q = np.convolve(p, np.ones(120) / 120, "same")
    on = np.nonzero(q > np.percentile(q, 80) / 4)[0]
    s = c[on[0] + int(0.045 * fs): on[-1] - int(0.02 * fs)]
    f, d = spectrum(s, fs, min(8192, len(s) // 4))
    k = np.abs(f) < 20000
    f, d = f[k], 10 ** (d[k] / 10)
    d = np.maximum(d - np.percentile(d, 10) * 0, 0)
    cum = np.cumsum(d) / d.sum()
    w = lambda a: f[np.searchsorted(cum, 1 - (1 - a) / 2)] - f[np.searchsorted(cum, (1 - a) / 2)]
    f0 = f[np.searchsorted(cum, 0.5)]
    return w(0.99), w(0.999), 10 * np.log10(d[np.abs(f - f0) > 8000].sum() / d.sum())


def files(txmode):
    if txmode == 5:
        for p in sorted(S.OUT.glob("speed_5_*.npy"), key=lambda p: [int(v) for v in p.stem.split("_")[2:]]):
            baud, spacing = (int(v) for v in p.stem.split("_")[2:])
            yield p, 2, baud, M.Mode(2, round(1e6 / baud), float(spacing), 300)
        return
    for m in (2, 4):
        for rate in RATES:
            p = S.OUT / f"speed_{txmode}_{m}_{rate}.npy"
            md = mode(m, rate)
            if p.exists():
                yield p, m, rate, md if md.nsym <= 720 else M.Mode(m, md.sym_us, md.spacing, 300)


def ana(txmode, trials=12):
    rng = np.random.default_rng(9)
    for _ in (0,):
        for p, m, rate, md in files(txmode):
            msg = M.message(md)
            tones = M.encode(msg, md)
            x = S.iq(np.load(p))
            bw = bandwidth(x, md)
            y, fs = chan(x, md)
            kw = dict(ppm=(-400, 400) if txmode == 5 else (0, 6000), fspan=max(600, 2 * md.spacing), t_max=0.4 + 0.2 + (170 / rate if txmode == 5 else 1.1 * md.seconds))
            d = M.decode(y, fs, md, **kw)
            if d is None:
                print(m, rate, "no burst")
                continue
            ser = np.mean(d["e"].argmax(1) != tones)
            q = np.abs(S.channel(x, decim=10)) ** 2     # constant envelope, silence around the burst
            q = np.convolve(q, np.ones(1200) / 1200, "valid")
            C, N0 = q.max() - q.min(), q.min() / 19200
            th = {}
            if d["ok"]:
                guess = 23 + 10 * np.log10(rate / 50) - (1 if m == 2 else 0)
                for cn in np.arange(int(guess) - 2, int(guess) + 14):
                    add = C / 10 ** (cn / 10) - N0
                    if add < 0:
                        break
                    s = np.sqrt(add * fs / 2)
                    ok = 0
                    for _ in range(trials):
                        z = M.decode(y + s * (rng.standard_normal(len(y)) + 1j * rng.standard_normal(len(y))), fs, md, **kw)
                        ok += bool(z["ok"] and np.array_equal(z["bits"], msg))
                    th[int(cn)] = ok
                    if ok == trials:
                        break
            t90 = next((c for c, k in th.items() if k >= 0.9 * trials), None)
            full = M.Mode(m, md.sym_us, md.spacing).seconds
            print(f"M={m} {rate:5d} Bd spacing {md.spacing:5.0f}  sym err {ser:.4f} crc {'ok ' if d['ok'] else 'BAD'} "
                  f"rate {(d['T'] / md.sym_us * 1e6 - 1) * 1e6:5.0f} ppm  99 % {bw[0]:6.0f} Hz 99.9 % {bw[1]:6.0f} Hz  >8 kHz off {bw[2]:5.1f} dBc  "
                  f"90 % decode at {t90} dB-Hz {th}  message {full:.2f} s", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "rec5":
        rec5(sys.argv[2], sys.argv[3:])
    elif sys.argv[1] == "rec":
        rec(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 6)
    else:
        ana(int(sys.argv[2]) if len(sys.argv) > 2 else 6)
