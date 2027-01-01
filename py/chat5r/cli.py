"""python -m chat5r {chat,web,wav-encode,wav-decode,lr-decode,probe} ..."""
import argparse
import sys
import threading
import time
import wave

import numpy as np

from . import frame as F
from . import link as L
from . import modem as M
from .config import callsign


# ---- WAV helpers ----
def wav_write(path, x):
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(M.FS)
        w.writeframes(pcm.tobytes())


def wav_read(path):
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2:
            raise SystemExit("need 16-bit PCM WAV")
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
        ch, fs = w.getnchannels(), w.getframerate()
    if ch > 1:
        x = x.reshape(-1, ch)[:, 0]
    if fs != M.FS:
        t = np.arange(0, len(x) * M.FS // fs) * fs / M.FS
        x = np.interp(t, np.arange(len(x)), x).astype(np.float32)
    return x


# ---- links ----
def add_link_args(p):
    p.add_argument("--link", default="soundcard", help="soundcard | serial:COMx | sdr (receives long-range "
                   "messages, needs --lr, no transmitter)")
    p.add_argument("--audio", default="USB Audio Device", help="soundcard name (substring)")
    p.add_argument("--ptt", default="COM9", help="serial port whose RTS keys the radio")
    p.add_argument("--call", default=None, help="own CALL-ssid (default <callsign>-0 for soundcard, "
                   "callsign from local.env or $CHAT5R_CALL)")
    p.add_argument("--baud", type=int, default=None, help="serial baud (38400 for COM8 K-plug, else 115200)")
    p.add_argument("--txd", type=int, default=300, help="lead-in ms (soundcard, simplex)")
    p.add_argument("--repeater", action="store_true",
                   help="the radio is on a repeater channel (soundcard; spec 4.2): 700 ms lead-in, "
                        "listen before answering, timers count from the end of channel activity")
    p.add_argument("--busy-limit", type=int, default=None,
                   help="s of busy channel before giving up (default 10 simplex, 60 repeater)")
    p.add_argument("--repeater-delay", type=int, default=0, help="repeater delay D in ms (spec 4.1)")
    p.add_argument("--tx-level", type=float, default=0.5)
    p.add_argument("--busy-level", type=float, default=0.02)
    p.add_argument("--lr", type=float, metavar="MHZ",
                   help="also receive long-range messages (spec 8) with the RTL-SDR on this frequency; "
                        "with a soundcard link they are acknowledged through its radio")
    p.add_argument("--lr-gain", type=float, default=40.2, help="SDR gain in dB for --lr")
    p.add_argument("--range-log", metavar="FILE",
                   help="append the positions of received range test messages to this CSV file")


def make_link(a, on_event):
    from .links import SdrLink, SerialLink, SoundcardLink
    if a.lr and a.link not in ("soundcard", "sdr") or a.link == "sdr" and not a.lr:
        raise SystemExit("--lr MHZ goes with --link soundcard or --link sdr")
    if a.range_log:
        from .range_log import RangeLog
        on_event = RangeLog(a.range_log, on_event)
    if a.link.lower().startswith("serial:"):
        port = a.link.split(":", 1)[1]
        baud = a.baud or (38400 if port.upper() == "COM8" else 115200)
        lk = SerialLink(port, baud, on_event, a.call)
        lk.keep_time()
        return lk
    if a.link not in ("soundcard", "sdr"):
        raise SystemExit(f"unknown link {a.link!r}")
    call, ssid = F.parse_addr(a.call or callsign() + "-0")
    if a.link == "sdr":
        return SdrLink(call, ssid, on_event, round(a.lr * 1e6), a.lr_gain)
    lk = SoundcardLink(a.audio, a.ptt, call, ssid, on_event, a.txd, a.tx_level, a.busy_level,
                       repeater=a.repeater, busy_limit_s=a.busy_limit,
                       repeater_delay_ms=a.repeater_delay)
    if a.lr:
        lk.listen_long_range(round(a.lr * 1e6), a.lr_gain)
    return lk


def fmt_event(e):
    t = e["type"]
    if t == "msg":
        lr = f" [long range, SNR {e['snr']:.0f} dB]" if "snr" in e else ""
        return f"<{e['from']} -> {e['to']} #{e['id']}>{lr} {e['text']}"
    if t == "sdr":
        return f"  long range: {e['text']}"
    if t == "queued":
        return f"  queued #{e['id']} to {e['to']}"
    if t in ("ack", "sent"):
        return f"  #{e['id']} {t.upper()}"
    if t == "pong":
        return f"  #{e['id']} PONG from {e['from']}"
    if t == "fail":
        return f"  #{e['id']} FAIL {e['reason']}"
    if t == "synct":
        return f"  sync end of {e['from']} #{e['id']} at shared {e['ms']}"
    if t == "txref":
        return f"  our sync end at shared {e['ms']}"
    return f"  {e.get('text', e)}"


def cmd_chat(a):
    lock = threading.Lock()
    trace = [False]

    def show(e):
        if e["type"] in ("synct", "txref") and not trace[0]:
            return
        with lock:
            print("\r" + fmt_event(e))

    lk = make_link(a, show)
    peer = "CQ"
    print(f"Chat5R as {lk.me}. Type text to send to the current peer ({peer}).")
    print("  /to CALL-ssid [text]   change peer, optionally send (CQ = broadcast)")
    print("  /ping CALL-ssid   /ping CQ (every station answers)   /quit")
    print("  /clock   /clock sync (send TIME)   /trace on|off (shared time of every frame)")
    try:
        for line in sys.stdin:
            line = line.rstrip("\r\n")
            if not line:
                continue
            try:
                if line.startswith("/to "):
                    arg, _, text = line[4:].strip().partition(" ")
                    new = arg.strip("\"'").upper()
                    if new != "CQ":
                        F.parse_addr(new)
                    peer = new
                    print(f"  peer = {peer}")
                    if text.strip():
                        lk.send(peer, text.strip())
                elif line.startswith("/ping "):
                    lk.ping(line[6:].strip().strip("\"'"))
                elif line == "/clock":
                    ms, synced = lk.clock()
                    print(f"  shared clock {ms} ms, {'synced' if synced else 'not synced'}")
                elif line == "/clock sync":
                    lk.clock_sync()
                elif line in ("/trace on", "/trace off"):
                    trace[0] = line.endswith("on")
                    if hasattr(lk, "trace"):
                        lk.trace(trace[0])
                elif line in ("/quit", "/q"):
                    break
                else:
                    lk.send(peer, line)
            except (L.LinkError, ValueError, TimeoutError) as e:
                print(f"  error: {e}")
    finally:
        lk.close()


def cmd_web(a):
    from .web import run
    run(a)


def cmd_wav_encode(a):
    src, ss = F.parse_addr(a.src)
    if a.dst.upper() == "CQ":
        dst, ds = "CQ", 0
    else:
        dst, ds = F.parse_addr(a.dst)
    hdr, payload = F.make_text(src, ss, dst, ds, a.id, a.text)
    data = F.pad_tx(F.build(hdr, payload))
    x = M.modulate(data, a.txd, level=a.level)
    if a.noise:
        x = x + np.random.default_rng(0).normal(0, a.noise, len(x)).astype(np.float32)
    x = np.concatenate([np.zeros(M.FS // 10, np.float32), x, np.zeros(M.FS // 10, np.float32)])
    wav_write(a.out, x)
    print(f"{a.out}: {len(data)} bytes after sync, encoding {hdr.enc}, "
          f"{M.airtime_s(len(data)):.3f} s preamble..end, {len(x) / M.FS:.3f} s file")


def cmd_wav_decode(a):
    from . import huff
    x = wav_read(a.wav)
    n = 0
    for data, start in M.decode_audio(x):
        r = F.parse(data)
        if r is None:
            print(f"{start / M.FS:8.3f}s header ok, payload failed")
            continue
        h, payload = r
        text = huff.decode(h.enc, payload) if h.type == F.T_TEXT else ""
        print(f"{start / M.FS:8.3f}s {F.TYPE_NAMES[h.type]} {F.fmt_addr(h.src, h.src_ssid)} -> "
              f"{F.fmt_addr(h.dst, h.dst_ssid)} #{h.msg_id} enc={h.enc} {text}")
        n += 1
    print(f"{n} frame(s)")


def cmd_lr_decode(a):
    from . import longrange as LR
    from .sdr import IQ_FS
    if a.file.endswith(".npy"):
        raw = np.load(a.file, mmap_mode="r")
    else:
        raw = np.memmap(a.file, np.uint8, "r")
    step = 2 * IQ_FS

    def blocks():
        for i in range(0, len(raw) // 2 * 2, step):
            u = np.asarray(raw[i:i + step])
            yield ((u[: len(u) // 2 * 2].astype(np.float32) - 127.5) / 127.5).view(np.complex64)

    n = 0
    for fr in LR.decode_iq(blocks(), a.offset):
        n += 1
        h = fr.header
        text = LR.text_of(fr)
        print(f"{fr.end / LR.FS:8.2f} s  SNR {fr.snr_db:5.1f} dB  {fr.offset_hz:+6.0f} Hz  "
              f"<{F.fmt_addr(h.src, h.src_ssid)} -> {F.fmt_addr(h.dst, h.dst_ssid)} #{h.msg_id}> "
              f"{text if text is not None else '(not readable)'}")
    print(f"{n} long-range frame(s) in {len(raw) / 2 / IQ_FS:.1f} s")


PROBE_MAPPINGS = [
    ("1=1200 MSB", M.PhyConfig(1200.0, 1800.0, True)),
    ("1=1800 MSB", M.PhyConfig(1800.0, 1200.0, True)),
    ("1=1200 LSB", M.PhyConfig(1200.0, 1800.0, False)),
    ("1=1800 LSB", M.PhyConfig(1800.0, 1200.0, False)),
]


def probe_decode(x, nbytes):
    """Raw bytes after every sync under each candidate bit convention, with the 16 bits before
    the sync (preamble phase)."""
    for name, phy in PROBE_MAPPINGS:
        found = M.decode_audio(x, phy=phy, raw=True, raw_len=nbytes)
        for data, start in found:
            pre = data[:2].hex().upper() if data[:2] != b"??" else "?"
            print(f"{name}: sync at {start / M.FS:.3f}s  pre {pre}  after: {data[2:].hex(' ').upper()}")
        if not found:
            print(f"{name}: no sync")


def cmd_probe(a):
    if a.decode:
        probe_decode(wav_read(a.decode), a.nbytes)
        return
    if a.record:
        import sounddevice as sd
        from .links import find_audio_device
        dev = find_audio_device(a.audio, "input")
        print(f"recording {a.record} s from device {dev} ...")
        x = sd.rec(int(a.record * M.FS), samplerate=M.FS, channels=1, dtype="float32", device=dev)
        sd.wait()
        x = x[:, 0]
        print(f"peak {np.max(np.abs(x)):.3f}, rms {np.sqrt(np.mean(x * x)):.4f}")
        if a.out:
            wav_write(a.out, x)
            print(f"saved {a.out}")
        probe_decode(x, a.nbytes)
        return
    if a.send:
        import sounddevice as sd
        from .links import find_audio_device, open_ptt
        data = bytes.fromhex(a.send)
        sync = bytearray(F.SYNC)
        rng = np.random.default_rng(a.seed)
        out = find_audio_device(a.audio, "output")
        ptt = open_ptt(a.ptt) if a.ptt else None
        try:
            for i in range(a.count):
                s = bytearray(sync)
                for b in rng.choice(32, a.flip_sync, replace=False) if a.flip_sync else []:
                    s[b // 8] ^= 0x80 >> (b % 8)
                x = M.modulate(data, a.txd, level=a.tx_level, raw_sync=bytes(s))
                if ptt:
                    ptt.rts = True
                time.sleep(0.05)
                sd.play(x, M.FS, device=out, blocking=True)
                if ptt:
                    ptt.rts = False
                print(f"sent {i + 1}/{a.count} (sync {bytes(s).hex().upper()})")
                time.sleep(a.gap)
        finally:
            if ptt:
                ptt.rts = False
                ptt.close()
        return
    raise SystemExit("probe: give --record, --send or --decode")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="chat5r", description="Chat5R text chat over FM radios")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("chat", help="interactive chat")
    add_link_args(p)
    p.set_defaults(fn=cmd_chat)

    p = sub.add_parser("web", help="web chat page")
    add_link_args(p)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=7388)
    p.set_defaults(fn=cmd_web)

    p = sub.add_parser("wav-encode", help="write a TEXT frame as audio")
    p.add_argument("--out", required=True)
    p.add_argument("--src", default=callsign() + "-0")
    p.add_argument("--dst", default="CQ")
    p.add_argument("--id", type=int, default=1)
    p.add_argument("--text", required=True)
    p.add_argument("--txd", type=int, default=300)
    p.add_argument("--level", type=float, default=0.5)
    p.add_argument("--noise", type=float, default=0.0, help="white noise sigma")
    p.set_defaults(fn=cmd_wav_encode)

    p = sub.add_parser("wav-decode", help="decode frames from a WAV file")
    p.add_argument("wav")
    p.set_defaults(fn=cmd_wav_decode)

    p = sub.add_parser("lr-decode", help="decode long-range messages (spec 8) from an SDR recording: "
                       "rtl_sdr -s 240000 (8-bit I/Q), raw or .npy")
    p.add_argument("file")
    p.add_argument("--offset", type=float, default=60000, help="Hz from the recording's centre to the channel")
    p.set_defaults(fn=cmd_lr_decode)

    p = sub.add_parser("probe", help="raw PHY characterisation (spec step 4)")
    p.add_argument("--record", type=float, help="record N seconds and decode raw")
    p.add_argument("--out", help="save the recording")
    p.add_argument("--decode", help="decode a saved recording")
    p.add_argument("--nbytes", type=int, default=16, help="raw bytes to show after sync")
    p.add_argument("--send", help="hex bytes to transmit after sync (no coding)")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--flip-sync", type=int, default=0, help="sync bits to invert")
    p.add_argument("--gap", type=float, default=1.0)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--audio", default="USB Audio Device")
    p.add_argument("--ptt", default="COM9")
    p.add_argument("--txd", type=int, default=300)
    p.add_argument("--tx-level", type=float, default=0.5)
    p.set_defaults(fn=cmd_probe)

    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
