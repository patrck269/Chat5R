"""SerialLink.set_tod against a radio with a slow, uneven USB (spec 4.1)"""
import random
import time

from chat5r.links import SerialLink


class Radio(SerialLink):
    def __init__(self, off, strd=True, known=True):
        self.off, self.strd, self.known, self.sent = off, strd, known, []
        self.rng = random.Random(4)

    def tod(self):
        return (time.perf_counter() * 1000 + 5e7) % 86400000

    def wait(self):
        end = time.perf_counter() + self.rng.choice((0.005, 0.005, 0.012, 0.03))
        while time.perf_counter() < end:
            pass

    def command(self, line, expect, timeout=3.0):
        self.sent.append(line)
        self.wait()
        p = line.split()
        r = "!OK"
        if line == "!CLOCK TOD":
            own = int(self.tod() + self.off) % 86400000
            r = "!ERR BADCMD" if not self.strd else f"!CLOCK TOD {own if self.known else '-'} -"
        elif p[1] == "TOD":
            self.off = int(p[2]) - self.tod()
            self.known = True
        else:
            self.off += int(p[2])
        self.wait()
        return r


def test_set_tod():
    for off in (-1234, 0, 43000000, -43000000):
        k = Radio(off)
        k.set_tod(k.tod)
        assert abs(k.off) < 10 or abs(abs(k.off) - 86400000) < 10
        assert k.sent[-1].startswith("!CLOCK BY ")
    k = Radio(0, known=False)
    k.set_tod(k.tod)
    assert abs(k.off) < 10 and k.sent[1].startswith("!CLOCK TOD ")
    k = Radio(777, strd=False)
    assert k.set_tod(k.tod) is None and abs(k.off) < 80 and len(k.sent) == 2
