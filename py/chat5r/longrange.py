"""Long-range frames (spec 8): direct 2-FSK of the carrier at 1200 or 300 baud, decoded from I/Q.

Receiver turns I/Q samples of one channel into frames, both speeds side by side. The sync search
tolerates +-SEARCH_HZ of frequency error. Bits are detected over blocks of SPAN symbols without a
carrier reference (the transmitter keeps its phase continuous), and the Golay words of the
unchanged frame (spec 2) are decoded with soft decisions.

LongRange runs a Receiver on the RTL-SDR and starts it again whenever the SDR disappears.
"""
import dataclasses
import itertools
import queue
import threading
import time

import numpy as np

from . import frame as F
from . import golay
from . import huff
from .sdr import IQ_FS, Channel, IqSource

DECIM = 25
FS = IQ_FS // DECIM         # rate of the channel samples
NOISE_HZ = Channel(IQ_FS, DECIM).noise_hz
SEARCH_HZ = 2000
SNR_HZ = 2500.0             # SNR is given in this bandwidth
SPAN = 5                    # symbols per detection block (odd)
SPS = 8                     # samples per symbol in the detector
PREAMBLE = bytes([0x55]) * 16
LEAD_IN_MS = 100
_SEG = 6                    # symbols per coherent piece of the sync search
_KNOWN = 48                 # sync search pattern: the last 16 preamble bits and the sync word
_FALSE = 34.0               # sync search threshold: pieces' energy over noise (noise: mean 8)


@dataclasses.dataclass(frozen=True)
class Speed:
    baud: int
    spacing: float          # Hz between the two tones


SPEEDS = (Speed(1200, 1006.0), Speed(300, 254.0))


@dataclasses.dataclass
class Frame:
    header: F.Header
    data: bytes             # bytes after sync as normal receivers deliver them, errors corrected
    payload: object         # bytes, or None if it could not be read
    baud: int
    offset_hz: float        # carrier against the tuned frequency
    snr_db: float           # in SNR_HZ
    end: int                # channel sample after the frame


def bits_of(data):
    return np.unpackbits(np.frombuffer(data, np.uint8))


def modulate_bits(bits, speed, fs=FS, phase=0.0):
    """The chip's waveform: the frequency goes from one bit's tone to the next on a sine that
    runs from bit centre to bit centre."""
    a = 2.0 * np.asarray(bits) - 1
    n = int(round(len(a) * fs / speed.baud))
    t = (np.arange(n) + 0.5) * speed.baud / fs - 0.5
    k = np.floor(t).astype(int)
    w = np.sin(np.pi / 2 * (t - k)) ** 2
    f = a[np.clip(k, 0, len(a) - 1)] * (1 - w) + a[np.clip(k + 1, 0, len(a) - 1)] * w
    return np.exp(1j * (phase + np.cumsum(f) * np.pi * speed.spacing / fs))


def modulate(data, speed, fs=FS, offset_hz=0.0):
    """A whole transmission (lead-in, preamble, sync, data = bytes after sync) as I/Q."""
    x = np.concatenate([np.ones(int(LEAD_IN_MS * fs / 1000)),
                        modulate_bits(bits_of(PREAMBLE + F.SYNC + data), speed, fs)])
    return x * np.exp(2j * np.pi * offset_hz / fs * np.arange(len(x)))


def airtime_s(length, baud):
    """Seconds on the air for `length` bytes after sync (with fill), with the lead-in."""
    return LEAD_IN_MS / 1000 + (len(PREAMBLE) + len(F.SYNC) + length) * 8 / baud


