"""Software FM repeater for Chat5R repeater-mode tests (spec 4.2): the RTL-SDR receives the
input frequency, the PC retransmits through the Digirig + KT-8900D on the KT's frequency
(set on the radio; the PC cannot tune it). Radios on a split channel (RX = KT frequency,
TX = input) then run in repeater mode.

  python tools/sw_repeater.py --input 146430000 --delay 0 --hang 3000 --beep --id-prob 0.3
  python tools/sw_repeater.py --input 146430000 --probe       carrier-detector levels only

- Delay: input samples are mapped to time by the earliest arrival seen for their position
  (rtl_fm delivers in bursts); the output callback plays the input exactly `--delay` ms behind
  that, so the delay is fixed, plus a constant pipeline delay (measure it: spec 4.2 echo).
- Carrier: without one the FM discriminator outputs wideband noise, so carrier = little
  energy above 6 kHz. The relay is muted without carrier, like a real repeater.
- Tail: after the input carrier drops, the transmitter hangs `--hang` ms (silent), optionally
  with a courtesy beep; an ID (CW "DE <callsign>/R", or --id-wav) follows at random
  (--id-prob), after chosen transmissions (--id-after 1,4), and at least every 10 minutes.
- --inject-every S: when the channel is idle, the repeater sends a Chat5R CQ frame of its own
  (source <callsign>-15) every S seconds. Every receiver hears it at the same instant, so the
  receivers' !SYNCT stamps of it show directly how well their shared clocks agree.
Events go to build/repeater-log.jsonl. Ctrl+C stops; the repeater identifies before exit.
"""
import argparse
import collections
import json
import pathlib
import random
import sys
import threading
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
from chat5r import frame as F  # noqa: E402
from chat5r import modem as M  # noqa: E402
from chat5r.config import callsign  # noqa: E402
from chat5r.links import find_audio_device, open_ptt  # noqa: E402
from chat5r.sdr import SdrSource  # noqa: E402

FS = M.FS
BLK = FS // 100                  # 10 ms carrier-detect blocks
RING_S = 30
LOG = ROOT / "build" / "repeater-log.jsonl"
MORSE = {"A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.",
         "H": "....", "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.",
         "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-",
         "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..", "0": "-----",
         "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....", "6": "-....",
         "7": "--...", "8": "---..", "9": "----.", "/": "-..-.", "-": "-....-"}


def cw(text, wpm, hz=800, level=0.4):
    dot = 1.2 / wpm
    out = []
    t = np.arange(int(dot * FS)) / FS
    tone = level * np.sin(2 * np.pi * hz * t)
    gap = np.zeros(len(t))
    for word in text.upper().split():
        for ch in word:
            for sym in MORSE.get(ch, ""):
                out += [tone] * (1 if sym == "." else 3) + [gap]
            out += [gap] * 2
        out += [gap] * 4
    return np.concatenate(out).astype(np.float32)


def hf_level(x):
    """RMS of the first difference: weights high frequencies, where only noise lives."""
    return float(np.sqrt(np.mean(np.diff(x) ** 2)))


