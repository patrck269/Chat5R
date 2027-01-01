"""A file from one UV-K1 to the other as in tools/fm_transfer.py: release firmware with ENABLE_C5R_DATA and the apps DATA TX and DATA RX.
Both radios are on this computer; what each side knows comes over the air only.

  python tools/fm_file.py send 7 10240 [3] [levels=4] [lead=350] [record=1]      7 sends, 6 receives: random bytes, so many times
       kind=zeros|ones|text; drop=0.1: the computers throw away that share of the blocks, HEADs and REPORTs; cut=2: the sending computer
       stops in the middle of transmission 2
  python tools/fm_file.py start 7 [10]                                           how long the two apps take to start and to end
SPDX-License-Identifier: Apache-2.0 """
import struct
import sys
import threading
import time

import numpy as np

import fm_codec as K
import fm_data as D
import fm_transfer as T
import fm_wave as F
import shift_lib as S

BAUD, BLOCK, CHUNK = 9600, 256, 64
TURN = [87, 357]                # where the two tone generators stand while they send, degrees
SCALE = [0.755]                 # with the data modem off a gain gives so much more than in the curves of tools/fm_wave.py


class Radio(F.Radio):
    def __init__(self, name):
        super().__init__(name)
        self.address = self.cmd("!INFO", ("!INFO",)).split()[-1]
        self.speed("STRD")

    def speed(self, s):
        return self.cmd("!SPEED " + s, ("!SPEED", "!ERR"))

    def app(self, number, greeting, size, timeout=3.0):
        """start it -> seconds until it says so, what follows the greeting"""
        self.raw = bytearray()
        time.sleep(0.005)
        t = time.monotonic()
        self.ser.write(f"!APP {number}\n".encode())
        while True:
            b = bytes(self.raw)
            i = b.find(greeting)
            if i >= 0 and len(b) >= i + len(greeting) + size:
                del self.raw[:i + len(greeting) + size]
                return time.monotonic() - t, b[i + len(greeting):i + len(greeting) + size]
            if b"!ERR" in b or time.monotonic() - t > timeout:
                self.raw = None
                raise RuntimeError(f"{self.name}: app {number} does not start: {b[-80:]!r}")
            time.sleep(0.001)


class Burst:
    """the sender's radio: one burst, in a thread of its own"""

    def __init__(self, r, lib, levels, blocks, lead, cut=False):
        self.cut = cut
        g, r40 = F.dev_gains(r.name, {2: 4000, 4: 4800}[levels] * SCALE[0])
        gain = np.round((g[128:] + g[128:0:-1]) / 2).astype(np.uint8)              # up and down alike
        level = np.resize(F.LEVELS[levels], 4).astype(np.int8)
        turn = [round(v / 360 / 0.016 * 10.32444) for v in TURN]
        self.n, self.sym = K.symbols(lib, levels, blocks)
        self.par = gain.tobytes() + F.table(0.5)[:, 1:7].astype(np.int8).tobytes() + level.tobytes() + \
            struct.pack("<IHHHH", self.n, 0x3000 | r40, *turn, lead)
        self.r, self.why, self.volts, self.seconds = r, None, (0, 0), {}
        self.thread = threading.Thread(target=self.run)
        self.thread.start()

    def run(self):
        r = self.r
        try:
            t0 = time.monotonic()
            self.seconds["start"] = r.app(5, b"WT", 0)[0]
            pieces = [self.par[i:i + CHUNK] for i in range(0, len(self.par), CHUNK)] + [self.sym[i:i + CHUNK] for i in range(0, len(self.sym), CHUNK)]
            fed, last, slow = 0, time.monotonic(), 0
            while True:
                b = bytes(r.raw)
                i = b.find(b"E")
                if i >= 0 and len(b) >= i + 6:
                    self.why, self.volts = b[i + 1], struct.unpack("<HH", b[i + 2:i + 6])
                    break
                if self.cut and fed > len(pieces) // 2:
                    time.sleep(0.01)            # the computer hangs: the app must end by itself
                    if time.monotonic() - last > 4:
                        self.why = "silent"
                        break
                elif b.count(b"F") > fed:
                    r.ser.write(pieces[fed])
                    fed += 1
                    slow, last = max(slow, time.monotonic() - last), time.monotonic()
                elif time.monotonic() - last > 4:
                    self.why = "silent"
                    break
                else:
                    time.sleep(0.0005)
            self.seconds["all"] = time.monotonic() - t0
            self.seconds["slowest request"] = slow
        except Exception as e:      # noqa: BLE001: a radio that is gone ends the burst, not the program
            self.why = repr(e)
        finally:
            r.raw = None