class _Detector:
    """Everything precomputed for one speed."""

    def __init__(self, speed):
        self.speed = speed
        self.n = FS // speed.baud                   # channel samples per symbol
        self.hop = self.n // 4
        known = bits_of(PREAMBLE + F.SYNC)
        k0 = len(known) - _KNOWN
        w = modulate_bits(known, speed)[k0 * self.n:]
        self.known = np.conj(w).astype(np.complex64)
        self.step = speed.baud / 12.0               # coherent over _SEG symbols: a small loss
        nb = int(np.ceil(SEARCH_HZ / self.step))
        self.freqs = np.arange(-nb, nb + 1) * self.step
        self.seg = _SEG * self.n
        self.nseg = _KNOWN // _SEG
        t = np.arange(self.seg)
        rot = np.exp(-2j * np.pi / FS * self.freqs[:, None] * t)
        # one matrix per piece: samples -> frequencies
        self.bank = [(self.known[i * self.seg:(i + 1) * self.seg] * rot).T.astype(np.complex64)
                     for i in range(self.nseg)]
        pats = np.array(list(itertools.product((0, 1), repeat=SPAN + 2)), np.uint8)
        self.templates = np.array([modulate_bits(p, speed, speed.baud * SPS)[SPS:-SPS] for p in pats]).conj().T
        self.mid = pats[:, 1 + SPAN // 2].astype(bool)

    @property
    def span(self):
        return _KNOWN * self.n

    def search(self, x):
        """Scores [hops, frequencies]: energy of the pieces over the noise in one of them."""
        nh = (len(x) - self.span) // self.hop + 1
        view = np.lib.stride_tricks.sliding_window_view(x, self.seg)[::self.hop]
        per = self.seg // self.hop
        score = np.zeros((nh, len(self.freqs)), np.float32)
        for i, m in enumerate(self.bank):
            c = np.ascontiguousarray(view[i * per:i * per + nh]) @ m
            score += c.real ** 2 + c.imag ** 2
        e = np.concatenate([[0.0], np.cumsum(np.abs(x) ** 2, dtype=np.float64)])
        at = np.arange(nh) * self.hop
        mean = (e[at + self.span] - e[at]) / self.span + 1e-20
        return score / (self.seg * mean[:, None])

    def refine(self, x, start, freq):
        """-> (start, freq) of the known bits near a search hit: coherent over all of them."""
        best = (-1.0, start, freq)
        rot = np.exp(-2j * np.pi * freq / FS * np.arange(self.span))
        nfft = 512
        k = np.arange(-nfft // 8, nfft // 8 + 1)            # +- baud / 8
        for s in range(max(0, start - self.hop), min(len(x) - self.span, start + self.hop) + 1):
            c = (x[s:s + self.span] * self.known * rot).reshape(_KNOWN, self.n).sum(axis=1)
            p = np.abs(np.fft.fft(c, nfft))
            i = int(np.argmax(p[k]))
            a, b, d = p[k[i] - 1], p[k[i]], p[(k[i] + 1) % nfft]
            frac = 0.5 * (a - d) / (a - 2 * b + d - 1e-20)
            if b > best[0]:
                best = (float(b), s, freq + (k[i] + frac) * self.speed.baud / nfft)
        return best[1], best[2]

    def soft_bits(self, x, start, freq, nbits):
        """Log likelihood ratios (> 0: bit 0) of nbits symbols from sample `start`."""
        pad = SPAN // 2
        i0 = start - pad * self.n
        n = (nbits + 2 * pad) * self.n
        y = np.zeros(n, np.complex64)
        a, b = max(0, i0), min(len(x), i0 + n)
        y[a - i0:b - i0] = x[a:b]
        y *= np.exp(-2j * np.pi * freq / FS * np.arange(n))
        r = self.n // SPS
        y = y.reshape(-1, r).sum(axis=1)
        view = np.lib.stride_tricks.sliding_window_view(y, SPAN * SPS)[::SPS]
        m = np.abs(view @ self.templates)
        amp = np.median(m.max(axis=1)) / (SPAN * SPS)
        noise = max(float(np.mean(np.abs(y) ** 2)) - amp ** 2, 0.02 * amp ** 2)
        m *= 2 * amp / noise
        m -= 0.5 * np.log(np.maximum(m, 1))
        return np.logaddexp.reduce(m[:, ~self.mid], axis=1) - np.logaddexp.reduce(m[:, self.mid], axis=1)


_BOOK = None


def _codebook():
    global _BOOK
    if _BOOK is None:
        cws = np.array([golay.encode(d) for d in range(4096)], np.uint32)
        _BOOK = (1 - 2 * ((cws[:, None] >> np.arange(23, -1, -1, dtype=np.uint32)) & 1).astype(np.float32)).T
    return _BOOK


def soft_words(llr, offset):
    """Whitened, interleaved block at frame byte `offset` -> (best words, second best, margin)."""
    pn = bits_of(F.whiten(bytes(len(llr) // 8), offset))
    m = (llr * (1.0 - 2.0 * pn)).reshape(24, -1).T.astype(np.float32) @ _codebook()
    best = m.argmax(axis=1)
    i = np.arange(len(m))
    top = m[i, best].copy()
    m[i, best] = -np.inf
    second = m.argmax(axis=1)
    return best, second, top - m[i, second]


def _variants(words, second, margin, tries):
    """The best words, then with the least certain ones replaced one at a time."""
    yield [int(w) for w in words]
    for i in np.argsort(margin)[:tries]:
        w = [int(v) for v in words]
        w[i] = int(second[i])
        yield w


def decode_header(llr):
    """-> (Header, the 18 header bytes, corrected block) or None. Long-range frames carry no
    time (spec 8), which makes the header's check stronger."""
    for words in _variants(*soft_words(llr, 0), 4):
        block = F.whiten(F.interleave([golay.encode(w) for w in words]))
        r = F.parse_header(block)
        if r and r[0].time is None:
            return r[0], r[1], block
    return None


def decode_payload(llr, hdr, hb):
    """-> (payload, corrected block) or None"""
    for words in _variants(*soft_words(llr, F.HEADER_SPAN), 2):
        p = F.check_payload(hb, hdr.length, words)
        if p is not None:
            return p, F.whiten(F.interleave([golay.encode(w) for w in words]), F.HEADER_SPAN)
    return None


class Receiver:
    """Streaming: feed(I/Q at FS, tuned to the channel) -> frames completed so far."""

    KEEP = int(FS * (airtime_s(F.MAX_FRAME + 6, 300) + 1))

    def __init__(self, speeds=SPEEDS):
        self.det = [_Detector(s) for s in speeds]
        self.buf = np.zeros(0, np.complex64)
        self.n0 = 0                                 # stream index of buf[0]
        self.next = [0] * len(speeds)               # stream index of the next search window
        self.wait = []                              # hits whose frame is not complete yet
        self.done = []                              # (baud, first, last sample, freq) of decoded frames

    def feed(self, x):
        self.buf = np.concatenate([self.buf, np.asarray(x, np.complex64)])
        out = []
        for i, d in enumerate(self.det):
            self._search(i, d)
        for hit in list(self.wait):
            r = self._try(hit)
            if r is not False:
                self.wait.remove(hit)
                if r:
                    out.append(r)
        cut = len(self.buf) - self.KEEP
        if cut > 0:
            self.buf = self.buf[cut:]
            self.n0 += cut
        return out

    def _search(self, i, d):
        block = 2 * d.span
        while self.next[i] + block <= self.n0 + len(self.buf):
            a = self.next[i] - self.n0
            inner = (block - d.span) // d.hop
            s = d.search(self.buf[a:a + block])[:inner]      # the last hop opens the next block
            for _ in range(4):
                t, f = np.unravel_index(int(np.argmax(s)), s.shape)
                if s[t, f] < _FALSE:
                    break
                self._hit(d, self.next[i] + int(t) * d.hop, float(d.freqs[f]), float(s[t, f]))
                s[:, np.abs(d.freqs - d.freqs[f]) < 2 * d.speed.spacing] = 0
            self.next[i] += inner * d.hop

    def _hit(self, d, at, freq, score):
        """Keep the best hit of a neighbourhood: a strong signal also correlates off the peak."""
        near = 2 * d.speed.spacing
        for b, first, last, f in self.done:
            if b == d.speed.baud and first <= at < last and abs(f - freq) < near:
                return
        for h in self.wait:
            if h["d"] is d and abs(h["at"] - at) < d.span and abs(h["freq"] - freq) < near:
                if score > h["score"] and h["head"] is None:
                    h.update(at=at, freq=freq, score=score)
                return
        self.wait.append(dict(d=d, at=at, freq=freq, score=score, head=None))

    def _try(self, h):
        """False: needs more samples; None: not a frame; else the Frame."""
        d = h["d"]
        have = self.n0 + len(self.buf)
        guard = SPAN * d.n
        if h["head"] is None:
            # wait until no better hit can follow, and for the header
            if self.next[self.det.index(d)] < h["at"] + d.span or \
                    have < h["at"] + d.span + F.HEADER_CODED * 8 * d.n + guard:
                return False
            s, f = d.refine(self.buf, h["at"] - self.n0, h["freq"])
            r = decode_header(d.soft_bits(self.buf, s + d.span, f, F.HEADER_CODED * 8))
            if r is None:
                return None
            h.update(head=r, start=s + self.n0 + d.span, freq=f)
        hdr, hb, block = h["head"]
        nbits = F.frame_len(hdr.length) * 8
        end = h["start"] + nbits * d.n
        if have < end + guard:
            return False
        a = h["start"] - self.n0
        payload, data = b"", block
        if hdr.length:
            llr = d.soft_bits(self.buf, a + F.HEADER_CODED * 8 * d.n, h["freq"], nbits - F.HEADER_CODED * 8)
            r = decode_payload(llr, hdr, hb)
            payload = None
            if r:
                payload, data = r[0], block + r[1]
        self.done = [q for q in self.done if q[2] > self.n0] + [(d.speed.baud, h["at"] - d.span, end, h["freq"])]
        return Frame(hdr, data, payload, d.speed.baud, h["freq"], self._snr(d, a, h["freq"], data), end)

    def _snr(self, d, a, freq, data):
        """Against the frame's own waveform, coherent over 8 symbols; the rest is noise."""
        w = modulate_bits(bits_of(data), d.speed)
        m = 8 * d.n
        n = min(len(w), len(self.buf) - a) // m * m
        x = self.buf[a:a + n]
        c = x * np.conj(w[:n]) * np.exp(-2j * np.pi * freq / FS * np.arange(n))
        c = np.mean(np.abs(c.reshape(-1, m).mean(axis=1)) ** 2)
        p = np.mean(np.abs(x) ** 2)
        s = max((c - p / m) / (1 - 1 / m), 1e-12)
        return float(10 * np.log10(s / max(p - s, 1e-12) * NOISE_HZ / SNR_HZ))


def text_of(fr):
    """Text of a TEXT frame, or None"""
    if fr.payload is None or fr.header.type != F.T_TEXT:
        return None
    try:
        return huff.decode(fr.header.enc, fr.payload)
    except ValueError:
        return None


def decode_iq(blocks, offset_hz=0.0):
    """Frames in I/Q blocks at IQ_FS whose channel lies offset_hz from the centre."""
    ch, rx = Channel(IQ_FS, DECIM), Receiver()
    for x in blocks:
        yield from rx.feed(ch.process(x, offset_hz))
    yield from rx.feed(np.zeros(FS, np.complex64))


class LongRange:
    """Live receiver. on_frame(Frame) and on_state(receiving, text) are called from its thread."""

    TUNE_BELOW = 60_000     # the SDR's own DC spike stays out of the channel
    RETRY_S = 5.0
    STALL_S = 3.0

    def __init__(self, freq_hz, on_frame, on_state, gain=40.2, source=IqSource):
        self.freq, self.on_frame, self.on_state = freq_hz, on_frame, on_state
        self.gain, self.source = gain, source
        self.listening = False
        self.running = True
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        told = False
        while self.running:
            why = self._listen()
            if not self.running:
                return
            if self.listening or not told:
                self.on_state(False, f"{why}; trying again every {self.RETRY_S:g} s")
                told = True
            self.listening = False
            self._stop.wait(self.RETRY_S)

    def _listen(self):
        """Receive until the SDR fails; returns why."""
        q = queue.Queue()
        try:
            src = self.source(self.freq - self.TUNE_BELOW, lambda x, clip: q.put((x, clip)), self.gain)
        except (OSError, RuntimeError) as e:
            return f"SDR not available ({e})"
        try:
            ch, rx = Channel(IQ_FS, DECIM), Receiver()
            warned = None
            while self.running:
                try:
                    x, clip = q.get(timeout=self.STALL_S)
                except queue.Empty:
                    return "the SDR stopped sending"
                if x is None:
                    return "the SDR was unplugged or taken" if self.listening else \
                        "SDR not available (not plugged in, or used by another program)"
                if not self.listening:
                    self.listening = True
                    self.on_state(True, f"listening on {self.freq / 1e6:.3f} MHz")
                if clip > 0.02 and (warned is None or time.monotonic() - warned > 60):
                    warned = time.monotonic()
                    self.on_state(True, "the SDR is overloaded, use a lower --lr-gain")
                for fr in rx.feed(ch.process(x, self.TUNE_BELOW)):
                    self.on_frame(fr)
            return "closed"
        finally:
            src.close()

    def close(self):
        self.running = False
        self._stop.set()
        self.thread.join(timeout=5)
