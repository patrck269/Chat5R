"""Press keys on a K1 and photograph its screen over USB (K5Viewer protocol, no PTT).

  python tools/k1screen.py PORT out.png [KEY ...]   KEY: 0-9 MENU UP DOWN EXIT STAR F SIDE1 SIDE2,
                                                    hold:KEY for a long press, wait:SECONDS,
                                                    shot:FILE to save the screen in between
"""
import sys
import time

import numpy as np
import serial

KEYS = {**{str(i): i for i in range(10)}, "MENU": 10, "UP": 11, "DOWN": 12, "EXIT": 13, "STAR": 14, "F": 15,
        "SIDE2": 17, "SIDE1": 18}
KEEPALIVE = b"\x55\xAA\x00\x00"


class Screen:
    def __init__(self, port):
        self.s = serial.Serial()
        self.s.port, self.s.baudrate, self.s.timeout = port, 115200, 0.02
        self.s.rts, self.s.dtr = False, True
        self.s.open()
        self.buf = b""
        self.chunks = np.zeros((128, 8), np.uint8)
        self.poll(1.0)

    def poll(self, sec):
        end, last = time.monotonic() + sec, 0.0
        while time.monotonic() < end:
            if time.monotonic() - last > 0.3:
                self.s.write(KEEPALIVE)
                last = time.monotonic()
            self.buf += self.s.read(4096)
            while (i := self.buf.find(b"\xAA\x55\x02")) >= 0 and len(self.buf) >= i + 5:
                n = int.from_bytes(self.buf[i + 3:i + 5], "big")
                if len(self.buf) < i + 5 + n:
                    break
                for j in range(i + 5, i + 5 + n, 9):
                    if self.buf[j] < 128:
                        self.chunks[self.buf[j]] = np.frombuffer(self.buf[j + 1:j + 9], np.uint8)
                self.buf = self.buf[i + 5 + n:]

    def key(self, name):
        long = name.startswith("hold:")
        self.s.write(bytes([0xAA, 0x55, 4 if long else 3, KEYS[name.removeprefix("hold:")]]))
        self.poll(1.2 if long else 0.45)

    def save(self, path, scale=6):
        from PIL import Image
        # per 8 rows: 8 rows of 16 bytes, bit 0 = left
        px = np.unpackbits(self.chunks.reshape(8, 8, 16), axis=2, bitorder="little").reshape(64, 128)
        Image.fromarray(np.where(px, 20, 235).astype(np.uint8)).resize((128 * scale, 64 * scale), 0).save(path)


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    sc = Screen(sys.argv[1])
    for k in sys.argv[3:]:
        if k.startswith("wait:"):
            sc.poll(float(k[5:]))
        elif k.startswith("shot:"):
            sc.poll(0.5)
            sc.save(k[5:])
        else:
            sc.key(k)
    sc.poll(1.0)
    sc.save(sys.argv[2])
    sc.s.close()


if __name__ == "__main__":
    main()
