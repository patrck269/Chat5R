"""Attempt every feasible amateur FM satellite pass: follow the Doppler shift, record the
downlink on the RTL-SDR, send short Chat5R frames through the satellite with the K5, and log
which of them come back down. A K1 on COM7 listens on the downlink too, if there is one: it
reports Chat5R frames only (no signal level, no voice) and needs no SDR.

  python tools/sat_track.py passes [--hours 24] [--min-el 10]     the schedule
  python tools/sat_track.py calibrate                             SDR frequency error
  python tools/sat_track.py selftest                              K5 split, tone, leak, SDR gain
  python tools/sat_track.py run [--hours 24] [--min-el 10] [--no-tx] [--no-audio] [--no-k1]
                                [--skip ISS,...]
  python tools/sat_track.py status | stop | report [run_dir]

Station position: C5R_LAT, C5R_LON (degrees) and C5R_ALT (metres) in local.env, or --lat --lon
--alt. The K5 is on COM8 with a 2 m / 70 cm antenna, on its charger; the RTL-SDR has its own
antenna. --skip (also for passes) leaves out satellites known to be off. Output goes to
build/sat/<start time>/: run.log, events.jsonl, passes.jsonl, and per pass a per-second CSV and
the demodulated audio. Needs skyfield (pip install skyfield).

A frame is only sent when the satellite is at least 10 degrees up, the SDR hears no voice on the
downlink and the radio's own listen-before-talk is clear.
"""
import argparse
import collections
import csv
import datetime as dt
import json
import pathlib
import queue
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import wave
from dataclasses import dataclass, field
from typing import Optional

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
import numpy as np  # noqa: E402

from chat5r import frame as F  # noqa: E402
from chat5r import huff  # noqa: E402
from chat5r import link as L  # noqa: E402
from chat5r import modem as M  # noqa: E402
from chat5r.config import callsign, setting  # noqa: E402
from chat5r.links import SerialLink  # noqa: E402
from chat5r.sdr import FmChannel, IqSource  # noqa: E402

OUT = ROOT / "build" / "sat"
C = 299_792_458.0
MIN_TX_EL = 10.0


# ---- satellites, orbit, schedule and policy ----

@dataclass(frozen=True)
class Sat:
    key: str
    src: tuple          # ("norad", number) | ("name", CelesTrak name) | ("satnogs", sat_id)
    up_hz: int
    tone: str
    down_hz: int
    tx: str = "yes"     # "yes" | "sunlit" | "no"
    prio: int = 0

    @property
    def mode(self):
        return "vu" if self.up_hz < 300e6 else "uv"


# Frequencies: AMSAT FM satellite page, 2026-12-17
SATS = [
    Sat("SO-131", ("satnogs", "AZNB-1972-1511-6151-8557"), 145925000, "-", 436888000),
    Sat("SO-50", ("norad", 27607), 145850000, "67.0", 436795000),
    Sat("AO-123", ("norad", 61781), 145850000, "67.0", 435400000),
    Sat("ISS", ("norad", 25544), 145990000, "67.0", 437800000),
    Sat("RS95S", ("name", "QMR-KWT-2"), 145920000, "67.0", 436950000),
    Sat("PO-101", ("norad", 43678), 437500000, "141.3", 145900000),
    Sat("CAS-3H", ("norad", 40908), 144350000, "-", 437200000),
    # the owner asks for no access in eclipse
    Sat("AO-91", ("norad", 43017), 435250000, "67.0", 145960000, tx="sunlit"),
    Sat("AO-27", ("norad", 22825), 145850000, "-", 436795000, tx="no", prio=1),
] + [Sat(f"TEVEL2-{i}", ("group", f"TEVEL2-{i}"), 145970000, "-", 436400000, tx="no", prio=2)
     for i in range(1, 10)]


@dataclass
class Pass:
    """Per-second arrays over [aos, los] (unix seconds)."""
    sat: Sat
    aos: float
    los: float
    t: np.ndarray
    az: np.ndarray
    el: np.ndarray
    range_rate: np.ndarray                  # m/s, negative while approaching
    sunlit: Optional[np.ndarray] = None     # only for satellites with tx == "sunlit"

    @property
    def max_el(self):
        return float(self.el.max())

    def index(self, t):
        return int(np.clip(np.searchsorted(self.t, t), 0, len(self.t) - 1))

    def el_at(self, t):
        return float(np.interp(t, self.t, self.el))

    def rate_at(self, t):
        return float(np.interp(t, self.t, self.range_rate))

    def az_at(self, t):
        return float(self.az[self.index(t)])

    def sunlit_at(self, t):
        return self.sunlit is None or bool(self.sunlit[self.index(t)])


@dataclass
class Segment:
    pass_: Pass
    start: float
    end: float

    @property
    def sat(self):
        return self.pass_.sat

    def window(self):
        """Indices of the pass's seconds inside this segment."""
        t = self.pass_.t
        return np.nonzero((t >= self.start) & (t <= self.end))[0]


def rx_freq(f_hz, range_rate):
    """What the ground hears when the satellite sends f_hz."""
    return f_hz * (1 - range_rate / C)


def tx_freq(f_hz, range_rate):
    """What the ground must send for the satellite to hear f_hz."""
    return f_hz * (1 + range_rate / C)


def follows_satellite(down_hz, points):
    """Does what came in while we sent move with the satellite? points: (range rate, offset from
    the Doppler-corrected downlink in Hz). A repeater stays at one offset; a stray product of our
    own transmitter stays on one frequency, so its offset runs against the correction.
    -> True, False, or None when the points do not tell."""
    d = [rx_freq(down_hz, r) - down_hz for r, _ in points]
    if not d or max(d) - min(d) < 3000:
        return None
    slope = np.polyfit(d, [hz for _, hz in points], 1)[0]
    return True if abs(slope) < 0.3 else False if slope < -0.6 else None


def _source(down_hz, bursts):
    """Where bursts of (t, range rate, offset from the Doppler-corrected downlink in Hz) come from.
    Against the Doppler shift the offset has slope 0 for the satellite and -1 for a fixed frequency.
    -> "satellite", "ground", or None when the slope is not known well enough."""
    x, y = [], []
    for b in bursts:
        _, rate, hz = np.array(b, float).T
        d = rx_freq(down_hz, rate) - down_hz
        x.append(d - d.mean())
        y.append(hz - hz.mean())
    x, y = np.concatenate(x), np.concatenate(y)
    free, sxx = len(x) - len(bursts) - 1, x @ x
    if free < 3 or not sxx:
        return None
    slope = x @ y / sxx
    sigma = max(np.sqrt(((y - slope * x) ** 2).sum() / free), 30)
    if sigma / np.sqrt(sxx) > 0.1:
        return None
    return "satellite" if abs(slope) < 0.3 else "ground" if -1.4 < slope < -0.6 else None


def sort_heard(down_hz, points):
    """Sort what was heard, points of (t, range rate, offset), into satellite, ground and unclear."""
    bursts = []
    for p in points:
        if not bursts or p[0] - bursts[-1][-1][0] > 3:
            bursts.append([])
        bursts[-1].append(p)
    out, rest = {"satellite": [], "ground": [], "unclear": []}, []
    for b in bursts:
        if source := _source(down_hz, [b]):
            out[source] += b
        else:
            rest += b
    # too short to tell one by one: a repeater or a ground station keeps its frequency between them
    if rest:
        out[_source(down_hz, [rest]) or "unclear"] += rest
    return out


def _free(start, end, taken):
    """Parts of [start, end] outside the taken intervals."""
    out, t = [], start
    for a, b in sorted(taken):
        if a > t:
            out.append((t, min(a, end)))
        t = max(t, b)
        if t >= end:
            break
    if t < end:
        out.append((t, end))
    return [(a, b) for a, b in out if b > a]


def schedule(passes, guard_s=20, min_seg_s=120, min_el=10.0):
    """One receiver: give each pass, best first, the longest time nobody better wants.
    -> (segments in time order, [(pass, reason)] dropped)"""
    taken, segs, dropped = [], [], []
    for p in sorted(passes, key=lambda p: (p.sat.prio, -p.max_el)):
        a, b = max(_free(p.aos, p.los, taken), key=lambda i: i[1] - i[0], default=(0, 0))
        seg = Segment(p, a, b)
        w = seg.window()
        if b - a < min_seg_s or not len(w) or p.el[w].max() < min_el:
            dropped.append((p, "overlap"))
            continue
        taken.append((a - guard_s, b + guard_s))
        segs.append(seg)
    return sorted(segs, key=lambda s: s.start), dropped


