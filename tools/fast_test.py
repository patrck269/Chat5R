"""Messages between two K1s over the air: fast mode (spec 7) against normal mode.

  python tools/fast_test.py [--modes FAST,NORMAL] [--rounds 25] [--drive A88] [--gain 5F]

Every round sends one message with ACK each way in every mode, the modes taking turns. Printed per
mode and direction: delivered at all, delivered by the first transmission, median time from the
send command to the receiver's !MSG and to the sender's !ACK. Needs the ENABLE_C5R_FAST build with
ENABLE_C5R_PROBE and, for --drive and --gain, ENABLE_C5R_SHIFT. 145.570 MHz, power 1.
"""
import argparse
import statistics
import time

import shift_k1rx as K
import shift_lib as S

TEXTS = ["The quick brown fox jumps over lazy dogs", "ok", "Running late, be there in 10 min. 73",
         "Meet at the north gate at 14:30, bring the spare battery and a map"]


class Pair:
    def __init__(self, names="7,6"):
        self.r = {n: S.Radio(n) for n in names.split(",")}
        self.me = {n: r.cmd("!INFO", ("!INFO",)).split()[-1] for n, r in self.r.items()}
        self.t_id = time.monotonic()
        self.n = int(time.time()) % 1000

    def reg(self, name, reg, v):
        self.r[name].cmd(f"!REG {reg:02X} {v:04X}", ("!REG",))

    def send(self, s, d, text, wait=25.0):
        """-> (delivered, transmissions heard as events, t_msg, t_ack), times in s or None"""
        tx, rx = self.r[s], self.r[d]
        S.quiet()
        for r in (tx, rx):
            r.drain("!")
        t0 = time.monotonic()
        q = tx.cmd(f"!SEND {self.me[d]} {text}", ("!QUEUED", "!ERR"))
        if not q.startswith("!QUEUED"):
            time.sleep(1.5)
            return self.send(s, d, text, wait)
        mid = q.split()[1]
        t_msg = t_ack = None
        refs = 0
        while time.monotonic() - t0 < wait:
            for r in rx.drain("!MSG"):
                if r.endswith(text) and t_msg is None:
                    t_msg = time.monotonic() - t0
            done = False
            for r in tx.drain("!"):
                refs += r.startswith("!TXREF")
                if r == f"!ACK {mid}":
                    t_ack = time.monotonic() - t0
                done |= r in (f"!ACK {mid}", f"!FAIL {mid} NOACK", f"!FAIL {mid} BUSY")
            if done:
                time.sleep(0.05)
                if t_msg is None and any(r.endswith(text) for r in rx.drain("!MSG")):
                    t_msg = t_ack
                break
            time.sleep(0.004)
        return t_msg is not None, refs, t_msg, t_ack

    def ident(self, force=False):
        if force or time.monotonic() - self.t_id > 420:
            for r in self.r.values():
                try:
                    r.power()
                except (RuntimeError, TimeoutError):
                    pass
                S.ident(r)
            self.t_id = time.monotonic()
            return True
        return False

    def close(self):
        self.ident(True)
        for r in self.r.values():
            r.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modes", default="FAST,NORMAL")
    ap.add_argument("--rounds", type=int, default=25)
    ap.add_argument("--drive", help="REG_36 of both transmitters (hex)")
    ap.add_argument("--gain", help="weaken both receivers: amplifier off, fixed REG_13 value such as 005F")
    ap.add_argument("--regs", default="", help="rr=vvvv ... written to both radios first")
    ap.add_argument("--gap", type=float, default=0.6)
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    p = Pair()
    if a.gain:
        K.GAIN = int(a.gain, 16)
    res = {}
    names = list(p.r)

    def drive():
        for r in p.r.values():
            if a.drive:
                r.power(int(a.drive, 16), 1)
    try:
        drive()
        if a.gain:
            for r in p.r.values():
                r.cs("!CSLNA 0")
        for w in a.regs.split():
            for n in names:
                p.reg(n, int(w[:2], 16), int(w[3:], 16))
        for i in range(a.rounds):
            for m in a.modes.split(","):
                for s, d in (names, names[::-1]):
                    p.r[s].cmd(f"!SPEED {m}", ("!SPEED", "!ERR"))    # a release build: always normal
                    p.n += 1
                    if a.gain:
                        for r in p.r.values():
                            K.set_gain(r)
                    ok, refs, tm, ta = p.send(s, d, f"{TEXTS[i % len(TEXTS)]} {p.n % 1000:03d}")
                    res.setdefault((m, s + ">" + d), []).append((ok, refs, tm, ta))
                    if a.v or not ok or refs != 1:
                        print(f"  {m} {s}>{d} #{p.n % 1000}: delivered {ok}, {refs} transmissions, msg {tm}, ack {ta}", flush=True)
                    time.sleep(a.gap)
            if p.ident():
                drive()
        for (m, k), v in res.items():
            med = lambda i: statistics.median([x[i] for x in v if x[i] is not None] or [float("nan")])
            print(f"{m:7s} {k}: delivered {sum(x[0] for x in v)}/{len(v)}, confirmed {sum(x[3] is not None for x in v)}, "
                  f"first try {sum(x[1] == 1 and x[3] is not None for x in v)}, to !MSG {med(2):.2f} s, to !ACK {med(3):.2f} s", flush=True)
    finally:
        for n in names:
            p.r[n].cmd("!SPEED NORMAL", ("!SPEED", "!ERR"))
            if a.gain:
                p.r[n].cs("!CSLNA 3")
                p.reg(n, 0x7E, 0x303E)
                p.reg(n, 0x13, 0x03DF)
        p.close()


if __name__ == "__main__":
    main()
