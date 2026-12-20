"""Check the ESP32 integer modem (esp32/src/modem.c) against the Python modem, on the PC.

  python esp32/test/check_modem.py

Builds esp32/test/harness.c with gcc in WSL (Ubuntu-22.04), then:
  RX: the 20 frames of spec/vectors.json, modulated by py/chat5r/modem.py, resampled to
      9,600 Hz with sample-rate errors of 0, +-1 and +-2 % (the C3 ADC clock is not exact),
      12-bit quantised with a DC offset; then with white noise, against the Python receiver.
  TX: frames sent by the C transmitter (19,200 Hz PWM levels) decoded by the Python receiver.
"""
import json
import pathlib
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "py"))
from chat5r import frame as F  # noqa: E402
from chat5r import modem as M  # noqa: E402

OUT = ROOT / "esp32" / "test" / "out"
WSL_ROOT = "/mnt/" + ROOT.drive[0].lower() + ROOT.as_posix()[2:]
HARNESS = "/tmp/c5r_esp32_harness"


def wsl(cmd):
    r = subprocess.run(["wsl", "-d", "Ubuntu-22.04", "--exec", "bash", "-lc", cmd],
                       capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"WSL command failed:\n{cmd}\n{r.stdout}{r.stderr}")
    return r.stdout


def build():
    core = f"'{WSL_ROOT}/core'"
    src = f"'{WSL_ROOT}/esp32/src'"
    wsl(f"gcc -O2 -Wall -Wextra -I{src} -I{core} {src}/modem.c {core}/c5r_frame.c {core}/c5r_golay.c "
        f"{core}/c5r_huff.c '{WSL_ROOT}/esp32/test/harness.c' -o {HARNESS}")


def c_rx(x9600: np.ndarray):
    p = OUT / "rx.s16"
    x9600.astype("<i2").tofile(p)
    return [bytes.fromhex(l) for l in wsl(f"{HARNESS} rx '{WSL_ROOT}/esp32/test/out/rx.s16'").split()]


def c_tx(frame: bytes, lead_ms: int) -> np.ndarray:
    wsl(f"{HARNESS} tx {frame.hex()} {lead_ms} '{WSL_ROOT}/esp32/test/out/tx.u8'")
    return np.fromfile(OUT / "tx.u8", dtype=np.uint8)


def matched(got, want):
    """Frames of `want` received intact, in order (a missed frame doesn't shift the rest)."""
    n = i = 0
    for g in got:
        j = i
        while j < len(want) and want[j] != g:
            j += 1
        if j < len(want):
            n += 1
            i = j + 1
    return n


def resample(x, fs_in, fs_out):
    t = np.arange(int(len(x) * fs_out / fs_in)) * (fs_in / fs_out)
    return np.interp(t, np.arange(len(x)), x)


def to_adc(x, amplitude=1400, dc=2048):
    return np.clip(np.round(x * amplitude / 0.5 + dc), 0, 4095).astype(np.int16)


def main():
    OUT.mkdir(exist_ok=True)
    build()
    vec = json.load(open(ROOT / "spec" / "vectors.json"))
    frames = [bytes.fromhex(v["frame"]) for v in vec]
    gap = np.zeros(int(0.3 * M.FS), np.float32)
    audio = np.concatenate([np.concatenate([M.modulate(bytes.fromhex(v["tx"]), 100, level=0.5), gap])
                            for v in vec])
    ok_all = True

    print("RX, clean, sample-rate error:")
    for err in (0.0, 0.01, -0.01, 0.02, -0.02):
        got = c_rx(to_adc(resample(audio, M.FS, 9600 * (1 + err))))
        n = matched(got, frames)
        ok_all &= n == len(frames) if abs(err) <= 0.01 else True
        print(f"  {err:+.0%}: {n}/{len(frames)} frames intact ({len(got)} decoded)")

    print("RX with white noise (100 frames), C at 9,600 Hz vs Python on the same signal:")
    rng = np.random.default_rng(1)
    clean = resample(np.concatenate([audio] * 5), M.FS, 9600)
    want = frames * 5
    for sigma in (0.15, 0.25, 0.35, 0.45):
        noisy = clean + rng.normal(0, sigma, len(clean)) * 0.5
        n_c = matched(c_rx(to_adc(noisy)), want)
        n_py = matched([d for d, _ in M.decode_audio(resample(noisy, 9600, M.FS).astype(np.float32))], want)
        print(f"  noise {sigma:.2f} x tone: C {n_c}/100, Python {n_py}/100")
        if sigma == 0.15:
            ok_all &= n_c >= 98

    print("TX (C transmitter, Python receiver):")
    n_ok = 0
    for v, f in zip(vec, frames):
        u8 = c_tx(bytes.fromhex(v["tx"]), 300)
        lead = int(np.argmax(u8 != 128))
        x = resample((u8.astype(np.float32) - 128) / 254, 19200, M.FS).astype(np.float32)
        got = [d for d, _ in M.decode_audio(x)]
        n_ok += got == [f]
        if lead != 300 * 19200 // 1000:
            print(f"  lead-in {lead} samples, expected {300 * 19200 // 1000}")
            ok_all = False
    print(f"  {n_ok}/{len(vec)} frames intact")
    ok_all &= n_ok == len(vec)
    print("PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
