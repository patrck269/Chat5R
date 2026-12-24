import numpy as np
import pytest

from chat5r import frame as F
from chat5r import modem as M
from chat5r.sdr import IQ_FS, FmChannel

BLOCK = 12000


def _noise(rng, n, snr_db):
    """Complex noise snr_db below a unit carrier in 16 kHz."""
    p = 10 ** (-snr_db / 10) * IQ_FS / 16000
    return (rng.normal(size=n) + 1j * rng.normal(size=n)) * np.sqrt(p / 2)


def _signal():
    """One frame on a carrier that slides from +41 to +39 kHz -> (frame, I/Q, offset per sample)"""
    data = F.build(*F.make_text("N0CALL", 0, "N0CALL", 5, 7, "The quick brown fox jumps over the lazy dog."))
    a = M.modulate(F.pad_tx(data), txd_ms=100)
    n = len(a) * IQ_FS // M.FS
    audio = np.interp(np.arange(n) * M.FS / IQ_FS, np.arange(len(a)), a)
    offset = np.linspace(41000, 39000, n)
    carrier = np.exp(2j * np.pi * np.cumsum(offset + audio * 6000) / IQ_FS)
    gap = IQ_FS // 5
    x = np.concatenate([np.zeros(gap), carrier, np.zeros(gap)])
    x = x + _noise(np.random.default_rng(1), len(x), 20)
    return data, x.astype(np.complex64), np.pad(offset, gap, mode="edge")


def _run(x, offset):
    ch = FmChannel()
    return np.concatenate([ch.process(x[i:i + BLOCK], offset[min(i + BLOCK // 2, len(x) - 1)])[0]
                           for i in range(0, len(x), BLOCK)])


def test_fm_channel_follows_offset_and_decodes():
    data, x, offset = _signal()
    assert [d for d, _ in M.decode_audio(_run(x, offset))] == [data]


def test_fm_channel_rejects_other_frequency():
    _, x, offset = _signal()
    assert M.decode_audio(_run(x, np.full_like(offset, 65000))) == []


def test_fm_channel_block_size_does_not_matter():
    _, x, _ = _signal()
    whole, parts = FmChannel(), FmChannel()
    a = whole.process(x[:30000], 40000)[0]
    cuts = [0, 1, 1, 4, 777, 12001, 30000]
    b = np.concatenate([parts.process(x[i:j], 40000)[0] for i, j in zip(cuts, cuts[1:])])
    assert len(a) == len(b) == 6000
    assert np.allclose(a, b, atol=1e-2)


def test_power_ratio():
    n = IQ_FS
    x = np.exp(2j * np.pi * 40000 * np.arange(n) / IQ_FS) + _noise(np.random.default_rng(1), n, 10)
    p = [FmChannel().process(x, f)[1] for f in (40000, -40000)]
    assert 10 * np.log10(p[0] / p[1]) == pytest.approx(10.4, abs=1.5)
