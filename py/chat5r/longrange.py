"""Long range (spec 8): 8-tone FSK of the carrier, 40 symbols per second, decoded from I/Q.

The same steps as the radio's receiver (core/c5r_lr.c) with floating-point numbers. Receiver turns the
I/Q samples of one channel into messages; LongRange runs one on the RTL-SDR and starts it again
whenever the SDR disappears.
"""
import dataclasses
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
BAUD = 40                   # symbols per second, and Hz between neighbouring tones
CENTER_HZ = 1440            # the middle of the 8 tones above the channel's centre
SEARCH_HZ = 500             # carrier error searched
SNR_HZ = 2500.0             # SNR is given in this bandwidth
SYNC = np.array([0, 7, 3, 5, 1, 6, 2, 4, 7, 0, 5, 3])
LEN_SYMBOLS = 16
MIN_BYTES, MAX_BYTES = 10, 105          # before the CRC
_N = FS // BAUD
_BIN = 20                               # Hz per line of the spectrum, half a tone spacing
_SCORE_MIN = 380 / 16                   # sum over the sync, 12 = noise


@dataclasses.dataclass
class Frame:
    header: F.Header
    data: bytes             # the same message as the bytes after sync of a legacy frame
    payload: bytes
    offset_hz: float        # carrier against the tuned frequency
    snr_db: float           # in SNR_HZ
    end: int                # channel sample after the frame


# ---- message bytes ----

def pack(hdr, payload=b""):
    """Header and payload -> bytes before the CRC. Length and time are left out; so is the
    destination when it is CQ."""
    cq = hdr.dst == "CQ"
    out = bytes((hdr.type << 5 | hdr.enc << 3 | hdr.ack_req << 2 | cq << 1, hdr.msg_id & 0xFF,
                 hdr.src_ssid << 4 | hdr.dst_ssid)) + (F.call_encode(hdr.src) << 2).to_bytes(7, "big")
    if not cq:
        out += (F.call_encode(hdr.dst) << 2).to_bytes(7, "big")
    return out + payload


def unpack(b):
    """-> (Header, payload) or None"""
    cq = b[0] >> 1 & 1
    n = 10 if cq else 17
    if len(b) < n or b[0] & 1:
        return None
    try:
        src = F.call_decode(int.from_bytes(b[3:10], "big") >> 2)
        dst = "CQ" if cq else F.call_decode(int.from_bytes(b[10:17], "big") >> 2)
    except (IndexError, ValueError):
        return None
    return F.Header(b[0] >> 5, b[0] >> 3 & 3, bool(b[0] >> 2 & 1), len(b) - n, b[1], src, b[2] >> 4, dst, b[2] & 15), b[n:]


# ---- code ----

