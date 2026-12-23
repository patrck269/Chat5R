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

    def add(self, call, ssid, seed, ofs=0, ppm=0, tod=None):
        """The station's local clock = channel time * (1 + ppm/1e6) + ofs (ms)."""
        st = {"msgs": [], "status": [], "pongs": [], "clk": lambda t: t * (1 + ppm / 1e6) + ofs}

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
                            status, rng=random.Random(seed), ms=lambda: st["clk"](self.now), tod=tod)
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
                    ref = t["start"] + 300 + F.PRE_SYNC_MS  # end of sync on air, channel time
                    for o in self.stations:
                        if o is not t["st"]:
                            o["link"].on_frame(t["data"], o["clk"](ref))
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


def _shared(st):
    return st["link"].clock()


def test_clock_converges_on_fastest():
    """The slowest station asks; both faster ones answer; everyone ends on the fastest clock."""
    n = AirNet()
    a = n.add("N0CALL", 0, 1, ofs=0)
    b = n.add("N0CALL", 1, 2, ofs=5000)
    c = n.add("N0CALL", 3, 3, ofs=12000)
    a["link"].time()
    n.run(15000)
    want = _shared(c)
    assert all(_shared(s) == want for s in (a, b, c))
    assert all(s["link"].clock_synced for s in (a, b, c))
    assert c["link"].clock_ofs == 0  # the fastest clock never moves


def test_clock_adopt_ahead_without_answer():
    n = AirNet()
    a = n.add("N0CALL", 0, 1, ofs=7000)
    b = n.add("N0CALL", 1, 2, ofs=0)
    mid = a["link"].time()
    n.run(9000)
    assert _shared(b) == _shared(a) and b["link"].clock_ofs == 7000
    assert a["status"] == [(L.ST_SENT, mid)]
    assert not n.on_air and b["status"] == []  # b only adopted; it transmitted nothing


def test_time_of_day_reaches_stations_without_a_clock():
    """b (no clock of its own, ahead) sends a 4-byte TIME; the PC adopts b's shared time and
    still answers, with its time of day; b learns it, keeps it running and passes it on."""
    n = AirNet()
    noon = 12 * 3600000
    a = n.add("N0CALL", 0, 1, tod=lambda local: (local + noon) % L.DAY_MS)
    b = n.add("N0CALL", 1, 2, ofs=7000)
    c = n.add("N0CALL", 2, 3, ofs=3000)
    n.stations.remove(c)  # c is switched on later
    b["link"].time()
    n.run(9000)
    assert len(n.on_air) == 0 and b["link"].tod_rx is not None
    pc_tod = n.now + noon
    assert abs(b["link"].tod_at(_shared(b), 0) - pc_tod) <= 5
    n.run(60000)  # b's time of day keeps running with its shared clock
    assert abs(b["link"].tod_at(_shared(b), 0) - (n.now + noon)) <= 5
    n.stations.remove(a)  # the PC goes away; c starts and asks
    n.stations.append(c)
    c["link"].time()
    n.run(9000)
    assert abs(c["link"].tod_at(_shared(c), 0) - (n.now + noon)) <= 10


def test_clock_within_tolerance_no_change():
    n = AirNet()
    a = n.add("N0CALL", 0, 1, ofs=0)
    b = n.add("N0CALL", 1, 2, ofs=4)  # 4 ms ahead: inside +-5 ms
    a["link"].time()
    n.run(9000)
    assert b["link"].clock_ofs == 0 and a["link"].clock_ofs == 0
    assert b["link"].clock_synced
    assert len(a["status"]) == 1 and b["status"] == []


def test_time_frame_carries_time_of_day():
    payload = F.time_payload(0x12345678, 45296789)
    assert payload.hex() == "12345678" + "02b32c95"
    assert F.time_payload(0x12345678) == bytes.fromhex("12345678")


def test_clock_wraps_at_32_bits():
    n = AirNet()
    a = n.add("N0CALL", 0, 1, ofs=(1 << 32) - 1000)  # about to wrap
    b = n.add("N0CALL", 1, 2, ofs=10)                # ahead of a across the wrap
    a["link"].time()
    n.run(15000)
    assert _shared(a) == _shared(b)
    assert b["link"].clock_ofs == 0  # b was ahead: a moved to b


