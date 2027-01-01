"""Broadcasts between two K1s: does a fast CQ get as far as a legacy one? Nothing repeats them.

  python tools/cq_test.py COUNT DRIVE[,DRIVE..] [--gain 005F] [--from 7]

DRIVE: REG_36 of the sender and its PA supply, such as 0C88:1; n = normal power. --gain: receive amplifier
off and this fixed REG_13 value. Per drive: COUNT messages in each speed, taking turns, then the signal
strength in units of 0.5 dB when the receiver started to listen for a fast frame (idle > signal).
Needs ENABLE_C5R_PROBE and ENABLE_C5R_SHIFT on both. 145.570 MHz, power 1.
"""
import argparse
import collections
import statistics
import time

import shift_k1rx as K
import shift_lib as S


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("count", type=int)
    ap.add_argument("drives")
    ap.add_argument("--gain")
    ap.add_argument("--from", dest="src", default="7", choices="67")
    ap.add_argument("--regs", default="", help="rr=vvvv ... written to the receiver first")
    a = ap.parse_args()
    tx, rx = S.Radio(a.src), S.Radio("6" if a.src == "7" else "7")
    n, t_id = int(time.time()) % 1000, time.monotonic()
    try:
        if a.gain:
            K.GAIN = int(a.gain, 16)
            rx.cs("!CSLNA 0")
        for w in a.regs.split():
            K.reg(rx, int(w[:2], 16), int(w[3:], 16))
        for dr in a.drives.split(","):
            ok, rise, false = collections.Counter(), [], 0
            v, pa = dr.split(":") if dr != "n" else (None, 1)
            for i in range(a.count):
                for m in ("FAST", "LEGACY") if i & 1 else ("LEGACY", "FAST"):
                    tx.power(None if v is None else int(v, 16), int(pa))
                    tx.cmd(f"!SPEED {m}", ("!SPEED",))
                    K.set_gain(rx)
                    n += 1
                    text = f"The quick brown fox jumps over lazy {n % 10000:04d}"
                    false += len(rx.drain("!FLISTEN"))
                    rx.drain("!")
                    while tx.cmd("!CQ " + text, ("!QUEUED", "!ERR")).startswith("!ERR"):
                        time.sleep(0.5)
                    end, got = time.monotonic() + (1.2 if m == "FAST" else 2.4), False
                    while time.monotonic() < end and not got:
                        for r in rx.drain("!"):
                            got |= r.startswith("!MSG") and text in r
                            if r.startswith("!FLISTEN"):
                                rise.append(tuple(map(int, r.split()[1:3])))
                        time.sleep(0.01)
                    ok[m] += got
                    time.sleep(0.3)
                if time.monotonic() - t_id > 420:
                    tx.power()
                    S.ident(tx)
                    t_id = time.monotonic()
            med = [statistics.median(x) for x in zip(*rise)] if rise else "-"
            print(f"drive {dr}: FAST {ok['FAST']}/{a.count}  LEGACY {ok['LEGACY']}/{a.count}   "
                  f"listened {len(rise)} x in {2 * a.count} frames, idle > signal {med}, between frames {false} x", flush=True)
    finally:
        tx.power()
        if a.gain:
            rx.cs("!CSLNA 3")
            K.reg(rx, 0x7E, 0x303E)
            K.reg(rx, 0x13, 0x03DF)
        for r in (tx, rx):
            r.cmd("!SPEED FAST", ("!SPEED",))
        S.ident(tx)
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
