"""The K1's own FSK receiver on direct carrier FSK (chip modem to chip modem), and normal frames
beside it at the same drive.

  python tools/shift_k1rx.py DRIVES LNA COUNT SPEC [SPEC ...]
DRIVES: comma list of REG_36:PA (transmitter 7), e.g. 0088:1,0088:0. LNA: 0..3, receiver 6 (!CSLNA), or
LNA/GAIN with a fixed REG_13 receive gain (hex): 0/001F weakens the signal most.
SPEC: FM = a real 40-character Chat5R message, or baud:TXREG70:REG40:RXREG58:BW43
      e.g. 300:98:3000:0341:2058
"""
import sys
import threading
import time

import numpy as np

import shift_lib as S

TEXT = "The quick brown fox jumps over lazy dogs"
DATA = np.random.default_rng(77).integers(0, 256, 40).astype(np.uint8)
WANT = b"\xFC\x1D" + DATA.tobytes()[:30]


def biterr(a, b):
    return int(np.unpackbits(np.frombuffer(a, np.uint8) ^ np.frombuffer(b[:len(a)], np.uint8)).sum())


def reg(r, a, v=None):
    return int(r.cmd(f"!REG {a:02X}" + ("" if v is None else f" {v:04X}"), ("!REG",)).split()[2], 16)


def rssi(r, sec):
    v, end = [], time.monotonic() + sec
    while time.monotonic() < end:
        v.append(reg(r, 0x67) & 511)
    return sorted(v)


def direct(tx, rx, spec, lna, verbose=False, extra=""):
    """-> (got a sync, bit errors of 240 or None, signal RSSI)"""
    baud, r70, r40, r58, r43 = spec.split(":")
    baud = int(baud)
    set_gain(rx)
    r72 = round(baud * 10.324)
    tx.seq([int(c, 16) for c in DATA.tobytes().hex()])
    if reg(rx, 0x43) != int(r43, 16):
        reg(rx, 0x43, int(r43, 16))
    if reg(rx, 0x72) != r72:
        reg(rx, 0x72, r72)
    reg(rx, 0x59, R59)
    reg(rx, 0x58, int(r58, 16))
    rx.drain("!PRX")
    air = (16 + 4 + 40) * 8 / baud
    h = threading.Thread(target=tx.tx, args=(5, int(air * 1e6 / 80) + 600, r72, 1, int(r70, 16), f"2B=0007 40={r40} {extra}"))
    h.start()
    time.sleep(0.12)
    lv = rssi(rx, max(0.1, air * 0.6))
    h.join()
    time.sleep(0.35)
    got = [bytes.fromhex(p.split()[1]) for p in rx.drain("!PRX")]
    if verbose:
        print("   ", [g.hex() for g in got])
    e = [biterr(g, WANT) for g in got if len(g) == 32]
    return len(got) > 0, min(e) if e else None, lv[len(lv) // 2]


GAIN = None
R59 = 0x00B0        # sync search for direct FSK; 0x0090 (right for normal frames) misses about a third


def set_gain(rx):
    """fixed AGC step; the firmware may rewrite it, so before every frame"""
    if GAIN is not None:
        reg(rx, 0x7E, 0xB03E)
        reg(rx, 0x13, GAIN)


def normal(tx, rx):
    set_gain(rx)
    if reg(rx, 0x43) != 0x3028:
        reg(rx, 0x43, 0x3028)
    reg(rx, 0x72, 0x3065)
    reg(rx, 0x59, 0x0090)
    reg(rx, 0x58, 0x3F43)
    rx.drain("!MSG")
    tx.cmd("!CQ " + TEXT, ("!QUEUED",))
    lv = rssi(rx, 2.3)
    return any(TEXT in m for m in rx.drain("!MSG")), lv[int(len(lv) * 0.8)]


def main():
    global GAIN
    drives, count, specs = sys.argv[1].split(","), int(sys.argv[3]), sys.argv[4:]
    lna, _, g = sys.argv[2].partition("/")
    GAIN = int(g, 16) if g else None
    tx, rx = S.Radio("7"), S.Radio("6")
    t_id = time.monotonic()
    try:
        rx.cs(f"!CSLNA {lna}")
        rx.cs("!CSIDLE 2000")
        for dr in drives:
            v, pa = dr.split(":")
            tx.power(int(v, 16), int(pa))
            set_gain(rx)
            idle = rssi(rx, 0.3)
            res = {s: [] for s in specs}
            for _ in range(count):
                for s in specs:
                    res[s].append(normal(tx, rx) if s == "FM" else direct(tx, rx, s, lna))
                    time.sleep(0.2)
            for s in specs:
                r = res[s]
                lv = np.median([x[-1] for x in r])
                if s == "FM":
                    print(f"{dr} LNA {sys.argv[2]} idle {idle[len(idle) // 2]} signal {lv:.0f}  FM frames {sum(x[0] for x in r)}/{count}", flush=True)
                else:
                    e = [x[1] for x in r if x[1] is not None]
                    print(f"{dr} LNA {sys.argv[2]} idle {idle[len(idle) // 2]} signal {lv:.0f}  {s}: sync {len(e)}/{count}, error-free {sum(k == 0 for k in e)}, "
                          f"bit errors of 240: {sorted(e)}", flush=True)
            if time.monotonic() - t_id > 400:
                tx.power()
                S.ident(tx)
                t_id = time.monotonic()
    finally:
        tx.power()
        S.ident(tx)
        rx.cs("!CSIDLE 200")
        rx.cs("!CSLNA 3")
        reg(rx, 0x7E, 0x303E)
        reg(rx, 0x13, 0x03DF)
        rx.cmd(f"!RADIO {S.FREQ} W 1 3", ("!RADIO", "!ERR"))
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