def tx_ok(sat, el, sunlit, selftest, no_tx):
    """-> (may transmit now, reason when not)"""
    if no_tx:
        return False, "tx off"
    if sat.tx == "no":
        return False, "listen-only satellite"
    if selftest is None:
        return False, "no selftest"
    if not selftest["cross_band"]:
        return False, "radio refused split"
    if sat.tone != "-" and not selftest["tone_ok"]:
        return False, "no tone on data"
    if selftest["leak"][sat.mode]:
        return False, "local leak"
    if sat.tx == "sunlit" and not sunlit:
        return False, "eclipse"
    if el < MIN_TX_EL:
        return False, "low"
    return True, ""


def cadence(sat, utc):
    """(maximum frames per pass, minimum seconds between sends)"""
    if sat.key == "SO-131" and utc.weekday() == 2:     # its day for digital modes
        return 12, 20
    return 6, 45


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "chat5r-sat-track"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode()


def _tles(text):
    """CelesTrak three-line text -> {name: [line1, line2]}"""
    lines = [s.rstrip() for s in text.splitlines() if s.strip()]
    return {lines[i].strip(): lines[i + 1:i + 3] for i in range(0, len(lines) - 2, 3)
            if lines[i + 1].startswith("1 ") and lines[i + 2].startswith("2 ")}


def load_elements(cache_dir, log=print):
    """{key: [line1, line2]}: from the cache under 6 hours old, else fetched; what cannot be
    fetched comes from the cache whatever its age."""
    cache = cache_dir / "elements.json"
    old = json.loads(cache.read_text()) if cache.is_file() else {"fetched_utc": 0, "sats": {}}
    if time.time() - old["fetched_utc"] < 6 * 3600:
        return old["sats"]
    base = "https://celestrak.org/NORAD/elements/gp.php?FORMAT=tle&"
    urls = {"group": base + "GROUP=amateur"}
    for s in SATS:
        kind, value = s.src
        if kind == "satnogs":
            urls[s.src] = "https://db.satnogs.org/api/tle/?format=json&sat_id=" + value
        elif kind == "name":
            urls[s.src] = base + "NAME=" + urllib.parse.quote(value)
    got, failed = {}, False
    for k, url in urls.items():
        try:
            text = _get(url)
            if k != "group" and k[0] == "satnogs":
                got[k] = [[e["tle1"], e["tle2"]] for e in json.loads(text)]
            else:
                got[k] = _tles(text)
        except (OSError, ValueError, KeyError) as e:
            failed = True
            log(f"elements: {url.split('/')[2]}: {e}")
    sats = dict(old["sats"])
    group = got.get("group", {})
    by_norad = {int(v[0][2:7]): v for v in group.values() if v[0][2:7].strip().isdigit()}
    for s in SATS:
        kind, value = s.src
        if kind == "norad":
            el = by_norad.get(value)
        elif kind == "group":
            el = group.get(value)
        elif kind == "name":
            el = next(iter(got.get(s.src, {}).values()), None)
        else:
            el = next(iter(got.get(s.src, [])), None)
        if el:
            sats[s.key] = list(el)
        elif s.key not in sats:
            log(f"elements: none for {s.key}, skipped")
    if not sats:
        raise SystemExit("no orbital elements: no network and no cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"fetched_utc": old["fetched_utc"] if failed else time.time(),
                                 "sats": sats}))
    return sats


_eph = None     # None = not loaded, False = unavailable


def _sunlit(sat, t, log):
    global _eph
    if _eph is None:
        from skyfield.api import Loader
        try:
            _eph = Loader(str(OUT))("de421.bsp")
        except OSError as e:
            log(f"no ephemeris, treating satellites as in eclipse: {e}")
            _eph = False
    return sat.at(t).is_sunlit(_eph) if _eph else np.zeros(len(t), bool)


def predict(elements, site, t0_utc, hours, min_el=10.0, track_el=3.0, log=print, skip=()):
    """Passes above track_el that begin (or are in progress) in the next `hours` and reach
    min_el. site = (latitude, longitude, metres); t0_utc = unix seconds."""
    try:
        from skyfield.api import EarthSatellite, load, wgs84
    except ImportError:
        raise SystemExit("skyfield is missing: pip install skyfield")
    ts = load.timescale()
    here = wgs84.latlon(site[0], site[1], elevation_m=site[2])

    def times(unix):
        return ts.from_datetimes([dt.datetime.fromtimestamp(u, dt.timezone.utc) for u in unix])

    t_end = t0_utc + hours * 3600
    span = times([t0_utc, t_end + 3600])    # past the end: passes begun before it are whole
    out = []
    for s in SATS:
        if s.key not in elements or s.key in skip:
            continue
        sat = EarthSatellite(*elements[s.key], s.key, ts)
        aos = t0_utc    # a pass in progress at t0 starts there
        tt, ev = sat.find_events(here, span[0], span[1], altitude_degrees=track_el)
        for t, e in zip(tt, ev):
            unix = t.utc_datetime().timestamp()
            if e == 0:
                aos = unix
            if e != 2 or aos >= t_end:
                continue
            grid = np.arange(aos, unix, 1.0)
            if len(grid) < 2:
                continue
            tg = times(grid)
            alt, az, _, _, _, rate = (sat - here).at(tg).frame_latlon_and_rates(here)
            if alt.degrees.max() >= min_el:
                out.append(Pass(s, aos, unix, grid, az.degrees, alt.degrees, rate.m_per_s,
                                _sunlit(sat, tg, log) if s.tx == "sunlit" else None))
    return sorted(out, key=lambda p: p.aos)


def site_from(args):
    vals = []
    for name, default in (("lat", None), ("lon", None), ("alt", "30")):
        v = getattr(args, name)
        v = v if v is not None else setting("C5R_" + name.upper()) or default
        if v is None:
            raise SystemExit("set C5R_LAT and C5R_LON in local.env")
        vals.append(float(v))
    return tuple(vals)


# ---- receiver ----

CH = 40_000                 # downlink above the SDR's centre, clear of its DC spike
BUSY_SNR_DB = 6.0
BUSY_AUDIO_RMS = 0.05       # 0.5 = 3 kHz deviation
HEARD_SNR_DB = 3.0
SDR_USED = OUT / "sdr-used"     # touched when the SDR stops: is it still warm?


def voice_rms(audio):
    """RMS of roughly 300-2700 Hz: a CTCSS tone, or the discriminator noise of a weak
    unmodulated carrier, is not a voice."""
    n = len(audio) // 160
    if not n:
        return 0.0
    v = audio[:n * 160].reshape(n, 20, 8).mean(axis=2)
    return float(np.std(v - v.mean(axis=1, keepdims=True)))


