"""K1 receiver at a known carrier-to-noise density: normal Chat5R frames, direct FSK through the
chip's modem, and slow FSK through the baseband output, all from radio 7 to radio 6.

  python tools/shift_k1cmp.py LNA COUNT "TX override" ["TX override" ...]
A TX override is a list of rr=vvvv written after key-up, e.g. "33=9064" (transmit/receive switch
half open) with the PA bias at 0; a leading "PA0 " also switches the PA supply off.
"""
import sys
import threading
import time

import numpy as np

import shift_k1rx as K
import shift_lib as S
from chat5r import frame as F
from chat5r.config import callsign

B = S.FREQ // 10
BASEBAND = "47=6442 2B=0700 73=4691"
SPECS = {"1200": "1200:E0:3200:00C1:3028", "2400": "2400:E0:3300:00C1:3028", "2400w": "2400:E0:33C0:00C1:3028",
         "600": "600:E0:3300:00C1:3028", "4800": "4800:E0:33C0:00C1:3028"}


def tone_cn0(tx, rx, ov, ofs=100):
    tx.seq([0])
    h = threading.Thread(target=tx.tx, args=(6, 650000, B + ofs, 0, 2, ov))
    threading.Timer(0.25, h.start).start()
    x = rx.capture(100, 14000, "A", BASEBAND)[:, 0].astype(float) / 4
    time.sleep(0.2)
    h.join()
    y = x[6500:13500] - x.mean()
    n = 2000
    w = np.hanning(n)
    p = np.mean(np.abs(np.fft.rfft(y[: len(y) // n * n].reshape(-1, n) * w, axis=1)) ** 2, axis=0)
    f = np.fft.rfftfreq(n, 1e-4)
    n0 = np.median(p[(f > 700) & (f < 1500)]) / np.sum(w ** 2) / 1e4 / np.log(2) * 0.9
    c = p[(f > 850) & (f < 1100)].max() / w.sum() ** 2
    return 10 * np.log10(c / n0)


def fm(tx, rx, ov, i):
    if K.reg(rx, 0x43) != 0x3028:
        K.reg(rx, 0x43, 0x3028)
    rx.cmd("!REG 59 0090", ("!REG",))
    K.reg(rx, 0x72, 0x3065)
    K.reg(rx, 0x58, 0x3F43)
    text = f"{K.TEXT[:36]}{i:04d}"
    h, p = F.make_text(callsign(), 7, "CQ", 0, 1 + i % 250, text)
    d = F.pad_tx(F.build(h, p))
    tx.seq([int(c, 16) for c in d.hex()])
    rx.drain("!MSG")
    tx.tx(5, 6000, 0x3065, 0x3F43, 0xE0, f"2B=0005 40=347E {ov}")
    time.sleep(0.25)
    return any(text in m for m in rx.drain("!MSG"))


def main():
    lna, count, ovs = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
    names = [n for n in ovs if n in SPECS] or ["600", "1200", "2400", "4800"]
    ovs = [o for o in ovs if o not in SPECS]
    tx, rx = S.Radio("7"), S.Radio("6")
    t_id = time.monotonic()
    i = int(time.time()) % 9000
    try:
        rx.cs(f"!CSLNA {lna}")
        rx.cs("!CSIDLE 2000")
        for o in ovs:
            pa = 0 if o.startswith("PA0") else 1
            ov = o[3:].strip() if o.startswith("PA0") else o
            tx.power(0, pa)
            c0 = tone_cn0(tx, rx, ov)
            time.sleep(0.8)
            ok, res = 0, {n: [] for n in names}
            for _ in range(count):
                i += 1
                ok += fm(tx, rx, ov, i)
                time.sleep(0.9)
                rx.cmd("!REG 59 00B0", ("!REG",))
                for n in names:
                    res[n].append(K.direct(tx, rx, SPECS[n], lna, extra=ov)[1])
                    time.sleep(0.2)
            c1 = tone_cn0(tx, rx, ov)
            print(f"LNA {lna} [{o}] C/N0 {c0:.1f}/{c1:.1f} dB-Hz: normal frames {ok}/{count}  " + "  ".join(
                f"{n}: sync {sum(e is not None for e in r)}/{count} errors/240 {sorted(e for e in r if e is not None)}" for n, r in res.items()), flush=True)
            if time.monotonic() - t_id > 300:
                tx.power()
                S.ident(tx)
                t_id = time.monotonic()
    finally:
        tx.power()
        S.ident(tx)
        rx.cs("!CSLNA 3")
        rx.cs("!CSIDLE 200")
        rx.cmd("!REG 59 0090", ("!REG",))
        rx.cmd(f"!RADIO {S.FREQ} W 1 3", ("!RADIO", "!ERR"))
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
