"""Device links for the Windows program. Both emit the same events through on_event(dict):

  {"type": "msg", "from": "N0CALL-5", "to": "N0CALL-0" | "CQ", "id": 7, "text": "..."}
  {"type": "queued", "id": 7, "to": "...", "text": "..."}     (text absent for ping)
  {"type": "ack" | "sent", "id": 7}
  {"type": "pong", "id": 7, "from": "N0CALL-5"}
  {"type": "fail", "id": 7, "reason": "NOACK" | "BUSY"}
  {"type": "log", "text": "..."}
"""
import queue
import threading
import time

import numpy as np
import serial

from . import frame as F
from . import link as L
from . import modem as M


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


class SoundcardLink:
    """Digirig (or any soundcard + RTS PTT) running the Python modem and link layer."""

    def __init__(self, audio, ptt, call, ssid, on_event, txd_ms=300, tx_level=0.5,
                 busy_level=0.02, phy=M.DEFAULT_PHY):
        import sounddevice as sd
        self.sd = sd
        self.on_event = on_event
        self.txd_ms = txd_ms
        self.tx_level = tx_level
        self.phy = phy
        self.in_dev = find_audio_device(audio, "input")
        self.out_dev = find_audio_device(audio, "output")
        self.ptt = open_ptt(ptt) if ptt else None
        self.demod = M.Demodulator(phy)
        self.busy = M.BusyDetector(busy_level)
        self.transmitting = False
        self.rxq = queue.Queue()
        self.link = L.Link(call, ssid, self._tx, lambda: self.busy.busy or self.transmitting,
                           self._msg, self._status)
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

    @property
    def me(self):
        return _addr(self.link.call, self.link.ssid)

    def _audio_cb(self, indata, frames, t, status):
        self.rxq.put(indata[:, 0].copy())

    def _out_cb(self, outdata, frames, t, status):
        p = self._play
        if p is None:
            outdata.fill(0)
            return
        n = min(frames, len(p) - self._pos)
        outdata[:n, 0] = p[self._pos:self._pos + n]
        outdata[n:] = 0
        self._pos += n
        if self._pos >= len(p):
            self._play = None
            self._played.set()

    def _rx_loop(self):
        while self.running:
            x = self.rxq.get()
            if self.transmitting:
                continue
            self.busy.feed(x)
            for data, _ in self.demod.feed(x):
                self.link.on_frame(data)

    def _tick_loop(self):
        last = time.monotonic()
        while self.running:
            time.sleep(0.01)
            t = time.monotonic()
            ms = int((t - last) * 1000)
            if ms:
                last += ms / 1000
                self.link.tick(ms)

    def _tx(self, data):
        threading.Thread(target=self._tx_thread, args=(data,), daemon=True).start()

    def _tx_thread(self, data):
        audio = M.modulate(data, self.txd_ms, self.phy, self.tx_level)
        self.transmitting = True
        try:
            if self.ptt:
                self.ptt.rts = True
            time.sleep(0.05)
            self._played.clear()
            self._pos = 0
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

    def _msg(self, h, text):
        self.on_event({"type": "msg", "from": _addr(h.src, h.src_ssid), "to": _target(h),
                       "id": h.msg_id, "text": text})

    def _status(self, st, mid, call, ssid):
        if st == L.ST_ACK:
            self.on_event({"type": "ack", "id": mid})
        elif st == L.ST_SENT:
            self.on_event({"type": "sent", "id": mid})
        elif st == L.ST_PONG:
            self.on_event({"type": "pong", "id": mid, "from": _addr(call, ssid)})
        else:
            self.on_event({"type": "fail", "id": mid, "reason": L.STATUS_NAMES[st]})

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
        self.running = True
        self.me = "?"
        self.pending = {}
        threading.Thread(target=self._reader, daemon=True).start()
        info = self.command("!INFO", ("!INFO",))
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
        elif kind.startswith("!P") and kind in ("!PRX", "!PTXOK"):
            self.on_event({"type": "log", "text": line})
        else:
            self.replies.put(line)

    def command(self, line, expect, timeout=3.0):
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

    def raw(self, line):
        self.ser.write((line + "\n").encode("ascii"))

    def close(self):
        self.running = False
        time.sleep(0.15)
        self.ser.close()
