"""Repeater-mode acceptance through the software repeater (tools/sw_repeater.py): K1 and K5 on a
split channel (receive the KT's 146.580 MHz output, transmit on the input), the PC relaying.

  python tools/rpt_test.py msgs [--count 20] [--delay 0] [--id-after 0,7,13] [--id-prob 0.2]
      messages with ACK each way (the repeater IDs right after some frames and at random), then
      a broadcast PING from each radio
  python tools/rpt_test.py clock [--delay 0] [--rpt-delay 167 | --echo] [--frames 20]
      TIME through the repeater, then the repeater's own injected frames stamped by both radios:
      their !SYNCT difference is how well the shared clocks agree (spec 4.1 / 4.2)

Ends with each radio back on simplex and a CQ "DE <callsign>" from each; the repeater IDs when
it stops.
"""
import argparse
import json
import pathlib
import subprocess
import sys
import threading
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
sys.path.insert(0, str(ROOT / "tools"))
import clock_test as C  # noqa: E402
from chat5r.config import callsign  # noqa: E402

OUTPUT, INPUT = 146_580_000, 146_430_000
OUT = ROOT / "build" / "rpt-results.jsonl"


def repeater(args, seconds):
    """Start the software repeater; it stops, identifying, when stop() closes its stdin, and
    by itself after `seconds`."""
    cmd = [sys.executable, str(ROOT / "tools" / "sw_repeater.py"), "--input", str(INPUT),
           "--delay", str(args.delay), "--seconds", str(seconds), "--stop-on-eof"] + args.rpt_extra
    log = open(ROOT / "build" / "rpt-test-repeater.log", "w")
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT)
    time.sleep(6)  # SDR and audio up, or the repeater gave up
    if p.poll() is not None:
        raise SystemExit("repeater did not start: " + (ROOT / "build" / "rpt-test-repeater.log").read_text())
    return p


def stop(p):
    p.stdin.close()
    try:
        p.wait(60)          # ID is about 13 s
    except subprocess.TimeoutExpired:
        p.kill()


def radios(trace):
    out = []
    for name in ("K1", "K5"):
        st = C.Station(name, lambda on, n=name: C.SerialLink(*C.PORTS[n], on))
        r = st.link.command(f"!RADIO {OUTPUT} W 1 3 RPT {INPUT} -", ("!RADIO", "!ERR"))
        assert r.startswith("!RADIO"), r
        rpt = st.link.command("!RPT", ("!RPT",))
        assert rpt.startswith("!RPT 1"), f"{name} not in repeater mode: {rpt}"
        st.link.trace(trace)
        out.append(st)
    return out


def finish(rs):
    for st in rs:
        st.link.command(f"!RADIO {C.FREQ} W 1 3", ("!RADIO",))   # back to simplex, then ID
        st.link.send("CQ", "DE " + callsign())
        time.sleep(3)
        st.link.close()


def send_wait(src, dst, text, timeout=90):
    m = src.mark()
    t0 = time.monotonic()
    mid = src.link.send(dst.addr, text)
    e = src.wait(m, lambda e: e.get("id") == mid and e["type"] in ("ack", "fail"), timeout)
    return (e["type"] if e else "timeout"), round(time.monotonic() - t0, 1)


def cmd_msgs(a):
    a.rpt_extra = ["--hang", "3000", "--beep", "--id-prob", str(a.id_prob), "--id-after", a.id_after]
    if a.record:
        a.rpt_extra += ["--record", str(ROOT / "build" / "rpt-out.wav")]
    rep = repeater(a, 3600)
    rs = []
    res = {"date": time.strftime("%Y-%m-%d %H:%M"), "test": "rpt-msgs", "delay": a.delay,
           "id_after": a.id_after, "id_prob": a.id_prob}
    try:
        rs = radios(True)   # !SYNCT: every header each radio decodes, for the events dump
        k1, k5 = rs
        dirs = [(s, d) for s, d in ((k1, k5), (k5, k1)) if s.name in a.senders.split(",")]
        for src, dst in dirs:
            got = []
            for i in range(a.count):
                r, secs = send_wait(src, dst, f"via repeater {src.name} {i}")
                got.append((r, secs))
                print(f"{src.name}->{dst.name} {i}: {r} {secs} s", flush=True)
                time.sleep(1)
            res[f"{src.name}->{dst.name}"] = {"ack": sum(r == "ack" for r, _ in got), "count": a.count,
                                              "secs": [s for _, s in got], "results": [r for r, _ in got]}
        for src, dst in dirs:
            m = src.mark()
            mid = src.link.ping("CQ")
            src.wait(m, lambda e: e.get("id") == mid and e["type"] in ("sent", "fail"), 90)
            pongs = sorted({e["from"] for e in src.events[m:] if e["type"] == "pong" and e["id"] == mid})
            res[f"{src.name} ping CQ"] = pongs
            print(f"{src.name} broadcast ping answered by {pongs}", flush=True)
    finally:
        dump(rs)
        finish(rs)
        stop(rep)
    OUT.open("a").write(json.dumps(res) + "\n")


