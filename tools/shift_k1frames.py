"""Real 40-character Chat5R frames (same FEC, same firmware decoder) sent as normal FFSK and as
direct FSK through the chip's own modem, radio 7 to radio 6, near the noise.

  python tools/shift_k1frames.py DRIVES GAINS COUNT [KIND ...]
DRIVES REG_36 values with the PA on; GAINS fixed REG_13 values with the receive amplifier off.
KIND: normal, or baud:REG_40 of a direct FSK mode.
"""
import sys
import time

import shift_k1rx as K
import shift_lib as S
from chat5r import frame as F
from chat5r.config import callsign


def send(tx, rx, kind, i):
    text = f"{K.TEXT[:36]}{i % 10000:04d}"
    h, p = F.make_text(callsign(), 7, "CQ", 0, 1 + i % 250, text)
    d = F.pad_tx(F.build(h, p))
    if kind == "normal":
        r72, r58, r40, r59, rx58, r2b, baud = 0x3065, 0, "", 0x0090, 0x3F43, "", 1200
    else:
        baud, r40 = kind.split(":")
        baud = int(baud)
        r72, r58, r59, rx58, r2b = round(baud * 10.324), 0x0001, 0x00B0, 0x00C1, "0007"
    K.set_gain(rx)
    K.reg(rx, 0x72, r72)
    K.reg(rx, 0x59, r59)
    K.reg(rx, 0x58, rx58)
    tx.seq([int(c, 16) for c in d.hex()])
    rx.drain("!MSG")
    if kind == "normal":        # the firmware's own path, with its 300 ms carrier lead-in
        tx.cmd("!CQ " + text, ("!QUEUED",))
        time.sleep(2.2)
        return any(text in m for m in rx.drain("!MSG"))
    air = (20 + len(d)) * 8 / baud
    tx.tx(5, int(air * 1e6 / (2 * len(d)) * 1.15) + 100, r72, r58, 0xE0, f"2B={r2b} 40={r40}")
    time.sleep(0.25)
    return any(text in m for m in rx.drain("!MSG"))


def main():
    drives, gains, count = sys.argv[1].split(","), sys.argv[2].split(","), int(sys.argv[3])
    kinds = sys.argv[4:] or ["normal", "1200:3300", "2400:33C0", "4800:33C0"]
    tx, rx = S.Radio("7"), S.Radio("6")
    t_id, i = time.monotonic(), int(time.time()) % 9000
    try:
        rx.cs("!CSLNA 0")
        rx.cs("!CSIDLE 2000")
        for g in gains:
            K.GAIN = int(g, 16)
            for dr in drives:
                tx.power(int(dr, 16), 1)
                K.set_gain(rx)
                idle = K.rssi(rx, 0.3)
                tx.seq([0])
                import threading
                h = threading.Thread(target=tx.tx, args=(6, 600000, S.FREQ // 10, 0, 1))
                h.start()
                time.sleep(0.3)
                sig = K.rssi(rx, 0.25)
                h.join()
                ok = {k: 0 for k in kinds}
                for _ in range(count):
                    for k in kinds:
                        i += 1
                        ok[k] += send(tx, rx, k, i)
                        time.sleep(0.7 if k == "normal" else 0.3)
                a, b = idle[len(idle) // 2], sig[len(sig) // 2]
                print(f"gain {g} drive {dr}: (S+N)/N {(b - a) / 2:4.1f} dB  " + "  ".join(f"{k} {v}/{count}" for k, v in ok.items()), flush=True)
                if time.monotonic() - t_id > 300:
                    tx.power()
                    S.ident(tx)
                    t_id = time.monotonic()
    finally:
        tx.power()
        S.ident(tx)
        rx.cs("!CSLNA 3")
        rx.cs("!CSIDLE 200")
        K.reg(rx, 0x7E, 0x303E)
        K.reg(rx, 0x13, 0x03DF)
        K.reg(rx, 0x59, 0x0090)
        rx.cmd(f"!RADIO {S.FREQ} W 1 3", ("!RADIO", "!ERR"))
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