class Repeater:
    def __init__(self, a):
        self.a = a
        self.ring = np.zeros(RING_S * FS, np.float32)
        self.car = np.zeros(RING_S * FS // BLK, bool)   # carrier per 10 ms block
        self.n = 0                                        # input samples received
        self.base = None                                  # ms: time of input sample 0 (earliest arrival)
        self.arrivals = collections.deque(maxlen=400)
        self.pend = np.zeros(0, np.float32)
        self.active = False
        self.tx_count = 0
        self.extra = []                                   # [start_ms, audio, next index] beeps, IDs, frames
        self.key_until = 0.0                              # output ms the transmitter stays keyed
        self.last_id = time.perf_counter() * 1000
        self.lock = threading.Lock()
        self.late = 0                                     # output blocks that ran out of input
        self.rd = None                                    # next input sample to play
        self.rec = [] if a.record else None
        self.ptt = open_ptt(a.ptt)
        self.id_audio = (cw(f"DE {callsign()}/R", a.id_wpm) if not a.id_wav else self._wav(a.id_wav))
        self.beep = (0.3 * np.sin(2 * np.pi * 1000 * np.arange(int(0.12 * FS)) / FS)).astype(np.float32)
        self.log = LOG.open("a")
        # -F 9: the KT transmitting nearby on the output would otherwise leak into the input
        # channel through rtl_fm's default filter and read as a carrier (measured: noise
        # 0.22 -> 0.045 keyed; with -F 9 0.37 either way)
        self.sdr = SdrSource(a.input, self._on_sdr, fir=9)
        import sounddevice as sd
        self.out = sd.OutputStream(device=find_audio_device(a.audio, "output"), samplerate=FS, channels=1,
                                   dtype="float32", blocksize=480, callback=self._out_cb)
        self.out.start()
        threading.Thread(target=self._ptt_loop, daemon=True).start()
        if a.inject_every:
            threading.Thread(target=self._inject_loop, daemon=True).start()

    def _inject_loop(self):
        k = 0
        while True:
            time.sleep(self.a.inject_every)
            now = time.perf_counter() * 1000
            at = now + 400                  # DAC time of the frame's first sample
            with self.lock:
                idle = not self.active and not self.extra and now > self.key_until - self.a.hang + 500
                if idle:
                    hdr, payload = F.make_text(callsign(), 15, "CQ", 0, k & 0xFF, f"rpt {k}", (1,))
                    self._add(at, M.modulate(F.pad_tx(F.build(hdr, payload)), 300, level=0.5))
            if idle:
                self._event(ev="inject", id=k & 0xFF, at=round(at, 1))
                k += 1

    @staticmethod
    def _wav(path):
        import wave
        with wave.open(path) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
        return x[: 15 * FS]

    def _event(self, **e):
        e["t"] = round(time.perf_counter() * 1000, 1)
        self.log.write(json.dumps(e) + "\n")
        self.log.flush()
        print(e, flush=True)

    def _time_of(self, n):
        return self.base + n * 1000.0 / FS

    def _on_sdr(self, x):
        now = time.perf_counter() * 1000
        with self.lock:
            k = self.n % len(self.ring)
            m = min(len(x), len(self.ring) - k)
            self.ring[k:k + m] = x[:m]
            self.ring[:len(x) - m] = x[m:]
            self.n += len(x)
            self.arrivals.append(now - self.n * 1000.0 / FS)
            self.base = min(self.arrivals)          # earliest arrival = least delayed
            self.pend = np.concatenate([self.pend, x])
            while len(self.pend) >= BLK:
                blk, self.pend = self.pend[:BLK], self.pend[BLK:]
                nb = self.n - len(self.pend)          # input index just after this block
                lvl = hf_level(blk)
                on = lvl < self.a.carrier_level
                if self.a.probe:
                    continue
                self.car[(nb // BLK - 1) % len(self.car)] = on
                self._carrier(on, nb)
        if self.a.probe:
            print(f"hf {hf_level(x):.3f}", flush=True)

    def _carrier(self, on, nb):
        t_out = self._time_of(nb) + self.a.delay + self.a.margin   # when this point plays
        if on and not self.active:
            self.active = True
            self._event(ev="input_on", out_ms=round(t_out, 1))
        if on:
            self.key_until = max(self.key_until, t_out + self.a.hang)
        if not on and self.active:
            self.active = False
            k = self.tx_count
            self.tx_count += 1
            self._event(ev="input_off", n=k, out_ms=round(t_out, 1))
            if self.a.beep:
                self._add(t_out + 300, self.beep)
            now = time.perf_counter() * 1000
            if (k in self.a.id_after or random.random() < self.a.id_prob or now - self.last_id > 570000):
                self._add(t_out + 100, self.id_audio)
                self.last_id = now
                self._event(ev="id", after=k, out_ms=round(t_out + 100, 1), s=round(len(self.id_audio) / FS, 1))

    def _add(self, start_ms, audio):
        self.extra.append([start_ms, audio, None])
        self.key_until = max(self.key_until, start_ms + len(audio) * 1000.0 / FS + self.a.hang)

    def _out_cb(self, outdata, frames, t, status):
        dac = (t.outputBufferDacTime or t.currentTime) * 1000.0  # PortAudio time = perf_counter
        ts = dac + np.arange(frames) * 1000.0 / FS
        y = np.zeros(frames, np.float32)
        with self.lock:
            if self.base is not None and not self.a.probe:
                # play the input `margin + delay` ms behind its earliest-arrival time: rtl_fm
                # delivers in bursts, so without the margin samples are played before they
                # arrive. The read position advances sample by sample (callback DAC times
                # jitter; following them would break the FFSK phase) and is re-anchored only
                # between transmissions, when it has drifted more than 1 ms.
                want = int(round((dac - self.a.delay - self.a.margin - self.base) * FS / 1000.0))
                relaying = self.rd is not None and self.car[(self.rd // BLK) % len(self.car)]
                if self.rd is None or (not relaying and abs(want - self.rd) > FS // 1000):
                    self.rd = want
                n = self.rd + np.arange(frames)
                self.rd += frames
                if (n >= self.n).any():
                    self.late += 1
                ok = (n >= 0) & (n < self.n) & (n > self.n - len(self.ring))
                idx = n[ok]
                car = self.car[(idx // BLK) % len(self.car)]
                y[ok] = np.where(car, self.ring[idx % len(self.ring)] * self.a.gain, 0)
            # anchored to the DAC time once, then sample by sample (as the relay): following
            # the jittering callback times would break an injected frame's FFSK phase
            for item in list(self.extra):
                s, audio, pos = item
                if pos is None:
                    pos = int(round((ts[0] - s) * FS / 1000.0))
                    if pos + frames <= 0:
                        continue
                k = pos + np.arange(frames)
                m = (k >= 0) & (k < len(audio))
                y[m] += audio[k[m]]
                item[2] = pos + frames
                if pos + frames >= len(audio):
                    self.extra.remove(item)
        outdata[:, 0] = np.clip(y, -0.9, 0.9)
        if self.rec is not None and self.ptt.rts:
            self.rec.append(outdata[:, 0].copy())

    def _ptt_loop(self):
        while True:
            now = time.perf_counter() * 1000
            want = now < self.key_until + 50
            if want != self.ptt.rts:
                self.ptt.rts = want
                self._event(ev="ptt", on=want)
            time.sleep(0.01)

    def close(self):
        self._add(time.perf_counter() * 1000 + 200, self.id_audio)   # identify before stopping
        time.sleep(len(self.id_audio) / FS + 0.6)
        self.sdr.close()
        self.out.stop()
        self.ptt.rts = False
        self.ptt.close()
        self._event(ev="stop", late_blocks=self.late)
        if self.rec:
            import wave
            x = (np.clip(np.concatenate(self.rec), -1, 1) * 32767).astype("<i2")
            with wave.open(self.a.record, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(FS)
                w.writeframes(x.tobytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=int, default=146_430_000)
    ap.add_argument("--audio", default="USB Audio Device")
    ap.add_argument("--ptt", default="COM9")
    ap.add_argument("--delay", type=float, default=0, help="extra delay in ms (plus the pipeline's)")
    ap.add_argument("--margin", type=float, default=150,
                    help="ms of input kept in hand against rtl_fm's bursts (part of the pipeline delay)")
    ap.add_argument("--record", default=None, help="WAV of everything transmitted, for checks")
    ap.add_argument("--hang", type=float, default=3000)
    ap.add_argument("--beep", action="store_true")
    ap.add_argument("--id-prob", type=float, default=0.0)
    ap.add_argument("--id-after", default="", help="comma list of transmission numbers (0-based)")
    ap.add_argument("--id-wpm", type=float, default=12, help="CW speed (12 wpm: about 13 s)")
    ap.add_argument("--id-wav", default=None, help="voice ID clip instead of CW (up to 15 s)")
    ap.add_argument("--gain", type=float, default=6.0, help="relay audio gain (FFSK ~0.08 -> 0.5)")
    ap.add_argument("--carrier-level", type=float, default=0.1,
                    help="HF RMS below this = carrier (no carrier: ~0.35 with -F 9)")
    ap.add_argument("--inject-every", type=float, default=0, help="s between own frames (0 = none)")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--seconds", type=float, default=0, help="run this long (0 = until Ctrl+C)")
    ap.add_argument("--stop-on-eof", action="store_true",
                    help="stop (and identify) when stdin closes: for test scripts")
    a = ap.parse_args()
    a.id_after = {int(v) for v in a.id_after.split(",") if v}
    r = Repeater(a)
    for _ in range(50):  # rtl_fm exits at once when the dongle is missing or in use
        if r.n or r.sdr.proc.poll() is not None:
            break
        time.sleep(0.1)
    if not r.n:
        r.sdr.close()
        sys.exit("no audio from rtl_fm: RTL-SDR missing or held by another rtl_fm")
    r._event(ev="input_ok")
    eof = threading.Event()
    if a.stop_on_eof:
        threading.Thread(target=lambda: (sys.stdin.read(), eof.set()), daemon=True).start()
    try:
        end = time.monotonic() + a.seconds if a.seconds else None
        while (end is None or time.monotonic() < end) and not eof.is_set():
            if r.sdr.proc.poll() is not None:
                sys.exit("rtl_fm stopped")  # finally still identifies
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        r.close()


if __name__ == "__main__":
    main()
