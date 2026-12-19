"""End-to-end Chat5R message test between the K1 (COM7) and K5 (COM8) with the RTL-SDR
counting every frame on air.

  python tools/msg_trace.py [--rounds 5] [--gap 9]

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
from chat5r.links import SerialLink  # noqa: E402

TEXTS = ["The quick brown fox jumps over the lazy dog.", "Running late, be there in 10 min. 73",
         "test", "Meet at the north gate at 14:30, bring the spare battery.", "ok"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--gap", type=float, default=2.0, help="seconds after each ACK/FAIL")
    a = ap.parse_args()
    events = []
    t0 = time.monotonic()
    k1 = SerialLink("COM7", 115200, lambda e: events.append(("K1", time.monotonic() - t0, e)))
    k5 = SerialLink("COM8", 38400, lambda e: events.append(("K5", time.monotonic() - t0, e)))
    for r in (k1, k5):
        r.raw(f"!RADIO {P.FREQ} W 1 3")
    time.sleep(1)
    rec = P.Recorder("sdr")
    rec_t0 = time.monotonic() - t0
    sent = []
    try:
        for i in range(a.rounds):
            for src, dst, name in ((k1, k5, "K1->K5"), (k5, k1, "K5->K1")):
                text = TEXTS[i % len(TEXTS)]
                ts = time.monotonic() - t0
                mid = src.send(dst.me, text)
                sent.append((name, src.me, mid, ts, text))
                who = "K1" if src is k1 else "K5"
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
        ack = next((t for w, t, e in events if e["type"] in ("ack", "fail") and e["id"] == mid
                    and ((w == "K1") == (src_addr == k1.me))), None)
        n_text = sum(1 for k, s, i, t in air if k == "TEXT" and s == src_addr and i == mid)
        n_ack = sum(1 for k, s, i, t in air if k == "ACK" and s != src_addr and i == mid)
        ok = msg is not None and ack is not None and n_text == 1
        first_try += ok
        f = lambda v: f"{v - ts:5.2f}s" if v is not None else "  --  "
        print(f"{name} #{mid:3d} msg {f(msg)} ack {f(ack)} on air TEXT x{n_text} ACK x{n_ack}  {text[:24]}")
    print(f"first-try delivery: {first_try}/{len(sent)}")
    k1.raw("!CQ DE N0CALL")
    time.sleep(3)
    k5.raw("!CQ DE N0CALL")
    time.sleep(3)
    k1.close()
    k5.close()


if __name__ == "__main__":
    main()
