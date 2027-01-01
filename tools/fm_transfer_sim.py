"""Simulation of tools/fm_transfer.py: lost and damaged blocks, lost messages, radios that lose USB, other stations. SPDX-License-Identifier: Apache-2.0

  python tools/fm_transfer_sim.py            the table of cases
  python tools/fm_transfer_sim.py length     net rate against the longest transmission
"""
import sys

import numpy as np

import fm_transfer as T

TURN = 0.10                     # s: the last block decoded, over USB, the REPORT made and the radio keyed (estimated)
READY = 0.05                    # s: the REPORT over USB, and the next command (estimated)
UNDERRUN = 0.6                  # s of blocks the sending radio still has when its computer is gone


class Air:
    """One sender, one receiver, one channel; time goes on with what they do"""

    def __init__(self, rng, block=0.0, damage=0.0, message=0.0, lock=0.0, two=None, down_tx=(), down_rx=(), others=0.0, undetected=(), think=0.0, agree=True, stop_tx=1e9, stop_rx=1e9):
        self.t, self.rng = 0.0, rng
        self.rx = T.Receiver(lambda *a: None if self.t < think else agree)
        self.p, self.damage, self.pm, self.lock, self.two = block, damage, message, lock, block if two is None else two
        self.down = {"tx": list(down_tx), "rx": list(down_rx)}
        self.others, self.queue, self.waits = others, [], []
        self.next = rng.exponential(1 / others) if others else 1e18
        self.stop_at = stop_tx, stop_rx
        self.undetected, self.blocks, self.keyed, self.longest, self.ids = set(undetected), 0, 0.0, 0.0, 0.0

    def up(self, side, a, b=None):
        return not any(x < (a if b is None else b) and y > a for x, y in self.down[side])

    def stop(self):
        return self.t >= self.stop_at[0]

    def now(self):
        return self.t

    def wait(self, s):
        self.t += s

    def port(self, limit):
        for x, y in self.down["tx"]:
            if x <= self.t < y:
                self.t = min(y, self.t + limit)
        return self.up("tx", self.t)

    def clear(self, gap):
        """until the channel has been clear for so long. Another station starts after 0.5 s (every second one: legacy, 0.1 to 0.45 s)"""
        since = self.t
        while True:
            while self.next <= since + gap:
                self.queue.append(self.next)
                self.next += self.rng.exponential(1 / self.others)
            self.queue = [q for q in self.queue if since - q < 10 or self.waits.append(10.0)]   # gave up: BUSY
            if not self.queue:
                break
            at = max(self.queue[0], since + (0.5 if self.rng.random() < 0.5 else 0.1 + 0.05 * self.rng.integers(0, 8)))
            if at >= since + gap:
                break
            self.waits.append(at - self.queue.pop(0))
            since = at + 0.6                                    # a text and its ACK
        self.t = since + gap
        if not self.up("tx", self.t):
            raise T.Gone

    def air(self, head, blocks):
        t0 = self.t
        if not self.up("tx", t0):
            raise T.Gone
        levels, n = T.read_head(head[:10])[1:3]
        if not levels:
            levels = 4
        end = t0 + T.burst_seconds(levels, n)
        t = end - n * T.SYMBOLS[levels] / T.BAUD if n else end
        heard = self.rng.random() >= self.pm and self.up("rx", t0, t0 + 0.3)
        if heard:
            self.rx.stopped |= t0 >= self.stop_at[1]
            heard = self.rx.on_head(head, t0, "A") is not None
        p = {4: self.p, 2: self.two}.get(levels, self.p)
        lost, short = False, False
        for b in blocks:
            t += T.SYMBOLS[levels] / T.BAUD
            self.blocks += 1
            lost = lost or self.rng.random() < self.lock        # the receiver loses the signal until the next burst
            if not self.up("tx", t0, t - UNDERRUN):
                short = True
                break
            if not heard or lost or self.rng.random() < p or not self.up("rx", t0, t):
                continue
            if self.blocks in self.undetected:                  # a wrong byte that the block's own check does not see
                i = int.from_bytes(b[:2], "big")
                b = T.block(head[0], i, b[4:-1] + bytes((b[-1] ^ 1,)))
            elif self.rng.random() < self.damage:
                i = int(self.rng.integers(len(b)))
                b = b[:i] + bytes((b[i] ^ int(self.rng.integers(1, 256)),)) + b[i + 1:]
            self.rx.on_block(b)
        self.t = t if short else end
        self.keyed += self.t - t0
        self.longest = max(self.longest, self.t - t0)
        answer = None
        if heard and self.up("rx", end, end + TURN):            # the receiver counts the blocks' time, also when they stop
            r = self.rx.report()
            x = end + TURN
            y = x + T.strd_seconds(len(r))
            if self.rng.random() >= self.pm and self.up("tx", x, y) and y >= self.t:
                answer, self.t = r, y + READY
        if answer is None:
            self.t = end + TURN + T.strd_seconds(19) + READY
        if not self.up("tx", t0, self.t):
            raise T.Gone
        return answer


