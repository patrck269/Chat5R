"""Device links for the Windows program. Both emit the same events through on_event(dict):

  {"type": "msg", "from": "N0CALL-5", "to": "N0CALL-0" | "CQ", "id": 7, "text": "..."}
      long-range messages (spec 8) also have "snr": dB in 2.5 kHz, "offset": Hz
  {"type": "queued", "id": 7, "to": "...", "text": "..."}     (text absent for ping)
  {"type": "ack" | "sent", "id": 7}
  {"type": "pong", "id": 7, "from": "N0CALL-5"}
  {"type": "fail", "id": 7, "reason": "NOACK" | "BUSY"}
  {"type": "synct", "ms": 123456, "from": "N0CALL-5", "id": 7}  (trace: shared ms at a frame's end of sync)
  {"type": "txref", "ms": 123456}       (soundcard: shared ms at the end of sync of our transmission)
  {"type": "sdr", "ok": true, "text": "..."}   (long-range receiver: receiving or not, and why)
  {"type": "log", "text": "..."}
"""
import collections
import queue
import threading
import time

import numpy as np
import serial

from . import frame as F
from . import link as L
from . import longrange as LR
from . import modem as M


def _tod():
    t = time.time()
    n = time.localtime(t)
    return (n.tm_hour * 3600 + n.tm_min * 60 + n.tm_sec + t % 1) * 1000


def _addr(call, ssid):
    return F.fmt_addr(call, ssid)


def _target(h):
    return "CQ" if F.call_encode(h.dst) == F.CQ else _addr(h.dst, h.dst_ssid)


def open_ptt(port):
    """Open a serial port with RTS/DTR held low from the start (RTS keys the Digirig)."""
    s = serial.Serial()
    s.port = port
    s.rts = False
    s.dtr = False
    s.open()
    return s


def find_audio_device(name, kind):
    import sounddevice as sd
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    apis = sd.query_hostapis()
    best = None
    for i, d in enumerate(sd.query_devices()):
        if name.lower() in d["name"].lower() and d[key] > 0:
            api = apis[d["hostapi"]]["name"]
            rank = {"Windows WASAPI": 0, "MME": 1, "Windows DirectSound": 2}.get(api, 3)
            if best is None or rank < best[0]:
                best = (rank, i)
    if best is None:
        raise RuntimeError(f"no {kind} audio device matching {name!r}")
    return best[1]


class _LinkEvents:
    """What the links with a Python link layer (self.link) share: its results as events, and the
    long-range receiver, whose frames go through the same link layer: address check, duplicate
    filter, ACK."""

    lr = None
    _lr_frame = None        # the long-range frame the link layer is handling

    @property
    def me(self):
        return _addr(self.link.call, self.link.ssid)

    def listen_long_range(self, freq_hz, gain):
        self.lr = LR.LongRange(freq_hz, self._on_long_range,
                               lambda ok, text: self.on_event({"type": "sdr", "ok": ok, "text": text}), gain)

    def _on_long_range(self, fr):
        with self.link.lock:
            self._lr_frame = fr
            self.link.on_frame(fr.data)
            self._lr_frame = None

    def _msg(self, h, text):
        ev = {"type": "msg", "from": _addr(h.src, h.src_ssid), "to": _target(h), "id": h.msg_id, "text": text}
        fr = self._lr_frame
        if fr:
            ev.update(snr=round(fr.snr_db, 1), offset=round(fr.offset_hz))
        self.on_event(ev)

    def _synct(self, ms, h):
        self.on_event({"type": "synct", "ms": ms, "from": _addr(h.src, h.src_ssid), "id": h.msg_id})

    def _status(self, st, mid, call, ssid):
        if st == L.ST_ACK:
            self.on_event({"type": "ack", "id": mid})
        elif st == L.ST_SENT:
            self.on_event({"type": "sent", "id": mid})
        elif st == L.ST_PONG:
            self.on_event({"type": "pong", "id": mid, "from": _addr(call, ssid)})
        else:
            self.on_event({"type": "fail", "id": mid, "reason": L.STATUS_NAMES[st]})

    def _tick_loop(self):
        last = time.monotonic()
        while self.running:
            time.sleep(0.01)
            t = time.monotonic()
            ms = int((t - last) * 1000)
            if ms:
                last += ms / 1000
                self.link.tick(ms)

    def clock(self):
        """(shared ms, synced)"""
        return self.link.clock(), self.link.clock_synced


