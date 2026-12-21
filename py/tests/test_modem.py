import numpy as np

from chat5r import cli
from chat5r import frame as F
from chat5r import huff
from chat5r import modem as M

TEXT44 = "The quick brown fox jumps over the lazy dog."


def _frame(text=TEXT44, mid=7):
    hdr, payload = F.make_text("N0CALL", 0, "N0CALL", 5, mid, text)
    return hdr, payload, F.build(hdr, payload)


def _pad(x, rng, before=None):
    before = rng.integers(0, M.FS // 10) if before is None else before
    return np.concatenate([np.zeros(before, np.float32), x, np.zeros(M.FS // 10, np.float32)])


def test_airtime_44_chars():
    assert len(TEXT44) == 44
    _, _, data = _frame()
    data = F.pad_tx(data)
    t = M.airtime_s(len(data))
    assert t < 1.0, t
    # and the modulated audio matches: everything except the lead-in and 10 ms tail
    x = M.modulate(data, txd_ms=0)
    assert abs(len(x) / M.FS - 0.010 - t) < 1e-3


def test_wav_round_trip(tmp_path):
    out = tmp_path / "f.wav"
    cli.main(["wav-encode", "--out", str(out), "--src", "N0CALL-0", "--dst", "N0CALL-5",
              "--id", "9", "--text", TEXT44])
    x = cli.wav_read(str(out))
    found = M.decode_audio(x)
    assert len(found) == 1
    hdr, payload = F.parse(found[0][0])
    assert hdr.msg_id == 9 and huff.decode(hdr.enc, payload) == TEXT44


def test_back_to_back_frames_and_offsets():
    rng = np.random.default_rng(5)
    parts = []
    want = []
    for i in range(5):
        hdr, payload, data = _frame(f"message {i} " + "x" * (i * 15), i)
        parts.append(_pad(M.modulate(data, 100), rng))
        want.append(i)
    got = [F.parse(d)[0].msg_id for d, _ in M.decode_audio(np.concatenate(parts))]
    assert got == want


def test_clock_offset_tolerance():
    """Receiver soundcard running 200 ppm off from the transmitter."""
    _, payload, data = _frame()
    x = M.modulate(data, 100)
    t = np.arange(0, len(x) * (1 + 200e-6)) / (1 + 200e-6)
    y = np.interp(t, np.arange(len(x)), x).astype(np.float32)
    found = M.decode_audio(_pad(y, np.random.default_rng(1), 1234))
    assert len(found) == 1 and F.parse(found[0][0])[1] == payload


def _raw_ber(sigma, rng, nbits=20000):
    bits = rng.integers(0, 2, nbits)
    x = M.modulate_bits(bits) + rng.normal(0, sigma, nbits * M.SPB).astype(np.float32)
    d = M.Demodulator()
    soft = d._soft(x)  # index j = window ending at input sample j + SPB - 1
    ends = np.arange(nbits) * M.SPB  # window for bit k ends at sample k*SPB + SPB-1 -> soft[k*SPB]
    hard = (soft[ends] > 0).astype(int)
    return np.mean(hard != bits)


def test_noise_2pct_ber():
    rng = np.random.default_rng(42)
    lo, hi = 0.1, 3.0
    for _ in range(14):
        mid = (lo + hi) / 2
        if _raw_ber(mid, rng) < 0.02:
            lo = mid
        else:
            hi = mid
    sigma = (lo + hi) / 2
    ber = _raw_ber(sigma, rng, 60000)
    assert 0.015 < ber < 0.025, ber

    hdr, payload, data = _frame()
    clean = M.modulate(data, 100)
    ok = 0
    for i in range(200):
        x = _pad(clean, rng)
        x = x + rng.normal(0, sigma, len(x)).astype(np.float32)
        found = M.decode_audio(x)
        if any(F.parse(d) == (hdr, payload) for d, _ in found):
            ok += 1
    assert ok >= 180, f"{ok}/200 frames decoded at raw BER {ber:.3f}"


def test_noise_only_no_frames():
    rng = np.random.default_rng(3)
    x = rng.normal(0, 0.3, M.FS * 10).astype(np.float32)
    assert M.decode_audio(x) == []


def test_busy_detector():
    b = M.BusyDetector(0.02)
    b.feed(np.zeros(4800, np.float32))
    assert not b.busy
    tone = M.modulate_bits([1, 0] * 60)  # 100 ms
    b.feed(tone[:1200])
    assert not b.busy  # 25 ms
    b.feed(tone[1200:2400])
    assert b.busy  # 50 ms


def test_busy_detector_tail_bridges_gaps():
    """Repeater mode (spec 4.2): busy until 1 s after the audio, across a CW word gap."""
    b = M.BusyDetector(0.02, tail_ms=1000)
    tone = M.modulate_bits([1, 0] * 120)  # 200 ms
    for k in range(0, len(tone), 480):
        b.feed(tone[k:k + 480])
    gap = np.zeros(480, np.float32)  # 10 ms blocks
    for _ in range(70):  # a 700 ms word gap
        b.feed(gap)
    assert b.busy
    for _ in range(40):
        b.feed(gap)
    assert not b.busy  # 1.1 s of quiet