class Receiver:
    """The SDR on one downlink: channel power against an empty reference channel, demodulated
    audio, Chat5R frames. Callbacks run on its worker thread:
      on_block(t, snr_db, p_ref, mean_hz, audio, clip)   every 50 ms
      on_row(t, {snr_db, afc_hz, audio_rms, clip, busy}) every second
      on_frame(text or None, header, t_frame, snr_db, afc_hz)"""

    def __init__(self, down_hz, ppm=0.0, gain=0, doppler_at=lambda t: 0.0, on_frame=None,
                 on_row=None, on_block=None, wav_path=None, record_from=0.0):
        self.down_hz, self.doppler_at = down_hz, doppler_at
        self.lo_hz = (down_hz - CH) * (1 + ppm * 1e-6)
        self.on_frame, self.on_row, self.on_block = on_frame, on_row, on_block
        self.record_from = record_from
        self.wav = None
        if wav_path:
            self.wav = wave.open(str(wav_path), "wb")
            self.wav.setnchannels(1)
            self.wav.setsampwidth(2)
            self.wav.setframerate(M.FS)
        self.hist = collections.deque(maxlen=60)        # 3 s of (t, snr_db, voice rms, mean_hz)
        self.snr_rows = collections.deque(maxlen=20)    # per-second medians
        self.error = None
        self.last_block = time.time()
        self.q = queue.Queue()
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()
        self.iq = IqSource(down_hz - CH, lambda x, clip: self.q.put((time.time(), x, clip)), gain)

    @property
    def lost(self):
        return self.error is not None or time.time() - self.last_block > 10

    def busy(self):
        return not self.lost and any(s >= BUSY_SNR_DB and a >= BUSY_AUDIO_RMS
                                     for _, s, a, _ in list(self.hist))

    def _run(self):
        try:
            self._work()
        except Exception as e:      # the owner sees it through `lost`
            self.error = f"receiver: {e!r}"

    def _work(self):
        sig, ref, demod = FmChannel(), FmChannel(), M.Demodulator()
        t0, sec, rows = None, None, []
        while (item := self.q.get()) is not None:
            t, x, clip = item
            if x is None:
                self.error = "sdr lost"
                return
            self.last_block = t
            if t0 is None:
                t0 = t - 0.05
            audio, p_sig, mean_hz = sig.process(x, rx_freq(self.down_hz, self.doppler_at(t)) - self.lo_hz)
            _, p_ref, _ = ref.process(x, -CH)
            snr = 10 * np.log10(max(p_sig, 1e-12) / max(p_ref, 1e-12))
            rms = voice_rms(audio)
            self.hist.append((t, snr, rms, mean_hz))
            if self.wav and t >= self.record_from:
                self.wav.writeframes((audio * 32767).astype("<i2").tobytes())
            if self.on_block:
                self.on_block(t, snr, p_ref, mean_hz, audio, clip)
            for data, start in demod.feed(audio):
                self._frame(data, t0 + start / M.FS)
            if sec is not None and int(t) != sec:
                s, hz, a, c = (np.array(v) for v in zip(*rows))
                strong = hz[s >= HEARD_SNR_DB]
                row = {"snr_db": round(float(np.median(s)), 2),
                       "afc_hz": round(float(np.median(strong))) if len(strong) else None,
                       "audio_rms": round(float(np.median(a)), 4), "clip": round(float(c.max()), 4),
                       "busy": int(self.busy())}
                self.snr_rows.append(row["snr_db"])
                if self.on_row:
                    self.on_row(t, row)
                rows = []
            sec = int(t)
            rows.append((snr, mean_hz, rms, clip))

    def _frame(self, data, t_frame):
        r = F.parse(data)
        if r is None or not self.on_frame:
            return
        hdr, payload = r
        text = None
        if hdr.type == F.T_TEXT:
            try:
                text = huff.decode(hdr.enc, payload)
            except ValueError:
                pass
        h = [b for b in list(self.hist) if b[0] >= t_frame] or list(self.hist)
        self.on_frame(text, hdr, t_frame, round(float(np.median([b[1] for b in h])), 1),
                      round(float(np.median([b[3] for b in h]))))

    def close(self):
        self.iq.close()
        self.q.put(None)
        self.worker.join(timeout=10)
        if self.wav:
            self.wav.close()
        SDR_USED.parent.mkdir(parents=True, exist_ok=True)
        SDR_USED.touch()


def collect(down_hz, seconds, ppm=0.0, gain=0, settle=0.5):
    """Blocks (t, snr_db, p_ref, mean_hz, audio, clip) of a stretch of reception."""
    blocks = []
    rx = Receiver(down_hz, ppm, gain, on_block=lambda *b: blocks.append(b))
    try:
        end = time.time() + 10
        while not blocks and not rx.lost and time.time() < end:
            time.sleep(0.05)
        while not rx.lost and (not blocks or blocks[-1][0] - blocks[0][0] < seconds + settle):
            time.sleep(0.05)
    finally:
        rx.close()
    if rx.error or not blocks:
        raise RuntimeError(rx.error or "sdr lost")
    return [b for b in blocks if b[0] - blocks[0][0] >= settle]


# ---- transmitter ----

LOCAL_GAIN = 0.9                    # SDR gain for our own transmitter on CH_446, the lowest: at
                                    # 8.7 it clips on some days (then both channels fill up and the
                                    # SNR reads near 0). On CH_144 the K5 is at full scale even here,
                                    # 20 ft away at its lowest power
PARK = "!RADIO 144930000 W 1 3"     # simplex, low power, this station's C5R PRI channel
CH_144, CH_446, RX_IDLE = 144_930_000, 446_100_000, 145_570_000


class Radio:
    """The K5, or the K1 as a receiver. Every command is retried once after reopening the port;
    when that does not help `available` is false until ensure() gets it back."""

    REFUSED = "the K5 refuses to transmit: see its screen (battery voltage, TX lock)"

    def __init__(self, log, name="K5", port="COM8", baud=38400, stubborn=True):
        """stubborn: spend up to half a minute and an adapter restart on getting it back."""
        self.log = log
        self.name, self.port, self.baud, self.stubborn = name, port, baud, stubborn
        self.link = None
        self.split = False
        self.events = queue.Queue()     # sent / refused / fail / msg, each with its time "t"
        self.on_air_by = 0.0            # earliest time the frame being sent can be over

    @property
    def available(self):
        return self.link is not None

    def _event(self, e):
        if e["type"] == "sent" and time.time() < self.on_air_by:
            # the K5 also answers !SENT when it refuses to key up (battery, TX lock)
            e = {**e, "type": "refused"}
        if e["type"] in ("sent", "refused", "fail", "msg"):
            self.events.put({**e, "t": time.time()})
        elif e["type"] == "log":
            self.log(f"{self.name}: {e['text']}")

    def _open(self):
        self.link = SerialLink(self.port, self.baud, self._event)

    def close(self):
        if self.link:
            link, self.link = self.link, None
            try:
                link.close()
            except OSError as e:
                self.log(f"{self.name} close: {e}")

    def _restart_adapter(self):
        ps = f"(Get-PnpDevice -PresentOnly | Where-Object FriendlyName -like '*({self.port})*').InstanceId"
        try:
            dev = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True,
                                 text=True, timeout=30).stdout.strip()
            if not dev:
                self.log(f"{self.name}: no {self.port} adapter present")
                return False
            # restarting a device needs an elevated session, which ssh gives
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "localhost",
                                f'pnputil /restart-device "{dev}"'], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.log(f"{self.name}: adapter restart failed: {e}")
            return False
        self.log(f"{self.name}: adapter restart: {' '.join((r.stdout + r.stderr).split())}")
        return r.returncode == 0

    def ensure(self):
        """Open the port if it is not; -> available"""
        if self.link or not self.stubborn:
            return self.probe()
        for i in range(3):
            if i:
                time.sleep(2)
            try:
                self._open()
                return True
            except OSError as e:
                self.log(f"{self.name} open: {e}")
        if self._restart_adapter():
            time.sleep(5)
            try:
                self._open()
                return True
            except OSError as e:
                self.log(f"{self.name} open after adapter restart: {e}")
        self.log(f"{self.name} unavailable")
        return False

    def probe(self):
        """One quick try, without touching the adapter; -> available"""
        if not self.link:
            try:
                self._open()
            except OSError:
                return False
        return True

    def command(self, line, expect):
        """Raises ConnectionError when the radio cannot be reached, RuntimeError on a refusal."""
        for attempt in (1, 2):
            if not self.ensure():
                break
            try:
                r = self.link.command(line, (expect, "!ERR"))
            except OSError as e:
                self.log(f"{self.name} {line!r}: {e}")
                self.close()
                continue
            if r.startswith(expect):
                return r
            if attempt == 2:
                raise RuntimeError(f"{self.name} refused {line!r}: {r}")
            # The K1 replays its last 256 bytes of commands, and garbles the next one, when a line
            # ends exactly at the end of its USB ring (usbd_cdc_if.c leaves the write position at 256)
            self.log(f"{self.name} {line!r}: {r}, trying again")
            time.sleep(1)
        raise ConnectionError(f"{self.name} unavailable")

    def tune(self, rx_hz, tx_hz, tone, power=7):
        rx, tx = round(rx_hz / 10) * 10, round(tx_hz / 10) * 10
        r = self.command(f"!RADIO {rx} W {power} 3 RPT {tx} {tone}", f"!RADIO {rx} {tx} ")
        self.split = True
        return r

    def listen(self, hz):
        """Receive on hz. Should the radio ever answer something by itself, that goes out at low
        power on the station's own channel, not on a satellite's downlink."""
        return self.tune(hz, CH_144, "-", power=1)

    def simplex(self, hz, power=1):
        self.command(f"!RADIO {hz} W {power} 3", f"!RADIO {hz} {hz} ")
        self.split = False

    def busylim(self, s):
        self.command(f"!BUSYLIM {s}", "!OK")

    def txd(self, ms):
        self.command(f"!TXD {ms}", "!OK")

    def send(self, text):
        """-> message id. Never retried: the frame may have gone out."""
        while not self.events.empty():
            self.events.get_nowait()
        if not self.link:
            raise ConnectionError("K5 unavailable")
        frame = F.build(*F.make_text(callsign(), 0, "CQ", 0, 0, text))
        self.on_air_by = time.time() + M.airtime_s(len(frame), txd_ms=700 if self.split else 300)
        try:
            return self.link.send("CQ", text)
        except OSError as e:
            self.close()
            raise ConnectionError(f"K5 send: {e}")
        except L.LinkError as e:
            raise RuntimeError(f"K5 refused to send: {e}")

    def send_wait(self, text, timeout=25):
        """-> (t_queued, t_sent or None)"""
        mid, t = self.send(text), time.time()
        while time.time() - t < timeout:
            try:
                e = self.events.get(timeout=0.2)
            except queue.Empty:
                continue
            if e["type"] == "refused" and e["id"] == mid:
                raise RuntimeError(self.REFUSED)
            if e["type"] in ("sent", "fail") and e["id"] == mid:
                return t, time.time() if e["type"] == "sent" else None
        return t, None

    def park(self):
        if not self.available:
            return
        try:
            if self.split:
                self.busylim(60)
            self.command(PARK, "!RADIO 144930000 144930000 ")
            self.split = False
        except (ConnectionError, RuntimeError) as e:
            self.log(f"{self.name}: park failed: {e}")


