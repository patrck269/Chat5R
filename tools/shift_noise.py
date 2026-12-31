"""Decoding thresholds from real recordings with white noise added (receive only, offline).

  python tools/shift_noise.py slow FILE.npy ...    carrier-shift bursts (4-FSK, 50 Bd)
  python tools/shift_noise.py fm FILE.npy ...      normal Chat5R frames through FmChannel + Demodulator

The files are strong recordings (build/shift). C/N0 counts the recording's own noise as well.
"""
import sys

import numpy as np

import shift_lib as S
import shift_modem as SM
from chat5r import frame as F
from chat5r import modem as M
from chat5r.sdr import FmChannel


def frame_ok(x, cut=8000):
    a, _, _ = FmChannel(cutoff_hz=cut).process(x.astype(np.complex64), S.SDR_OFS)
    for d, _ in M.decode_audio(a):
        try:
            if F.parse(d)[1] is not None:
                return True
        except (ValueError, TypeError, IndexError):
            pass
    return False


def carrier_noise(x):
    """(C, N0) of a recording with a constant-envelope signal at SDR_OFS and silence around it"""
    c = S.channel(x, decim=10)
    p = np.abs(c) ** 2
    q = np.convolve(p, np.ones(2400) / 2400, "valid")
    nz = np.percentile(q, 5)
    return np.percentile(q, 82) - nz, nz / 19200


def main():
    kind, files = sys.argv[1], sys.argv[2:]
    rng = np.random.default_rng(5)
    md = SM.Mode(4, 20000, 50.0)
    msg = SM.message(md)
    ran = range(20, 29) if kind == "slow" else range(40, 56, 1)
    trials = max(1, 20 // len(files))
    tab = {}
    for f in files:
        x = S.iq(np.load(f if f.endswith(".npy") else S.OUT / f"{f}.npy"))
        if kind == "slow":
            y, fs = S.channel(x, decim=50), S.FS / 50
            d = SM.decode(y, fs, md, ppm=(0, 6000), fspan=600)
            C, N0 = SM.snr(d["e"], SM.encode(msg, md))
            C, N0 = C / int(d["T"] * fs), N0 / fs     # energies are |sum|^2 / samples
        else:
            y, fs = x, S.FS
            C, N0 = carrier_noise(x)
        print(f"{f}: C/N0 as recorded {10 * np.log10(C / N0):.1f} dB-Hz", flush=True)
        for cn in ran:
            add = C / 10 ** (cn / 10) - N0
            if add <= 0:
                continue
            s = np.sqrt(add * fs / 2)
            for _ in range(trials):
                z = y + s * (rng.standard_normal(len(y)) + 1j * rng.standard_normal(len(y)))
                if kind == "slow":
                    d = SM.decode(z, fs, md, ppm=(0, 6000), fspan=600)
                    ok = d["ok"] and np.array_equal(d["bits"], msg)
                    r = [ok]
                else:
                    r = [frame_ok(z, cut) for cut in (8000, 5000)]
                tab.setdefault(cn, []).append(r)
    for cn, v in sorted(tab.items()):
        print(f"C/N0 {cn} dB-Hz: " + "  ".join(f"{int(sum(k))}/{len(k)}" for k in zip(*v)))


if __name__ == "__main__":
    main()