class SdrLink(_LinkEvents):
    """Receive only: long-range messages from the RTL-SDR, no transmitter."""

    def __init__(self, call, ssid, on_event, freq_hz, gain):
        self.on_event = on_event
        # answers the link layer wants to send go nowhere
        self.link = L.Link(call, ssid, lambda data: self.link.tx_done(), lambda: False, self._msg,
                           self._status, on_synct=self._synct)
        self.link.time_done = True
        self.running = True
        threading.Thread(target=self._tick_loop, daemon=True).start()
        self.listen_long_range(freq_hz, gain)

    def _refuse(self, *args):
        raise L.LinkError("this station only receives")

    send = ping = clock_sync = _refuse

    def close(self):
        self.running = False
        self.lr.close()


class SoundcardLink(_LinkEvents):
    """Digirig (or any soundcard + RTS PTT) running the Python modem and link layer.

    Shared clock (spec 4.1): the local clock is time.perf_counter in ms. PortAudio reports the
    ADC time of every input buffer and the DAC time of every output buffer; with those, a
    received sync end is stamped from its sample position, and a transmission is started on a
    chosen output sample whose DAC time is known before the TIME payload is built.
    rx_delay_ms / tx_delay_ms are the radio's audio-path delays (air -> ADC, DAC -> air),
    measured on air (spec/phy-measurements.md)."""

    TX_MARGIN_S = 0.15  # schedule a transmission this far ahead of the buffer being filled

    def __init__(self, audio, ptt, call, ssid, on_event, txd_ms=300, tx_level=0.5,
                 busy_level=0.02, phy=M.DEFAULT_PHY, rx_delay_ms=54.7, tx_delay_ms=0.0,
                 repeater=False, busy_limit_s=None, repeater_delay_ms=0):
        import sounddevice as sd
        self.sd = sd
        self.on_event = on_event
        self.txd_ms = txd_ms
        self.tx_level = tx_level
        self.phy = phy
        self.rx_delay_ms, self.tx_delay_ms = rx_delay_ms, tx_delay_ms
        self.in_dev = find_audio_device(audio, "input")
        self.out_dev = find_audio_device(audio, "output")
        self.ptt = open_ptt(ptt) if ptt else None
        self.demod = M.Demodulator(phy)
        self.busy = M.BusyDetector(busy_level)
        self.transmitting = False
        self.rxq = queue.Queue()
        self._st_ofs = None     # perf_counter - PortAudio stream time, seconds (minimum seen)
        self._out_map = None    # (absolute output sample of the current block, its DAC time in local ms)
        self._out_n = 0
        self._play_at = 0
        self.link = L.Link(call, ssid, self._tx, lambda: self.busy.busy or self.transmitting,
                           self._msg, self._status, txd_ms=txd_ms, on_synct=self._synct,
                           tod=L.wall_tod())
        # repeater mode (spec 4.2): the PC cannot read the radio's split, so the user says so;
        # busy is input audio either way, so a repeater's silent hang carrier counts as clear
        self.link.set_rpt(repeater)
        if repeater:
            self.busy.tail = M.FS  # busy until 1 s after the last audio (spec 4.2)
        if busy_limit_s:
            self.link.busylim_s[self.link.rpt] = busy_limit_s
        self.link.rpt_delay_ms = repeater_delay_ms
        self.running = True
        self.stream = sd.InputStream(device=self.in_dev, samplerate=M.FS, channels=1, dtype="float32",
                                     blocksize=2400, callback=self._audio_cb)
        self.stream.start()
        # Opened here because WASAPI streams can't be started from the TX worker thread
        # (PortAudio host error). The callback plays self._play and silence between
        # transmissions; the worker hands it a buffer and waits for _played.
        self._play = None
        self._pos = 0
        self._played = threading.Event()
        self.out = sd.OutputStream(device=self.out_dev, samplerate=M.FS, channels=1, dtype="float32",
                                   callback=self._out_cb)
        self.out.start()
        threading.Thread(target=self._rx_loop, daemon=True).start()
        threading.Thread(target=self._tick_loop, daemon=True).start()

    def _stream_ms(self, st):
        """PortAudio stream time (s) -> local ms."""
        return (st + self._st_ofs) * 1000.0

    def _track(self, t):
        o = time.perf_counter() - t.currentTime  # callback runs a little after currentTime
        if self._st_ofs is None or o < self._st_ofs:
            self._st_ofs = o

    def _audio_cb(self, indata, frames, t, status):
        self._track(t)
        adc = t.inputBufferAdcTime or t.currentTime
        self.rxq.put((indata[:, 0].copy(), self._stream_ms(adc)))

    def _out_cb(self, outdata, frames, t, status):
        self._track(t)
        n0 = self._out_n
        self._out_map = (n0, self._stream_ms(t.outputBufferDacTime or t.currentTime))
        self._out_n += frames
        outdata.fill(0)
        p = self._play
        if p is None:
            return
        k = max(0, self._play_at - n0)  # first sample of the transmission in this block
        if k >= frames:
            return
        n = min(frames - k, len(p) - self._pos)
        outdata[k:k + n, 0] = p[self._pos:self._pos + n]
        self._pos += n
        if self._pos >= len(p):
            self._play = None
            self._played.set()

    def _rx_loop(self):
        demod, n, blocks = None, 0, collections.deque(maxlen=64)
        while self.running:
            x, adc_ms = self.rxq.get()
            if self.transmitting:
                continue
            if demod is not self.demod:  # new receiver after a transmission: sample count restarts
                demod, n = self.demod, 0
                blocks.clear()
            blocks.append((n, adc_ms))
            n += len(x)
            self.busy.feed(x)
            for data, first in demod.feed(x):
                end = first + (len(F.SYNC) * 8 - 1) * M.SPB  # end of the last sync bit
                b0, ms0 = next((b for b in reversed(blocks) if b[0] <= end), blocks[0])
                self.link.on_frame(data, ms0 + (end - b0) * 1000.0 / M.FS - self.rx_delay_ms)

    def _tx(self, data):
        threading.Thread(target=self._tx_thread, args=(data,), daemon=True).start()

    def _tx_thread(self, data):
        self.transmitting = True
        try:
            if self.ptt:
                self.ptt.rts = True
            time.sleep(0.05)
            # start on an output sample far enough ahead that it is not yet in a buffer;
            # its DAC time fixes the end of sync, so a TIME frame is stamped for exactly that
            n0, ms0 = self._out_map
            start = n0 + int(self.TX_MARGIN_S * M.FS)
            txd = self.link.txd_ms
            ref = ms0 + (start - n0) * 1000.0 / M.FS + txd + F.PRE_SYNC_MS + 1 / 3 + self.tx_delay_ms
            data = self.link.tx_stamp(ref) or data
            audio = M.modulate(data, txd, self.phy, self.tx_level)
            self.on_event({"type": "txref", "ms": self.link.clock(ref)})
            self._played.clear()
            self._pos = 0
            self._play_at = start
            self._play = audio
            self._played.wait(len(audio) / M.FS + 2)
            time.sleep(self.out.latency + 0.02)     # let the last buffer leave the soundcard
        finally:
            if self.ptt:
                self.ptt.rts = False
            time.sleep(0.02)
            self.demod = M.Demodulator(self.phy)
            self.busy.run = 0
            self.busy.busy = False
            self.transmitting = False
            self.link.tx_done()

    def clock_sync(self):
        mid = self.link.time()
        self.on_event({"type": "queued", "id": mid, "to": "CQ"})
        return mid

    def send(self, to, text):
        if to.upper() == "CQ":
            mid = self.link.send("CQ", 0, text)
        else:
            call, ssid = F.parse_addr(to)
            mid = self.link.send(call, ssid, text)
        self.on_event({"type": "queued", "id": mid, "to": to.upper(), "text": text})
        return mid

    def ping(self, to):
        call, ssid = F.parse_addr(to)
        mid = self.link.ping(call, ssid)
        self.on_event({"type": "queued", "id": mid, "to": to.upper()})
        return mid

    def close(self):
        self.running = False
        if self.lr:
            self.lr.close()
        self.stream.stop()
        self.stream.close()
        self.out.stop()
        self.out.close()
        if self.ptt:
            self.ptt.rts = False
            self.ptt.close()


