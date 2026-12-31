"""RTL-SDR receive path: rtl_fm FM-demodulates the channel to 48 kHz audio for the modem, or
rtl_sdr delivers I/Q that FmChannel demodulates here, on a frequency that may move (Doppler).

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


IQ_FS = 240_000


def find_rtl(name="rtl_fm"):
    exe = shutil.which(name)
    if exe:
        return exe
    p = pathlib.Path(os.environ.get("TEMP", "/tmp")) / "rtlsdr" / "x64" / f"{name}.exe"
    if p.is_file():
        return str(p)
    raise RuntimeError(f"{name} not found (put it on PATH or in %TEMP%/rtlsdr/x64)")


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


class _RtlProcess:
    """An rtl_* child process streaming to stdout, read by self._pump on a daemon thread."""

    def _start(self, cmd):
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        # the child would otherwise outlive a crashed or killed caller and hold the dongle
        atexit.register(self.close)
        _kill_with_parent(self.proc)
        self.running = True
        threading.Thread(target=self._pump, daemon=True).start()

    def close(self):
        self.running = False
        atexit.unregister(self.close)
        if self.proc.poll() is not None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class SdrSource(_RtlProcess):
    """Streams float32 audio blocks at 48 kHz to on_audio(x) from an rtl_fm subprocess."""

    def __init__(self, freq_hz, on_audio, gain=None, ppm=0, squelch=0, fir=None):
        """fir=9: rtl_fm's low-leakage downsampling filter; needed when a strong transmitter is
        nearby on another frequency (it otherwise leaks in and reads as a carrier)."""
        cmd = [find_rtl(), "-f", str(int(freq_hz)), "-M", "fm", "-s", str(M.FS),
               "-l", str(squelch), "-p", str(ppm)]
        if gain is not None:
            cmd += ["-g", str(gain)]
        if fir:
            cmd += ["-F", str(fir)]
        cmd.append("-")
        self.on_audio = on_audio
        self._start(cmd)

    def _pump(self):
        block = M.FS // 20 * 2  # 50 ms of int16
        while self.running:
            raw = self.proc.stdout.read(block)
            if not raw:
                break
            x = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
            self.on_audio(x)


class IqSource(_RtlProcess):
    """Streams complex64 I/Q blocks (50 ms at IQ_FS) to on_iq(x, clip) from an rtl_sdr subprocess;
    clip = fraction of the raw bytes at full scale. If the stream ends by itself (dongle
    unplugged or in use), on_iq(None, 0.0) is called once."""

    BLOCK = IQ_FS // 20 * 2  # bytes

    def __init__(self, center_hz, on_iq, gain=0):
        """gain in dB, 0 = automatic."""
        self.on_iq = on_iq
        # -b: small USB transfers; the default hands over 0.55 s at a time
        self._start([find_rtl("rtl_sdr"), "-f", str(int(center_hz)), "-s", str(IQ_FS),
                     "-g", str(gain), "-b", "16384", "-"])

    def _pump(self):
        buf = bytearray()
        while self.running:
            raw = self.proc.stdout.read(self.BLOCK - len(buf))
            if not raw:
                break
            buf += raw
            if len(buf) < self.BLOCK:
                continue
            u = np.frombuffer(bytes(buf), dtype=np.uint8)
            buf.clear()
            clip = np.count_nonzero((u == 0) | (u == 255)) / len(u)
            x = ((u.astype(np.float32) - 127.5) / 127.5).view(np.complex64)
            self.on_iq(x, clip)
        if self.running:
            self.on_iq(None, 0.0)


class Channel:
    """One channel out of an I/Q stream: mix, low-pass, decimate. The offset may change on every
    call; oscillator and filter state carry over without a break."""

    def __init__(self, fs=IQ_FS, decim=25, cutoff_hz=4800, taps=241):
        self.h = self.lowpass(fs, cutoff_hz, taps)
        self.fs, self.decim = fs, decim
        self.phase = 0.0
        self.tail = np.zeros(taps - 1, np.complex64)
        self.skip = 0       # filtered samples to drop before the next decimated one

    @staticmethod
    def lowpass(fs, cutoff_hz, taps):
        n = np.arange(taps) - (taps - 1) / 2
        h = 2 * cutoff_hz / fs * np.sinc(2 * cutoff_hz / fs * n) * np.hamming(taps)
        return (h / h.sum()).astype(np.float32)

    @property
    def noise_hz(self):
        """Noise bandwidth of the filter"""
        return float(np.sum(self.h.astype(np.float64) ** 2) * self.fs)

    def process(self, x, offset_hz):
        """Samples of the channel at fs / decim"""
        w = -2 * np.pi * offset_hz / self.fs
        mixed = np.concatenate([self.tail, (x * np.exp(1j * (self.phase + w * np.arange(len(x)))))
                                .astype(np.complex64)])
        self.phase = (self.phase + w * len(x)) % (2 * np.pi)
        self.tail = mixed[len(mixed) - len(self.tail):]
        if not len(x):
            return np.zeros(0, np.complex64)
        y = np.convolve(mixed, self.h, "valid")[self.skip::self.decim]
        self.skip = (self.skip - len(x)) % self.decim
        return y


class FmChannel(Channel):
    """One FM channel out of an I/Q stream: a Channel with a discriminator."""

    def __init__(self, fs=IQ_FS, decim=5, cutoff_hz=8000, taps=161):
        super().__init__(fs, decim, cutoff_hz, taps)
        self.last = None    # last decimated sample of the previous call

    def process(self, x, offset_hz):
        """-> (audio, power, mean_hz). audio: +-3 kHz deviation = +-0.5; power: mean in the
        channel; mean_hz: mean frequency relative to offset_hz."""
        y = super().process(x, offset_hz)
        if not len(y):
            return np.zeros(0, np.float32), 0.0, 0.0
        prev = np.concatenate([[y[0] if self.last is None else self.last], y[:-1]])
        self.last = y[-1]
        hz = np.angle(y * np.conj(prev)) * (self.fs / self.decim) / (2 * np.pi)
        return (np.clip(hz / 6000, -1, 1).astype(np.float32), float(np.mean(np.abs(y) ** 2)),
                float(np.mean(hz)))
