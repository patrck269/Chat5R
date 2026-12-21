"""Link layers in repeater mode (spec 4.2) on a simulated repeater, against the simplex rules."""
import random

from chat5r import frame as F
from chat5r import link as L


class RptNet:
    """Stations send to the repeater input; the repeater relays each frame `delay` ms later,
    then hangs (silent carrier, not busy) and may add a courtesy beep or a voice/CW ID, which
    are audio (busy). A frame that overlaps another frame or the repeater's own beep/ID at the
    input is lost. Stations hear only the repeater output, plus their own transmitter."""

    SENSE_MS = 30

    def __init__(self, delay=0, beep_ms=0, id_after=(), id_ms=15000, hang_ms=3000):
        self.stations, self.now = [], 0
        self.inp = []          # transmissions at the repeater input
        self.audio = []        # (start, end) of repeater output audio: relayed frames, beeps, IDs
        self.delay, self.beep_ms, self.id_ms, self.hang_ms = delay, beep_ms, id_ms, hang_ms
        self.id_after = set(id_after)  # the repeater IDs right after these relayed frames (0-based)
        self.relayed = 0
        self.log = []          # every transmission's station, in order
        self.pending = []      # (deliver_at, data, sender, ref): relayed frames on their way out

    def add(self, call, ssid, seed, ofs=0, rpt=True):
        st = {"msgs": [], "status": [], "pongs": [], "clk": lambda t: t + ofs}

        def tx(data, st=st):
            self.log.append(st)
            lead = st["link"].txd_ms
            dur = lead + (20 + len(data)) * 8 * 1000 // 1200
            self.inp.append({"st": st, "start": self.now, "end": self.now + dur, "data": data,
                             "ref": self.now + lead + F.PRE_SYNC_MS})

        def busy():  # repeater output: frames being relayed now, then beeps and IDs
            return (any(t["start"] + self.delay + self.SENSE_MS <= self.now for t in self.inp) or
                    any(s + self.SENSE_MS <= self.now < e for s, e in self.audio))

        def status(s, i, c, ss, st=st):
            st["status"].append((s, i))
            if s == L.ST_PONG:
                st["pongs"].append((c, ss))

        st["link"] = L.Link(call, ssid, tx, busy, lambda h, t, st=st: st["msgs"].append((h, t)),
                            status, rng=random.Random(seed), ms=lambda: st["clk"](self.now))
        st["link"].set_rpt(rpt)
        st["link"].time_done = True  # no start-up TIME: not under test here
        self.stations.append(st)
        return st

    def run(self, ms):
        for _ in range(ms // 10):
            self.now += 10
            for t in self.inp:
                for u in self.inp:
                    if u is not t and u["start"] < t["end"] and t["start"] < u["end"]:
                        t["hit"] = True
                # the repeater's own beep/ID mixed into a relayed frame ruins it
                if any(s < t["end"] + self.delay and t["start"] + self.delay < e
                       for s, e in self.audio if (s, e) != t.get("out")):
                    t["hit"] = True
            for t in [t for t in self.inp if t["end"] <= self.now]:
                self.inp.remove(t)
                start = t["start"] + self.delay
                t["out"] = (start, t["end"] + self.delay)
                self.audio.append(t["out"])
                if not t.get("hit"):
                    self.pending.append((t["end"] + self.delay, t["data"], t["st"], t["ref"] + self.delay))
                end = t["end"] + self.delay
                if self.beep_ms:
                    self.audio.append((end + 300, end + 300 + self.beep_ms))
                if self.relayed in self.id_after:
                    self.audio.append((end + 100, end + 100 + self.id_ms))
                self.relayed += 1
                t["st"]["link"].tx_done()
            for p in [p for p in self.pending if p[0] <= self.now]:
                self.pending.remove(p)
                _, data, sender, ref = p
                for o in self.stations:  # the sender hears its echo too (if the delay allows)
                    if o is not sender or self.delay > 600:
                        o["link"].on_frame(data, o["clk"](ref))
            self.audio = [(s, e) for s, e in self.audio if e > self.now - 1000]
            for st in self.stations:
                st["link"].tick(10)


def test_rpt_ack_waits_out_repeater_id():
    """The repeater reads a 15 s ID right after the message: the ACK waits for it to end, and
    the sender, counting its wait from the end of channel activity, does not retry."""
    n = RptNet(id_after={0}, beep_ms=150)
    a, b = n.add("N0CALL", 1, 1), n.add("N0CALL", 5, 2)
    mid = a["link"].send("N0CALL", 5, "through the repeater")
    n.run(30000)
    assert b["msgs"][0][1] == "through the repeater"
    assert a["status"] == [(L.ST_ACK, mid)]
    assert n.relayed == 2  # the message and one ACK, no retry


def test_rpt_ack_listens_first_simplex_does_not():
    """A 2 s repeater ID starts 100 ms after the frame. In repeater mode the ACK waits for it
    plus 100 ms of clear channel; on simplex it goes at the fixed 250 ms (spec 4)."""
    for rpt in (True, False):
        n = RptNet(id_after={0}, id_ms=2000)
        a, b = n.add("N0CALL", 1, 1, rpt=rpt), n.add("N0CALL", 5, 2, rpt=rpt)
        a["link"].send("N0CALL", 5, "x")
        frame_end = b_start = None
        for _ in range(1000):
            n.run(10)
            if frame_end is None and n.relayed:
                frame_end = n.now
            if b_start is None and any(t["st"] is b for t in n.inp):
                b_start = n.now
        gap = b_start - frame_end
        if rpt:
            assert 100 + 2000 + 100 <= gap <= 100 + 2000 + 100 + 7 * 50 + 50, gap
            assert a["status"][-1][0] == L.ST_ACK
        else:
            assert 240 <= gap <= 260, gap  # 250 ms, to the 10 ms tick


def test_rpt_busy_limit_60s_simplex_10s():
    for rpt, ok in ((True, True), (False, False)):
        n = RptNet(id_ms=25000)
        a = n.add("N0CALL", 1, 1, rpt=rpt)
        n.audio.append((0, 25000))  # someone else's 25 s on the repeater
        mid = a["link"].send("CQ", 0, "hi")
        n.run(40000)
        assert (a["status"] == [(L.ST_SENT, mid)]) == ok
        assert (a["status"] == [(L.ST_FAIL_BUSY, mid)]) == (not ok)


def test_rpt_answer_dropped_after_30s_busy():
    n = RptNet()
    a, b = n.add("N0CALL", 1, 1), n.add("N0CALL", 5, 2)
    a["link"].send("N0CALL", 5, "x")
    while not b["msgs"]:
        n.run(10)
    assert b["link"].resp is not None  # ACK pending
    n.audio.append((n.now, n.now + 40000))  # the channel stays busy 40 s
    n.run(35000)
    assert b["link"].resp is None and b not in n.log


def test_rpt_broadcast_ping_everyone_answers_despite_id():
    n = RptNet(id_after={0}, hang_ms=3000)
    a = n.add("N0CALL", 0, 100)
    for s in (1, 3, 5):
        n.add("N0CALL", s, s)
    mid = a["link"].ping("CQ", 0)
    n.run(60000)
    assert sorted(a["pongs"]) == [("N0CALL", 1), ("N0CALL", 3), ("N0CALL", 5)]
    assert a["status"][-1] == (L.ST_SENT, mid)


def test_rpt_echo_measures_delay():
    n = RptNet(delay=800)
    a = n.add("N0CALL", 1, 1)
    n.add("N0CALL", 5, 2)
    a["link"].send("CQ", 0, "echo")
    n.run(5000)
    assert a["link"].rpt_delay_ms == 800
    assert a["msgs"] == []  # still not shown as a message


def test_rpt_clock_agrees_with_delay():
    """D = 300 ms set by hand: the TIME carries +D, so the receiver's clock matches the
    sender's at the receivers' reference instant."""
    n = RptNet(delay=300)
    a = n.add("N0CALL", 1, 1, ofs=50000)
    b = n.add("N0CALL", 5, 2, ofs=0)
    a["link"].rpt_delay_ms = 300
    a["link"].time()
    n.run(5000)
    assert b["link"].clock() == a["link"].clock()


def test_rpt_lead_in_700_and_txd():
    lk = L.Link("N0CALL", 0, lambda d: None, lambda: False, None, lambda *a: None)
    assert lk.txd_ms == 300
    lk.set_rpt(True)
    assert lk.txd_ms == 700
    lk.set_txd(900)
    lk.set_rpt(False)
    assert lk.txd_ms == 300
    lk.set_rpt(True)
    assert lk.txd_ms == 900
