"""RTL-SDR receive path: rtl_fm FM-demodulates the channel to 48 kHz audio for the modem.

No de-emphasis: Chat5R transmitters send FFSK without pre-emphasis.
"""
import atexit
import os
import pathlib
import shutil
import subprocess
import sys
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


def _kill_with_parent(proc):
    """Windows: put the child in a job that is killed when this process's handle to it closes,
    which also happens when this process is killed (atexit handlers do not run then)."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    class IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in
                    ("r_ops", "w_ops", "o_ops", "r_bytes", "w_bytes", "o_bytes")]

    class BasicLimits(ctypes.Structure):
        _fields_ = [("per_process_time", ctypes.c_int64), ("per_job_time", ctypes.c_int64),
                    ("flags", wintypes.DWORD), ("min_ws", ctypes.c_size_t),
                    ("max_ws", ctypes.c_size_t), ("active", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("sched", wintypes.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("basic", BasicLimits), ("io", IoCounters), ("proc_mem", ctypes.c_size_t),
                    ("job_mem", ctypes.c_size_t), ("peak_proc_mem", ctypes.c_size_t),
                    ("peak_job_mem", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)
    info = ExtendedLimits()
    info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info))
    if not k32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(int(proc._handle))):
        raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject")
    _jobs.append(job)  # the handle stays open for this process's lifetime


_jobs = []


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
        # rtl_fm would otherwise outlive a crashed or killed caller and hold the dongle
        atexit.register(self.close)
        _kill_with_parent(self.proc)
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
