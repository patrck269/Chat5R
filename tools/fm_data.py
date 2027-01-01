"""Data from one UV-K1 to another with the processor as the modem (fw-k1, ENABLE_C5R_WAVE; core/c5r_wave.c): both radios stream over USB.
Results: spec/phy-measurements.md.

  python tools/fm_data.py frames 7 4 200 [random|zeros|ones|text|worst]   7 sends, 6 receives: 4 levels, 200 frames, counted at the first try
  python tools/fm_data.py file 7 4 10000 [3]                              10000 bytes, 3 times: lost frames are asked for again, every byte is compared
Options: dev=4800 a=0.5 baud=9600 drive=0B88 gain=005F lna=0
SPDX-License-Identifier: Apache-2.0 """
import struct
import sys
import threading
import time

import numpy as np

import fm_wave as F
import shift_lib as S

FRAME, PARITY, MARK, HEAD = 255, 16, 16, 352
DATA = FRAME - PARITY
SYMBOLS = {2: 2040, 4: 1020, 6: 816, 8: 680}


def crc(b):
    c = 0xFFFF
    for x in b:
        c ^= x << 8
        for _ in range(8):
            c = (c << 1 ^ 0x1021 if c & 0x8000 else c << 1) & 0xFFFF
    return c


def packet(no, body):
    """2 bytes number, 2 bytes CRC, the rest data"""
    h = struct.pack(">H", no)
    return h + struct.pack(">H", crc(h + body)) + body


def unpack(p):
    return struct.unpack(">H", p[:2])[0] if struct.unpack(">H", p[2:4])[0] == crc(p[:2] + p[4:]) else None


class Sender:
    def __init__(self, r, m, baud=9600, dev=None, a=0.5, turn=(115.3, 295.4)):
        self.r, self.m, self.baud = r, m, baud
        g, r40 = F.dev_gains(r.name, dev or {2: 4000, 4: 4800, 6: 4800, 8: 4800}[m])
        r.shape(g, F.table(a), F.LEVELS[m])
        self.turn = [round(v / 360 / 0.016 * 10.32444) for v in turn]
        self.r40 = r40

    def seconds(self, n):
        return (HEAD + n * (SYMBOLS[self.m] + MARK)) / self.baud

    def send(self, packets, lead=350):
        """one transmission -> (seconds from the command to its end, longest interrupt, late ones); feeds the radio as it asks"""
        r = self.r
        period = r.clock() / (F.CHIP * 3)
        F.hold()
        r.drain("!")
        r.raw = bytearray()
        time.sleep(0.06)
        t0 = time.monotonic()
        r.ser.write(f"!WVS {round(period * 65536)} {round(self.baud / (F.CHIP * 3) * 2 ** 32)} {self.m} {len(packets)} {lead} {self.turn[0]} {self.turn[1]} 16000 40={0x3000 | self.r40:04X}\n".encode())
        fed, end = 0, t0 + self.seconds(len(packets)) + 4
        while time.monotonic() < end:
            b = bytes(r.raw)
            if b"WV\r\n" in b:
                break
            while fed < len(packets) and b.count(b"F") > fed:
                r.ser.write(packets[fed])
                fed += 1
            time.sleep(0.001)
        b, r.raw = bytes(r.raw), None
        t = time.monotonic() - t0
        r.loaded = {k: v for k, v in r.loaded.items() if k < 528}
        if b"!OK WV" not in b:
            raise RuntimeError(f"{r.name}: sending failed after {fed} frames: {b[-60:]!r}")
        return t