def new_k1(log):
    return Radio(log, "K1", "COM7", 115200, stubborn=False)


# ---- calibration and self-test ----

NOAA = [162400000 + 25000 * i for i in range(7)]


def _offset(blocks, min_snr=None):
    hz = [b[3] for b in blocks if min_snr is None or b[1] >= min_snr]
    return float(np.mean(hz)) if hz else None


def _calibrate_noaa(log):
    snr = {f: float(np.median([b[1] for b in collect(f, 2)])) for f in NOAA}
    f = max(snr, key=snr.get)
    log("calibrate: " + ", ".join(f"{k / 1e6:.3f} {v:.0f} dB" for k, v in snr.items()))
    if snr[f] < 10:
        return None
    d = [_offset(collect(f, 20)) for _ in range(3)]
    if max(d) - min(d) > 150:
        log(f"calibrate: {f / 1e6:.3f} spread {max(d) - min(d):.0f} Hz, too wide")
        return None
    return {"ppm": -float(np.median(d)) / (f - CH) * 1e6, "source": "noaa", "station_hz": f,
            "snr_db": round(snr[f], 1), "spread_hz": round(max(d) - min(d))}


def _calibrate_k5(radio, log):
    f, blocks, deltas = CH_446, [], []
    try:
        radio.simplex(f)
        rx = Receiver(f, gain=LOCAL_GAIN, on_block=lambda *b: blocks.append(b))
        try:
            time.sleep(3)
            for _ in range(3):
                n = len(blocks)
                radio.send_wait(f"DE {callsign()} cal")
                time.sleep(0.5)
                deltas.append(_offset(blocks[n:], 20))
        finally:
            rx.close()
        snr = max((b[1] for b in blocks), default=0.0)
    except (ConnectionError, RuntimeError) as e:
        log(f"calibrate: {e}")
        return None
    finally:
        radio.park()
    deltas = [d for d in deltas if d is not None]
    if not deltas:
        log("calibrate: K5 not heard")
        return None
    return {"ppm": -float(np.median(deltas)) / (f - CH) * 1e6, "source": "k5", "station_hz": f,
            "snr_db": round(float(snr), 1), "spread_hz": round(max(deltas) - min(deltas))}


def calibrate(radio, log, first=True):
    """SDR frequency error -> build/sat/sdr-cal.json. first=False: a quick repeat between
    passes; None when it fails. radio = None: do not transmit for it."""
    try:
        if first and not (SDR_USED.is_file() and time.time() - SDR_USED.stat().st_mtime < 600):
            log("calibrate: warming the SDR up for 2 minutes")
            collect(NOAA[3], 120)
        cal = _calibrate_noaa(log)
    except RuntimeError as e:       # no dongle: the run goes on without it
        log(f"calibrate: {e}")
        cal = None
    if not cal and not first:
        return None
    cal = cal or (radio and _calibrate_k5(radio, log)) or {"ppm": 0.0, "source": "none", "station_hz": 0,
                                                           "snr_db": 0, "spread_hz": 0}
    cal["ppm"] = round(cal["ppm"], 3)
    cal["utc"] = time.time()
    (OUT / "sdr-cal.json").write_text(json.dumps(cal))
    log(f"calibrate: {cal['ppm']} ppm from {cal['source']} {cal['station_hz'] / 1e6:.3f} MHz, "
        f"SNR {cal['snr_db']} dB, spread {cal['spread_hz']} Hz")
    return cal


def tone_level(audio, hz):
    """Is a CTCSS tone at hz there? -> (yes, dB above the neighbourhood, deviation in Hz)"""
    if len(audio) < 1.2 * M.FS:
        return False, 0.0, 0.0
    w = np.hanning(len(audio))
    x = np.abs(np.fft.rfft((audio - audio.mean()) * w))
    f = np.fft.rfftfreq(len(audio), 1 / M.FS)
    band = np.nonzero((f >= 55) & (f <= 80))[0]
    peak = band[np.argmax(x[band])]
    around = x[(f >= 40) & (f <= 120) & (np.abs(f - hz) > 3)]
    db = 20 * np.log10(x[peak] / np.median(around))
    return bool(abs(f[peak] - hz) <= 1 and db >= 10), float(db), float(2 * x[peak] / w.sum() * 6000)


def _test_tone(radio, tone, ppm, log):
    radio.tune(RX_IDLE, CH_446, tone, power=1)
    text, blocks, texts = f"DE {callsign()} selftest tone {tone}", [], []
    rx = Receiver(CH_446, ppm, LOCAL_GAIN, on_block=lambda *b: blocks.append(b),
                  on_frame=lambda s, *_: texts.append(s))
    try:
        time.sleep(3)
        end = time.time() + 60
        while rx.busy() and time.time() < end:      # the radio listens on another frequency
            time.sleep(0.5)
        n = len(blocks)
        _, sent = radio.send_wait(text)
        time.sleep(1)
    finally:
        rx.close()
    if sent is None:
        raise RuntimeError("the K5 did not send")
    strong = [b for b in blocks[n:] if b[1] >= 20]
    if not strong:      # says nothing about the tone; the test is repeated later
        raise RuntimeError(f"the SDR did not hear the K5 (best {max(b[1] for b in blocks[n:]):.0f} dB): "
                           "check its antenna")
    ok, db, dev = tone_level(np.concatenate([b[4] for b in strong]) if strong else np.zeros(0), float(tone))
    decoded = text in texts
    log(f"selftest: tone {tone}: decoded={decoded} tone {db:.0f} dB up, "
        f"{dev:.0f} Hz deviation, {len(strong) * 0.05:.1f} s of signal")
    return ok and decoded, round(dev)


def best_gain(rows):
    """The row that hears the weakest signal while the K5 transmits: lowest noise referred to
    the antenna. Little desense alone is not enough: at a low gain the SDR's own quantization
    noise hides both the transmitter's noise and the satellite."""
    return min([r for r in rows if r["clip"] <= 0.01] or rows[-1:], key=lambda r: r["noise_db"] - r["gain"])


