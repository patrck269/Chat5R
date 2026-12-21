"""Link-margin tests on the bench (probe firmware with ENABLE_C5R_STATS on the radios).

Weak signals come from lowering the K5's transmit power: its 2 m low-power calibration
(EEPROM 0x1EF0..0x1EF2, read on every channel setup) is temporarily replaced so power
level 1 drives the PA at the requested bias (normally 95 * 4/25 = 15). The original
bytes are written back at the end and read back to check.

For every (bias, deviation, receiver gain) step the source sends N probe frames; the table
shows frames decoded by the receiver, its peak RSSI during each frame (median), and the
deviation the RTL-SDR measured on the source's transmissions.

  python tools/margin.py --src K5 --dst K1 --k5-bias 15,8,4,2,1,0 --count 20
  python tools/margin.py --src K5 --dst K1 --k5-bias 2 --dev 1150,1200,1250,1300
  python tools/margin.py --src PC --dst K1

--dev sets REG_40<11:0> on a radio source (1150 = 1.9 kHz, 1300 = 2.8 kHz); a PC source
transmits at the KT-8900D's fixed deviation. --gain fixes the receiver's AGC on its top
step and sets that step's gain (REG_13 hex). Ends with an ID from every transmitter used.
"""
import argparse
import json
import pathlib
import sys
import threading
import time

import numpy as np

import phy_probe as P
from chat5r import modem as M

TOOLKIT = pathlib.Path.home() / "AppData/Local/Temp/k1/quansheng_toolkit"
OUT = pathlib.Path(__file__).resolve().parents[1] / "build" / "margin-results.jsonl"
GAIN_TOP = 0x03BE  # firmware value of REG_13 (AGC index 3)
DEV_DEFAULT = 1150
K5_CAL = 0x1EF0    # 137-174 MHz band, low power: 3 bytes in an 8-byte write block


def reg(radio, r, v=None):
    line = f"!REG {r:02X}" + ("" if v is None else f" {v:04X}")
    return int(radio.cmd(line, ("!REG", "!ERR")).split()[2], 16)


def k5_cal(block=None):
    """Read the K5's 8-byte calibration block at K5_CAL, or write `block` (COM8 must be free)."""
    sys.path.insert(0, str(TOOLKIT))
    from kradio import protocol as kp
    rp = kp.open_radio(P.RADIOS["K5"][0])
    try:
        kp.hello(rp)
        if block is not None:
            kp.write_mem(rp, K5_CAL, block)
        return kp.read_mem(rp, K5_CAL, 8)
    finally:
        rp.port.close()


def sdr_deviation(x):
    """Peak deviation (kHz) of the probe frames in an rtl_fm recording (output a -> a*24 kHz)."""
    devs = []
    for d, start in M.decode_audio(x, raw=True, raw_len=12):
        if d[2:14] == P.PATTERN:
            seg = x[start: start + 32 * 8 * M.SPB].astype(np.float64)
            devs.append(np.std(seg - seg.mean()) * np.sqrt(2) * 24.0)
    return (round(float(np.median(devs)), 2), len(devs)) if devs else (None, 0)