def test_clock_learns_rate():
    """b's clock runs 1000 ppm slow (about 1 ms/s). One TIME syncs the offset only; a second
    one 60 s later teaches b the rate, so 10 minutes on the two still agree."""
    n = AirNet()
    a = n.add("N0CALL", 0, 1)
    a["link"].clock_synced = True  # the network's time: its TIMEs are not requests
    b = n.add("N0CALL", 1, 2, ofs=-3000, ppm=-1000)
    a["link"].time()
    n.run(60000)
    drift_without = (_shared(a) - _shared(b) + (1 << 31)) % (1 << 32) - (1 << 31)
    assert 50 <= drift_without <= 70  # offset only: ~1 ms/s
    a["link"].time()
    n.run(600000)
    err = (_shared(a) - _shared(b) + (1 << 31)) % (1 << 32) - (1 << 31)
    assert abs(err) <= 5, err
    assert b["link"].rate > 0 and a["link"].rate == 0


def test_clock_rate_ignores_sender_behind():
    """A restarted station whose clock is a little behind the network must not teach the
    others a rate: they answer it, it adopts, and their own rate stays as it was."""
    n = AirNet()
    a = n.add("N0CALL", 0, 1)
    a["link"].clock_synced = True  # the network's time: its TIMEs are not requests
    b = n.add("N0CALL", 1, 2, ofs=-3000, ppm=-1000)
    a["link"].time()
    n.run(60000)
    a["link"].time()
    n.run(60000)
    learned = b["link"].rate
    c = n.add("N0CALL", 3, 3)  # restarted: its clock is about 175 ms behind the network
    c["link"].clock_ofs = (_shared(a) - int(c["link"].ms()) - 175) & 0xFFFFFFFF
    c["link"].time()
    n.run(15000)
    # each other's answers (within a few ms) may still nudge them a little
    assert abs(b["link"].rate - learned) < 100 and abs(a["link"].rate) < 100
    assert abs((_shared(a) - _shared(c) + (1 << 31)) % (1 << 32) - (1 << 31)) <= 5  # c followed


def test_clock_rate_from_first_sync_averages_jitter():
    """A clock 466 ppm slow hears TIMEs 35 s apart, each stamped up to 3 ms off. Measured from
    the first sync, the rate error shrinks as the span grows; from the previous TIME it stayed
    up to ~170 ppm off (the K5's first minutes on air, spec/phy-measurements.md)."""
    link = L.Link("N0CALL", 2, lambda d: None, lambda: False, lambda h, t: None,
                  lambda s, i, c, ss: None, rng=random.Random(0))
    true_rate = 466e-6 * (1 << 20)  # sender time per local ms, minus 1, in units of 2^-20

    def sender(local):
        return int(round(1_000_000 + local * (1 + 466e-6)))

    def err(local):
        return (sender(local) - link.clock(local) + (1 << 31)) % (1 << 32) - (1 << 31)

    for k, jitter in enumerate((3, -3, 3, -3, 3)):
        local = 10_000 + 35_000 * k
        h = F.make_time("W1AW", 1, k, 0)[0]
        link._time_rx(sender(local) & 0xFFFFFFFF, h, local + jitter)
    assert abs(link.rate - true_rate) < 40, link.rate  # about 40 ppm after 140 s
    # the offset left over is the sender's to adopt (this station answers it); what the rate
    # guarantees is that it stays put: within 3 ms over the next 80 s
    last = 10_000 + 35_000 * 4
    assert abs(err(last + 80_000) - err(last)) <= 3, (err(last), err(last + 80_000))


def test_clock_rate_rebases_after_step():
    """A sender far ahead (another network's clock, not drift) is adopted and measured from;
    the jump does not become a rate."""
    link = L.Link("N0CALL", 2, lambda d: None, lambda: False, lambda h, t: None,
                  lambda s, i, c, ss: None, rng=random.Random(0))
    h = F.make_time("W1AW", 1, 0, 0)[0]
    link._time_rx(500_000, h, 10_000)
    link._time_rx(500_000 + 30_000 + 400, h, 40_000)  # 400 ms after 30 s: a step
    assert link.rate == 0
    link._time_rx(530_400 + 30_000, h, 70_000)       # same clock again: no drift
    assert abs(link.rate) < 5


def test_clock_time_once_after_start():
    n = AirNet()
    a = n.add("N0CALL", 0, 1)
    n.run(29000)
    assert a["status"] == []
    n.run(10000)
    assert [s for s, _ in a["status"]] == [L.ST_SENT]
    n.run(60000)
    assert len(a["status"]) == 1  # no periodic beacons