class Receiver:
    def __init__(self, r, m, baud=9600, regs="", idle=6000):
        self.r, self.m, self.baud, self.regs, self.idle = r, m, baud, regs, idle
        self.got = []

    def start(self):
        r = self.r
        period = r.clock() / (4 * self.baud)
        r.loaded = {}
        r.drain("!")
        r.raw = bytearray()
        time.sleep(0.06)
        r.ser.write(f"!WVR {round(period * 65536)} {self.m} {self.idle} {self.regs}".rstrip().encode() + b"\n")
        end = time.monotonic() + 2
        while b"WR" not in r.raw:
            if time.monotonic() > end:
                raise RuntimeError(f"{r.name}: does not receive: {bytes(r.raw)!r}")
            time.sleep(0.002)
        self.at = bytes(r.raw).index(b"WR") + 2

    def poll(self):
        """-> new frames: (wrong bytes put right or None, slips, error, buffer used, data)"""
        b, out = bytes(self.r.raw), []
        while len(b) >= self.at + 6 + DATA:
            h = b[self.at:self.at + 6]
            if h[:2] != b"WF":
                raise RuntimeError(f"{self.r.name}: out of step: {b[self.at:self.at + 20]!r}")
            out.append((None if h[2] == 255 else h[2], h[3], h[4] / 1024, h[5] / 200, b[self.at + 6:self.at + 6 + DATA]))
            self.at += 6 + DATA
        self.got += out
        return out

    def stop(self):
        self.poll()
        self.r.ser.write(b"\n")
        end = time.monotonic() + 3
        while b"WV\r\n" not in bytes(self.r.raw[-12:]) and time.monotonic() < end:
            time.sleep(0.005)
        self.r.raw = None


def body(kind, n, rng):
    if kind == "zeros":
        return bytes(n)
    if kind == "ones":
        return b"\xFF" * n
    if kind == "text":
        t = b"The quick brown fox jumps over the lazy dog. 0123456789\r\n"
        return (t * (n // len(t) + 1))[:n]
    return rng.integers(0, 256, n).astype(np.uint8).tobytes()


def options(a):
    o = dict(x.split("=", 1) for x in a if "=" in x)
    return o, [x for x in a if "=" not in x]


def radios(who, o):
    tx, rx = F.Radio(who), F.Radio({"6": "7", "7": "6"}[who])
    rx.cs("!CSLNA " + o.get("lna", "3"))
    if "drive" in o:
        tx.power(int(o["drive"].split(":")[0], 16), int(o["drive"].split(":")[1]) if ":" in o["drive"] else 1)
    else:
        tx.power()
    return tx, rx


def rx_regs(o):
    return "7E=B03E 13=" + o["gain"] if "gain" in o else ""


def frames(tx, rx, m, count, kind, o, rng):
    s = Sender(tx, m, int(o.get("baud", 9600)), float(o["dev"]) if "dev" in o else None, float(o.get("a", 0.5)))
    q = Receiver(rx, m, s.baud, rx_regs(o))
    per = int(o.get("per", 50))
    good = lost = 0
    fixed, err, slips, t_air = [], [], 0, 0
    for at in range(0, count, per):
        n = min(per, count - at)
        p = [packet(at + i, body(kind, DATA - 4, rng)) for i in range(n)]
        q.start()
        q.got = []
        t = s.send(p)
        time.sleep(0.25)
        q.stop()
        t_air += t
        ok = {unpack(g[4]) for g in q.got if g[4] in p}
        good += len(ok)
        lost += n - len(ok)
        fixed += [g[0] for g in q.got]
        err += [g[2] for g in q.got]
        slips += sum(g[1] for g in q.got)
        print(f"   {time.strftime('%H:%M:%S')} {len(ok)}/{n}, missing {[i for i in range(n) if at + i not in ok][:12]}, {t:.2f} s, error {np.median(err) if err else 0:.3f}, "
              f"wrong bytes {[g[0] for g in q.got if g[0] != 0][:12]}, buffer {max([g[3] for g in q.got] or [0]):.2f}", flush=True)
        time.sleep(s.seconds(n) + 0.3)              # as long a pause
        tx.ident()
    f = np.array([99 if v is None else v for v in fixed])
    print(f"{tx.name}>{rx.name} {m} levels {s.baud} Bd {kind} {o}: {good}/{count} frames at the first try; bytes put right per frame: {np.bincount(np.minimum(f, 20)).tolist() if len(f) else []}; "
          f"wrong marks {slips}; error {np.median(err) if err else 0:.3f}", flush=True)
    return good


def main():
    o, a = options(sys.argv[1:])
    rng = np.random.default_rng(int(o.get("seed", time.time())))
    tx, rx = radios(a[1], o)
    try:
        if a[0] == "frames":
            for m in a[2].split(","):
                for kind in (a[4] if len(a) > 4 else "random").split(","):
                    frames(tx, rx, int(m), int(a[3]), kind, o, rng)
    finally:
        tx.power()
        rx.cs("!CSLNA 3")
        for r in (tx, rx):
            r.raw = None
        S.ident(tx)
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
