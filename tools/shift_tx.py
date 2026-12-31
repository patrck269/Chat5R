"""Carrier-shift transmit tests, SDR side (needs the ENABLE_C5R_SHIFT build on the K1).

  python tools/shift_tx.py listen            is the frequency free? (receive only)
  python tools/shift_tx.py rec NAME RADIO MODE US BASE_OFS STEP REP SEQHEX [--gain G] [--ovr "rr=vvvv"]
                                             record one !CSTX to build/shift/NAME.npy
"""
import argparse
import sys
import time

import numpy as np

import shift_lib as S


def spectrum(x, fs, n=4096):
    w = np.hanning(n)
    k = len(x) // n
    p = np.mean(np.abs(np.fft.fftshift(np.fft.fft(x[: k * n].reshape(k, n) * w, axis=1), axes=1)) ** 2, axis=0)
    return np.fft.fftshift(np.fft.fftfreq(n, 1 / fs)), 10 * np.log10(p / (w.sum() ** 2) + 1e-20)


def listen(gain=40.2, sec=8.0):
    sdr = S.Sdr(gain)
    time.sleep(sec)
    u = sdr.take()
    sdr.close()
    c = S.channel(S.iq(u))
    p = np.abs(c.reshape(-1, 240)[: len(c) // 240]) ** 2 if False else np.abs(c[: len(c) // 240 * 240].reshape(-1, 240)) ** 2
    lv = 10 * np.log10(p.mean(axis=1))
    print(f"145.570 +-9.6 kHz at gain {gain}: median {np.median(lv):.1f} dBFS, max {lv.max():.1f}, clip {S.clip(u):.5f}")
    return lv


def record(radio, sdr, tx, tail=0.3):
    sdr.mark()
    time.sleep(0.25)
    tx()
    time.sleep(tail)
    return sdr.take()


def main():
    if sys.argv[1] == "listen":
        listen()
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    ap.add_argument("name")
    ap.add_argument("radio")
    ap.add_argument("mode", type=int)
    ap.add_argument("us", type=int)
    ap.add_argument("ofs", type=int)
    ap.add_argument("step", type=int)
    ap.add_argument("rep", type=int)
    ap.add_argument("seq")
    ap.add_argument("--gain", type=float, default=0.9)
    ap.add_argument("--ovr", default="")
    a = ap.parse_args()
    S.OUT.mkdir(parents=True, exist_ok=True)
    r = S.Radio(a.radio)
    sdr = S.Sdr(a.gain)
    try:
        r.seq([int(c, 16) for c in a.seq])
        base = S.FREQ // 10 + a.ofs if a.mode < 256 else a.ofs
        u = record(r, sdr, lambda: r.tx(a.mode, a.us, base, a.step, a.rep, a.ovr))
    finally:
        sdr.close()
        r.close()
    np.save(S.OUT / f"{a.name}.npy", u)
    print(f"{a.name}: {len(u) / 2 / S.FS:.1f} s, clip {S.clip(u):.5f}")


if __name__ == "__main__":
    main()
