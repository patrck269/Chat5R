"""Long range between two K1s (spec 8): what the software receiver costs the other speeds, and how
far it reaches.

  python tools/lr_test.py COUNT DRIVE[,DRIVE..] [--knobs 0,F] [--modes LEGACY,FAST,LR] [--gain 005F]

DRIVE: REG_36 of the sender and its PA supply, such as 0C88:1; n = normal power. KNOBS: "!REG 85" of the
receiver, taking turns: 1 = audio output carries carrier minus tuned frequency, 2 = AFC off, 4 = audio
filters off, 8 = the decoder runs; LR messages need F. CQ texts of 40 characters. Needs ENABLE_C5R_LR,
ENABLE_C5R_PROBE and ENABLE_C5R_SHIFT on both. 145.570 MHz, power 1.
"""
import argparse
import collections
import time

import shift_k1rx as K
import shift_lib as S

WAIT = {"FAST": 1.2, "LEGACY": 2.4, "LR": 9.5}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("count", type=int)
    ap.add_argument("drives")
    ap.add_argument("--knobs", default="0,F")
    ap.add_argument("--modes", default="LEGACY,FAST")
    ap.add_argument("--gain")
    ap.add_argument("--from", dest="src", default="7", choices="67")
    ap.add_argument("-v", action="store_true", help="show the receiver's own lines")
    a = ap.parse_args()
    tx, rx = S.Radio(a.src), S.Radio("6" if a.src == "7" else "7")
    n, t_id = int(time.time()) % 1000, time.monotonic()
    try:
        if a.gain:
            K.GAIN = int(a.gain, 16)
            rx.cs("!CSLNA 0")
        for dr in a.drives.split(","):
            ok, tot, lrs = collections.Counter(), collections.Counter(), []
            v, pa = dr.split(":") if dr != "n" else (None, 1)
            for i in range(a.count):
                for k in a.knobs.split(","):
                    rx.cmd(f"!REG 85 {int(k, 16):04X}", ("!REG",))
                    if not int(k, 16) & 2:                  # what the firmware sets itself
                        rx.cmd(f"!RADIO {S.FREQ} W 1 3", ("!RADIO",))
                    time.sleep(0.6)
                    for m in a.modes.split(","):
                        if m == "LR" and not int(k, 16) & 8:
                            continue
                        tx.power(None if v is None else int(v, 16), int(pa))
                        tx.cmd(f"!SPEED {m}", ("!SPEED",))
                        K.set_gain(rx)
                        n += 1
                        text = f"The quick brown fox jumps over lazy {n % 10000:04d}"
                        for r in rx.drain("!"):
                            if r.startswith("!LRS"):
                                lrs.append(r)
                            if a.v and r.startswith(("!LR", "!FLISTEN")):
                                print("     ", r)
                        while tx.cmd("!CQ " + text, ("!QUEUED", "!ERR")).startswith("!ERR"):
                            time.sleep(0.5)
                        end, got = time.monotonic() + WAIT[m], False
                        while time.monotonic() < end and not got:
                            for r in rx.drain("!"):
                                got |= r.startswith("!MSG") and text in r
                                if a.v and r.startswith("!LR"):
                                    print("     ", r)
                            time.sleep(0.01)
                        ok[k, m] += got
                        tot[k, m] += 1
                        if a.v:
                            print(f"  knob {k} {m}: {got}", flush=True)
                        time.sleep(4.0 if m == "LR" else 0.3)
                if time.monotonic() - t_id > 420:
                    tx.power()
                    S.ident(tx)
                    t_id = time.monotonic()
            print(f"drive {dr}: " + "  ".join(f"[{k}] {m} {ok[k, m]}/{tot[k, m]}" for k, m in tot) +
                  (f"   last status {lrs[-1]}" if lrs else ""), flush=True)
    finally:
        tx.power()
        rx.cmd("!REG 85 0000", ("!REG",))
        if a.gain:
            rx.cs("!CSLNA 3")
            K.reg(rx, 0x7E, 0x303E)
            K.reg(rx, 0x13, 0x03DF)
        for r in (tx, rx):
            r.cmd("!SPEED FAST", ("!SPEED",))
            r.cmd(f"!RADIO {S.FREQ} W 1 3", ("!RADIO",))
        S.ident(tx)
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