class SerialLink:
    """A radio or ESP32 speaking the host line protocol."""

    def __init__(self, port, baud, on_event, call=None):
        self.on_event = on_event
        self.ser = serial.Serial()
        self.ser.port, self.ser.baudrate, self.ser.timeout = port, baud, 0.1
        self.ser.rts = False
        self.ser.dtr = True  # the K1/ESP32 USB CDC only sends while DTR is set
        self.ser.open()
        self.replies = queue.Queue()
        self.asking = threading.Lock()
        self.running = True
        self.me = "?"
        self.pending = {}
        threading.Thread(target=self._reader, daemon=True).start()
        try:
            info = self.command("!INFO", ("!INFO",))
        except OSError:     # no answer: release the port so that it can be opened again
            self.close()
            raise
        self.me = info.split()[-1] if info.startswith("!INFO") else "?"
        self.on_event({"type": "log", "text": info})
        if call and call.upper() != self.me:
            r = self.command(f"!ME {call}", ("!OK", "!ERR"))
            if r != "!OK":
                raise RuntimeError(f"device refused callsign {call}: {r}")
            self.me = call.upper()

    def _reader(self):
        buf = b""
        while self.running:
            try:
                chunk = self.ser.read(256)
            except serial.SerialException as e:
                self.on_event({"type": "log", "text": f"serial error: {e}"})
                return
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                i = raw.find(b"!")
                if i < 0:
                    continue
                line = raw[i:].rstrip(b"\r").decode("ascii", "replace")
                self._line(line)
            if len(buf) > 512:
                buf = buf[-200:]

    def _line(self, line):
        p = line.split(" ")
        kind = p[0]
        if kind == "!MSG" and len(p) >= 4:
            self.on_event({"type": "msg", "from": p[1], "to": p[2], "id": int(p[3]),
                           "text": line.split(" ", 4)[4] if len(p) > 4 else ""})
        elif kind in ("!ACK", "!SENT") and len(p) >= 2:
            self.on_event({"type": kind[1:].lower(), "id": int(p[1])})
        elif kind == "!PONG" and len(p) >= 3:
            self.on_event({"type": "pong", "id": int(p[1]), "from": p[2]})
        elif kind == "!FAIL" and len(p) >= 3:
            self.on_event({"type": "fail", "id": int(p[1]), "reason": p[2]})
        elif kind == "!SYNCT" and len(p) >= 4:
            self.on_event({"type": "synct", "ms": int(p[1]), "from": p[2], "id": int(p[3])})
        elif kind == "!TXREF" and len(p) >= 2:  # test builds: our transmission's end of sync
            self.on_event({"type": "txref", "ms": int(p[1])})
        elif kind in ("!PRX", "!PTXOK", "!VRN"):  # test builds: raw frames, vernier details
            self.on_event({"type": "log", "text": line})
        else:
            self.replies.put(line)

    def command(self, line, expect, timeout=3.0):
        with self.asking:
            while not self.replies.empty():
                self.replies.get_nowait()
            self.ser.write((line + "\n").encode("ascii"))
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                try:
                    r = self.replies.get(timeout=max(0.01, end - time.monotonic()))
                except queue.Empty:
                    break
                if r.startswith(expect):
                    return r
                self.on_event({"type": "log", "text": r})
            raise TimeoutError(f"no reply to {line!r}")

    def _queued(self, r, to, text):
        if r.startswith("!ERR"):
            raise L.LinkError(r.split()[-1])
        mid = int(r.split()[1])
        ev = {"type": "queued", "id": mid, "to": to.upper()}
        if text is not None:
            ev["text"] = text
        self.on_event(ev)
        return mid

    def send(self, to, text):
        if to.upper() == "CQ":
            r = self.command(f"!CQ {text}", ("!QUEUED", "!ERR"))
        else:
            r = self.command(f"!SEND {to} {text}", ("!QUEUED", "!ERR"))
        return self._queued(r, to, text)

    def ping(self, to):
        return self._queued(self.command(f"!PING {to}", ("!QUEUED", "!ERR")), to, None)

    def clock(self):
        """(shared ms, synced)"""
        p = self.command("!CLOCK", ("!CLOCK",)).split()
        return int(p[1]), p[2] == "1"

    def set_tod(self, tod=None):
        """Put the radio's time of day right, spec 4.1. tod() -> ms since local midnight. Returns (ms it was off, shortest
        round trip in ms), or None if the radio only takes it as it comes. Call it again after 30 s, 1, 2 and 3 minutes, then every 5."""
        tod = tod or _tod
        r = self.command("!CLOCK TOD", ("!CLOCK TOD", "!ERR"))
        if r.startswith("!ERR") or r.split()[2] == "-":
            self.command(f"!CLOCK TOD {int(tod())}", ("!OK",))
            if r.startswith("!ERR"):
                return None
        best = None
        for _ in range(8):
            t0, a = tod(), time.perf_counter()
            r = self.command("!CLOCK TOD", ("!CLOCK TOD",))
            trip = (time.perf_counter() - a) * 1000
            if best is None or trip < best[1]:
                best = ((t0 + trip / 2 - int(r.split()[2]) + 43200000) % 86400000 - 43200000, trip)
        self.command(f"!CLOCK BY {round(best[0])}", ("!OK",))
        return best

    def keep_time(self):
        """Our time of day on the radio, and through it on all stations, as long as this link is open"""
        def run():
            waits = iter((30, 30, 60, 60))
            while self.running:
                try:
                    if self.set_tod() is None:
                        return
                except (TimeoutError, OSError, ValueError, IndexError) as e:
                    self.on_event({"type": "log", "text": f"time of day not set: {e}"})
                end = time.monotonic() + next(waits, 300)
                while self.running and time.monotonic() < end:
                    time.sleep(0.5)
        threading.Thread(target=run, daemon=True).start()

    def clock_sync(self):
        return self._queued(self.command("!CLOCK SYNC", ("!QUEUED", "!ERR")), "CQ", None)

    def trace(self, on):
        self.command(f"!CLOCK TRACE {int(bool(on))}", ("!OK",))

    def raw(self, line):
        self.ser.write((line + "\n").encode("ascii"))

    def close(self):
        self.running = False
        time.sleep(0.15)
        self.ser.close()
