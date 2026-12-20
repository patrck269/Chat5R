"""Chat5R link layer (Python port of core/c5r_link.c): ACK/retry, PING/PONG, duplicates,
channel access, retry combining. Driven by tick(ms); the owner supplies the callbacks."""
import random
import threading

from . import frame as F
from . import huff

ACK_DELAY_MS = 250
ACK_WAIT_MS = 2500
MAX_RETRIES = 3
CLEAR_MS = 100
SLOT_MS = 50
ACCESS_LIMIT_MS = 10000
DUP_N = 8
DUP_MS = 60000
# Broadcast PING: answers start at a random 50 ms step over 5.6 s so that a later starter
# hears the earlier carrier and defers; an answer that cannot start within 7 s is dropped so
# it ends inside the sender's 8 s window (a PONG is about 0.65 s on air).
BCAST_STEPS = 112
BCAST_ANSWER_MS = 7000
BCAST_WAIT_MS = 8000

ST_ACK, ST_SENT, ST_PONG, ST_FAIL_NOACK, ST_FAIL_BUSY = range(1, 6)
STATUS_NAMES = {ST_ACK: "ack", ST_SENT: "sent", ST_PONG: "pong", ST_FAIL_NOACK: "NOACK", ST_FAIL_BUSY: "BUSY"}

O_IDLE, O_ACCESS, O_TX, O_WAIT, O_BACKOFF = range(5)


class LinkError(Exception):
    """BADCALL, TOOLONG or QFULL."""