class Pair:
    """io of fm_transfer.send()"""

    def __init__(self, tx, rx, lead=350, record=None):
        self.tx, self.rx, self.lib, self.lead = tx, rx, K.library(), lead
        self.receiver = T.Receiver(self.agree)
        self.user_stops, self.record, self.volts, self.errors, self.log = False, record, [], [], []
        self.end, self.drop, self.cut, self.bursts = 0.0, 0.0, 0, 0
        self.rng = np.random.default_rng()

    def agree(self, station, name, size):
        print(f"   receiver: {station} offers {name!r}, {size} bytes: accepted", flush=True)
        return True

    now = staticmethod(time.monotonic)
    wait = staticmethod(time.sleep)

    def stop(self):
        if len(self.errors) >= 4 and np.median(self.errors[-2:]) > max(0.09, 1.6 * self.errors[0]):
            print("   the error rate drifts: stop")
            self.user_stops = True
        if self.volts and self.volts[0][1] - self.volts[-1][1] > 30:
            print("   the supply drifts: stop")
            self.user_stops = True
        return self.user_stops

    def port(self, limit):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if self.tx.ser.is_open:
                return True
            time.sleep(0.2)
        return False

    def clear(self, gap):
        time.sleep(max(0.0, self.end + gap - time.monotonic()))     # the radio listens before it talks

    def say(self, a, b, payload, timeout):
        """a message about the file from radio a to radio b -> what b's computer gets, or None"""
        a.drain("!")
        b.drain("!")
        q = a.cmd(f"!DATA {b.address} {payload.hex().upper()}", ("!QUEUED", "!ERR"))
        if not q.startswith("!QUEUED"):
            raise RuntimeError(f"{a.name}: {q}")
        end, sent, got = time.monotonic() + timeout, False, None
        while time.monotonic() < end and not (sent and got):
            for m in a.drain("!"):
                sent |= m == "!SENT " + q.split()[1]
            for m in b.drain("!DATA"):
                _, who, h = m.split()
                if who == a.address:
                    got = bytes.fromhex(h)
            time.sleep(0.001)
        if got is not None and self.rng.random() < self.drop:
            print("   thrown away: a message", flush=True)
            return None
        return got

    def air(self, head, blocks):
        F.hold()
        tx, rx, t0 = self.tx, self.rx, time.monotonic()
        at = {}
        n = None
        h = self.say(tx, rx, head, 2.0)
        at["head"] = time.monotonic() - t0
        if h is not None:
            n = self.receiver.on_head(h, time.monotonic(), tx.address)
        got = []
        if blocks:
            levels = head[1]
            D.doing[0] = f"{tx.name} sent {len(blocks)} blocks, {levels} levels, {rx.name} received"
            self.bursts += 1
            s = Burst(tx, self.lib, levels, blocks, self.lead, self.cut and self.bursts == self.cut)
            if n:
                try:
                    at["rx start"], clock = rx.app(6, b"WR", 4)
                    got = self.listen(s, K.Decoder(self.lib, levels, struct.unpack("<I", clock)[0]), n)
                except RuntimeError as e:
                    print("   " + str(e), flush=True)
                    rx.raw = None
            s.thread.join()
            at["burst"] = time.monotonic() - t0
            D.doing[0] = "nothing"
            self.volts.append(s.volts)
            if s.why in (3, 5, 6):              # EXIT; a burst that is too long is a fault of this program
                self.user_stops = True
            ok = [g for g in got if g[0]]
            if len(ok) > 4:                     # the last block's figure takes in what follows the signal
                self.errors.append(float(np.median([g[3] for g in ok])))
            print(f"   {time.strftime('%H:%M:%S')} {len(blocks)} blocks, {len(ok)} readable, lost at place {[(i, round(g[3], 2)) for i, g in enumerate(got[:len(blocks)]) if not g[0]]}, wrong bytes {sum(g[1] for g in ok)}, error {self.errors[-1] if self.errors else 0:.3f}, end {s.why}, "
                  f"battery {s.volts[0] / 100:.2f} {s.volts[1] / 100:.2f} V, app start {s.seconds.get('start', 0):.3f} {at.get('rx start', 0):.3f} s, "
                  f"slowest request {s.seconds.get('slowest request', 0):.3f} s", flush=True)
        r = None
        if n is not None:
            r = self.say(rx, tx, self.receiver.report(), 1.5)
        self.end = time.monotonic()
        at["report"] = self.end - t0
        self.log.append({k: round(v, 3) for k, v in at.items()})
        return r

    def listen(self, s, dec, n):
        """samples until the blocks are there or the sender's time is over"""
        rx, at, count, keep = self.rx, 0, None, []
        end = time.monotonic() + 1.2 + self.lead / 1000 + (K.HEAD + n * K.SYMBOLS[dec.levels]) / BAUD
        asked = False
        while True:
            b = bytes(rx.raw[at:at + 2 * BLOCK * 64])
            full = len(b) // (2 * BLOCK)
            for i in range(full):
                x = np.frombuffer(b, "<u2", BLOCK, i * 2 * BLOCK)
                at += 2 * BLOCK
                if x[0] == 0x4557 and x[1] == 0xFFFF:
                    self.receiver.stopped |= x[2] == 3              # EXIT; 4, 6: the radio gave up, the next HEAD starts it again
                    rx.raw = None
                    if self.record:
                        np.savez_compressed(self.record.format(len(self.log)), y=np.concatenate(keep) if keep else 0)
                    return dec.got
                c = int(x[0] >> 12)
                if count is not None and c != (count + 1) % 16:
                    print(f"   {rx.name}: {(c - count - 1) % 16} blocks of samples missing", flush=True)
                count = c
                k = len(dec.got)
                dec.feed(x & 0xFFF)
                if self.record:
                    keep.append(x & 0xFFF)
                for g in dec.got[k:]:
                    if g[0] and self.rng.random() >= self.drop:
                        self.receiver.on_block(g[0])
            if not asked and (len(dec.got) >= n or time.monotonic() > end or not s.thread.is_alive()):
                rx.ser.write(b"\n")
                asked, end = True, time.monotonic() + 1.5
            elif asked and time.monotonic() > end:
                rx.raw = None
                print(f"   {rx.name}: the app does not end", flush=True)
                return dec.got
            if not full:
                time.sleep(0.001)


