"""Two Python link layers on a simulated channel with controllable loss."""
import random

from chat5r import frame as F
from chat5r import link as L


class Net:
    def __init__(self):
        self.stations = []
        self.drop = 0          # drop the next N frames
        self.corrupt = None    # function(bytes) -> bytes for the next frame
        self.sent = []

    def add(self, call, ssid):
        st = {"msgs": [], "status": []}

        def tx(data, st=st):
            self.sent.append((st["link"].ssid, data))
            if self.drop:
                self.drop -= 1
            else:
                if self.corrupt:
                    data, self.corrupt = self.corrupt(data), None
                for o in self.stations:
                    if o is not st:
                        o["link"].on_frame(data)
            st["link"].tx_done()

        st["link"] = L.Link(call, ssid, tx, lambda: False,
                            lambda h, t, st=st: st["msgs"].append((h, t)),
                            lambda s, i, c, ss, st=st: st["status"].append((s, i)),
                            rng=random.Random(len(self.stations)))
        self.stations.append(st)
        return st

    def run(self, ms):
        for _ in range(ms // 10):
            for st in self.stations:
                st["link"].tick(10)


def test_send_ack():
    n = Net()
    a, b = n.add("N0CALL", 0), n.add("N0CALL", 5)
    mid = a["link"].send("N0CALL", 5, "hi")
    n.run(2000)
    assert b["msgs"][0][1] == "hi" and a["status"] == [(L.ST_ACK, mid)]
    assert len(n.sent) == 2


def test_retry_then_ack():
    n = Net()
    a, b = n.add("N0CALL", 0), n.add("N0CALL", 5)
    n.drop = 1
    mid = a["link"].send("N0CALL", 5, "retry me")
    n.run(8000)
    assert a["status"] == [(L.ST_ACK, mid)] and len(b["msgs"]) == 1


def test_lost_ack_duplicate_not_shown():
    n = Net()
    a, b = n.add("N0CALL", 0), n.add("N0CALL", 5)
    a["link"].send("N0CALL", 5, "once")
    n.run(200)              # TEXT delivered
    n.drop = 1              # the ACK is lost
    n.run(8000)
    assert len(b["msgs"]) == 1 and a["status"][0][0] == L.ST_ACK


def test_noack_after_four_transmissions():
    n = Net()
    a = n.add("N0CALL", 0)
    mid = a["link"].send("N0CALL", 5, "nobody home")
    n.run(20000)
    assert a["status"] == [(L.ST_FAIL_NOACK, mid)] and len(n.sent) == 4


def test_cq_sent_once_not_acked():
    n = Net()
    a, b, c = n.add("N0CALL", 0), n.add("N0CALL", 5), n.add("W1AW", 1)
    mid = a["link"].send("CQ", 0, "cq all")
    n.run(3000)
    assert a["status"] == [(L.ST_SENT, mid)] and len(n.sent) == 1
    assert b["msgs"][0][1] == c["msgs"][0][1] == "cq all"


def test_ping_pong_and_ssid_any():
    n = Net()
    a, b = n.add("N0CALL", 0), n.add("N0CALL", 5)
    mid = a["link"].ping("N0CALL", 15)
    n.run(1000)
    assert a["status"] == [(L.ST_PONG, mid)]


def test_queue_full_and_errors():
    n = Net()
    a = n.add("N0CALL", 0)
    a["link"].send("N0CALL", 5, "x")
    for args, err in ((("N0CALL", 5, "y"), "QFULL"),):
        try:
            a["link"].send(*args)
        except L.LinkError as e:
            assert str(e) == err
        else:
            raise AssertionError("no error")


def test_retry_combining():
    """Each copy loses different payload words; neither decodes alone, both together do."""
    n = Net()
    a, b = n.add("N0CALL", 0), n.add("N0CALL", 5)
    text = "The quick brown fox jumps over the lazy dog."

    def kill(words):
        def f(data):
            d = bytearray(data)
            W = (len(d) - F.HEADER_SPAN) // 3
            for w in words:
                for bit in (0, 5, 10, 15):
                    p = bit * W + w
                    d[F.HEADER_SPAN + p // 8] ^= 0x80 >> (p % 8)
            return bytes(d)
        return f

    n.corrupt = kill(range(0, 6))
    a["link"].send("N0CALL", 5, text)
    n.run(200)
    assert b["msgs"] == []
    n.run(2400)
    n.corrupt = kill(range(6, 12))
    n.run(6000)
    assert [t for _, t in b["msgs"]] == [text] and a["status"][0][0] == L.ST_ACK


class AirNet:
    """Channel with airtime: 300 ms lead-in + 20 bytes preamble/sync + frame at 1200 baud.
    Others hear a carrier SENSE_MS after it starts; frames that overlap are lost."""
    SENSE_MS = 30

    def __init__(self):
        self.stations, self.on_air, self.now = [], [], 0

    def add(self, call, ssid, seed):
        st = {"msgs": [], "status": [], "pongs": []}

        def tx(data, st=st):
            dur = 300 + (20 + len(data)) * 8 * 1000 // 1200
            self.on_air.append({"st": st, "start": self.now, "end": self.now + dur, "data": data, "hit": False})

        def busy(st=st):
            return any(t["st"] is not st and self.now - t["start"] >= self.SENSE_MS for t in self.on_air)

        def status(s, i, c, ss, st=st):
            st["status"].append((s, i))
            if s == L.ST_PONG:
                st["pongs"].append((c, ss))

        st["link"] = L.Link(call, ssid, tx, busy, lambda h, t, st=st: st["msgs"].append((h, t)),
                            status, rng=random.Random(seed))
        self.stations.append(st)
        return st

    def run(self, ms):
        for _ in range(ms // 10):
            self.now += 10
            for t in self.on_air:
                for u in self.on_air:
                    if u is not t and u["start"] < t["end"] and t["start"] < u["end"]:
                        t["hit"] = True
            for t in [t for t in self.on_air if t["end"] <= self.now]:
                self.on_air.remove(t)
                if not t["hit"]:
                    for o in self.stations:
                        if o is not t["st"]:
                            o["link"].on_frame(t["data"])
                t["st"]["link"].tx_done()
            for st in self.stations:
                st["link"].tick(10)


def test_broadcast_ping_everyone_answers():
    n = AirNet()
    a = n.add("N0CALL", 0, 100)
    others = [n.add("N0CALL", s, s) for s in (1, 3, 5)]
    mid = a["link"].ping("CQ", 0)
    n.run(7000)
    assert a["status"][-1][0] == L.ST_PONG  # still listening, answers reported as they come
    n.run(3000)
    assert sorted(a["pongs"]) == [("N0CALL", 1), ("N0CALL", 3), ("N0CALL", 5)]
    assert a["status"][-1] == (L.ST_SENT, mid) and not a["link"].busy_out()
    assert all(o["msgs"] == [] for o in others)


def test_broadcast_ping_no_answers_reports_sent():
    n = AirNet()
    a = n.add("N0CALL", 0, 1)
    mid = a["link"].ping("CQ", 0)
    n.run(10000)
    assert a["status"] == [(L.ST_SENT, mid)]


def _bcast_rate(answering, trials):
    got = 0
    for trial in range(trials):
        n = AirNet()
        a = n.add("N0CALL", 0, 1000 + trial)
        for s in range(1, answering + 1):
            n.add("N0CALL", s, trial * 10 + s)
        a["link"].ping("CQ", 0)
        n.run(10000)
        assert a["status"][-1][0] == L.ST_SENT
        got += len(set(a["pongs"]))
    return got / (answering * trials)


def test_broadcast_ping_answers_avoid_collisions():
    """Random starts plus carrier sense: only answers starting within the sense delay of
    each other collide (measured 97% with 3 answering stations, 91% with 6)."""
    assert _bcast_rate(3, 100) >= 0.95
    assert _bcast_rate(6, 50) >= 0.85
