"""RTL-SDR receive path: rtl_fm FM-demodulates the channel to 48 kHz audio for the modem.

No de-emphasis: Chat5R transmitters send FFSK without pre-emphasis.
"""
import atexit
import os
import pathlib
import shutil
import subprocess
import threading

import numpy as np

from . import modem as M


def find_rtl_fm():
    exe = shutil.which("rtl_fm")
    if exe:
        return exe
    p = pathlib.Path(os.environ.get("TEMP", "/tmp")) / "rtlsdr" / "x64" / "rtl_fm.exe"
    if p.is_file():
        return str(p)
    raise RuntimeError("rtl_fm not found (put it on PATH or in %TEMP%/rtlsdr/x64)")


class SdrSource:
    """Streams float32 audio blocks at 48 kHz to on_audio(x) from an rtl_fm subprocess."""

    def __init__(self, freq_hz, on_audio, gain=None, ppm=0, squelch=0, fir=None):
        """fir=9: rtl_fm's low-leakage downsampling filter; needed when a strong transmitter is
        nearby on another frequency (it otherwise leaks in and reads as a carrier)."""
        cmd = [find_rtl_fm(), "-f", str(int(freq_hz)), "-M", "fm", "-s", str(M.FS),
               "-l", str(squelch), "-p", str(ppm)]
        if gain is not None:
            cmd += ["-g", str(gain)]
        if fir:
            cmd += ["-F", str(fir)]
        cmd.append("-")
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        atexit.register(self.close)  # rtl_fm would otherwise outlive a crashed caller and hold the dongle
        self.on_audio = on_audio
        self.running = True
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        block = M.FS // 20 * 2  # 50 ms of int16
        while self.running:
            raw = self.proc.stdout.read(block)
            if not raw:
                break
            x = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
            self.on_audio(x)

    def close(self):
        self.running = False
        if self.proc.poll() is not None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