def coded_bits(n):
    return -(-((n + 2) * 8 + 6) * 2 // 3) * 3


def interleaver(nbits):
    """Channel bit p carries coded bit p * m mod nbits."""
    m = nbits * 25033 >> 16
    while np.gcd(m, nbits) != 1:
        m += 1
    return np.arange(nbits) * m % nbits


def length_bits(n):
    a, b = golay.encode(n * 29 & 0xFFF), ~golay.encode((n * 37 ^ 0x5A5) & 0xFFF)
    return np.array([v >> i & 1 for v in (a, b) for i in range(23, -1, -1)], np.uint8)


_LENGTHS = np.array([length_bits(n) for n in range(MIN_BYTES, MAX_BYTES + 1)]) * 2.0 - 1
_G = (0o171, 0o133)


def convolve(bits):
    reg = np.zeros(len(bits), int)
    for k in range(7):
        reg[k:] |= bits[:len(bits) - k].astype(int) << (6 - k)
    par = np.array([bin(i).count("1") & 1 for i in range(128)], np.uint8)
    return np.stack([par[reg & g] for g in _G], 1).reshape(-1)


def viterbi(soft, steps):
    """soft > 0 means bit 1"""
    s = np.arange(64)                           # new state: newest bit on top
    old = np.stack([(s << 1) & 63, (s << 1) & 63 | 1])
    reg = (s >> 5) << 6 | old
    par = np.array([bin(i).count("1") & 1 for i in range(128)]) * 2.0 - 1
    e = [par[reg & g] for g in _G]
    m = np.full(64, -1e9)
    m[0] = 0
    dec = np.zeros((steps, 64), np.uint8)
    for t in range(steps):
        c = m[old] + e[0] * soft[2 * t] + e[1] * soft[2 * t + 1]
        dec[t] = c[1] > c[0]
        m = c.max(0)
    st, out = 0, np.zeros(steps, np.uint8)
    for t in range(steps - 1, -1, -1):
        out[t] = st >> 5
        st = (st << 1) & 63 | dec[t, st]
    return out


def tones(data):
    """All symbols (0-7) of a message, sync included"""
    n = len(data)
    if not MIN_BYTES <= n <= MAX_BYTES:
        raise ValueError("message length")
    bits = np.unpackbits(np.frombuffer(data + F.crc16(data).to_bytes(2, "big") + b"\0", np.uint8))[:(n + 2) * 8 + 6]
    c = convolve(bits)
    nbits = coded_bits(n)
    c = np.concatenate([c, np.zeros(nbits - len(c), np.uint8)])[interleaver(nbits)].reshape(-1, 3)
    v = np.concatenate([length_bits(n).reshape(3, LEN_SYMBOLS).T, c]) @ (4, 2, 1)
    return np.concatenate([SYNC, v ^ v >> 1])


def airtime_s(n):
    """Seconds on the air of a message of n bytes before the CRC"""
    return (len(SYNC) + LEN_SYMBOLS + coded_bits(n) // 3) / BAUD


def modulate(data, fs=FS, offset_hz=0.0, clock_ppm=0.0):
    """I/Q of a whole message around the channel's centre"""
    t = tones(data)
    k = np.minimum((np.arange(int(len(t) * fs / BAUD * (1 + clock_ppm * 1e-6))) * BAUD / fs / (1 + clock_ppm * 1e-6)).astype(int),
                   len(t) - 1)
    return np.exp(2j * np.pi / fs * np.cumsum(CENTER_HZ + offset_hz + (t[k] - 3.5) * BAUD))


# ---- receiver ----

_VAL = np.arange(8) ^ np.arange(8) >> 1 ^ np.arange(8) >> 2                 # tone -> bits
_ONE = np.array([_VAL >> (2 - k) & 1 for k in range(3)], bool)
_SMAX = SEARCH_HZ // _BIN
_LO = (CENTER_HZ - 140) // _BIN - _SMAX                                     # first line used by the search
_LINES = 2 * _SMAX + 15


class Receiver:
    """feed() takes channel samples at FS and returns the messages completed by them."""

    def __init__(self):
        self.buf = np.zeros(0, np.complex64)
        self.n0 = 0                             # index of buf[0] in the stream
        self.srd = 0                            # next search window
        self.hist = np.zeros((48, _LINES))      # every quarter symbol, 1 = mean of the line
        self.filled = 0
        self.best = None
        self.state = "search"

    def feed(self, x):
        self.buf = np.concatenate([self.buf, np.asarray(x, np.complex64)])
        out = []
        while True:
            end = self.n0 + len(self.buf)
            if self.state != "data" and self.srd + _N <= end:
                self._search()
            elif self.state != "search" and int(self.at) + _N * 9 // 8 <= end:
                fr = self._symbol()
                if fr:
                    out.append(fr)
            else:
                break
        cut = int(min(self.srd, self.at if self.state != "search" else self.srd)) - 2 * _N - self.n0
        if cut > 0:
            self.buf = self.buf[cut:]
            self.n0 += cut
        return out

    def _window(self, at):
        a = int(round(at)) - self.n0
        return self.buf[max(a, 0):a + _N]

    def _search(self):
        a = np.abs(np.fft.fft(self._window(self.srd), FS // _BIN)[_LO:_LO + _LINES])
        a = a / (a.mean() + 1e-12)
        self.hist = np.roll(self.hist, -1, 0)
        # flat above 3.5 times the mean: a few strong tones must not look like a sync
        self.hist[-1] = np.where(a > 3.5, 3.5 + (a - 3.5) / 8, a)
        self.filled += 1
        if self.filled >= 48:
            offs = 2 * _SMAX + 1
            s = sum(self.hist[3 + 4 * k, 2 * SYNC[k]:2 * SYNC[k] + offs] for k in range(12))
            o = int(np.argmax(s))
            if s[o] >= _SCORE_MIN and (self.best is None or s[o] > self.best[0]):
                l, r = s[max(o - 1, 0)], s[min(o + 1, offs - 1)]
                self.best = (s[o], self.srd, (o - _SMAX + np.clip((r - l) / (2 * (2 * s[o] - l - r) + 1e-9), -.5, .5)) * _BIN)
                self.age = 0
            elif self.best and self.age < 6:
                self.age += 1
                if self.age == 6:
                    self.at, self.offset = float(self.best[1] + _N), self.best[2]
                    self.rate = 0.0
                    self.soft, self.amps = [], []
                    self.state = "length"
        self.srd += _N // 4

    def _tones_at(self, at):
        w = self._window(at)
        f = CENTER_HZ + self.offset + (np.arange(8) - 3.5) * BAUD
        return np.abs(np.exp(-2j * np.pi / FS * np.outer(f, np.arange(len(w)))) @ w)

    def _symbol(self):
        a = self._tones_at(self.at)
        top = int(np.argmax(a))
        self.amps.append(a)
        self.soft.append([(a[o].max() - a[~o].max()) / (a.sum() + 1e-12) for o in _ONE])
        e, l = (self._tones_at(self.at + d * _N / 8)[top] for d in (-1, 1))
        err = (l - e) / (l + e + 1e-12) * _N * 7 / 8            # follow the sender's clock
        self.rate += err / 512
        self.at += _N + err / 16 + self.rate
        n = len(self.soft)
        if n == LEN_SYMBOLS and self.state == "length":
            s = np.array(self.soft).T.reshape(-1)
            fit = _LENGTHS @ s
            if fit.max() < 0.65 * np.abs(s).sum():             # a real start at the limit: 0.71, noise: up to 0.64
                self.state, self.best = "search", None
                return None
            self.len = MIN_BYTES + int(np.argmax(fit))
            self.state = "data"
        elif self.state == "data" and n == LEN_SYMBOLS + coded_bits(self.len) // 3:
            return self._decode()
        elif self.state == "data" and (n - LEN_SYMBOLS) % 80 == 0:
            q = np.array(self.amps[-80:])
            if np.mean(q.max(1) / q.mean(1)) < 1.9:             # 2 s of noise: a false start
                self.state, self.best, self.filled = "search", None, 0
                self.srd = int(self.at)
        return None

    def _decode(self):
        self.state, self.best, self.filled = "search", None, 0
        self.srd = int(self.at)
        nbits, steps = coded_bits(self.len), (self.len + 2) * 8 + 6
        soft = np.zeros(nbits)
        soft[interleaver(nbits)] = np.array(self.soft[LEN_SYMBOLS:]).reshape(-1)
        b = np.packbits(viterbi(soft, steps)[:-6]).tobytes()
        if F.crc16(b[:-2]) != int.from_bytes(b[-2:], "big"):
            return None
        r = unpack(b[:-2])
        if r is None:
            return None
        e = np.array(self.amps) ** 2
        on = np.zeros(e.shape, bool)
        on[np.arange(len(e)), tones(b[:-2])[len(SYNC):]] = True
        n0 = np.median(e[~on]) / np.log(2)                      # exponentially distributed
        c = max(e[on].mean() / n0 - 1, 1e-3) * BAUD
        return Frame(r[0], F.build(*r), r[1], self.offset, float(10 * np.log10(c / SNR_HZ)), int(self.at))


def text_of(fr):
    """Text of a TEXT frame, or None"""
    if fr.header.type != F.T_TEXT:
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
