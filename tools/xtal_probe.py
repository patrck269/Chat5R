"""Crystal of the radio chip as clock reference: capture tone 1 of the chip on PA4 and time it against the USB frames.

python tools/xtal_probe.py RADIO look  TONE_HZ [GAIN] [HALVES] [MODE]     one capture, printed
python tools/xtal_probe.py RADIO run   TONE_HZ EVERY_S MINUTES [GAIN] [HALVES] [MODE]   log to build/xtal-RADIO.jsonl

Receives only. Needs a probe build with "!CAP" (ENABLE_C5R_PROBE, ENABLE_C5R_LR).
"""
import json
import sys
import time

import numpy as np

import shift_lib as S

CPU = 48e6
TIM = 48000000 // 20480          # processor cycles per sample, as the firmware sets timer 3
FS = CPU / TIM


def word(hz):
    return round(hz * 10.32444)


def true_hz(w):
    return w / 10.32444


def capture(r, mode=0x6242, halves=20):
    """-> dict with the samples, the processor cycle of every sample, and two USB frame starts"""
    r.drain("!C")
    head = r.cmd(f"!CAP {mode:04X} {halves:02X}", ("!CAP", "!ERR"), 5)
    if head.startswith("!ERR"):
        raise RuntimeError(head)
    v = [int(x) for x in head.split()[1:]]
    lines, t0 = [], time.monotonic()
    while len(lines) < v[0] and time.monotonic() - t0 < 5:
        lines += [q[3:] for q in r.drain("!C ") if len(q) >= 99]
        time.sleep(0.01)
    if len(lines) != v[0]:
        raise RuntimeError(f"{len(lines)} of {v[0]} lines")
    x = np.array([int(q[i:i + 3], 16) for q in lines for i in range(0, 96, 3)], float)
    # when the first half (samples 0 to 31) was copied, `done` more had been stored; the timer's last overflow
    # started the newest of these, or the one after it if that conversion was still running (4.5 us)
    at, cnt, left = v[1:4]
    done = -left % 32
    first = at - cnt - (31 + done + (cnt < 216)) * TIM
    return dict(x=x, first=first, cnt=cnt, left=left, sof=((v[4], v[5]), (v[6], v[7])), r47=(v[8], v[9]))


def phase(x, hz_per_sample, skip=0):
    """amplitude, phase in turns at sample 0, rest noise of a tone of known frequency (cycles per sample)"""
    n = np.arange(len(x)) + skip
    a = np.stack([np.cos(2 * np.pi * hz_per_sample * n), np.sin(2 * np.pi * hz_per_sample * n), np.ones(len(x))], 1)
    c, *_ = np.linalg.lstsq(a, x, rcond=None)
    return np.hypot(c[0], c[1]), np.arctan2(-c[1], c[0]) / (2 * np.pi), (x - a @ c).std()


def fit(x, f0, span=0.01):
    """frequency (cycles per sample) with the smallest rest around f0"""
    best = f0
    for s in (span, span / 20, span / 400):
        g = best * (1 + np.linspace(-s, s, 41))
        best = g[np.argmin([phase(x, f)[2] for f in g])]
    return best


def main():
    r = S.Radio(sys.argv[1])
    what, hz = sys.argv[2], float(sys.argv[3])
    a = sys.argv[4:]
    every, minutes = (float(a.pop(0)), float(a.pop(0))) if what == "run" else (0, 0)
    gain = int(a[0]) if a else 28
    halves = int(a[1]) if len(a) > 1 else 20
    mode = int(a[2], 16) if len(a) > 2 else 0x6242
    w = word(hz)
    old = r.cmd("!REG 71", ("!REG",)), r.cmd("!REG 70", ("!REG",))
    r.cmd(f"!REG 71 {w:04X}", ("!REG",))
    r.cmd(f"!REG 70 {0x80E0 | gain << 8:04X}", ("!REG",))
    try:
        if what == "look":
            for m in (mode,):
                c = capture(r, m, halves)
                x = c["x"]
                mid = x[6 * 32:-4 * 32]
                f = fit(mid, true_hz(w) / FS)
                amp, ph, rest = phase(mid, f)
                print("sof", c["sof"], "REG_47", [hex(q) for q in c["r47"]], "cnt", c["cnt"], "left", c["left"])
                print(f"tone word {w} = {true_hz(w):.2f} Hz: found {f * FS:.2f} Hz on the processor's clock"
                      f" ({(f * FS / true_hz(w) - 1) * 1e6:.0f} ppm), amplitude {amp:.1f}, rest {rest:.2f}, mean {mid.mean():.0f}")
                for i in range(0, len(x), 32):
                    print(i // 32, f"{x[i:i+32].mean():7.1f} {np.ptp(x[i:i+32]):6.0f}", end=" |" if i // 32 % 5 < 4 else "\n")
                np.save("build/xtal-look.npy", x)
                print()
        else:
            with open(f"build/xtal-{sys.argv[1]}.jsonl", "a") as out:
                end = time.monotonic() + minutes * 60
                n = 0
                while time.monotonic() < end:
                    t = time.monotonic()
                    try:
                        c = capture(r, mode, halves)
                        c["x"] = [int(q) for q in c["x"]]
                        print(json.dumps(dict(pc=time.time(), w=w, **c)), file=out, flush=True)
                        n += 1
                    except RuntimeError as e:
                        print(time.strftime("%H:%M:%S"), e, flush=True)
                    time.sleep(max(0, every - (time.monotonic() - t)))
                print(n, "captures")
    finally:
        for q in old[::-1]:
            p = q.split()
            r.cmd(f"!REG {p[1]} {p[2]}", ("!REG",))
        r.close()


if __name__ == "__main__":
    main()