def test_clock_no_start_time_after_hearing_one():
    n = AirNet()
    a = n.add("N0CALL", 0, 1)
    b = n.add("N0CALL", 1, 2, ofs=3)
    n.run(10000)
    a["link"].time()
    n.run(60000)
    assert b["status"] == []  # heard a TIME within 30 s: no start-up TIME of its own


def _diff(a, b):
    return (_shared(a) - _shared(b) + (1 << 31)) % (1 << 32) - (1 << 31)


def _times_on_air(n, sent):
    return [d for d in sent if F.parse_header(d)[0].type == F.T_TIME]


def _sync_pair(n, slow_ppm):
    """a sends the first TIME (b, behind, adopts it and does not answer): sending makes a
    synchronized, so its later header times count. b: clock slow_ppm off, no rate yet."""
    a = n.add("N0CALL", 0, 1)
    b = n.add("N0CALL", 1, 2, ofs=-3000, ppm=slow_ppm)
    a["link"].time()
    n.run(9000)
    assert b["link"].clock_synced and abs(_diff(a, b)) <= 5 + abs(slow_ppm) * 9 // 1000
    return a, b


def test_header_time_keeps_clocks_in_step_without_time_frames():
    """Spec 4.1: every frame's header time counts. b's clock is 1000 ppm slow; a and b chat
    every 30 s for 10 min; once the second frame has taught b the rate they stay within
    10 ms of each other, with no TIME frame sent (without the header time they would end
    ~600 ms apart)."""
    n = AirNet()
    a, b = _sync_pair(n, -1000)
    sent = []
    for st in (a, b):
        tx = st["link"]._tx
        st["link"]._tx = lambda d, tx=tx: (sent.append(d), tx(d))
    worst = 0
    for k in range(20):
        src, dst = (a, b) if k % 2 == 0 else (b, a)
        src["link"].send("N0CALL", dst["link"].ssid, f"msg {k}")
        n.run(30000)
        if k >= 2:
            worst = max(worst, abs(_diff(a, b)))
    assert worst <= 10, worst
    assert not _times_on_air(n, sent)
    assert all([s for s, _ in st["status"]].count(L.ST_ACK) == 10 for st in (a, b))


def test_header_time_out_of_window_is_ignored():
    """Two clocks 100 s apart: header times differ by more than 2 s modulo 65.536 s (16 bits
    cannot tell how far), so neither moves and no TIME is sent; TIME frames merge them."""
    n = AirNet()
    a = n.add("N0CALL", 0, 1)
    b = n.add("N0CALL", 1, 2, ofs=100_000)
    for st in (a, b):
        st["link"].clock_synced = st["link"].time_done = True
    before = _diff(a, b)
    a["link"].send("N0CALL", 1, "hello")
    n.run(10000)
    assert _diff(a, b) == before and not n.on_air
    assert [s for s, _ in a["status"]] == [L.ST_ACK]


def test_header_time_syncs_a_station_close_enough():
    """A station not yet synchronized whose clock is within 2 s takes a header time like a
    TIME frame, and from then on marks its own frames synchronized."""
    n = AirNet()
    a = n.add("N0CALL", 0, 1)
    a["link"].clock_synced = True
    b = n.add("N0CALL", 1, 2, ofs=-700)
    b["link"].time_done = True
    a["link"].send("CQ", 0, "hello")
    n.run(5000)
    assert b["link"].clock_synced and abs(_diff(a, b)) <= 2


def test_tx_stamp_rebuilds_time_frame():
    sent = []
    lk = L.Link("N0CALL", 0, sent.append, lambda: False, None, lambda *a: None, ms=lambda: 1000.0)
    lk.time()
    for _ in range(100):  # channel access: 100 ms clear plus a random slot
        lk.tick(10)
    assert len(sent) == 1
    assert F.parse(sent[0])[1] == F.time_payload(1000 + 300 + F.PRE_SYNC_MS)
    late = lk.tx_stamp(2345.4)
    assert len(late) == len(sent[0]) and F.parse(late)[1] == F.time_payload(2345)
    lk.tx_done()
    assert lk.tx_stamp(5000) is None  # nothing in flight


def test_broadcast_ping_answers_avoid_collisions():
    """Random starts plus carrier sense: only answers starting within the sense delay of
    each other collide (measured 97% with 3 answering stations, 91% with 6)."""
    assert _bcast_rate(3, 100) >= 0.95
    assert _bcast_rate(6, 50) >= 0.85
