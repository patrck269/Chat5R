import datetime as dt
import pathlib
import queue
import sys

import numpy as np
import pytest

from chat5r import frame as F

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tools"))
import sat_track as S  # noqa: E402

SAT = {s.key: s for s in S.SATS}
GOOD = {"cross_band": True, "tone_ok": True, "leak": {"vu": False, "uv": False}}


def _sat(key, prio):
    return S.Sat(key, ("norad", 0), 145850000, "-", 436795000, prio=prio)


def _pass(sat, top, aos, los, el=None):
    t = np.arange(aos, los + 1.0)
    if el is None:
        el = np.interp(t, [aos, (aos + los) / 2, los], [3, top, 3])
    return S.Pass(sat, aos, los, t, np.zeros(len(t)), el, np.zeros(len(t)))


def test_doppler():
    assert S.rx_freq(436_795_000, -7000.0) == pytest.approx(436_805_199, abs=1)
    assert S.tx_freq(145_850_000, -7000.0) == pytest.approx(145_846_594, abs=1)


def _three(b_el=None):
    a = _pass(_sat("A", 0), 82, 100, 760)
    b = _pass(_sat("B", 1), 65, 1180, 1960, b_el)
    c = _pass(_sat("C", 0), 53, 1300, 1780)
    segs, dropped = S.schedule([b, c, a])
    return [(s.sat.key, s.start, s.end) for s in segs], [(p.sat.key, why) for p, why in dropped]


def test_schedule_gives_the_rest_to_the_lower_priority():
    assert _three() == ([("A", 100, 760), ("C", 1300, 1780), ("B", 1800, 1960)], [])


def test_schedule_drops_a_rest_that_is_too_low():
    t = np.arange(1180, 1961.0)
    segs, dropped = _three(np.where(t < 1790, 65.0, 8.0))
    assert segs == [("A", 100, 760), ("C", 1300, 1780)]
    assert dropped == [("B", "overlap")]


def test_tx_ok_rules_in_order():
    so50, ao91, ao27, so131 = SAT["SO-50"], SAT["AO-91"], SAT["AO-27"], SAT["SO-131"]
    leak = {**GOOD, "leak": {"vu": True, "uv": False}}
    assert S.tx_ok(ao27, 50, True, None, True) == (False, "tx off")
    assert S.tx_ok(ao27, 50, True, None, False) == (False, "listen-only satellite")
    assert S.tx_ok(so50, 50, True, None, False) == (False, "no selftest")
    assert S.tx_ok(so50, 50, True, {**leak, "cross_band": False, "tone_ok": False},
                   False) == (False, "radio refused split")
    assert S.tx_ok(so50, 50, True, {**leak, "tone_ok": False}, False) == (False, "no tone on data")
    assert S.tx_ok(so131, 50, True, {**GOOD, "tone_ok": False}, False) == (True, "")
    assert S.tx_ok(so50, 5, True, leak, False) == (False, "local leak")
    assert S.tx_ok(ao91, 5, False, leak, False) == (False, "eclipse")
    assert S.tx_ok(ao91, 5, True, leak, False) == (False, "low")
    assert S.tx_ok(ao91, 50, True, leak, False) == (True, "")


def test_cadence():
    wed, thu = (dt.datetime(2026, 12, d, 12, tzinfo=dt.timezone.utc) for d in (23, 24))
    assert S.cadence(SAT["SO-131"], wed) == (12, 20)
    assert S.cadence(SAT["SO-131"], thu) == (6, 45)
    assert S.cadence(SAT["SO-50"], wed) == (6, 45)


class _FakeLink:
    def __init__(self, *replies):
        self.replies = list(replies)

    def command(self, line, expect):
        return self.replies.pop(0)


def test_garbled_command_is_retried_once(monkeypatch):
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    radio = S.Radio(lambda text: None)
    radio.link = _FakeLink("!ERR BADCMD", "!OK")
    assert radio.command("!BUSYLIM 60", "!OK") == "!OK"
    radio.link = _FakeLink("!ERR BADCMD", "!ERR BADCMD", "!OK")
    with pytest.raises(RuntimeError):
        radio.command("!BUSYLIM 60", "!OK")


class _FakeK1:
    def __init__(self):
        self.events, self.tuned = queue.Queue(), []

    def listen(self, hz):
        self.tuned.append(hz)


def _attempt(tmp_path, **st):
    p = _pass(SAT["SO-50"], 60, 0, 600)
    p.range_rate = np.linspace(-6000, 6000, len(p.t))      # -29 Hz/s on 436.795 MHz
    st = {**GOOD, "gain": {"vu": 49.6, "uv": 49.6}, "k1_ok": True, "k1_leak": {"vu": False, "uv": False}, **st}
    run = S.Run(tmp_path, None, st, {"ppm": 0.0}, False, True, _FakeK1())
    return S.Attempt(run, S.Segment(p, 0, 600), 1), run.k1


def test_k1_follows_the_downlink_but_not_during_a_frame(tmp_path):
    a, k1 = _attempt(tmp_path)
    for now in range(100, 160):
        a.k1_step(now)
    assert k1.tuned[0] == pytest.approx(S.rx_freq(436_795_000, -4000), abs=20)
    assert len(k1.tuned) == 2 and 1000 <= k1.tuned[0] - k1.tuned[1] < 1060
    a.pending = {"kind": "frame", "n": 1, "id": 1, "t": 160}
    a.k1_step(240)
    a.pending, a.last_close = None, 241
    a.k1_step(242)
    assert len(k1.tuned) == 2
    a.k1_step(243)
    assert len(k1.tuned) == 3