def run(size, seed, levels=4, **kw):
    rng = np.random.default_rng(seed)
    data = rng.integers(0, 256, size).astype(np.uint8).tobytes()
    a = Air(rng, **kw)
    what, turns, sent = T.send(a, data, seed % 256, levels, b"a name of some length.txt")
    right = a.rx.files == [data]
    assert all(f == data for f in a.rx.files), "a wrong file was called complete"
    assert what != "complete" or right, "complete, but it is not"
    assert a.rx.closed(a.t + T.FORGET), "the receiver stays open"
    assert a.longest <= T.KEYED + 1e-6, a.longest
    return what, a.t, turns, sent, right, a


def line(name, size, n=300, **kw):
    r = []
    for s in range(n):
        k = {x: (y(np.random.default_rng(s + 10 ** 6)) if callable(y) else y) for x, y in kw.items()}
        r.append(run(size, s, **k))
    t = np.array([x[1] for x in r if x[0] == "complete"])
    ends = {}
    for x in r:
        ends[x[0]] = ends.get(x[0], 0) + 1
    w = [v for x in r for v in x[5].waits]
    need = -(-size // T.DATA)
    print(f"{name:58s} {size:7d} {ends.get('complete', 0):4d}/{n}", f"{np.median(t):6.1f} {t.max():6.1f} s {size * 8 / np.median(t) / 1000:5.1f} kbit/s" if len(t) else " " * 29,
          f"{np.median([x[2] for x in r]):4.0f} transmissions, {100 * (np.mean([x[3] for x in r]) / need - 1):4.0f} % sent again", {k: v for k, v in ends.items() if k != "complete"} or "",
          f"receiver has it all the same: {sum(x[4] for x in r if x[0] != 'complete')}" if len(t) < n else "",
          f"others wait {np.median(w):.1f} s, 99 % {np.percentile(w, 99):.1f} s, give up {np.mean(np.array(w) >= 10) * 100:.1f} %" if w else "", flush=True)


def once(lo, hi, s):
    """gone once for s seconds, beginning at a random time"""
    def f(r):
        x = r.uniform(lo, hi)
        return [(x, x + s)]
    return f


def cases():
    for size in (10240, 102400):
        end = 7 if size < 20000 else 60
        line("no fault", size, 20)
        for p in (0.01, 0.02, 0.05, 0.1, 0.2, 0.4):
            line(f"blocks lost: {p:.0%}", size, block=p, two=0.0)
        line("blocks damaged: 5 %", size, damage=0.05)
        line("the signal is lost to the end of the burst, 1 % per block", size, lock=0.01)
        for p in (0.02, 0.1, 0.3):
            line(f"HEADs and REPORTs lost: {p:.0%}", size, message=p)
        line("blocks 5 %, damaged 2 %, messages 10 %", size, block=0.05, damage=0.02, message=0.1)
        line("one damaged block that its own CRC does not show", size, undetected=(7,))
        line("two such, in both attempts", size, undetected=(7, -(-size // T.DATA) + 9))
        for side in ("tx", "rx"):
            who = "sender" if side == "tx" else "receiver"
            for s in (3, 20):
                line(f"{who} without USB for {s} s", size, **{"down_" + side: once(0.5, end, s)})
            line(f"{who} gone for good", size, **{"down_" + side: once(0.5, end, 1e6)})
        line("both without USB for 3 s, 2 % blocks, 2 % messages lost", size, block=0.02, message=0.02, down_tx=once(0.5, end, 3), down_rx=once(0.5, end, 3))
        line("the user thinks for 20 s first", size, 50, think=20)
        line("the user does not answer", size, 50, think=1e9)
        line("the user says no after 20 s", size, 50, think=20, agree=False)
        line("the sender's user stops after 5 s", size, 50, stop_tx=5)
        line("the receiver's user stops after 5 s", size, 50, stop_rx=5)
        line("nobody there, or a radio without this", size, 50, message=1.0)
        line("nothing comes through but the messages", size, 50, block=1.0)
        line("4 levels do not come through, 2 do", size, 50, block=1.0, two=0.02)
        for m in (2, 6, 20):
            line(f"others send {m} texts a minute", size, others=m / 60)
        print()


def length():
    print("longest transmission, blocks in it, kbit/s for 10 and 100 KB without a fault and with 5 % of the blocks lost; longest wait of another station")
    for k in (3, 5, 8, 12, 20, 28):
        T.KEYED = k
        T.WINDOW = max(128, (2 * T.most(4) + 7) // 8 * 8)
        o = [np.median([size * 8 / run(size, s, block=p)[1] / 1000 for s in range(100)]) for p in (0, 0.05) for size in (10240, 102400)]
        print(f"{k:3d} s {T.most(4):4d}   {o[0]:5.1f} {o[1]:5.1f}   {o[2]:5.1f} {o[3]:5.1f}   {k + TURN + T.strd_seconds(19) + 0.5:5.1f} s")


if __name__ == "__main__":
    length() if sys.argv[1:] == ["length"] else cases()