def main():
    o, a = D.options(sys.argv[1:])
    D.watch_usb()
    tx, rx = Radio(a[1]), Radio({"6": "7", "7": "6"}[a[1]])
    time.sleep(3)               # STRD is not heard right after !RADIO
    before = [(r.cmd("!RADIO", ("!RADIO",)), r.cmd("!SPEED", ("!SPEED",))) for r in (tx, rx)]
    try:
        if a[0] == "start":
            for r in (tx, rx):
                for number, greet, size in ((5, b"WT", 0), (6, b"WR", 4)):
                    up, down = [], []
                    for _ in range(int(a[2]) if len(a) > 2 else 10):
                        up.append(r.app(number, greet, size)[0])
                        if number == 6:
                            time.sleep(0.3)
                            r.ser.write(b"\n")
                        t, mark = time.monotonic(), b"E" if number == 5 else b"WE\xff\xff"
                        while mark not in bytes(r.raw) and time.monotonic() - t < 3:
                            time.sleep(0.001)
                        r.raw = None
                        t = time.monotonic()
                        r.cmd("!INFO", ("!INFO",))
                        down.append(time.monotonic() - t)
                        time.sleep(0.2)
                    print(f"{r.name} app {number}: start {np.median(up):.3f} s, at most {max(up):.3f}; chat answers {np.median(down):.3f} s after its end, at most {max(down):.3f}", flush=True)
        if a[0] == "send":
            for i in range(int(a[3]) if len(a) > 3 else 1):
                data = D.body(o.get("kind", "random"), int(a[2]), np.random.default_rng())
                p = Pair(tx, rx, int(o.get("lead", 350)), record=str(F.OUT / f"file{a[1]}-{i}-{{}}.npz") if "record" in o else None)
                p.drop, p.cut = float(o.get("drop", 0)), int(o.get("cut", 0))
                t = time.monotonic()
                what, turns, sent = T.send(p, data, int(time.time()) & 127, int(o.get("levels", 4)), b"test.bin")
                t = time.monotonic() - t
                print(f"{tx.name}>{rx.name} {len(data)} bytes: {what}, equal {p.receiver.files == [data]}, {t:.2f} s = {len(data) * 8 / t / 1000:.1f} kbit/s, {turns} transmissions, "
                      f"{sent} blocks for {-(-len(data) // T.DATA)}; {p.log}", flush=True)
                time.sleep(t + 1)           # as long a pause
    finally:
        for r, b in zip((tx, rx), before):
            r.raw = None
            time.sleep(0.2)
            r.drain("!")
            now = r.cmd("!RADIO", ("!RADIO",)), r.cmd("!SPEED", ("!SPEED",))
            print(f"{r.name}: channel and speed {'as before' if now == b else f'CHANGED: {b} -> {now}'}", flush=True)
        S.ident(tx, rx)
        tx.close()
        rx.close()


if __name__ == "__main__":
    main()
