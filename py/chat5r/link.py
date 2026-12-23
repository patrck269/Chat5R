"""Chat5R link layer (Python port of core/c5r_link.c): ACK/retry, PING/PONG, duplicates,
channel access, retry combining, shared clock. Driven by tick(ms); the owner supplies the
callbacks."""
import dataclasses
import random
import threading
import time

from . import frame as F
from . import huff

ACK_DELAY_MS = 250
ACK_WAIT_MS = 2500
MAX_RETRIES = 3
CLEAR_MS = 100
SLOT_MS = 50
DUP_N = 8
DUP_MS = 60000
# Broadcast PING: answers start at a random 50 ms step over 5.6 s so that a later starter
# hears the earlier carrier and defers; an answer that cannot start within 7 s is dropped so
# it ends inside the sender's 8 s window (a PONG is about 0.65 s on air).
BCAST_STEPS = 112
BCAST_ANSWER_MS = 7000
BCAST_WAIT_MS = 8000
TIME_TOL_MS = 5         # spec 4.1: adopt or answer beyond +-5 ms
HDR_TOL_MS = 10         # header time: answer a sender behind by more than this
HDR_WINDOW_MS = 2000    # header time: used within +-2 s (16 bits wrap at 65.536 s)
TIME_BOOT_MS = 30000    # send one TIME if none heard this long after start
RATE_MIN_MS = 20000     # learn the clock rate over at least this span
RATE_SPAN_MAX = 1 << 25  # 9.3 h: measure from a new base beyond (as the C core's 32-bit math)
RATE_MAX = 5243         # +-5000 ppm, in units of 2^-20 (as the C core)
RATE_Q_MAX = 409600     # 256 ms steps: the C product stays within 32 bits (29 h)
RPT_ANSWER_MS = 30000   # repeater mode: drop an ACK/PONG whose channel stays busy this long
ECHO_MS = 2000          # repeater mode: own frame heard back within this = echo (spec 4.2)
DAY_MS = 86400000

ST_ACK, ST_SENT, ST_PONG, ST_FAIL_NOACK, ST_FAIL_BUSY = range(1, 6)
STATUS_NAMES = {ST_ACK: "ack", ST_SENT: "sent", ST_PONG: "pong", ST_FAIL_NOACK: "NOACK", ST_FAIL_BUSY: "BUSY"}

O_IDLE, O_ACCESS, O_TX, O_WAIT, O_BACKOFF = range(5)


class LinkError(Exception):
    """BADCALL, TOOLONG or QFULL."""


def _mono_ms():
    return time.perf_counter() * 1000.0


def wall_tod(ms=_mono_ms):
    """Time-of-day source for Link(tod=...): the computer's local time of day in ms at local
    clock ms(), so a PC stamps its own clock into TIME frames (spec 4.1)."""
    def tod(local_ms):
        now = time.time()
        lt = time.localtime(now)
        return int((now + lt.tm_gmtoff) * 1000 + local_ms - ms()) % DAY_MS
    return tod