class Link:
    def __init__(self, call, ssid, tx, busy, on_msg, on_status, rng=None, combine=True):
        """tx(frame_bytes) must eventually call tx_done(); busy() -> bool;
        on_msg(Header, text); on_status(status, id, call, ssid)."""
        self.call, self.ssid = call.upper(), ssid
        self._tx, self._busy, self._on_msg, self._on_status = tx, busy, on_msg, on_status
        self.rng = rng or random.Random()
        self.combine = combine
        self.lock = threading.RLock()
        self.now = 0
        self.next_id = self.rng.randrange(256)
        self.tx_active = None
        self.state = O_IDLE
        self.out_hdr = None
        self.out_payload = b""
        self.tries = 0
        self.t = 0
        self.access_start = 0
        self.clear_ms = 0
        self.slot_wait = -1
        self.resp = None  # (due, Header)
        self.dups = []  # (call, ssid, id, t)
        self.comb = None  # (key, words)

    # ---- sending ----
    def _queue(self, hdr, payload):
        if self.state != O_IDLE:
            raise LinkError("QFULL")
        hdr.msg_id = self.next_id
        self.next_id = (self.next_id + 1) & 0xFF
        self.out_hdr, self.out_payload = hdr, payload
        self.tries = 0
        self._start_access()
        return hdr.msg_id

    def send(self, dst, dst_ssid, text, allowed=(0, 1, 2)):
        with self.lock:
            try:
                F.call_encode(dst)
            except ValueError:
                raise LinkError("BADCALL") from None
            if self.state != O_IDLE:
                raise LinkError("QFULL")
            try:
                enc, payload = huff.encode(text, allowed)
            except ValueError:
                raise LinkError("TOOLONG") from None
            cq = F.call_encode(dst) == F.CQ
            hdr = F.Header(F.T_TEXT, enc, not cq, len(payload), 0, self.call, self.ssid,
                           dst.upper(), 0 if cq else dst_ssid)
            return self._queue(hdr, payload)

    def ping(self, dst, dst_ssid):
        """PING to CQ: every station answers; each PONG is reported, then ST_SENT."""
        with self.lock:
            try:
                cq = F.call_encode(dst) == F.CQ
            except ValueError:
                raise LinkError("BADCALL") from None
            if not 0 <= dst_ssid <= 15:
                raise LinkError("BADCALL")
            hdr = F.Header(F.T_PING, 0, False, 0, 0, self.call, self.ssid, dst.upper(),
                           0 if cq else dst_ssid)
            return self._queue(hdr, b"")

    def busy_out(self):
        return self.state != O_IDLE

    def _start_access(self):
        self.state = O_ACCESS
        self.access_start = self.now
        self.clear_ms = 0
        self.slot_wait = -1

    def _finish(self, st, call, ssid):
        mid = self.out_hdr.msg_id
        self.state = O_IDLE
        self._on_status(st, mid, call, ssid)

    def _transmit(self, which, hdr, payload):
        data = F.pad_tx(F.build(hdr, payload))
        self.tx_active = which
        if which == "out":
            self.state = O_TX
        else:
            self.resp = None
        self._tx(data)

    def tx_done(self):
        with self.lock:
            which, self.tx_active = self.tx_active, None
            if which != "out" or self.state != O_TX:
                return
            h = self.out_hdr
            if h.type == F.T_TEXT and not h.ack_req:
                self._finish(ST_SENT, h.dst, h.dst_ssid)
                return
            self.state = O_WAIT
            self.t = self.now + (BCAST_WAIT_MS if self._bcast(h) else ACK_WAIT_MS)

    def tick(self, ms):
        with self.lock:
            self.now += ms
            if self.tx_active:
                return
            if self.resp and self.now >= self.resp[0]:
                due, hdr, sense, limit = self.resp
                if not sense:
                    self._transmit("resp", hdr, b"")
                    return
                if self.now >= limit:
                    self.resp = None
                elif self._busy():  # someone else is answering: try again after it
                    self.resp = (self.now + CLEAR_MS + self.rng.randrange(8) * SLOT_MS, hdr, sense, limit)
                else:
                    self._transmit("resp", hdr, b"")
                    return
            h = self.out_hdr
            if self.state == O_ACCESS:
                if self.now - self.access_start >= ACCESS_LIMIT_MS:
                    self._finish(ST_FAIL_BUSY, h.dst, h.dst_ssid)
                elif self._busy():
                    self.clear_ms = 0
                    self.slot_wait = -1
                elif self.slot_wait < 0:
                    self.clear_ms += ms
                    if self.clear_ms >= CLEAR_MS:
                        self.slot_wait = self.rng.randrange(8) * SLOT_MS
                elif self.slot_wait <= ms:
                    self._transmit("out", h, self.out_payload)
                else:
                    self.slot_wait -= ms
            elif self.state == O_WAIT:
                if self.now >= self.t:
                    if h.type == F.T_TEXT and self.tries < MAX_RETRIES:
                        self.tries += 1
                        self.state = O_BACKOFF
                        self.t = self.now + 500 + self.rng.randrange(1001)
                    elif self._bcast(h):  # broadcast PING: answers already reported
                        self._finish(ST_SENT, "CQ", 0)
                    else:
                        self._finish(ST_FAIL_NOACK, h.dst, h.dst_ssid)
            elif self.state == O_BACKOFF:
                if self.now >= self.t:
                    self._start_access()

    # ---- receiving ----
    @staticmethod
    def _bcast(h):
        return F.call_encode(h.dst) == F.CQ

    def _respond(self, typ, rx):
        hdr = F.Header(typ, 0, False, 0, rx.msg_id, self.call, self.ssid, rx.src, rx.src_ssid)
        sense = self._bcast(rx)
        due = self.now + ACK_DELAY_MS
        if sense:  # every station answers: spread the starts
            due += self.rng.randrange(BCAST_STEPS) * SLOT_MS
        self.resp = (due, hdr, sense, self.now + BCAST_ANSWER_MS)

    def _dup(self, h):
        key = (h.src, h.src_ssid, h.msg_id)
        for c, s, i, t in self.dups:
            if (c, s, i) == key and self.now - t < DUP_MS:
                return True
        self.dups.append(key + (self.now,))
        del self.dups[:-DUP_N]
        return False

    def _from_peer(self, h):
        o = self.out_hdr
        return (h.src == o.dst and h.msg_id == o.msg_id and
                (o.dst_ssid == F.SSID_ANY or h.src_ssid == o.dst_ssid))

    def on_frame(self, data: bytes):
        with self.lock:
            r = F.parse_header(data)
            if r is None:
                return
            h, hb, _ = r
            if h.src == self.call and h.src_ssid == self.ssid:
                return
            directed = h.dst == self.call and h.dst_ssid in (self.ssid, F.SSID_ANY)
            if not directed and F.call_encode(h.dst) != F.CQ:
                return
            o = self.out_hdr
            if h.type == F.T_ACK:
                if (directed and o and o.type == F.T_TEXT and self.state in (O_WAIT, O_BACKOFF)
                        and self._from_peer(h)):
                    self._finish(ST_ACK, h.src, h.src_ssid)
                return
            if h.type == F.T_PONG:
                if not (directed and o and o.type == F.T_PING and self.state == O_WAIT):
                    return
                if self._bcast(o):  # broadcast: report each answer, keep listening
                    if h.msg_id == o.msg_id:
                        self._on_status(ST_PONG, o.msg_id, h.src, h.src_ssid)
                elif self._from_peer(h):
                    self._finish(ST_PONG, h.src, h.src_ssid)
                return
            if h.type == F.T_PING:  # directed, or CQ: everyone answers
                self._respond(F.T_PONG, h)
                return
            if h.type != F.T_TEXT or not h.length or len(data) < F.frame_len(h.length):
                return
            words = F.payload_words(data, h.length)
            payload = F.check_payload(hb, h.length, words)
            if payload is None:
                if not self.combine:
                    return
                key = (h.src, h.src_ssid, h.msg_id, h.length)
                if self.comb and self.comb[0] == key:
                    stored = self.comb[1]
                    merged = [w if w is not None else s for w, s in zip(words, stored)]
                    payload = F.check_payload(hb, h.length, merged)
                    if payload is None:
                        self.comb = (key, [s if s is not None else w for w, s in zip(words, stored)])
                        return
                    self.comb = None
                else:
                    self.comb = (key, words)
                    return
            try:
                text = huff.decode(h.enc, payload)
            except ValueError:
                return
            if directed and h.ack_req:
                self._respond(F.T_ACK, h)
            if not self._dup(h):
                self._on_msg(h, text)
