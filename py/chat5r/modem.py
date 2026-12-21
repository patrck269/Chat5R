"""Soundcard FFSK modem: 1200 baud, 1200/1800 Hz, 48 kHz mono float32."""
from dataclasses import dataclass

import numpy as np

from . import frame as F

FS = 48000
BAUD = 1200
SPB = FS // BAUD  # 40 samples per bit
SYNC_BITS = 32
SYNC_TOLERANCE = 4


@dataclass
class PhyConfig:
    """Physical-layer conventions (spec section 1, measured on air from BK4819/BK4829)."""
    one_hz: float = 1200.0      # tone for bit 1
    zero_hz: float = 1800.0     # tone for bit 0
    msb_first: bool = True
    preamble_byte: int = 0x55


DEFAULT_PHY = PhyConfig()


def bytes_to_bits(data: bytes, msb_first=True) -> np.ndarray:
    bits = np.unpackbits(np.frombuffer(bytes(data), dtype=np.uint8))
    if not msb_first:
        bits = bits.reshape(-1, 8)[:, ::-1].reshape(-1)
    return bits


def bits_to_bytes(bits, msb_first=True) -> bytes:
    b = np.asarray(bits, dtype=np.uint8).reshape(-1, 8)
    if not msb_first:
        b = b[:, ::-1]
    return np.packbits(b.reshape(-1)).tobytes()


def modulate_bits(bits, phy=DEFAULT_PHY, level=0.5, phase=0.0) -> np.ndarray:
    freqs = np.where(np.repeat(np.asarray(bits, dtype=np.uint8), SPB) == 1, phy.one_hz, phy.zero_hz)
    ph = phase + np.cumsum(2 * np.pi * freqs / FS)
    return (level * np.sin(ph)).astype(np.float32)


def tx_bits(after_sync: bytes, phy=DEFAULT_PHY, raw_sync=F.SYNC) -> np.ndarray:
    """Modulated part of a transmission: preamble, sync, frame, 10 ms tail."""
    alt = bytes_to_bits(bytes((phy.preamble_byte,)), phy.msb_first)
    pre = bytes_to_bits(bytes((phy.preamble_byte,)) * 16, phy.msb_first)
    body = bytes_to_bits(raw_sync + after_sync, phy.msb_first)
    tail = np.resize(alt, int(round(0.010 * BAUD)))
    return np.concatenate([pre, body, tail])


def modulate(after_sync: bytes, txd_ms=300, phy=DEFAULT_PHY, level=0.5, raw_sync=F.SYNC) -> np.ndarray:
    """Audio for one transmission: txd_ms of silence (unmodulated carrier lead-in), then data."""
    lead = np.zeros(int(round(txd_ms * FS / 1000)), dtype=np.float32)
    return np.concatenate([lead, modulate_bits(tx_bits(after_sync, phy, raw_sync), phy, level)])


def airtime_s(after_sync_len: int, txd_ms=0) -> float:
    """Seconds from preamble start to end of frame (plus lead-in if given)."""
    return (txd_ms / 1000) + (16 + 4 + after_sync_len) * 8 / BAUD


