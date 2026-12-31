"""Does listening for fast frames cost normal ones? Radio 7 sends normal CQ frames, radio 6 receives.

  python tools/listen_cost.py COUNT DRIVE[,DRIVE..] [KNOBS | release]

DRIVE: REG_36 of the sender and its PA supply, such as 0888:1; n = normal power. KNOBS: values of the
receiver's "!REG 82" (RSSI step that starts the listening; 7F00 = never) that take turns, default
0014,7F00. "release": the receiver runs a release build, nothing is switched.
--txd MS: the sender's lead-in. --late MS: the receiver is retuned this long after the send command,
so that it meets the carrier somewhere in the lead-in. Needs ENABLE_C5R_SHIFT on radio 7.
"""
import argparse
import collections
import random
import time

import shift_k1rx as K
import shift_lib as S


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("count", type=int)
    ap.add_argument("drives")
    ap.add_argument("knobs", nargs="?", default="0014,7F00")
    ap.add_argument("--txd", type=int, default=300)
    ap.add_argument("--late", type=int)
    ap.add_argument("--gain", help="weaken the receiver (needs ENABLE_C5R_SHIFT there too): amplifier off, fixed "
                    "REG_13 value such as 005F")
    a = ap.parse_args()
    tx, rx = S.Radio("7"), S.Radio("6")
    knobs = a.knobs.split(",")
    t_id = time.monotonic()
    n = int(time.time()) % 1000
    try:
        tx.cmd("!SPEED NORMAL", ("!SPEED",))
        tx.cmd(f"!TXD {a.txd}", ("!OK",))
        if a.gain:
            K.GAIN = int(a.gain, 16)
            rx.cs("!CSLNA 0")
            K.set_gain(rx)
        for dr in a.drives.split(","):
            ok, listened, tot = collections.Counter(), collections.Counter(), collections.Counter()
            if dr == "n":
                tx.power()
            else:
                v, pa = dr.split(":")
                tx.power(int(v, 16), int(pa))
            for i in range(a.count):
                for k in random.sample(knobs, len(knobs)):
                    if a.gain:
                        K.set_gain(rx)
                    if k != "release":
                        rx.cmd(f"!REG 82 {k}", ("!REG",))
                    n += 1
                    text = f"The quick brown fox jumps over lazy {n % 10000:04d}"
                    rx.drain("!")
                    while tx.cmd("!CQ " + text, ("!QUEUED", "!ERR")).startswith("!ERR"):
                        time.sleep(0.5)
                    end = time.monotonic() + 3.0
                    if a.late is not None:
                        # the message starts after 100 ms + 0..350 ms of listening: a random phase
                        time.sleep(a.late / 1000 + random.random() * 0.3)
                        rx.cmd(f"!RADIO {S.FREQ} W 1 3", ("!RADIO",))
                    got = False
                    while time.monotonic() < end and not got:
                        for r in rx.drain("!"):
                            got |= r.startswith("!MSG") and text in r
                            listened[k] += r.startswith("!FLISTEN")
                        time.sleep(0.01)
                    ok[k] += got
                    tot[k] += 1
                    time.sleep(0.25)
                if time.monotonic() - t_id > 420:
                    tx.power()
                    S.ident(tx)
                    t_id = time.monotonic()
                    if dr != "n":
                        tx.power(int(v, 16), int(pa))
            print(f"drive {dr}: " + "  ".join(f"[{k}] {ok[k]}/{tot[k]} received, listened {listened[k]} x" for k in knobs), flush=True)
    finally:
        tx.power()
        tx.cmd("!TXD 300", ("!OK",))
        if a.gain:
            rx.cs("!CSLNA 3")
            K.reg(rx, 0x7E, 0x303E)
            K.reg(rx, 0x13, 0x03DF)
        if knobs != ["release"]:
            rx.cmd("!REG 82 0014", ("!REG",))
        S.ident(tx)
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
