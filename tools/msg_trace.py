"""End-to-end Chat5R message test between two stations with the RTL-SDR counting every frame
on air. Stations: K1 (COM7), K5 (COM8), PC (Digirig COM9 + KT-8900D, Python modem), or the
port of another K1, such as COM12.

  python tools/msg_trace.py [--pair K1,K5] [--rounds 5] [--gap 2]

Per message: time to !MSG at the receiver, time to !ACK at the sender, TEXT and ACK
transmissions seen by the SDR (1 TEXT + 1 ACK = first-try delivery).
"""
import argparse
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "py"))
import phy_probe as P  # noqa: E402
from chat5r import frame as F  # noqa: E402
from chat5r import modem as M  # noqa: E402
from chat5r.config import callsign  # noqa: E402
from chat5r.link import LinkError  # noqa: E402
from chat5r.links import SerialLink, SoundcardLink  # noqa: E402

TEXTS = ["The quick brown fox jumps over the lazy dog.", "Running late, be there in 10 min. 73",
         "test", "Meet at the north gate at 14:30, bring the spare battery.", "ok"]


def open_station(name, events, t0):
    cb = lambda e: events.append((name, time.monotonic() - t0, e))
    if name == "K1":
        st = SerialLink("COM7", 115200, cb)
    elif name == "K5":
        st = SerialLink("COM8", 38400, cb)
    elif name.startswith("COM"):
        st = SerialLink(name, 115200, cb)
    else:   # PC: Digirig + KT-8900D, Python modem and link layer
        return SoundcardLink("USB Audio Device", "COM9", callsign(), 0, cb)
    st.raw(f"!RADIO {P.FREQ} W 1 3")
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default="K1,K5", help="two of K1, K5, PC or a K1's port")
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--gap", type=float, default=2.0, help="seconds after each ACK/FAIL")
    a = ap.parse_args()
    events = []
    t0 = time.monotonic()
    na, nb = a.pair.upper().split(",")
    st = {n: open_station(n, events, t0) for n in (na, nb)}
    owner = {s.me: n for n, s in st.items()}
    time.sleep(1)
    rec = P.Recorder("sdr")
    rec_t0 = time.monotonic() - t0
    sent = []
    try:
        for i in range(a.rounds):
            for s, d in ((na, nb), (nb, na)):
                src, dst, name = st[s], st[d], f"{s}->{d}"
                text = TEXTS[i % len(TEXTS)]
                ts = time.monotonic() - t0
                while True:
                    try:
                        mid = src.send(dst.me, text)
                        break
                    except LinkError as e:
                        # the station is sending its own power-on TIME frame
                        if "QFULL" not in str(e) or time.monotonic() - t0 - ts > 20:
                            raise
                        time.sleep(0.2)
                ts = time.monotonic() - t0
                sent.append((name, src.me, mid, ts, text))
                who = s
                while time.monotonic() - t0 - ts < 40 and not any(
                        w == who and e["type"] in ("ack", "fail") and e["id"] == mid for w, t, e in events):
                    time.sleep(0.1)
                time.sleep(a.gap)
    finally:
        x = rec.stop()
    air = []
    for d, s in M.decode_audio(x):
        r = F.parse(d)
        if r:
            h = r[0]
            air.append((F.TYPE_NAMES[h.type], F.fmt_addr(h.src, h.src_ssid), h.msg_id, rec_t0 + s / M.FS))
    first_try = 0
    for name, src_addr, mid, ts, text in sent:
        msg = next((t for w, t, e in events if e["type"] == "msg" and e["id"] == mid and e["from"] == src_addr), None)
        ack = next((t for w, t, e in events if e["type"] == "ack" and e["id"] == mid
                    and w == owner[src_addr]), None)
        n_text = sum(1 for k, s, i, t in air if k == "TEXT" and s == src_addr and i == mid)
        n_ack = sum(1 for k, s, i, t in air if k == "ACK" and s != src_addr and i == mid)
        # a resend starts over 3 s after the first try; the SDR alone misses some of them
        ok = msg is not None and ack is not None and ack - ts < 5 and n_text <= 1
        first_try += ok
        f = lambda v: f"{v - ts:5.2f}s" if v is not None else "  --  "
        print(f"{name} #{mid:3d} msg {f(msg)} ack {f(ack)} on air TEXT x{n_text} ACK x{n_ack}  {text[:24]}")
    print(f"first-try delivery: {first_try}/{len(sent)}")
    for s in st.values():   # station identification (97.119)
        s.send("CQ", "DE " + callsign())
        time.sleep(3)
    for s in st.values():
        s.close()


if __name__ == "__main__":
    main()