class Demodulator:
    """Streaming receiver. feed(samples) returns a list of (frame_bytes, start_sample).

    Coherent mix with 1200/1800 Hz quadrature references, 40-sample moving average, magnitude
    difference = soft bits sampled at bit ends. Sync search every 5 samples, <= 4 of 32 bits
    wrong; bit clock tracked by early/late comparison, +-1 sample per 8 bits.
    raw=True returns, for every sync, the 2 bytes before it followed by `raw_len` bytes after it,
    without parsing (probe mode).
    """

    def __init__(self, phy=DEFAULT_PHY, raw=False, raw_len=12, sync=F.SYNC, sync_tolerance=SYNC_TOLERANCE):
        self.phy = phy
        self.raw = raw
        self.raw_len = raw_len
        self.tol = sync_tolerance
        sbits = bytes_to_bits(sync, phy.msb_first).astype(np.int8)
        self.sync_sign = np.where(sbits == 1, 1.0, -1.0).astype(np.float32)
        self.sync_bits = sbits.astype(bool)
        self.n = 0  # absolute index of self.buf[0] in the input stream
        self.t = 0  # absolute sample count fed so far
        self.buf = np.zeros(0, dtype=np.float32)  # soft values
        self.raw_audio = np.zeros(0, dtype=np.float32)
        self.pos = 0  # next absolute sync-search position
        self.ph1 = 0.0
        self.ph0 = 0.0
        self.tail1 = np.zeros(0, dtype=np.complex64)
        self.tail0 = np.zeros(0, dtype=np.complex64)
        self.frame_end = 0

    def _soft(self, x: np.ndarray) -> np.ndarray:
        k = np.arange(len(x))
        w1 = 2 * np.pi * self.phy.one_hz / FS
        w0 = 2 * np.pi * self.phy.zero_hz / FS
        m1 = x * np.exp(-1j * (self.ph1 + w1 * k))
        m0 = x * np.exp(-1j * (self.ph0 + w0 * k))
        self.ph1 = (self.ph1 + w1 * len(x)) % (2 * np.pi)
        self.ph0 = (self.ph0 + w0 * len(x)) % (2 * np.pi)
        m1 = np.concatenate([self.tail1, m1])
        m0 = np.concatenate([self.tail0, m0])
        c1 = np.cumsum(np.concatenate([[0], m1]))
        c0 = np.cumsum(np.concatenate([[0], m0]))
        a1 = np.abs(c1[SPB:] - c1[:-SPB])
        a0 = np.abs(c0[SPB:] - c0[:-SPB])
        self.tail1 = m1[-(SPB - 1):] if len(m1) >= SPB - 1 else m1
        self.tail0 = m0[-(SPB - 1):] if len(m0) >= SPB - 1 else m0
        return ((a1 - a0) / SPB).astype(np.float32)

    def feed(self, x: np.ndarray):
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        if not len(x):
            return []
        first = self.t == 0
        soft = self._soft(x)
        if first:
            # the first SPB-1 outputs are missing; pad so index == input sample index
            soft = np.concatenate([np.zeros(SPB - 1, dtype=np.float32), soft])
        self.buf = np.concatenate([self.buf, soft])
        self.t += len(x)
        out = []
        while True:
            r = self._step()
            if r is None:
                break
            if r is not False:
                out.append(r)
        # drop old soft values (keep everything after the search position minus a margin)
        keep_from = max(0, self.pos - self.n - 20 * SPB)
        if keep_from:
            self.buf = self.buf[keep_from:]
            self.n += keep_from
        return out

    def _s(self, abs_idx):
        return self.buf[abs_idx - self.n]

    def _step(self):
        """Search for one sync from self.pos. None = need more samples; False = consumed."""
        need = SYNC_BITS * SPB
        end = self.n + len(self.buf)
        last_start = end - need - SPB  # leave room for the fine search (up to 3/4 bit later)
        if self.pos > last_start:
            return None
        starts = np.arange(self.pos, last_start + 1, 5)
        idx = (starts[:, None] + SPB * np.arange(SYNC_BITS)[None, :]) - self.n
        hard = self.buf[idx] > 0
        mism = np.count_nonzero(hard != self.sync_bits[None, :], axis=1)
        hits = np.nonzero(mism <= self.tol)[0]
        if not len(hits):
            self.pos = int(starts[-1]) + 5
            return False
        s0 = int(starts[hits[0]])
        # fine alignment: best correlation from just before the first hit to most of a bit after
        cand = np.arange(max(s0 - 5, self.n), s0 + 3 * SPB // 4)
        idx = (cand[:, None] + SPB * np.arange(SYNC_BITS)[None, :]) - self.n
        corr = (self.buf[idx] * self.sync_sign[None, :]).sum(axis=1)
        best = int(cand[int(np.argmax(corr))])
        r = self._read_frame(best + SYNC_BITS * SPB)
        if r is None:
            # not enough samples yet for the frame; retry this sync later
            self.pos = s0
            return None
        data, ok = r
        if ok:
            self.pos = self.frame_end
            return data, best
        self.pos = s0 + 5
        return False

    def _read_bytes(self, p, n):
        """Read n bytes with bit clock tracking starting at the sample of the first bit end."""
        end = self.n + len(self.buf)
        if p + n * 8 * SPB + 3 > end:
            return None
        bits = []
        for _ in range(n):
            for _ in range(8):
                bits.append(1 if self._s(p) > 0 else 0)
                p += SPB
            # early/late: compare magnitude a few samples before/after the bit-end samples
            e = l = 0.0
            q = p - 8 * SPB
            for k in range(8):
                e += abs(self._s(q + k * SPB - 3))
                l += abs(self._s(q + k * SPB + 3))
            if l > e * 1.05:
                p += 1
            elif e > l * 1.05:
                p -= 1
        return bits_to_bytes(bits, self.phy.msb_first), p

    def _read_frame(self, p):
        if self.raw:
            # 2 bytes before the sync (preamble phase) + raw_len bytes after it
            q = p - (SYNC_BITS + 16) * SPB
            pre = self._read_bytes(q, 2)[0] if q >= self.n else b"??"
            r = self._read_bytes(p, self.raw_len)
            if r is None:
                return None
            self.frame_end = r[1]
            return pre + r[0], True
        r = self._read_bytes(p, F.HEADER_SPAN)
        if r is None:
            return None
        head, p2 = r
        h = F.parse_header(head)
        if h is None:
            return b"", False
        rest = F.frame_len(h[0].length) - F.HEADER_SPAN
        if rest:
            r = self._read_bytes(p2, rest)
            if r is None:
                return None
            head += r[0]
            p2 = r[1]
        self.frame_end = p2
        return head, True


def decode_audio(x: np.ndarray, **kw):
    d = Demodulator(**kw)
    out = []
    step = 4800
    for i in range(0, len(x), step):
        out += d.feed(x[i:i + step])
    out += d.feed(np.zeros(SPB * 8 * (F.MAX_FRAME + 8), dtype=np.float32))
    return out


class BusyDetector:
    """Channel busy = input RMS above level for 50 ms; with tail_ms (repeater mode, spec 4.2)
    it stays busy that long after the audio stops, bridging pauses in speech and CW."""

    def __init__(self, level=0.02, hold_ms=50, tail_ms=0):
        self.level = level
        self.need = int(FS * hold_ms / 1000)
        self.tail = int(FS * tail_ms / 1000)
        self.left = 0
        self.run = 0
        self.busy = False

    def feed(self, x: np.ndarray):
        if not len(x):
            return
        rms = float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
        if rms > self.level:
            self.run += len(x)
        else:
            self.run = 0
        if self.run >= self.need:
            self.left = self.tail
            self.busy = True
        elif self.left > 0:
            self.left -= len(x)
            self.busy = True
        else:
            self.busy = False