def dump(rs):
    """Every event of both radios, with arrival times, for timelines."""
    with (ROOT / "build" / "rpt-events.jsonl").open("w") as f:
        for st in rs:
            for e in st.events:
                f.write(json.dumps({"station": st.name, **e}) + "\n")


def cmd_clock(a):
    a.rpt_extra = ["--hang", "2000", "--inject-every", "8"]
    rep = repeater(a, 3600)
    rs = []
    res = {"date": time.strftime("%Y-%m-%d %H:%M"), "test": "rpt-clock", "delay": a.delay}
    try:
        rs = radios(True)
        k1, k5 = rs
        if not a.echo:
            for st in rs:
                st.link.command(f"!RPT DELAY {a.rpt_delay}", ("!OK",))
        # three TIME rounds from the K1, 40 s apart (the K5 misses more after >= 60 s of
        # silence); the K5 runs faster, answers each, and the K1 learns its rate from them
        for k in range(3):
            m5 = k5.mark()
            k1.link.clock_sync()
            time.sleep(15)
            heard = any(e["type"] == "synct" and e["from"] == k1.addr for e in k5.events[m5:])
            print(f"TIME round {k + 1}: K5 heard it: {heard}", flush=True)
            if k < 2:
                time.sleep(25)
        res["rpt"] = {st.name: st.link.command("!RPT", ("!RPT",)) for st in rs}
        print("D:", res["rpt"], flush=True)
        # the repeater's own frames, stamped by both radios
        src = callsign() + "-15"
        marks = {st.name: st.mark() for st in rs}
        time.sleep(a.frames * 8 + 10)
        st1 = {e["id"]: e["ms"] for e in k1.events[marks["K1"]:] if e["type"] == "synct" and e["from"] == src}
        st5 = {e["id"]: e["ms"] for e in k5.events[marks["K5"]:] if e["type"] == "synct" and e["from"] == src}
        d = [C.signed(st5[i] - st1[i]) for i in st1 if i in st5]
        res.update(frames=len(d), k5_minus_k1=d)
        if d:
            res.update(mean=round(float(np.mean(d)), 1), max_abs=int(np.max(np.abs(d))))
            print(f"K5 - K1 over {len(d)} repeater frames: mean {np.mean(d):+.1f} ms, max |diff| "
                  f"{np.max(np.abs(d))} ms", flush=True)
    finally:
        dump(rs)
        finish(rs)
        stop(rep)
    OUT.open("a").write(json.dumps(res) + "\n")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("msgs")
    m.add_argument("--count", type=int, default=20)
    m.add_argument("--delay", type=float, default=0)
    m.add_argument("--id-after", default="0,7,13,22,30")
    m.add_argument("--id-prob", type=float, default=0.15)
    m.add_argument("--senders", default="K1,K5", help="which radios send (K1, K5 or both)")
    m.add_argument("--record", action="store_true", help="WAV of the repeater's output")
    c = sub.add_parser("clock")
    c.add_argument("--delay", type=float, default=0)
    c.add_argument("--rpt-delay", type=int, default=167, help="D to set on the radios (ms)")
    c.add_argument("--echo", action="store_true", help="let the radios measure D from their echo")
    c.add_argument("--frames", type=int, default=10)
    a = ap.parse_args()
    {"msgs": cmd_msgs, "clock": cmd_clock}[a.cmd](a)


if __name__ == "__main__":
    main()
