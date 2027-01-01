"""Long-range messages of a K1 as the RTL-SDR and the PC decoder hear them (spec 8).

  python tools/lr_air.py [--from 7] [--count 3] [--drives n,0C88:1] [--gain 0.9]

Sends CQ texts, one of the longest length and one to a station that does not answer (long range, legacy,
long range) and prints what was decoded. Needs ENABLE_C5R_LR, _PROBE and _SHIFT. 145.570 MHz, power 1.
"""
import argparse
import time

import numpy as np

import shift_lib as S
from chat5r import longrange as LR


def listen(sdr, sec):
    time.sleep(sec)
    u = sdr.take()
    x = ((u.astype(np.float32) - 127.5) / 127.5).view(np.complex64)
    return list(LR.decode_iq([x[i:i + 240000] for i in range(0, len(x), 240000)], S.SDR_OFS)), u


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", default="7")
    ap.add_argument("--count", type=int, default=3)
    ap.add_argument("--drives", default="n")
    ap.add_argument("--gain", type=float, default=0.9)
    ap.add_argument("--short", action="store_true", help="only the CQ texts")
    a = ap.parse_args()
    tx = S.Radio(a.src)
    sdr = S.Sdr(a.gain)
    n = int(time.time()) % 1000
    try:
        tx.cmd("!SPEED LR", ("!SPEED",))
        for dr in a.drives.split(","):
            v, pa = dr.split(":") if dr != "n" else (None, 1)
            tx.power(None if v is None else int(v, 16), int(pa))
            ok = 0
            for i in range(a.count):
                n += 1
                text = f"The quick brown fox jumps over lazy {n % 10000:04d}"
                S.quiet()
                sdr.mark()
                print(tx.cmd("!CQ " + text, ("!QUEUED", "!ERR")), end="  ")
                fr, u = listen(sdr, 9.0)
                for f in fr:
                    print(f"{LR.text_of(f)!r}  SNR {f.snr_db:.0f} dB, carrier {f.offset_hz:+.0f} Hz", end="  ")
                ok += any(LR.text_of(f) == text for f in fr)
                print(flush=True)
                time.sleep(6)
            print(f"drive {dr}: {ok}/{a.count}", flush=True)
        tx.power()
        if not a.short:
            for cmd, sec in (("!CQ " + "Zq9@" * 25, 17), ("!SEND NOBODY-3 is anybody there", 26)):
                sdr.mark()
                tx.drain("!")
                print(tx.cmd(cmd, ("!QUEUED", "!ERR")))
                fr, u = listen(sdr, sec)
                np.save(S.OUT / "lr_air.npy", u)
                for f in fr:
                    print(f"   {f.end / LR.FS:6.2f} s  {LR.text_of(f)!r}  SNR {f.snr_db:.0f} dB")
                print("   ", [r for r in tx.drain("!") if r.startswith(("!SENT", "!FAIL", "!TXREF"))], flush=True)
                time.sleep(15)
    finally:
        sdr.close()
        tx.power()
        tx.cmd("!SPEED FAST", ("!SPEED",))
        S.ident(tx)
        tx.close()


if __name__ == "__main__":
    main()