def _k1_listen(k1, hz, log):
    try:
        k1.listen(hz)
    except (ConnectionError, RuntimeError) as e:
        log(f"selftest: {e}")
        return False
    k1.events.queue.clear()
    return True


def _k1_texts(k1):
    texts = []
    while not k1.events.empty():
        e = k1.events.get_nowait()
        if e["type"] == "msg":
            texts.append(e["text"])
    return texts


def _test_k1(radio, k1, log):
    """Does the K1 decode the K5, on both bands? Three tries each."""
    for f in (CH_144, CH_446):
        if not _k1_listen(k1, f, log):
            return False
        radio.simplex(f)
        for i in range(1, 4):
            text = f"DE {callsign()} selftest K1 {i}"
            radio.send_wait(text)
            time.sleep(1)
            if text in _k1_texts(k1):
                break
        else:
            log(f"selftest: K1 does not decode the K5 on {f / 1e6:.2f} MHz")
            return False
        log(f"selftest: K1 decodes the K5 on {f / 1e6:.2f} MHz (try {i})")
    return True


def _test_leak(radio, k1, mode, up_hz, down_hz, ppm, log):
    """Transmit at full power while listening on a downlink frequency, at falling SDR gains;
    with a K1, it listens there as well."""
    radio.tune(RX_IDLE, up_hz, "-")
    k1_on = k1 is not None and _k1_listen(k1, down_hz, log)
    rows = []
    for gain in (49.6, 40.2, 32.8, 25.4):
        blocks, frames = [], []
        rx = Receiver(down_hz, ppm, gain, on_block=lambda *b: blocks.append(b),
                      on_frame=lambda s, *_: frames.append(s))
        try:
            time.sleep(3.5)
            idle = float(np.median([b[2] for b in blocks[-40:]]))
            n = len(blocks)
            t0, sent = radio.send_wait(f"DE {callsign()} selftest {gain}")
            m = len(blocks)
            time.sleep(1.5)
        finally:
            rx.close()
        if sent is None or m <= n:
            raise RuntimeError("the K5 did not send")
        p = [b[2] for b in blocks[n:m]]
        # the reference channel's power rises with noise and falls with gain compression
        d = max(10 * np.log10(np.percentile(p, 90) / idle), -10 * np.log10(np.percentile(p, 10) / idle))
        rows.append({"gain": gain, "desense_db": round(float(d), 1),
                     "noise_db": round(float(10 * np.log10(np.percentile(p, 90))), 1),
                     "clip": round(float(max(b[5] for b in blocks[n:m])), 4), "leak": bool(frames)})
        log(f"selftest: {mode} gain {gain}: desense {d:.1f} dB, noise {rows[-1]['noise_db']} dB, "
            f"clip {rows[-1]['clip']}, "
            f"leak {rows[-1]['leak']}")
    best = best_gain(rows)
    k1_leak = not k1_on or bool(_k1_texts(k1))
    if k1_on:
        log(f"selftest: {mode} K1 leak {k1_leak}")
    return {"rows": rows, "leak": any(r["leak"] for r in rows), "gain": best["gain"],
            "desense_warning": best["desense_db"] > 3 or best["clip"] > 0.01, "k1_leak": k1_leak}


def pair_leak(radio, k1, sat, gain, ppm, log):
    """One full-power frame on a satellite's own frequency pair while it is below the horizon:
    what arrives on the downlink then comes straight from the K5. -> {"sdr", "k1"}, None when
    the test did not work."""
    blocks, frames, rx = [], [], None
    try:
        k1_on = k1 is not None and _k1_listen(k1, sat.down_hz, log)
        radio.tune(RX_IDLE, sat.up_hz, sat.tone)
        radio.busylim(15)
        rx = Receiver(sat.down_hz, ppm, gain, on_block=lambda *b: blocks.append(b),
                      on_frame=lambda s, *_: frames.append(s))
        time.sleep(3)
        n = len(blocks)
        _, sent = radio.send_wait(f"DE {callsign()} leak test")
        time.sleep(1.2)
        if sent is None or len(blocks) <= n:
            raise RuntimeError("the K5 did not send" if sent is None else "sdr lost")
    except (ConnectionError, RuntimeError) as e:
        log(f"{sat.key}: no leak test: {e}")
        return None
    finally:
        if rx:
            rx.close()
        radio.park()
    strong = sum(b[1] >= HEARD_SNR_DB for b in blocks[n:])
    r = {"sdr": bool(frames) or strong >= 6, "k1": bool(k1_on and _k1_texts(k1))}
    log(f"{sat.key}: leak test: SDR {r['sdr']} ({strong * 0.05:.1f} s, best "
        f"{max(b[1] for b in blocks[n:]):.0f} dB, {len(frames)} decoded), K1 {r['k1'] if k1_on else 'not used'}")
    return r


def selftest(radio, k1, ppm, log):
    """What the K5 can do and what it does to the receivers -> build/sat/selftest.json; None
    without K5. k1 = None: do not use one."""
    st = {"radio": False, "utc": time.time()}
    try:
        if radio.ensure():
            split = []
            for rx, tx, tone in ((436795000, 145850000, "67.0"), (145900000, 437500000, "141.3")):
                try:
                    r = radio.tune(rx, tx, tone, power=1)
                    split.append(r.startswith(f"!RADIO {rx} {tx} W 1 3 C0/1"))
                except RuntimeError as e:
                    log(str(e))
                    split.append(False)
            st.update(cross_band=all(split), tone_ok=False, arm_ok=False,
                      leak={"vu": False, "uv": False}, gain={"vu": 49.6, "uv": 49.6},
                      desense_warning={"vu": False, "uv": False}, rows={},
                      k1_found=False, k1_ok=False, k1_leak={"vu": True, "uv": True})
            log(f"selftest: cross_band {all(split)}")
            if all(split):
                radio.busylim(15)
                st["tone_ok"], st["tone_dev_hz"] = _test_tone(radio, "67.0", ppm, log)
                st["arm_ok"], st["arm_dev_hz"] = _test_tone(radio, "74.4", ppm, log)
                if k1:
                    st["k1_found"] = k1.probe()
                    st["k1_ok"] = st["k1_found"] and _test_k1(radio, k1, log)
                for mode, up, down in (("vu", CH_144, 436800000), ("uv", CH_446, 145900000)):
                    r = _test_leak(radio, k1 if st["k1_ok"] else None, mode, up, down, ppm, log)
                    for k in ("rows", "leak", "gain", "desense_warning", "k1_leak"):
                        st[k][mode] = r[k]
            st["radio"] = True
    except (ConnectionError, RuntimeError) as e:
        st = {"radio": False, "utc": time.time(), "error": str(e)}
        log(f"selftest failed, listening only: {e}")
    finally:
        radio.park()
        if k1:
            k1.park()
    (OUT / "selftest.json").write_text(json.dumps(st))
    log("selftest: " + json.dumps({k: v for k, v in st.items() if k != "rows"}))
    return st if st["radio"] else None


# ---- one pass ----

@dataclass
class Run:
    dir: pathlib.Path
    radio: Radio
    selftest: Optional[dict]
    cal: dict
    no_tx: bool
    no_audio: bool
    k1: Optional[Radio] = None
    leaks: dict = field(default_factory=dict)   # satellite key -> pair_leak()

    def log(self, text):
        line = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {text}"
        print(line, flush=True)
        with open(self.dir / "run.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def event(self, name, /, **kw):
        with open(self.dir / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"utc": round(time.time(), 3), "type": name, **kw}) + "\n")

    def stopping(self):
        return (self.dir / "stop").exists()

    def state(self, phase, seg=None):
        s = {"phase": phase}
        if seg:
            s.update(sat=seg.sat.key, start=seg.start, end=seg.end, max_el=round(seg.pass_.max_el, 1))
        (self.dir / "state.json").write_text(json.dumps(s))


