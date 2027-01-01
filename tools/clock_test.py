"""Shared-clock calibration and acceptance on air (spec 4.1). Needs test (probe) firmware on
the K1 (!SYNCT, !TXREF), the Digirig + KT-8900D on the PC and, for `cal`, the RTL-SDR.

  python tools/clock_test.py cal [--pairs 10]
      PC and K1 send CQ frames in turn. Per device the stamp error that matters is
      c = receive error - transmit error; two synced devices differ by c1 + c2.
        A: K1 stamp of a PC frame - PC claim        = rx_K1 - tx_PC + offset
        B: PC stamp of a K1 frame - K1 claim        = rx_PC - tx_K1 - offset
        C: (PC stamp of K1 frame - PC claim of the PC frame before it)
           - (gap between the two sync ends seen by the SDR) = c_PC
      so c_K1 = mean(A) + mean(B) - c_PC.
  python tools/clock_test.py agree [--frames 20] [--radios K1,K5] [--drift-min 10]
      Sync (two TIME rounds 30 s apart, so rates are learned), then PC frames stamped by the
      PC (its claim) and by every radio (!SYNCT); optionally wait and repeat for drift.
  python tools/clock_test.py profile [--minutes 20] [--every 5] [--heat-at 5 --heat-n 30]
      No TIME frames: PC frames every few seconds, each radio's stamp minus the PC's claim
      and the K1's MCU temperature (probe !VRN), so each radio's clock drift against the PC
      and its temperature can be compared; --heat-at makes the K1 transmit --heat-n CQs.
      Rows go to build/clock-profile-<time>.json.
Every run ends with a CQ "DE <callsign>" from each transmitter used.
"""
import argparse
import json
import pathlib
import sys
import threading
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
from chat5r import frame as F  # noqa: E402
from chat5r import modem as M  # noqa: E402
from chat5r.config import callsign  # noqa: E402
from chat5r.links import SerialLink, SoundcardLink  # noqa: E402

FREQ = 144_930_000      # C5R PRI
PORTS = {"K1": ("COM7", 115200), "K5": ("COM8", 38400)}
OUT = ROOT / "build" / "clock-results.jsonl"


class Station:
    """A link plus the events it reported, in arrival order."""

    def __init__(self, name, make):
        self.name = name
        self.events = []
        self.cv = threading.Condition()
        self.link = make(self._on)
        self.addr = self.link.me

    def _on(self, e):
        e.setdefault("t", round(time.perf_counter() * 1000, 1))  # arrival, perf_counter ms
        with self.cv:
            self.events.append(e)
            self.cv.notify_all()

    def mark(self):
        with self.cv:
            return len(self.events)

    def wait(self, since, pred, timeout):
        end = time.monotonic() + timeout
        with self.cv:
            while True:
                for e in self.events[since:]:
                    if pred(e):
                        return e
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cv.wait(left)


def pc_station(args):
    call = callsign()
    return Station("PC", lambda on: SoundcardLink(
        "USB Audio Device", "COM9", call, 0, on, rx_delay_ms=args.pc_rx_delay,
        tx_delay_ms=args.pc_tx_delay))


def radio_station(name):
    port, baud = PORTS[name]
    st = Station(name, lambda on: SerialLink(port, baud, on))
    st.link.command(f"!RADIO {FREQ} W 1 3", ("!RADIO", "!ERR"))  # simplex, low power, in RAM
    st.link.command("!SPEED LEGACY", ("!SPEED", "!ERR"))         # the PC does not hear fast frames
    st.link.trace(True)
    return st


def send(st, text, others, timeout=8.0):
    """CQ frame from st. Returns (claim, {other: stamp or None}, frame id)."""
    m = {o.name: o.mark() for o in others}
    m0 = st.mark()
    mid = st.link.send("CQ", text)
    claim = st.wait(m0, lambda e: e["type"] == "txref", timeout)
    st.wait(m0, lambda e: e["type"] in ("sent", "fail"), timeout)
    stamps = {}
    for o in others:
        e = o.wait(m[o.name], lambda e: e["type"] == "synct" and e["from"] == st.addr, 2.0)
        stamps[o.name] = e["ms"] if e else None
    time.sleep(0.5)
    return (claim["ms"] if claim else None), stamps, mid


