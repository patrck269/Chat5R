"""The apps DATA TX and DATA RX on this computer, sources unchanged, with a fake radio and a computer that can fail (tools/fm_app_test.c):
what goes out, when they end and why, and that nothing stays keyed. Needs gcc.

  python tools/fm_app_test.py            all cases
SPDX-License-Identifier: Apache-2.0 """
import pathlib
import struct
import subprocess
import sys

import numpy as np

import fm_codec as K

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "build"
GAINS = np.round(np.arange(128) * 105 / 127).astype(np.uint8)
LEVELS = np.array([-91, -30, 30, 91])
SENT, HOST, NOT_ALLOWED, EXIT, STUCK, REFUSED, TIME = range(7)
bad = 0


def build(app, name, *defs):
    o = OUT / f"apptest-{name}.exe"
    subprocess.run(["gcc", "-O1", "-w", "-fno-strict-aliasing", "-D_Static_assert(...)=", "-I", str(ROOT / "tools/fake_radio"), "-I", str(ROOT / "fw-k1/App/apps"),
                    "-I", str(ROOT / "fw-k1/App/apps" / app), f'-DAPP="{app}_app.c"', *defs, "-o", str(o), str(ROOT / "tools/fm_app_test.c"),
                    # the app keeps addresses in 32 bits
                    *(["-Wl,--image-base=0x400000", "-Wl,--disable-dynamicbase", "-Wl,--disable-high-entropy-va"] if sys.platform == "win32" else ["-no-pie"])], check=True)
    return o


def run(exe, fault, text, reason, seconds, keyed=None):
    """seconds, keyed: (at least, at most)"""
    global bad
    r = subprocess.run([str(exe), fault, str(OUT / "apptest.in"), str(OUT / "apptest.out")], capture_output=True, text=True, timeout=300)
    v = r.stdout.split()
    ok = r.returncode == 0 and int(v[2]) == reason and v[3] == "1" and v[5] == "0" and seconds[0] <= float(v[0]) <= seconds[1] and \
        (keyed is None or keyed[0] <= float(v[1]) <= keyed[1])
    bad += not ok
    print("ok  " if ok else "FAIL", f"{text}: " + (f"ends after {v[0]} s, keyed for {v[1]} s, reason {v[2]}" if r.returncode == 0 else r.stdout.strip()), flush=True)


def parameters(n, lead=350):
    pulse = np.zeros((32, 6), np.int8)
    for p in range(32):                 # a straight line from symbol to symbol
        pulse[p, 2], pulse[p, 3] = 64 - 2 * p, 2 * p
    return GAINS.tobytes() + pulse.tobytes() + LEVELS.astype(np.int8).tobytes() + struct.pack("<IHHHH", n, 0x3680, 1, 2, lead)


def main():
    lib, rng = K.library(), np.random.default_rng(1)
    n, sym = K.symbols(lib, 4, [rng.integers(0, 256, K.DATA).astype(np.uint8).tobytes() for _ in range(20)])

    def computer(n, lead=350):
        (OUT / "apptest.in").write_bytes(parameters(n, lead) + sym)

    tx, free, rx = build("datatx", "tx", "-DTX"), build("datatx", "free", "-DTX", "-DMOST_SYMBOLS=0xFFFFFFFFu"), build("datarx", "rx")
    none, burst = (0, 0), n / 9600 + 0.37
    print("DATA TX")
    computer(n)
    run(tx, "none", "a burst", SENT, (burst, burst + 0.3), (burst, burst + 0.1))
    y = np.fromfile(OUT / "apptest.out", np.int8).astype(float)
    a = np.frombuffer(sym, np.uint8)
    s = np.stack([a >> 6, a >> 4 & 3, a >> 2 & 3, a & 3], 1).ravel()[:n]
    at = (np.arange(n)[:, None] + np.arange(2, 8, 0.05)) * 26e6 * 3 / 1024 / 9600
    got = y[np.clip(np.round(at).astype(int), 0, len(y) - 1)] * 127 / 105
    wrong = (np.abs(got[..., None] - LEVELS).argmin(-1) != s[:, None]).sum(0).min()
    global bad
    bad += wrong > 0
    print("ok  " if wrong == 0 else "FAIL", f"{wrong} of {n} symbols wrong")
    run(tx, "usb frames too fast", "a clock measured wrong is not used", SENT, (burst - 0.3, burst + 0.3))
    run(tx, "computer stops", "the computer stops", HOST, (0, 3))
    run(tx, "no parameters", "the computer sends no parameters", HOST, (0, 1.2), none)
    run(tx, "not allowed", "may not transmit here", NOT_ALLOWED, (0, 1), none)
    run(tx, "exit", "EXIT", EXIT, (1.2, 2))
    run(tx, "exit held", "EXIT held for good", EXIT, (1.2, 5))
    run(tx, "interrupt stops", "the interrupt stops", STUCK, (0, 3))
    run(tx, "usb takes nothing", "USB takes nothing", -1, (0, 5))
    print("DATA TX, the computer delivers for ever")
    computer(76800, 500)
    run(tx, "none", "the longest burst", SENT, (8.5, 8.8), (8.5, 8.6))
    for count, lead in ((76801, 350), (0xFFFFFFFF, 350), (0xFFFFFFF8, 350), (1000, 501), (1000, 65535), (1000, 0)):
        computer(count, lead)
        run(tx, "none", f"{count} symbols, {lead} ms of lead-in", REFUSED, (0, 0.1), none)
    computer(76800)
    run(tx, "slow timer", "symbols four times too slow", TIME, (9.98, 10.2), (9.98, 10.05))
    computer(0x7FFFFFFF)
    run(free, "none", "without the limit of symbols", TIME, (9.98, 10.2), (9.98, 10.05))
    run(free, "computer stops late", "the same, the computer stops 0.3 s before the end of the time", TIME, (9.98, 10.2), (9.98, 10.05))
    print("DATA RX")
    run(rx, "none", "a byte from the computer after 2 s", SENT, (2, 2.1))
    run(rx, "exit", "EXIT", EXIT, (1.2, 2))
    run(rx, "exit held", "EXIT held for good", EXIT, (1.2, 5))
    run(rx, "converter stops", "the converter stops", STUCK, (1.5, 2))
    run(rx, "usb takes nothing", "the computer takes nothing", -1, (1.5, 2))
    run(rx, "program hangs", "the computer takes everything for ever", TIME, (11.9, 12.3))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