class Attempt:
    """One segment: the SDR receives throughout, the K5 follows the Doppler shift and sends, and
    a K1 that passed the self-test follows the downlink when the K5 may send."""

    TX_TIMEOUT = 25     # s; !BUSYLIM 15 + lead-in + frame

    def __init__(self, run, seg, nn):
        self.run, self.seg, self.sat, self.p = run, seg, seg.sat, seg.pass_
        self.radio, self.st = run.radio, run.selftest
        self.leak = run.leaks.get(self.sat.key) or {"sdr": False, "k1": False}
        self.k1 = (run.k1 if self.st and self.st["k1_ok"] and not self.st["k1_leak"][self.sat.mode] and
                   not self.leak["k1"] else None)
        self.k1_set = 0.0
        self.last_close = 0.0       # when the last frame of ours ended
        self.lock = threading.Lock()    # both receivers report frames
        self.base = run.dir / f"{nn:02d}-{self.sat.key}-{dt.datetime.fromtimestamp(seg.start):%H%M}"
        self.gain = self.st["gain"][self.sat.mode] if self.st else 49.6
        self.pending = None         # {"kind": "frame" | "arm", "n", "id", "t"}
        self.sent_at = {}           # text -> (n, time queued)
        self.last_send = self.last_arm = self.last_tune = 0.0
        self.rx_set = self.tx_set = 0.0
        self.rows, self.repeats = [], []
        self.tx_spans = []          # (from, to): we were, or may have been, on the air
        self.n = {"queued": 0, "sent": 0, "busy_failed": 0, "lost": 0, "arm_attempts": 0,
                  "other_frames": 0, "retunes": 0}
        self.tx_on = False
        self.fault = ""             # why transmitting stopped during the pass
        self.csv = None

    def allowed(self, t):
        return tx_ok(self.sat, self.p.el_at(t), self.p.sunlit_at(t), self.st, self.run.no_tx)

    # receiver callbacks (worker thread)

    def on_row(self, t, row):
        if self.csv is None or not self.seg.start <= t <= self.seg.end:
            return
        self.rows.append({**row, "t": t})
        self.csv.writerow([f"{dt.datetime.fromtimestamp(t, dt.timezone.utc):%Y-%m-%dT%H:%M:%S}",
                           round(self.p.az_at(t), 1), round(self.p.el_at(t), 1),
                           round(self.p.rate_at(t)), *row.values()])

    def on_frame(self, text, hdr, t, snr, afc):
        self.heard("SDR", text, F.fmt_addr(hdr.src, hdr.src_ssid), t, snr_db=snr, afc_hz=afc)

    def heard(self, by, text, src, t, **level):
        info = {"sat": self.sat.key, "by": by, "t_rx": round(t, 3), **level,
                "el": round(self.p.el_at(t), 1), "az": round(self.p.az_at(t), 1)}
        with self.lock:
            mine = self.sent_at.get(text)
            if not mine:
                self.n["other_frames"] += 1
                self.run.event("frame", src=src, text=text, **info)
                self.run.log(f"{self.sat.key}: {by}: frame from {src}: {text!r}")
                return
            n, t_queued = mine
            before = next((r for r in self.repeats if r["n"] == n), None)
            if before and by in before["by"]:
                return
            info.update(n=n, since_queued_s=round(t - t_queued, 2))
            self.run.event("repeat", **info)
            if before:
                before["by"].append(by)
            else:
                self.repeats.append({**info, "by": [by]})
            by = (before or self.repeats[-1])["by"]
            if "K1" in by:
                self.run.log(f"{self.sat.key}: frame {n} REPEATED, heard by {', '.join(by)}")
            else:
                self.run.log(f"{self.sat.key}: frame {n} decoded by the SDR alone, SNR {level['snr_db']} dB: "
                             "judged when the pass ends")

    def ours(self, row):
        """Did we send during the second this row covers?"""
        return any(a <= row["t"] and row["t"] - 1 <= b for a, b in self.tx_spans)

    def judge(self):
        """Mark each frame that came back "satellite", "local" (straight from our transmitter) or
        "unsure". The K1 is only used where it does not hear the K5 directly."""
        moves = follows_satellite(self.sat.down_hz, [
            (self.p.rate_at(r["t"]), r["afc_hz"]) for r in self.rows
            if self.ours(r) and r["snr_db"] >= HEARD_SNR_DB and r["afc_hz"] is not None])
        for r in self.repeats:
            if "K1" in r["by"]:
                r["verdict"] = "satellite"
                continue
            r["verdict"] = ("satellite" if moves else
                            "local" if moves is False or self.leak["sdr"] else "unsure")
            self.run.log(f"{self.sat.key}: frame {r['n']} " + {
                "satellite": "REPEATED, heard by SDR, follows the satellite's Doppler shift",
                "local": "came straight from the K5, not from the satellite",
                "unsure": "possibly REPEATED, heard by the SDR alone, source not clear"}[r["verdict"]])

    # second receiver and transmitter (main thread)

    def k1_step(self, now):
        """Take the K1's frames and keep it on the downlink; tuning would cut a frame that is
        just coming back, so not while one of ours is on its way."""
        if not self.k1:
            return
        while not self.k1.events.empty():
            e = self.k1.events.get_nowait()
            if e["type"] == "msg":
                self.heard("K1", e["text"], e["from"], e["t"])
        if self.pending or now - self.last_close < 1.5:
            return
        rx = rx_freq(self.sat.down_hz, self.p.rate_at(now))
        if abs(rx - self.k1_set) >= 1000:
            try:
                self.k1.listen(rx)
                self.k1_set = rx
            except (ConnectionError, RuntimeError) as e:
                self.run.log(f"{self.sat.key}: going on without the K1: {e}")
                self.k1 = None

    def tune(self, now, tone=None):
        rate = self.p.rate_at(now)
        rx, tx = rx_freq(self.sat.down_hz, rate), tx_freq(self.sat.up_hz, rate)
        if tone is None and abs(rx - self.rx_set) < 2000 and abs(tx - self.tx_set) < 1000:
            return
        if tone is None and now - self.last_tune < 2:
            return
        self.radio.tune(rx, tx, tone or self.sat.tone)
        self.rx_set, self.tx_set, self.last_tune = rx, tx, now
        self.n["retunes"] += 1

    def send(self, kind, text, now, n=0):
        self.sent_at[text] = (n, now)
        self.pending = {"kind": kind, "n": n, "id": None, "t": now}
        self.pending["id"] = self.radio.send(text)
        self.run.event("queued", sat=self.sat.key, kind=kind, n=n, el=round(self.p.el_at(now), 1))

    def poll(self, now):
        """Radio events; closes the pending frame."""
        result = None
        while not self.radio.events.empty():
            e = self.radio.events.get_nowait()
            if e["type"] == "msg":
                self.run.event("k5_msg", sat=self.sat.key, src=e["from"], text=e["text"])
            elif self.pending and e["id"] == self.pending["id"]:
                if e["type"] == "refused":
                    raise RuntimeError(self.radio.REFUSED)
                result = "sent" if e["type"] == "sent" else "busy_failed"
        if self.pending and result is None and now - self.pending["t"] > self.TX_TIMEOUT:
            result = "lost"
        if self.pending and result:
            self.close_pending(result, now)

    def close_pending(self, result, now):
        p, self.pending = self.pending, None
        self.last_close = now
        if result == "sent":
            self.tx_spans.append((now - 5, now + 0.5))
        elif result == "lost":
            self.tx_spans.append((p["t"], now + 0.5))
        self.run.event(result, sat=self.sat.key, kind=p["kind"], n=p["n"])
        if p["kind"] == "arm":
            self.radio.txd(700)
            self.tune(now, self.sat.tone)
        else:
            self.n[result] += 1

    def step(self, now, rx):
        self.poll(now)
        if self.pending:
            return
        self.tune(now)
        # nothing that could still be waiting for a clear channel when the pass ends
        if not self.allowed(now)[0] or self.seg.end - now < 20:
            return
        quiet = len(rx.snr_rows) == 20 and max(rx.snr_rows) < HEARD_SNR_DB
        if (self.sat.key == "SO-50" and self.st["arm_ok"] and quiet and self.n["arm_attempts"] < 2 and
                now - self.last_arm >= 60):
            # its 10-minute timer starts after 2 s of carrier with 74.4 Hz
            self.last_arm = now
            self.n["arm_attempts"] += 1
            self.tune(now, "74.4")
            self.radio.txd(1000)
            self.send("arm", f"DE {callsign()} SO-50 arm".ljust(44, "."), now)
            return
        limit, spacing = cadence(self.sat, dt.datetime.fromtimestamp(now, dt.timezone.utc))
        if self.n["queued"] < limit and now - self.last_send >= spacing and not rx.busy():
            self.n["queued"] += 1
            self.last_send = now
            n = self.n["queued"]
            self.send("frame", f"DE {callsign()} {self.sat.key} {n}", now, n)

    def radio_step(self, fn, *args):
        """Run a transmitter step; a radio that fails leaves the rest of the pass listen-only."""
        try:
            fn(*args)
        except (ConnectionError, RuntimeError) as e:
            self.run.log(f"{self.sat.key}: listening only from here: {e}")
            if self.pending:
                self.tx_spans.append((self.pending["t"], time.time() + 5))
                self.n["lost"] += self.pending["kind"] == "frame"
            self.pending = None
            self.tx_on = False
            self.fault = str(e)

    def go(self):
        seg, run = self.seg, self.run
        run.state("segment", seg)
        w = seg.window()
        possible = [self.allowed(t)[0] for t in self.p.t[w]]
        reason = "" if any(possible) else self.allowed(self.p.t[w[np.argmax(self.p.el[w])]])[1]
        run.log(f"{self.sat.key}: {dt.datetime.fromtimestamp(seg.start):%H:%M:%S}-"
                f"{dt.datetime.fromtimestamp(seg.end):%H:%M:%S}, max {self.p.max_el:.0f} deg, gain "
                f"{self.gain}, {'TX' if any(possible) else reason}")
        if not any(possible):
            self.k1 = None          # it hears Chat5R frames only, and there will be none
        k1 = self.k1
        if k1:
            k1.events.queue.clear()     # frames from before this pass
        error, rx, f = None, None, None
        try:
            f = open(f"{self.base}.csv", "w", newline="")
            self.csv = csv.writer(f)
            self.csv.writerow(["utc", "az", "el", "range_rate", "snr_db", "afc_hz", "audio_rms", "clip", "busy"])
            rx = Receiver(self.sat.down_hz, run.cal["ppm"], self.gain, self.p.rate_at, self.on_frame,
                          self.on_row, wav_path=None if run.no_audio else f"{self.base}.wav",
                          record_from=seg.start)
            if any(possible):
                self.tx_on = self.radio.ensure()
                if not self.tx_on:
                    reason = "radio unavailable"
            tuned = False
            while (now := time.time()) < seg.end and not run.stopping():
                if rx.lost and not error:
                    error = rx.error or "sdr lost"
                    run.log(f"{self.sat.key}: {error}")
                if error and not self.k1:
                    break
                self.k1_step(now)
                if self.tx_on and not tuned and now >= seg.start - 10:
                    tuned = True
                    self.radio_step(lambda: (self.tune(seg.start, self.sat.tone), self.radio.busylim(15)))
                elif self.tx_on and now >= seg.start:
                    self.radio_step(self.step, now, rx)
                time.sleep(0.5 if now >= seg.start - 10 else 1)
        except Exception as e:
            error = repr(e)
        finally:
            try:
                # a frame still waiting in the radio must not go out on the parking channel
                while self.pending and self.tx_on:
                    self.radio_step(self.poll, time.time())
                    time.sleep(0.2)
                if self.k1 and time.time() - self.last_close < 2:
                    time.sleep(1.4)
                    self.k1_step(self.last_close)       # only takes frames, no tuning
            finally:
                if rx:
                    rx.close()
                if f:
                    f.close()
                if any(possible):
                    self.radio.park()
                if k1:
                    k1.park()
        if error and not (rx and rx.lost):
            run.log(f"{self.sat.key}: {error}")
        self.judge()
        repeated = sum(r["verdict"] == "satellite" for r in self.repeats)
        # our own transmitter reaches the SDR as well
        others = [r for r in self.rows if not self.ours(r)]
        snr = [r["snr_db"] for r in others]
        heard = sort_heard(self.sat.down_hz, [
            (r["t"], self.p.rate_at(r["t"]), r["afc_hz"]) for r in others if r["snr_db"] >= HEARD_SNR_DB])
        afc = [hz for _, _, hz in heard["satellite"]]
        ground_hz = float(np.median([rx_freq(self.sat.down_hz, rate) + hz
                                     for _, rate, hz in heard["ground"]])) if heard["ground"] else None
        s = {"sat": self.sat.key, "aos": self.p.aos, "los": self.p.los, "start": seg.start, "end": seg.end,
             "max_el": round(self.p.max_el, 1), "tx_allowed": any(possible) and not reason,
             "tx_reason": reason or self.fault, **self.n, "repeats": self.repeats,
             "heard_s": len(heard["satellite"]), "ground_s": len(heard["ground"]), "ground_hz": ground_hz,
             "unclear_s": len(heard["unclear"]), "strong_s": sum(v >= 10 for v in snr),
             "snr_max_db": max(snr, default=None), "afc_median_hz": float(np.median(afc)) if afc else None,
             "clip_max": max((r["clip"] for r in self.rows), default=None), "gain": self.gain,
             "ppm": run.cal["ppm"], "error": error, "k1": self.k1 is not None,
             "desense_warning": bool(self.st and self.st["desense_warning"][self.sat.mode])}
        with open(run.dir / "passes.jsonl", "a", encoding="utf-8") as out:
            out.write(json.dumps(s) + "\n")
        run.log(f"{self.sat.key}: heard {s['heard_s']} s, max SNR {s['snr_max_db']} dB, "
                f"sent {s['sent']}, repeated {repeated}" + _not_satellite(s))