def sync(pc, radios, gap=30, need=3):
    """The PC first joins the network time from a radio's TIME: a freshly started PC is behind
    the radios, and its TIME would teach them a bogus rate (they count its jump as their own
    drift). Then TIME rounds from the PC `gap` s apart until every radio has heard `need` of
    them; each round after the first corrects the radio's rate (spec 4.1)."""
    m = pc.mark()
    radios[0].link.clock_sync()
    time.sleep(10)
    joined = any(e["type"] == "synct" for e in pc.events[m:])
    print(f"PC joined the network time from {radios[0].name}: {joined}", flush=True)
    count = {r.name: 0 for r in radios}
    for k in range(3 * need):  # a radio misses about 1 round in 5 after a silence
        marks = {r.name: r.mark() for r in radios}
        pc.link.clock_sync()
        time.sleep(10)  # answers start within 7 s
        heard = [r.name for r in radios
                 if any(e["type"] == "synct" and e["from"] == pc.addr for e in r.events[marks[r.name]:])]
        print(f"TIME round {k + 1}: heard by {heard or 'nobody'}", flush=True)
        for n in heard:
            count[n] += 1
        if min(count.values()) >= need:
            break
        time.sleep(max(0, gap - 10))


def ident(stations):
    for st in stations:
        st.link.send("CQ", "DE " + callsign())
        time.sleep(3)


def signed(x):
    return (x + (1 << 31)) % (1 << 32) - (1 << 31)


def record(row):
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("a") as f:
        f.write(json.dumps(row) + "\n")


def cmd_cal(a):
    from chat5r.sdr import SdrSource
    pc, k1 = pc_station(a), radio_station("K1")
    chunks = []
    sdr = SdrSource(FREQ, chunks.append)
    time.sleep(1.5)
    try:
        sync(pc, [k1])
        A, B, seq = [], [], []
        for i in range(a.pairs):
            t_pc, s, id_pc = send(pc, f"cal pc {i}", [k1])
            t_k1, s2, id_k1 = send(k1, f"cal k1 {i}", [pc])
            seq.append((t_pc, s2["PC"], id_pc, id_k1))
            if t_pc is not None and s["K1"] is not None:
                A.append(signed(s["K1"] - t_pc))
            if t_k1 is not None and s2["PC"] is not None:
                B.append(signed(s2["PC"] - t_k1))
            print(f"pair {i}: A {A[-1] if A else None}  B {B[-1] if B else None}", flush=True)
        ident([pc, k1])
    finally:
        sdr.close()
        x = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
        for st in (pc, k1):
            st.link.close()
    # SDR: sync end of every frame, by (source, id)
    ends = {}
    for data, first in M.decode_audio(x):
        r = F.parse_header(data)
        if r:
            ends[(F.fmt_addr(r[0].src, r[0].src_ssid), r[0].msg_id)] = first + (len(F.SYNC) * 8 - 1) * M.SPB
    C = []
    for t_pc, s_pc, id_pc, id_k1 in seq:
        n_pc, n_k1 = ends.get((pc.addr, id_pc)), ends.get((k1.addr, id_k1))
        if None in (t_pc, s_pc, n_pc, n_k1):
            continue
        C.append(signed(s_pc - t_pc) - (n_k1 - n_pc) * 1000.0 / M.FS)
    res = {"date": time.strftime("%Y-%m-%d %H:%M"), "test": "cal", "pairs": a.pairs,
           "A": A, "B": B, "C": [round(c, 2) for c in C],
           "pc_rx_delay": a.pc_rx_delay, "pc_tx_delay": a.pc_tx_delay}
    if A and B and C:
        c_pc = float(np.median(C))
        c_k1 = float(np.mean(A) + np.mean(B)) - c_pc
        res.update(c_pc=round(c_pc, 2), c_k1=round(c_k1, 2),
                   sd_A=round(float(np.std(A)), 2), sd_B=round(float(np.std(B)), 2),
                   sd_C=round(float(np.std(C)), 2))
        print(f"c_PC {c_pc:.2f} ms (C sd {np.std(C):.2f}, n {len(C)}); "
              f"c_K1 {c_k1:.2f} ms (A sd {np.std(A):.2f}, B sd {np.std(B):.2f})")
    else:
        print("not enough data", res)
    record(res)


