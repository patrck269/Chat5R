"""Does squelch limit Chat5R range? (spec/phy-measurements.md, "Squelch and range")

  python tools/squelch_test.py [biases] [squelch levels] [frames per level]
  python tools/squelch_test.py 7,9,11,15 0,9 12

The K5 transmits CQ frames at a reduced PA bias (its low-power calibration, restored at the
end, as tools/margin.py). Receivers:
  K1  - squelch level rotated frame by frame (!RADIO ... W 1 <sql>, RAM only)
  KT  - the PC's KT-8900D, audio recorded raw from the USB soundcard (its own squelch as set)
  SDR - RTL-SDR, no squelch: shows which frames were on air at all
For every frame the SDR saw: did the K1 decode it (per squelch level), did the KT audio
decode, and was the KT's squelch open during it (audio RMS) or muted.
"""
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "py"))
import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402

import margin  # noqa: E402
from chat5r import frame as F  # noqa: E402
from chat5r import huff  # noqa: E402
from chat5r import modem as M  # noqa: E402
from chat5r.config import callsign  # noqa: E402
from chat5r.links import SerialLink  # noqa: E402
from chat5r.sdr import SdrSource  # noqa: E402

BIASES = [int(v) for v in sys.argv[1].split(",")] if len(sys.argv) > 1 else [4, 5, 7]
SQLS = [int(v) for v in sys.argv[2].split(",")] if len(sys.argv) > 2 else [0, 3, 6, 9]
COUNT = int(sys.argv[3]) if len(sys.argv) > 3 else 12
FREQ = 144_930_000      # C5R PRI


def audio_dev():
    for i, d in enumerate(sd.query_devices()):
        if "USB Audio Device" in d["name"] and d["max_input_channels"] > 0 and d["hostapi"] == 0:
            return i
    raise SystemExit("no USB Audio Device input")


class Rec:
    def __init__(self):
        self.chunks, self.t0 = [], None
        self.st = sd.InputStream(device=audio_dev(), samplerate=M.FS, channels=1, dtype="float32",
                                 callback=self._cb)
        self.st.start()

    def _cb(self, x, n, t, s):
        if self.t0 is None:
            self.t0 = time.perf_counter()
        self.chunks.append(x[:, 0].copy())

    def stop(self):
        self.st.stop()
        self.st.close()
        return np.concatenate(self.chunks)


def main():
    cal0 = margin.k5_cal()
    print("K5 calibration", cal0.hex(" "), flush=True)
    k1_msgs = []
    k1 = SerialLink("COM7", 115200, lambda e: e["type"] == "msg" and k1_msgs.append(e))
    k1.command(f"!RADIO {FREQ} W 1 3", ("!RADIO",))
    sdr_chunks = []
    sdr_t0 = [None]

    def on_sdr(x):
        if sdr_t0[0] is None:
            sdr_t0[0] = time.perf_counter()
        sdr_chunks.append(x)

    sdr = SdrSource(FREQ, on_sdr, fir=9)
    kt = Rec()
    sent = []  # (bias, sql, text, t_sent)
    k5 = None
    try:
        for bias in BIASES:
            cal = (bias * 25 + 3) // 4
            got = margin.k5_cal(bytes([cal] * 3) + cal0[3:])
            assert got[:3] == bytes([cal] * 3), got.hex()
            time.sleep(7)
            k5 = SerialLink("COM8", 38400, lambda e: None)
            k5.command(f"!RADIO {FREQ} W 1 3", ("!RADIO",))   # power 1 = the lowered bias
            for i in range(COUNT * len(SQLS)):
                sql = SQLS[i % len(SQLS)]
                k1.command(f"!RADIO {FREQ} W 1 {sql}", ("!RADIO",))
                text = f"sq b{bias} s{sql} n{i}"
                t = time.perf_counter()
                k5.send("CQ", text)
                sent.append((bias, sql, text, t))
                time.sleep(2.2)
            k5.close()
            k5 = None
    finally:
        if k5:
            k5.close()
        back = margin.k5_cal(cal0)
        print("K5 calibration restored:", back.hex(" "), "OK" if back == cal0 else "MISMATCH", flush=True)
        time.sleep(7)
        k1.command(f"!RADIO {FREQ} W 1 3", ("!RADIO",))
        k5 = SerialLink("COM8", 38400, lambda e: None)
        print(k5.command(f"!RADIO {FREQ} W 7 3", ("!RADIO",)), flush=True)
        time.sleep(1)
        k5.send("CQ", "DE " + callsign())
        time.sleep(4)
        k5.close()
        kt_audio = kt.stop()
        sdr.close()
        k1.close()
    sdr_audio = np.concatenate(sdr_chunks)

    def frames(x, t0):
        out = {}
        for data, first in M.decode_audio(x):
            r = F.parse(data)
            if r and r[0].type == F.T_TEXT:
                try:
                    out[huff.decode(r[0].enc, r[1])] = t0 + first / M.FS
                except ValueError:
                    pass
        return out

    on_sdr = frames(sdr_audio, sdr_t0[0])
    on_kt = frames(kt_audio, kt.t0)
    k1_got = {e["text"] for e in k1_msgs}
    # KT squelch state per frame: audio RMS in the frame's window (aligned by the SDR time)
    rms = {}
    for text, t in on_sdr.items():
        a = int((t - kt.t0) * M.FS)
        w = kt_audio[max(0, a):a + int(0.6 * M.FS)]
        rms[text] = float(np.sqrt(np.mean(w ** 2))) if len(w) else 0.0
    quiet = float(np.percentile(np.abs(kt_audio), 20))
    print(f"KT audio idle level (20th pct |x|): {quiet:.4f}", flush=True)
    for bias in BIASES:
        rows = [s for s in sent if s[0] == bias]
        aired = [s for s in rows if s[2] in on_sdr]
        print(f"bias {bias}: K5 sent {len(rows)}, SDR saw {len(aired)}; "
              f"KT decoded {sum(s[2] in on_kt for s in aired)}, KT audio RMS median "
              f"{np.median([rms[s[2]] for s in aired]) if aired else 0:.4f}", flush=True)
        for sql in SQLS:
            sub = [s for s in aired if s[1] == sql]
            print(f"   K1 squelch {sql}: decoded {sum(s[2] in k1_got for s in sub)}/{len(sub)} "
                  f"(of frames the SDR saw)", flush=True)
    for s in sent:
        if s[2] in on_sdr:
            print(f"  {s[2]:<18} K1={'Y' if s[2] in k1_got else '-'} KT={'Y' if s[2] in on_kt else '-'}"
                  f" ktRMS={rms[s[2]]:.4f}", flush=True)


if __name__ == "__main__":
    main()
