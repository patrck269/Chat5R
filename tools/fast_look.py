"""Fast frames (spec 7) as the RTL-SDR hears them: who sent them, carrier offset, the two tones, bit clock.
Listens only. Run it outside satellite passes.

  python tools/fast_look.py SECONDS [GAIN]        record 145.570 MHz and print every fast frame
  python tools/fast_look.py FILE.npy              the same from a recording
"""
import sys
import time

import numpy as np

import shift_lib as S
from chat5r import frame as F

FS = S.FS
SPB = FS / 4800
SYNC = np.unpackbits(np.frombuffer(b"\x55\x55\x55\x55" + F.SYNC, np.uint8)) * 2.0 - 1


def frames(u):
    """u: uint8 I/Q -> dicts, one per fast frame"""
    x = ((u.astype(np.float32) - 127.5) / 127.5).view(np.complex64)
    clip = np.abs(u.astype(int) - 127) > 126
    x = x * np.exp(-2j * np.pi * S.SDR_OFS / FS * np.arange(len(x)))
    h = np.hamming(41)
    x = np.convolve(x, h / h.sum(), "same")[::1]               # about +-6 kHz
    p = np.convolve(np.abs(x) ** 2, np.ones(240) / 240, "same")
    on = p > 30 * np.median(p)
    edge = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(np.int8), [0]])))
    for a, b in edge.reshape(-1, 2):
        if b - a < 0.08 * FS:
            continue
        f = np.angle(x[a + 1:b] * np.conj(x[a:b - 1])) * FS / 2 / np.pi
        g = np.convolve(f, np.ones(25) / 25, "same")            # half a bit
        ref = np.repeat(SYNC, int(SPB))
        lead = np.median(f[int(.015 * FS):int(.035 * FS)])
        seg = g[:int(.4 * FS)] - lead
        c = np.correlate(np.clip(seg, -4000, 4000), ref, "valid") / len(ref)
        if not len(c) or c.max() < 1000:
            continue
        i0 = int(np.argmax(c)) + len(ref)                       # first bit after the sync
        nb = int((len(g) - i0) / SPB) - 1
        best = None
        for ppm in range(-3000, 3001, 250):                     # the bit clock that opens the eye most
            t = (i0 + (np.arange(nb) + .5) * SPB * (1 + ppm * 1e-6)).astype(int)
            v = g[t[t < len(g)]]
            e = np.mean(np.abs(v - np.median(v)))
            if best is None or e > best[0]:
                best = (e, ppm, v)
        v = best[2]
        mid = (np.percentile(v, 80) + np.percentile(v, 20)) / 2
        data = np.packbits(v > mid).tobytes()
        try:
            r = F.parse(data)
        except IndexError:                                      # cut short
            r = None
        hd = r[0] if r else None
        pre = g[i0 - len(ref) - int(60 * SPB):i0 - len(ref)]     # the alternating preamble
        one, zero = np.median(v[v > mid]), np.median(v[v <= mid])
        yield dict(t=a / FS, src=F.fmt_addr(hd.src, hd.src_ssid) if hd else "?", ms=(b - a) / FS * 1000, lead=lead,
                   mid=(one + zero) / 2, spacing=one - zero, spread=(np.std(v[v > mid]) + np.std(v[v <= mid])) / 2,
                   ppm=best[1], pre=float(np.mean(np.clip(pre, -5000, 5000))) if len(pre) else 0,
                   db=10 * np.log10(np.mean(np.abs(x[a:b]) ** 2) / np.median(np.abs(x) ** 2)), clip=float(clip[2 * a:2 * b].mean()),
                   lead_ms=(i0 - 20 * 8 * SPB) / FS * 1000)


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    if sys.argv[1].endswith(".npy"):
        u = np.load(sys.argv[1])
    else:
        sdr = S.Sdr(float(sys.argv[2]) if len(sys.argv) > 2 else 0.9)
        try:
            sdr.mark()
            time.sleep(float(sys.argv[1]))
            u = sdr.take()
        finally:
            sdr.close()
        S.OUT.mkdir(parents=True, exist_ok=True)
        np.save(S.OUT / "fast_look.npy", u)
    by = {}
    for r in frames(u):
        print(f"{r['t']:7.2f} s {r['src']:12s} {r['ms']:4.0f} ms  carrier {r['lead']:+6.0f} Hz  middle of the tones {r['mid']:+6.0f}  "
              f"spacing {r['spacing']:5.0f}  spread {r['spread']:4.0f}  clock {r['ppm']:+5d} ppm  lead-in {r['lead_ms']:3.0f} ms  "
              f"{r['db']:4.0f} dB  clipped {r['clip']:.3f}")
        by.setdefault(r["src"], []).append(r)
    for k, v in by.items():
        print(f"{k}: {len(v)} frames, " + ", ".join(f"{n} {np.median([r[n] for r in v]):.0f}" for n in ("lead", "mid", "spacing", "spread", "ppm")))


if __name__ == "__main__":
    main()