def send_frame(src, pc, dst):
    """One probe frame; returns the receiver's peak RSSI register value while it was sent."""
    if src:
        t = threading.Thread(target=src.cmd, args=("!PTX " + P.PROBE32.hex().upper(),))
    else:
        t = threading.Thread(target=pc.raw, args=(P.PROBE32,))
    t.start()
    peak, end = 0, time.monotonic() + 1.3
    while t.is_alive() or time.monotonic() < end:
        peak = max(peak, reg(dst, 0x67) & 0x1FF)
    t.join()
    time.sleep(0.2)
    return peak


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", choices=("K1", "K5", "PC"), required=True)
    ap.add_argument("--dst", choices=("K1", "K5"), required=True)
    ap.add_argument("--dev", default=str(DEV_DEFAULT), help="comma list of REG_40 values (decimal)")
    ap.add_argument("--gain", help="comma list of receiver REG_13 values (hex); fixes its AGC")
    ap.add_argument("--k5-bias", help="comma list of K5 PA bias values (0-15) at power level 1")
    ap.add_argument("--count", type=int, default=30)
    a = ap.parse_args()
    devs = [int(v) for v in a.dev.split(",")] if a.src != "PC" else [None]
    gains = [int(v, 16) for v in a.gain.split(",")] if a.gain else [None]
    biases = [int(v) for v in a.k5_bias.split(",")] if a.k5_bias else [None]
    if biases != [None] and a.src != "K5":
        ap.error("--k5-bias needs --src K5")

    cal0 = k5_cal() if biases != [None] else None
    if cal0 is not None:
        print(f"K5 calibration {K5_CAL:04X}: {cal0.hex(' ')}")
    dst = P.Radio(a.dst)
    pc = P.PcTx(M.DEFAULT_PHY) if a.src == "PC" else None
    src = P.Radio(a.src) if a.src != "PC" else None
    agc0 = reg(dst, 0x7E)
    last_id = time.monotonic()
    rows = []
    try:
        for bias in biases:
            if bias is not None:
                src.close()
                cal = (bias * 25 + 3) // 4  # firmware: bias = cal * 4 / 25
                got = k5_cal(bytes([cal] * 3) + cal0[3:])
                assert got[:3] == bytes([cal] * 3), got.hex()
                time.sleep(7)  # the K5 stays in serial-config mode for 6 s after a write
                src = P.Radio("K5")  # its !RADIO re-runs the power calculation
            for gain in gains:
                if gain is not None:
                    reg(dst, 0x7E, (agc0 & ~0x7000) | 0x8000 | (3 << 12))
                rec = P.Recorder("sdr")
                ok = {d: 0 for d in devs}
                rssi = {d: [] for d in devs}
                try:
                    # deviations take turns frame by frame, so drift in signal level hits all alike
                    for i in range(a.count * len(devs)):
                        dev = devs[i % len(devs)]
                        if src:
                            reg(src, 0x40, dev)
                        if gain is not None:
                            reg(dst, 0x13, gain)  # the firmware rewrites it on some events
                        dst.drain()
                        rssi[dev].append(send_frame(src, pc, dst))
                        ok[dev] += any(P.matches(g) for g in dst.drain())
                        if time.monotonic() - last_id > 540:  # ID at least every 10 minutes
                            P.ident([src] if src else [], pc)
                            last_id = time.monotonic()
                finally:
                    audio = rec.stop()
                # SDR deviation only means something for a single deviation setting
                dev_khz, seen = sdr_deviation(audio) if len(devs) == 1 else (None, None)
                for dev in devs:
                    med = int(np.median(rssi[dev]))
                    row = {"date": time.strftime("%Y-%m-%d %H:%M"), "src": a.src, "dst": a.dst,
                           "k5_bias": bias, "reg40": dev, "dev_khz": dev_khz, "sdr_frames": seen,
                           "reg13": None if gain is None else f"{gain:04X}",
                           "rssi_raw": med, "rssi_dbm": med / 2 - 160,
                           "ok": ok[dev], "count": a.count}
                    rows.append(row)
                    print(f"{a.src}->{a.dst} bias={bias} REG_40={dev} ({dev_khz} kHz, SDR {seen}) "
                          f"REG_13={row['reg13']} RSSI {med / 2 - 160:.1f} dBm: {ok[dev]}/{a.count}",
                          flush=True)
                if gain is not None:
                    reg(dst, 0x13, GAIN_TOP)
                    reg(dst, 0x7E, agc0)
    finally:
        if cal0 is not None:
            src.close()
            back = k5_cal(cal0)
            print(f"K5 calibration restored: {back.hex(' ')} ({'OK' if back == cal0 else 'MISMATCH'})")
            time.sleep(7)
            src = P.Radio("K5")  # re-runs the power calculation with the original calibration
        if src:
            reg(src, 0x40, DEV_DEFAULT)
        P.ident([src] if src else [], pc)
        for r in (dst, src):
            if r:
                r.close()
        if pc:
            pc.close()
        OUT.parent.mkdir(exist_ok=True)
        with OUT.open("a") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