# ---- commands ----

def _compass(az):
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[round(az / 45) % 8]


def _hm(t, fmt="%a %H:%M"):
    return f"{dt.datetime.fromtimestamp(t):{fmt}}"


def cmd_passes(a):
    f = OUT / "selftest.json"
    st = json.loads(f.read_text()) if f.is_file() else None
    if st is None:
        print("no selftest yet: TX assumes that it passes")
        st = {"cross_band": True, "tone_ok": True, "leak": {"vu": False, "uv": False}}
    elif not st["radio"]:
        st = None
    passes = predict(load_elements(OUT), site_from(a), time.time(), a.hours, a.min_el, skip=a.skip)
    segs, dropped = schedule(passes, min_el=a.min_el)
    for s in segs:
        p, i = s.pass_, s.window()
        top = i[np.argmax(p.el[i])]
        ok, why = tx_ok(p.sat, p.el[top], p.sunlit_at(p.t[top]), st, False)
        print(f"{_hm(s.start)}-{_hm(s.end, '%H:%M')}  {p.sat.key:<9} {p.el[top]:3.0f} deg  "
              f"{_compass(p.az[i[0]]):>2} -> {_compass(p.az[i[-1]]):<2}  {'TX' if ok else why}")
    for p, why in sorted(dropped, key=lambda d: d[0].aos):
        print(f"{_hm(p.aos)}-{_hm(p.los, '%H:%M')}  {p.sat.key:<9} {p.max_el:3.0f} deg  dropped: {why}")
    print(f"{len(segs)} segments, {len(dropped)} dropped")


def cmd_calibrate(a):
    radio = Radio(print)
    try:
        calibrate(radio, print)
    finally:
        radio.close()


def cmd_selftest(a):
    f = OUT / "sdr-cal.json"
    radio, k1 = Radio(print), new_k1(print)
    try:
        selftest(radio, k1, json.loads(f.read_text())["ppm"] if f.is_file() else 0.0, print)
    finally:
        radio.close()
        k1.close()