class Link:
    def __init__(self, call, ssid, tx, busy, on_msg, on_status, rng=None, combine=True,
                 ms=_mono_ms, txd_ms=300, on_synct=None, tod=None):
        """tx(frame_bytes) must eventually call tx_done(); busy() -> bool;
        on_msg(Header, text); on_status(status, id, call, ssid).
        ms() is the local clock in milliseconds (float); on_synct(shared_ms, Header) is
        called for every received header (spec 5, !SYNCT). tod(local_ms) -> ms since midnight
        for a station with a clock of its own (wall_tod); without it the time of day is
        learned from TIME frames (spec 4.1)."""
        self.call, self.ssid = call.upper(), ssid
        self._tx, self._busy, self._on_msg, self._on_status = tx, busy, on_msg, on_status
        self.rng = rng or random.Random()
        self.combine = combine
        self.ms, self.txd_ms, self._on_synct = ms, txd_ms, on_synct
        self.clock_ofs = 0          # shared time = local + clock_ofs + rate correction (mod 2^32)
        self.clock_synced = False
        self.tod = tod
        self.tod_rx = None          # (shared ms, ms of day) of the last time of day received
        self.anchor = 0             # local ms of the last TIME received
        self.base_local = 0         # local and shared ms the rate is measured from
        self.base_shared = 0
        self.rate = 0               # clock rate correction, units of 2^-20
        self.time_done = False      # a TIME was heard or sent: no start-up TIME
        self.tx_hdr = None          # header of the frame being transmitted (with its time)
        self.tx_payload = b""
        self.tx_ref = 0             # local ms of the end of sync of our last transmission
        self.rpt = False            # repeater mode (spec 4.2); use set_rpt()
        self.rpt_delay_ms = 0       # repeater delay D
        self.busylim_s = [10, 60]   # BUSY limit: simplex, repeater
        self.txd_mode = [txd_ms, 700]
        self.wait_start = 0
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
        self.lbt = [0, -1]  # listen before talk: clear ms, slot wait (-1 = not drawn)
        self.resp = None    # dict(due, hdr, sense: None | "bcast" | "rpt", limit, lbt)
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

    def time(self):
        """Queue a TIME frame to CQ (spec 4.1); returns its id."""
        with self.lock:
            self.time_done = True
            hdr, _ = F.make_time(self.call, self.ssid, 0, 0)
            return self._queue(hdr, b"")

    def clock(self, local_ms=None):
        """Shared time in ms (32-bit) now, or at local time local_ms."""
        t = int(round(self.ms() if local_ms is None else local_ms))
        dt = (t - self.anchor + (1 << 31)) % (1 << 32) - (1 << 31)
        q = max(-RATE_Q_MAX, min(RATE_Q_MAX, dt >> 8))  # 256 ms steps, as the C core
        return (t + self.clock_ofs + ((q * self.rate) >> 12)) & 0xFFFFFFFF

    def set_rpt(self, on):
        """Repeater mode on/off (spec 4.2); switches the lead-in."""
        with self.lock:
            self.rpt = bool(on)
            self.txd_ms = self.txd_mode[self.rpt]

    def set_txd(self, ms):
        with self.lock:
            self.txd_ms = self.txd_mode[self.rpt] = ms

    def _shared_at_rx(self, ref_ms):
        # through a repeater the receivers hear it D later (spec 4.1)
        return (self.clock(ref_ms) + (self.rpt_delay_ms if self.rpt else 0)) & 0xFFFFFFFF

    def _stamped(self, hdr, payload, ref_ms):
        """Frame for a reference instant at local ms ref_ms: the header time (spec 2.1) and, for
        TIME, the payload."""
        if hdr.type == F.T_TIME and not self.clock_synced:
            # sending a TIME synchronizes (spec 4.1); no rate yet, so shared = local + offset
            # holds at any instant and the rate can be measured from here
            ref = int(round(ref_ms))
            self.base_local, self.base_shared = ref & 0xFFFFFFFF, self.clock(ref)
            self.clock_synced = True
        t = self._shared_at_rx(ref_ms)
        if hdr.type == F.T_TIME:
            payload = F.time_payload(t, self.tod_at(t, ref_ms))
            hdr = dataclasses.replace(hdr, length=len(payload))
        self.tx_hdr = dataclasses.replace(hdr, time=t & 0xFFFF if self.clock_synced else None)
        self.tx_payload = payload
        return F.pad_tx(F.build(self.tx_hdr, payload))

    def tod_at(self, t, ref_ms):
        """Time of day in ms at shared time t (local ms ref_ms), or None if unknown."""
        if self.tod:
            return self.tod(ref_ms + (self.rpt_delay_ms if self.rpt else 0))
        if self.tod_rx:
            s0, m0 = self.tod_rx
            return ((t - s0) % (1 << 32) + m0) % DAY_MS
        return None

    def tx_stamp(self, ref_ms):
        """Called by the owner as late as possible before the first bit leaves, with the local
        ms of this transmission's end of sync on air. Returns the frame being sent rebuilt (same
        length) for that instant, or None if nothing is in flight."""
        with self.lock:
            self.tx_ref = ref_ms
            if not self.tx_active or self.tx_hdr is None:
                return None
            return self._stamped(self.tx_hdr, self.tx_payload, ref_ms)

    def busy_out(self):
        return self.state != O_IDLE

    def _start_access(self):
        self.state = O_ACCESS
        self.access_start = self.now
        self.lbt = [0, -1]

    def _lbt_step(self, lbt, ms):
        """One tick of listen before talk; True when the station may transmit now."""
        if self._busy():
            lbt[:] = [0, -1]
        elif lbt[1] < 0:
            lbt[0] += ms
            if lbt[0] >= CLEAR_MS:
                lbt[1] = self.rng.randrange(8) * SLOT_MS
        elif lbt[1] <= ms:
            return True
        else:
            lbt[1] -= ms
        return False

    def _busylim_ms(self):
        return self.busylim_s[self.rpt] * 1000

    def _finish(self, st, call, ssid):
        mid = self.out_hdr.msg_id
        self.state = O_IDLE
        self._on_status(st, mid, call, ssid)

    def _transmit(self, which, hdr, payload):
        self.tx_ref = self.ms() + self.txd_ms + F.PRE_SYNC_MS
        data = self._stamped(hdr, payload, self.tx_ref)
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
            if not h.ack_req and h.type != F.T_PING:  # TEXT to CQ, TIME
                self._finish(ST_SENT, h.dst, h.dst_ssid)
                return
            self.state = O_WAIT
            self.wait_start = self.now
            self.t = self.now + (BCAST_WAIT_MS if self._bcast(h) else ACK_WAIT_MS)

    def tick(self, ms):
        with self.lock:
            self.now += ms
            if self.tx_active:
                return
            if not self.time_done and self.now >= TIME_BOOT_MS and self.state == O_IDLE:
                self.time()
            r = self.resp
            # via a repeater a broadcast answer's window pauses while the channel is busy
            if r and r["sense"] == "bcast" and self.rpt and self._busy() and self.now < r["cap"]:
                r["limit"] += ms
            if r and self.now >= r["due"]:
                if r["sense"] is None:
                    self._transmit("resp", r["hdr"], b"")
                    return
                if self.now >= r["limit"]:
                    self.resp = None
                elif r["sense"] == "rpt":  # repeater tails and IDs: listen first (spec 4.2)
                    if self._lbt_step(r["lbt"], ms):
                        self._transmit("resp", r["hdr"], b"")
                        return
                elif self._busy():  # someone else is answering: try again after it
                    r["due"] = self.now + CLEAR_MS + self.rng.randrange(8) * SLOT_MS
                else:
                    self._transmit("resp", r["hdr"], b"")
                    return
            h = self.out_hdr
            if self.state == O_ACCESS:
                if self.now - self.access_start >= self._busylim_ms():
                    self._finish(ST_FAIL_BUSY, h.dst, h.dst_ssid)
                elif self._lbt_step(self.lbt, ms):
                    self._transmit("out", h, self.out_payload)
            elif self.state == O_WAIT:
                # via a repeater the wait counts from the end of channel activity (tails, IDs)
                if self.rpt and self._busy() and self.now - self.wait_start < self._busylim_ms():
                    self.t = self.now + (BCAST_WAIT_MS if self._bcast(h) else ACK_WAIT_MS)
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
        sense = "bcast" if self._bcast(rx) else "rpt" if self.rpt else None
        due = self.now + ACK_DELAY_MS
        limit = self.now + BCAST_ANSWER_MS
        if sense == "bcast":  # every station answers: spread the starts
            due += self.rng.randrange(BCAST_STEPS) * SLOT_MS
        else:
            limit = due + RPT_ANSWER_MS
        self.resp = {"due": due, "hdr": hdr, "sense": sense, "limit": limit, "lbt": [0, -1],
                     "cap": self.now + RPT_ANSWER_MS}

    def _respond_time(self, h):
        """Answer with our TIME, timed like a broadcast PING answer (spec 4.1)."""
        self._respond(F.T_TIME, F.Header(h.type, 0, False, 0, h.msg_id, h.src, h.src_ssid, "CQ", 0))
        self.resp["hdr"] = F.make_time(self.call, self.ssid, h.msg_id, 0)[0]

    def _clock_rx(self, h, ref_ms):
        """A synchronized sender's header time within +-2 s of our clock counts like a TIME
        frame (spec 4.1); TIME frames are handled with their payload."""
        if h.type == F.T_TIME or h.time is None:
            return
        ref = int(round(ref_ms))
        d = (h.time - self.clock(ref) + (1 << 15)) % (1 << 16) - (1 << 15)
        if abs(d) <= HDR_WINDOW_MS:  # 16 bits wrap at 65.536 s
            self._time_rx((self.clock(ref) + d) & 0xFFFFFFFF, h, ref_ms, HDR_TOL_MS)

    def _time_rx(self, t, h, ref_ms, answer_tol=TIME_TOL_MS):
        ref = int(round(ref_ms))
        d = (t - self.clock(ref) + (1 << 31)) % (1 << 32) - (1 << 31)
        since = (ref - self.anchor) & 0xFFFFFFFF
        span = (ref - self.base_local) & 0xFFFFFFFF
        # measure from a new base at the first sync, after a step no drift explains (above
        # 3900 ppm since the last TIME, + 20 ms), or past the 32-bit span
        rebase = not self.clock_synced or span > RATE_SPAN_MAX or d > (since >> 8) + 20
        # re-anchor at this reference instant (spec 4.1)
        self.clock_ofs = (self.clock(ref) - ref) & 0xFFFFFFFF
        self.anchor = ref & 0xFFFFFFFF
        # rate = the sender's time against our local clock since the base. A sender behind by
        # more than our own overshoot could explain (5 ms + 244 ppm since the last TIME)
        # teaches nothing: it may have restarted
        if not rebase and span >= RATE_MIN_MS and d >= -(TIME_TOL_MS + (since >> 12)):
            err = ((t - self.base_shared + (1 << 31)) % (1 << 32) - (1 << 31)) - span
            e = abs(err)
            r = RATE_MAX if e > span >> 8 else min(RATE_MAX, (e << 14) // (span >> 6))
            self.rate = -r if err < 0 else r  # in units of 2^-20, as the C core
        if d > TIME_TOL_MS:  # sender is ahead: adopt
            self.clock_ofs = (self.clock_ofs + d) & 0xFFFFFFFF
        elif d < -answer_tol:  # sender is behind: answer with ours, like a broadcast PING answer
            self._respond_time(h)
        if rebase:
            self.base_local = ref & 0xFFFFFFFF
            self.base_shared = (ref + self.clock_ofs) & 0xFFFFFFFF  # shared time at ref, as adopted
        self.clock_synced = True
        self.time_done = True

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

    def on_frame(self, data: bytes, ref_ms=None):
        """data = bytes after sync; ref_ms = local ms at its reference instant (end of sync)."""
        with self.lock:
            r = F.parse_header(data)
            if r is None:
                return
            h, hb, _ = r
            if ref_ms is None:
                ref_ms = self.ms()
            if self._on_synct:
                self._on_synct(self.clock(ref_ms), h)
            if h.src == self.call and h.src_ssid == self.ssid:
                # our own frame back through a slow repeater: measure its delay (spec 4.2)
                if (self.rpt and self.tx_hdr is not None and h.msg_id == self.tx_hdr.msg_id
                        and 0 <= ref_ms - self.tx_ref < ECHO_MS):
                    self.rpt_delay_ms = int(round(ref_ms - self.tx_ref))
                return
            self._clock_rx(h, ref_ms)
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
            if h.type not in (F.T_TEXT, F.T_TIME) or not h.length or len(data) < F.frame_len(h.length):
                return
            words = F.payload_words(data, h.length)
            payload = F.check_payload(hb, h.length, words)
            if h.type == F.T_TIME:
                if payload is not None and h.length in (4, 8):
                    t = int.from_bytes(payload[:4], "big")
                    self._time_rx(t, h, ref_ms)
                    if h.length == 8:  # learn the time of day (spec 4.1)
                        self.tod_rx = (t, int.from_bytes(payload[4:], "big") % DAY_MS)
                    elif (self.tod or self.tod_rx) and self.resp is None:
                        self._respond_time(h)  # teach it the time of day
                return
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