def cmd_agree(a):
    pc = pc_station(a)
    radios = [radio_station(n) for n in a.radios.split(",")]
    rows = []

    def batch(label, n):
        diffs = {r.name: [] for r in radios}
        for i in range(n):
            claim, stamps, _ = send(pc, f"{label} {i}", radios)
            for r in radios:
                if claim is not None and stamps[r.name] is not None:
                    diffs[r.name].append(signed(stamps[r.name] - claim))
        out = {}
        for name, d in diffs.items():
            if d:
                out[name] = {"n": len(d), "mean": round(float(np.mean(d)), 2),
                             "max_abs": int(np.max(np.abs(d))), "values": d}
                print(f"{label}: {name} - PC over {len(d)}/{n} frames: mean {np.mean(d):+.1f} ms, "
                      f"max |diff| {np.max(np.abs(d))} ms", flush=True)
        if len(radios) > 1:
            pair = [signed(a - b) for a, b in zip(diffs[radios[0].name], diffs[radios[1].name])]
            if pair:
                out["between_radios"] = {"mean": round(float(np.mean(pair)), 2),
                                         "max_abs": int(np.max(np.abs(pair)))}
        return out

    try:
        sync(pc, radios, a.sync_gap)
        for r in radios:
            try:
                print(f"{r.name} clock {r.link.clock()}, PC {pc.link.clock()}")
            except TimeoutError:  # status only; the radio may be busy transmitting
                print(f"{r.name} clock: no reply")
        rows.append({"phase": "after sync", **batch("agree", a.frames)})
        if a.drift_min:
            print(f"waiting {a.drift_min} min without TIME frames", flush=True)
            time.sleep(a.drift_min * 60)
            rows.append({"phase": f"after {a.drift_min} min", **batch("drift", max(5, a.frames // 4))})
        ident([pc] + radios)
    finally:
        for st in [pc] + radios:
            st.link.close()
    record({"date": time.strftime("%Y-%m-%d %H:%M"), "test": "agree", "radios": a.radios,
            "pc_rx_delay": a.pc_rx_delay, "pc_tx_delay": a.pc_tx_delay, "rows": rows})


def temp_c(raw):
    """K1 probe temperature field (sensor << 16 | vref, 12-bit) to deg C, as App/apps/sysinfo."""
    t, v = raw >> 16, raw & 0xFFFF
    return None if not v else 30 + (t * 1200 / v - 760) / 2.5


def cmd_profile(a):
    pc = pc_station(a)
    radios = [radio_station(n) for n in a.radios.split(",")]
    rows = []
    path = ROOT / "build" / f"clock-profile-{time.strftime('%Y%m%d-%H%M')}.json"
    t0 = time.monotonic()
    heated = False
    try:
        i = 0
        while time.monotonic() - t0 < a.minutes * 60:
            if a.heat_at and not heated and time.monotonic() - t0 >= a.heat_at * 60:
                k1 = next(r for r in radios if r.name == "K1")
                print(f"heating: the K1 sends {a.heat_n} CQs", flush=True)
                for h in range(a.heat_n):
                    m = k1.mark()
                    k1.link.send("CQ", f"heat {h} " + "x" * 30)
                    k1.wait(m, lambda e: e["type"] in ("sent", "fail"), 15)
                heated = True
            marks = {r.name: r.mark() for r in radios}
            claim, stamps, _ = send(pc, f"prof {i}", radios)
            row = {"t": round(time.monotonic() - t0, 1), "claim": claim}
            for r in radios:
                row[r.name] = None if claim is None or stamps[r.name] is None else signed(stamps[r.name] - claim)
                vrn = [e for e in r.events[marks[r.name]:]
                       if e["type"] == "log" and e["text"].startswith("!VRN")]
                if vrn:
                    f = vrn[-1]["text"].split()
                    if len(f) > 7:
                        row[r.name + "_temp"] = temp_c(int(f[7]))
            rows.append(row)
            if i % 6 == 0:
                print(" ".join(f"{k} {v:.1f}" if isinstance(v, float) else f"{k} {v}"
                               for k, v in row.items() if k != "claim"), flush=True)
            i += 1
            time.sleep(max(0.0, a.every - 1.5))
        ident([pc] + radios)
    finally:
        for st in [pc] + radios:
            st.link.close()
        path.write_text(json.dumps({"radios": a.radios, "every": a.every, "rows": rows}))
        print("rows:", path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pc-rx-delay", type=float, default=0.0)
    ap.add_argument("--pc-tx-delay", type=float, default=0.0)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cal")
    c.add_argument("--pairs", type=int, default=10)
    g = sub.add_parser("agree")
    g.add_argument("--frames", type=int, default=20)
    g.add_argument("--radios", default="K1")
    g.add_argument("--drift-min", type=float, default=0)
    g.add_argument("--sync-gap", type=float, default=40,
                   help="s between TIME rounds (the K5 misses more frames after >= 60 s of silence)")
    p = sub.add_parser("profile")
    p.add_argument("--radios", default="K1,K5")
    p.add_argument("--minutes", type=float, default=20)
    p.add_argument("--every", type=float, default=5)
    p.add_argument("--heat-at", type=float, default=0, help="minutes in; 0 = no heating")
    p.add_argument("--heat-n", type=int, default=30)
    a = ap.parse_args()
    {"cal": cmd_cal, "agree": cmd_agree, "profile": cmd_profile}[a.cmd](a)


if __name__ == "__main__":
    main()