def test_k1_is_not_used_when_it_hears_the_uplink_directly(tmp_path):
    assert _attempt(tmp_path, k1_leak={"vu": True, "uv": False})[0].k1 is None
    assert _attempt(tmp_path, k1_ok=False)[0].k1 is None


def test_frame_back_through_both_receivers_counts_once(tmp_path):
    a, k1 = _attempt(tmp_path)
    a.sent_at["DE N0CALL SO-50 1"] = (1, 100.0)
    for text in ("DE N0CALL SO-50 1", "DE N0CALL SO-50 1", "hello"):
        k1.events.put({"type": "msg", "from": "N0CALL-5", "to": "CQ", "id": 1, "text": text, "t": 102.0})
    a.k1_step(103)
    a.on_frame("DE N0CALL SO-50 1", F.Header(src_ssid=5), 101.9, 12.0, 300)
    assert [(r["n"], r["by"], r["since_queued_s"]) for r in a.repeats] == [(1, ["K1", "SDR"], 2.0)]
    assert a.n["other_frames"] == 1


def _sent(a, n, t):
    a.sent_at[f"DE N0CALL SO-50 {n}"] = (n, t)
    a.pending = {"kind": "frame", "n": n, "id": n, "t": t}
    a.close_pending("sent", t + 2)


@pytest.mark.parametrize("offset, leak, verdict", [
    (lambda doppler: 300 - doppler, False, "local"),        # stands still: comes from the ground
    (lambda doppler: 300, True, "satellite"),
    (None, False, "unsure"),
    (None, True, "local"),
])
def test_frame_decoded_by_the_sdr_alone_is_judged_by_its_doppler(tmp_path, offset, leak, verdict):
    a, _ = _attempt(tmp_path)
    a.leak = {"sdr": leak, "k1": False}
    for n, t in ((1, 200.0), (2, 300.0), (3, 400.0)):
        _sent(a, n, t)
        if offset or n == 2:
            doppler = S.rx_freq(436_795_000, a.p.rate_at(t + 1)) - 436_795_000
            a.rows.append({"t": t + 1, "snr_db": 15.0, "afc_hz": offset(doppler) if offset else 300})
    a.on_frame("DE N0CALL SO-50 2", F.Header(src_ssid=5), 301.0, 15.0, 300)
    a.judge()
    assert [r["verdict"] for r in a.repeats] == [verdict]


def test_only_seconds_we_did_not_send_in_count_as_heard(tmp_path):
    a, _ = _attempt(tmp_path)
    _sent(a, 1, 200.0)
    assert [t for t in range(190, 215) if a.ours({"t": float(t)})] == list(range(197, 204))
    a.pending = {"kind": "frame", "n": 2, "id": 2, "t": 300.0}
    a.close_pending("busy_failed", 315)         # never went out: somebody else was on
    assert not a.ours({"t": 310.0})


def _points(times, offset):
    """A 2 m pass with the Doppler shift falling about 27 Hz/s; offset(doppler, t) in Hz."""
    rate = {t: 55.0 * (t - 300) for t in times}
    return [(float(t), rate[t], offset(S.rx_freq(145_900_000, rate[t]) - 145_900_000, t)) for t in times]


SHORT = [t for start in (200, 230, 260, 290) for t in (start, start + 1)]


@pytest.mark.parametrize("times, offset, source", [
    (range(280, 297), lambda d, t: 400 + 40 * (-1) ** t, "satellite"),
    (range(280, 297), lambda d, t: 3000 - d + 40 * (-1) ** t, "ground"),
    (range(280, 284), lambda d, t: 400, "unclear"),                    # too short to tell
    (range(280, 297), lambda d, t: 400 + 900 * (-1) ** t, "unclear"),  # too unsteady to tell
    (SHORT, lambda d, t: 400, "satellite"),                            # only together do they tell
    (SHORT, lambda d, t: 3000 - d, "ground"),
])
def test_heard_signal_is_sorted_by_its_doppler(times, offset, source):
    points = _points(times, offset)
    got = S.sort_heard(145_900_000, points)
    assert {k: len(v) for k, v in got.items() if v} == {source: len(points)}


def test_satellite_and_ground_station_in_one_pass_are_kept_apart():
    points = (_points(range(200, 220), lambda d, t: 3000 - d)
              + _points(range(300, 330), lambda d, t: 400))
    got = S.sort_heard(145_900_000, points)
    assert (len(got["ground"]), len(got["satellite"]), len(got["unclear"])) == (20, 30, 0)


def test_nothing_heard():
    assert S.sort_heard(145_900_000, []) == {"satellite": [], "ground": [], "unclear": []}


def test_best_gain():
    def row(gain, noise_db, clip=0.0):
        return {"gain": gain, "noise_db": noise_db, "clip": clip}
    # quantization noise only at the low gain: 14 dB of desense at the high one still hears better
    assert S.best_gain([row(49.6, -38), row(25.4, -54)])["gain"] == 49.6
    # the transmitter's noise dominates at the high gain
    assert S.best_gain([row(49.6, -20), row(25.4, -54)])["gain"] == 25.4
    assert S.best_gain([row(49.6, -38, clip=0.3), row(25.4, -54)])["gain"] == 25.4
    assert S.best_gain([row(49.6, -10, clip=0.5), row(25.4, -12, clip=0.3)])["gain"] == 25.4


def test_voice_rms_ignores_tone_and_weak_carrier_noise():
    t = np.arange(2400) / 48000
    assert S.voice_rms((0.1 * np.sin(2 * np.pi * 67 * t)).astype(np.float32)) < S.BUSY_AUDIO_RMS
    assert S.voice_rms((0.3 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)) > 3 * S.BUSY_AUDIO_RMS
