"""Step-4 acceptance matrix: the 12-byte probe pattern in all six directions plus PC sync-error
tolerance, N frames each. PC receive = RTL-SDR, PC transmit = Digirig (KT-8900D or UV-5R).
Writes results to spec/phy-results.json.

  python tools/phy_matrix.py [--count 50]
"""
import argparse
import json
import pathlib
import time

import numpy as np

import phy_probe as P
from chat5r import frame as F
from chat5r import modem as M

OUT = pathlib.Path(__file__).resolve().parents[1] / "spec" / "phy-results.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=50)
    a = ap.parse_args()
    n = a.count
    k5, k1 = P.Radio("K5"), P.Radio("K1")
    pc = P.PcTx(M.DEFAULT_PHY)
    res = {"count": n, "date": time.strftime("%Y-%m-%d %H:%M"), "freq_hz": P.FREQ}
    last_id = time.monotonic()

    def maybe_ident(radios):
        nonlocal last_id
        if time.monotonic() - last_id > 300:
            P.ident(radios, pc)
            last_id = time.monotonic()

    def show(key):
        print(f"{key}: {res[key]}/{n}", flush=True)

    # radio -> PC (SDR) and radio -> radio at the same time
    for src, dst in ((k5, k1), (k1, k5)):
        rec = P.Recorder("sdr")
        dst.drain()
        ok = 0
        replies = {}
        for i in range(n):
            r = src.cmd("!PTX " + P.PROBE32.hex().upper())
            replies[r] = replies.get(r, 0) + 1
            time.sleep(1.1)
            ok += any(P.matches(g) for g in dst.drain())
            maybe_ident([src])
        x = rec.stop()
        found = M.decode_audio(x, raw=True, raw_len=12)
        res[f"{src.name}->PC"] = int(sum(d[2:14] == P.PATTERN for d, _ in found))
        res[f"{src.name}->{dst.name}"] = int(ok)
        res[f"{src.name} !PTX replies"] = replies
        print(f"{src.name} !PTX replies: {replies}", flush=True)
        show(f"{src.name}->PC")
        show(f"{src.name}->{dst.name}")
        P.ident([src], None)

    # PC -> radios, with 0..3 sync bits inverted
    rng = np.random.default_rng(1)
    for flip in range(4):
        hits = {"K5": 0, "K1": 0}
        for i in range(n):
            s = bytearray(F.SYNC)
            for b in (rng.choice(32, flip, replace=False) if flip else []):
                s[b // 8] ^= 0x80 >> (b % 8)
            pc.raw(P.PROBE32, bytes(s))
            time.sleep(0.7)
            for r in (k5, k1):
                hits[r.name] += any(P.matches(g) for g in r.drain())
            maybe_ident([])
        for name, h in hits.items():
            key = f"PC->{name}" if flip == 0 else f"PC->{name} sync-{flip}"
            res[key] = int(h)
            show(key)
    pc.ident()
    pc.close()
    k5.close()
    k1.close()
    OUT.write_text(json.dumps(res, indent=1) + "\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
