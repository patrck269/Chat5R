"""Long-range messages with ACK, long-range pings and the longest text between two K1s (spec 8).

  python tools/lr_link.py COUNT [--drive 0C88:1] [--gain 005F]

Each way COUNT directed texts of 40 characters, then a ping, a CQ ping and a text of 100 characters. Prints
how each one ended, how long it took and the free stack of both. Needs ENABLE_C5R_LR, ENABLE_C5R_PROBE and
ENABLE_C5R_SHIFT on both. 145.570 MHz, power 1.
"""
import argparse
import time

import shift_k1rx as K
import shift_lib as S

DONE = ("!ACK", "!FAIL", "!PONG")


def run(tx, rx, what, expect, limit, everyone=False):
    """-> result line, seconds, did the text arrive, further answers"""
    S.quiet()
    S.take_turn()
    tx.drain("!")
    rx.drain("!")
    t = time.monotonic()
    r = tx.cmd(what, ("!QUEUED", "!ERR"))
    if r.startswith("!ERR"):
        return r, 0, False, 0
    end, res, got, pongs = None, None, False, 0
    while time.monotonic() - t < limit:
        for x in tx.drain("!"):
            if x.startswith(DONE):
                pongs += x.startswith("!PONG")
                res = res or x
                end = end or time.monotonic() - t
        got |= any(expect in x for x in rx.drain("!MSG")) if expect else False
        if not everyone and res and (got or not expect) and time.monotonic() - t > end + 1:
            break
        time.sleep(0.01)
    return res, end or 0, got, pongs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("count", type=int)
    ap.add_argument("--drive")
    ap.add_argument("--gain")
    a = ap.parse_args()
    r = {n: S.Radio(n) for n in "76"}
    try:
        for x in r.values():
            x.cmd("!SPEED LR", ("!SPEED", "!ERR"))
            if a.gain:
                K.GAIN = int(a.gain, 16)
                x.cs("!CSLNA 0")
        for src, dst in (("7", "6"), ("6", "7")):
            tx, rx = r[src], r[dst]
            to = rx.cmd("!INFO", ("!INFO",)).split()[-1]
            good = []
            for i in range(a.count):
                if a.drive:
                    v, pa = a.drive.split(":")
                    for x in r.values():
                        x.power(int(v, 16), int(pa))
                if a.gain:
                    K.set_gain(rx)
                text = f"The quick brown fox jumps over lazy {i:04d}"
                res, s, got, _ = run(tx, rx, f"!SEND {to} {text}", text, 60)
                good.append(s)
                print(f"{src} to {dst} text {i}: {res} after {s:.1f} s, arrived {got}", flush=True)
                time.sleep(3)
            print(f"{src} to {dst} ping:", run(tx, rx, f"!PING {to}", "", 40)[:2], flush=True)
            time.sleep(3)
            print(f"{src} CQ ping:", run(tx, rx, "!PING CQ", "", 42, True), flush=True)
            time.sleep(1)
            text = ("the longest text there is, " * 4)[:100]
            print(f"{src} to {dst} 100 characters:", run(tx, rx, f"!SEND {to} {text}", text, 90), flush=True)
            time.sleep(3)
        for n, x in r.items():
            print(n, x.cmd("!STK", ("!STK",)))
    finally:
        for x in r.values():
            x.power()
            x.cmd("!SPEED FAST", ("!SPEED",))
            if a.gain:
                x.cs("!CSLNA 3")
            S.ident(x)
            x.close()


if __name__ == "__main__":
    main()