def cmd_run(a):
    if sys.platform == "win32":     # no system sleep while this process lives
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    site, t_end = site_from(a), time.time() + a.hours * 3600
    run = Run(OUT / f"{dt.datetime.now():%Y%m%d-%H%M}", None, None, None, a.no_tx, a.no_audio)
    run.dir.mkdir(parents=True)
    run.radio = Radio(run.log)
    run.k1 = None if a.no_k1 else new_k1(run.log)
    if callsign() == "N0CALL" and not run.no_tx:
        run.log("no callsign in local.env: not transmitting")
        run.no_tx = True
    (OUT / "current.json").write_text(json.dumps({"pid": _own_pid(), "run_dir": str(run.dir),
                                                  "started_utc": time.time()}))
    done, segs, planned, last_end, checked = [], [], 0.0, 0.0, 0.0
    try:
        run.state("calibrate")
        run.cal = calibrate(None if run.no_tx else run.radio, run.log)
        cal_try = time.time()
        if not run.no_tx and not run.stopping():
            run.state("selftest")
            run.selftest = selftest(run.radio, run.k1, run.cal["ppm"], run.log)
        while not run.stopping():
            now = time.time()
            if now - planned >= 6 * 3600:
                planned = now
                passes = predict(load_elements(OUT, run.log), site, now, max(0, t_end - now) / 3600, a.min_el,
                                 log=run.log, skip=a.skip)
                # a pass already attempted in part is not attempted again
                passes = [p for p in passes if not any(d.sat.key == p.sat.key and d.start < p.los and
                                                       d.end > p.aos for d in done)]
                segs, dropped = schedule(passes, min_el=a.min_el)
                run.log(f"planned {len(segs)} segments, {len(dropped)} dropped")
            while segs and segs[0].end - now < 60:
                run.log(f"{segs[0].sat.key}: missed")
                segs.pop(0)
            if not segs:
                break
            seg = segs[0]
            # equipment that was missing may have been connected since
            if seg.start - now >= 480 and now - checked >= 900:
                checked = now
                if run.cal["source"] == "none":
                    cal_try = now
                    run.cal = calibrate(run.radio, run.log, first=False) or run.cal
                k1_new = run.k1 and run.selftest and not run.selftest["k1_found"] and run.k1.probe()
                if not run.no_tx and (run.selftest is None or k1_new) and run.radio.probe():
                    run.selftest = selftest(run.radio, run.k1, run.cal["ppm"], run.log)
                continue
            recal = seg.start - max(last_end, planned) >= 200 and now - cal_try > 4 * 3600
            if now < seg.start - (200 if recal else 120):
                run.state("waiting", seg)
                until = min(seg.start - (200 if recal else 120), now + 900)
                while time.time() < until and not run.stopping():
                    time.sleep(1)
                continue
            if recal and seg.start - now >= 180:
                cal_try = now
                run.cal = calibrate(run.radio, run.log, first=False) or run.cal
            segs.pop(0)
            try:
                # once per run and satellite, with no satellite up that listens there
                if (run.selftest and not run.no_tx and seg.sat.tx != "no" and seg.sat.key not in run.leaks and
                        seg.pass_.aos - now >= 60 and
                        not any(abs(p.sat.up_hz - seg.sat.up_hz) <= 20000 and p.aos <= now + 20 and now <= p.los
                                for p in passes)):
                    leak = pair_leak(run.radio, run.k1 if run.selftest["k1_ok"] else None, seg.sat,
                                     run.selftest["gain"][seg.sat.mode], run.cal["ppm"], run.log)
                    if leak:
                        run.leaks[seg.sat.key] = leak
                Attempt(run, seg, len(done) + 1).go()
            except Exception:       # one bad pass must not end the run
                run.log(f"{seg.sat.key}: failed\n{traceback.format_exc()}")
            done.append(seg)
            last_end = time.time()
        run.log("stopped" if run.stopping() else "finished")
    except KeyboardInterrupt:
        run.log("interrupted")
    except BaseException as e:
        run.log(f"failed: {e!r}")
        raise
    finally:
        for r in filter(None, (run.radio, run.k1)):
            r.park()
            r.close()
        run.state("ended")
        report(run.dir)


def _own_pid():
    import os
    return os.getpid()


def _alive(pid):
    if sys.platform != "win32":
        import os
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)     # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = wintypes.DWORD()
    k32.GetExitCodeProcess(wintypes.HANDLE(h), ctypes.byref(code))
    k32.CloseHandle(wintypes.HANDLE(h))
    return code.value == 259                    # STILL_ACTIVE


def _current():
    f = OUT / "current.json"
    if not f.is_file():
        raise SystemExit("no run yet")
    return json.loads(f.read_text())


def cmd_status(a):
    cur = _current()
    d = pathlib.Path(cur["run_dir"])
    print(f"pid {cur['pid']} {'running' if _alive(cur['pid']) else 'not running'}, since "
          f"{_hm(cur['started_utc'])}, {d}")
    f = d / "state.json"
    if f.is_file():
        s = json.loads(f.read_text())
        print(s["phase"] + (f": {s['sat']} {_hm(s['start'], '%a %H:%M:%S')}-{_hm(s['end'], '%H:%M:%S')}, "
                            f"max {s['max_el']} deg" if "sat" in s else ""))
    f = d / "run.log"
    if f.is_file():
        print(*f.read_text(encoding="utf-8").splitlines()[-10:], sep="\n")


def cmd_stop(a):
    cur = _current()
    (pathlib.Path(cur["run_dir"]) / "stop").touch()
    end = time.time() + 60
    while _alive(cur["pid"]) and time.time() < end:
        time.sleep(0.5)
    print("still running" if _alive(cur["pid"]) else "stopped")


def _not_satellite(s):
    # runs recorded before signals were sorted have neither key
    return ((f"; ground signal {s['ground_s']} s on {s['ground_hz'] / 1e6:.3f} MHz" if s.get("ground_s") else "")
            + (f"; unclear signal {s['unclear_s']} s" if s.get("unclear_s") else ""))


def report(run_dir):
    f = run_dir / "passes.jsonl"
    rows = [json.loads(s) for s in f.read_text(encoding="utf-8").splitlines()] if f.is_file() else []
    print(f"{'time':<10} {'satellite':<10} {'el':>3} {'heard s':>7} {'SNR':>5} {'sent':>4} {'back':>4}  notes")
    back = [[x for x in r["repeats"] if x.get("verdict") == "satellite"] for r in rows]
    for r, good in zip(rows, back):
        notes = [r["tx_reason"], r["error"]]
        if good:
            notes.append("heard by " + ", ".join(sorted({b for x in good for b in x["by"]})))
        if len(good) < len(r["repeats"]):
            notes.append(f"{len(r['repeats']) - len(good)} more decoded, not shown to be from the satellite")
        notes.append(_not_satellite(r)[2:])
        if r["sent"] and r["desense_warning"]:
            notes.append("repeats may be missed (SDR desensed while transmitting)")
        snr = "-" if r["snr_max_db"] is None else f"{r['snr_max_db']:.0f}"
        print(f"{_hm(r['start']):<10} {r['sat']:<10} {r['max_el']:3.0f} {r['heard_s']:7} {snr:>5} "
              f"{r['sent']:4} {len(good):4}  {'; '.join(n for n in notes if n)}")
    total = {"segments": len(rows), "heard": sum(r["heard_s"] >= 10 for r in rows),
             "frames_sent": sum(r["sent"] for r in rows), "frames_repeated": sum(map(len, back))}
    print(f"{total['segments']} segments, {total['heard']} heard for 10 s or more, {total['frames_sent']} "
          f"frames sent, {total['frames_repeated']} repeated")
    (run_dir / "summary.json").write_text(json.dumps({**total, "passes": rows}, indent=1))


def cmd_report(a):
    report(pathlib.Path(a.run_dir or _current()["run_dir"]))


def _keys(text):
    keys = text.split(",")
    unknown = set(keys) - {s.key for s in SATS}
    if unknown:
        raise argparse.ArgumentTypeError(f"unknown satellite {', '.join(sorted(unknown))}")
    return keys


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("passes", cmd_passes), ("calibrate", cmd_calibrate), ("selftest", cmd_selftest),
                     ("run", cmd_run), ("status", cmd_status), ("stop", cmd_stop), ("report", cmd_report)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name in ("passes", "run"):
            p.add_argument("--hours", type=float, default=24)
            p.add_argument("--min-el", type=float, default=10.0)
            p.add_argument("--skip", type=_keys, default=())
            for o in ("--lat", "--lon", "--alt"):
                p.add_argument(o, type=float)
        if name == "run":
            p.add_argument("--no-tx", action="store_true")
            p.add_argument("--no-audio", action="store_true")
            p.add_argument("--no-k1", action="store_true")
        if name == "report":
            p.add_argument("run_dir", nargs="?")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    a.fn(a)


if __name__ == "__main__":
    main()
