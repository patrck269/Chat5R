"""Files from one UV-K1 to another with the fast data of core/c5r_wave.c: what is missing is sent again. PROPOSAL, tried in simulation only
(tools/fm_transfer_sim.py). Both ends run on the computers; the radios only send and receive the messages and the blocks.

Three things go over the air:
  HEAD    an STRD message to the station, so with both callsigns. "So many blocks follow at once in fast data, of this file." It starts a transfer,
          goes before every burst of blocks, and with 0 blocks it asks how things stand; then it also carries the file's name.
  blocks  right after the HEAD, in fast data: 2 bytes number, 2 bytes CRC-16 (begun with the transfer's id), 235 bytes of the file
  REPORT  an STRD message back after every HEAD and its blocks: all blocks below this one are here, and which of those after it
Every REPORT tells the whole state, so it does not matter which one is lost. The sender leads; the receiver speaks only when spoken to.
Nothing is received before the receiving computer's user has agreed to this file from this station. Name and size come from the air and are not trusted.
SPDX-License-Identifier: Apache-2.0 """
import binascii
import re
import struct
import unicodedata
import zlib

DATA = 235                      # bytes of the file in a block
KEYED = 8.0                     # s: no transmission is longer. Other stations give up after 10 s on a busy channel
GAP = 0.7                       # s of clear channel before every burst but the first: others start after 0.5 s (legacy: 0.1 to 0.45 s)
WINDOW = 128                    # blocks from the first missing one on that may be sent: limits the REPORT to 16 bytes of bits
SYMBOLS = {2: 2056, 4: 1036}    # of a block, with the mark after it
BAUD, TRAIN, LEAD = 9600, 352, 0.45
ASK, ASK_LATER, GIVE_UP, FORGET = 3, 5.0, 60.0, 90.0        # questions at once; s between later ones; sender without an answer; receiver without a HEAD
ASK_USER = 120.0                # s the sender waits for the other user's answer
MOST_BYTES = 1 << 20            # larger files are refused without asking
NOBODY = 12.0                   # s of questions if that station has never answered: it has no such firmware, no app or no computer
GOING, COMPLETE, WRONG, REFUSED = range(4)
ASKING = 0x3FFF                 # first missing block of a REPORT: its user has not answered yet
ANSWER = 0x80                   # in a REPORT's first byte: the radio sends it at once
NAME = 60                       # bytes

HEAD = ">BBBIHB"                # id, levels (0: stop), blocks that follow, CRC-32, size


def strd_seconds(payload):
    """an STRD message to a station on the air (spec 9) with its lead-in"""
    return 0.018 + (88 + 16 * (17 + payload) + 44) / 2400


def head(no, levels, n, size, crc):
    return struct.pack(HEAD, no, levels, n, crc, size >> 8, size & 255)


def read_head(b):
    no, levels, n, crc, hi, lo = struct.unpack(HEAD, b)
    return no, levels, n, hi << 8 | lo, crc


def safe_name(raw):
    """a name from the air -> one that is harmless as a file's name in a folder of its own"""
    s = unicodedata.normalize("NFC", raw.decode("utf-8", "replace")).replace("\\", "/").rsplit("/", 1)[-1]
    s = "".join("_" if c in '<>:"|?*\ufffd' else c for c in s if unicodedata.category(c)[0] != "C").strip(" .")
    if re.match(r"(?i)(con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)\s*(\.|$)", s):
        s = "_" + s
    return s[:80].strip(" .") or "file"


def block(no, i, data):
    h = struct.pack(">H", i)
    return h + struct.pack(">H", binascii.crc_hqx(h + data, 0xFFFF ^ no)) + data


def burst_seconds(levels, n):
    return strd_seconds(struct.calcsize(HEAD)) + (LEAD + (TRAIN + n * SYMBOLS[levels]) / BAUD if n else 0)


def most(levels):
    return int((KEYED - burst_seconds(levels, 1)) * BAUD / SYMBOLS[levels]) + 1


class Receiver:
    """ask(station, name, size) -> True, False, or None while the user has not answered; asked again at every HEAD, so it must return at once"""

    def __init__(self, ask=lambda station, name, size: True):
        self.ask, self.stopped = ask, False
        self.key = self.have = None
        self.last = -1e9
        self.files = []

    def refuse(self, no):
        self.answer = struct.pack(">BH", no | ANSWER, REFUSED << 14)
        return False

    def on_head(self, b, now, station="?"):
        """-> how many blocks follow. The answer is due at their end"""
        if len(b) < struct.calcsize(HEAD) or b[0] & ANSWER:
            return None                                         # not a HEAD: no answer either
        no, levels, n, size, crc = read_head(b[:struct.calcsize(HEAD)])
        key = station, size, crc
        if self.key != key:
            if not levels:
                return None                                     # the end of something unknown
            if self.have is not None and now - self.last < FORGET or levels not in SYMBOLS or not 0 < size <= MOST_BYTES:
                return self.refuse(no)                          # busy with another file, or not possible
            self.key, self.have, self.state, self.stopped, self.agreed = key, {}, GOING, False, None
            self.name = safe_name(b[struct.calcsize(HEAD):])
        elif self.state == WRONG:
            self.state = GOING                                  # from the beginning
        self.no, self.last, self.count = no, now, -(-size // DATA)
        if not levels:
            self.have = self.key = None                         # the sender stops
            return None
        self.answer = None
        if self.state == GOING and not self.agreed:
            self.agreed = self.ask(station, self.name, size)
            if self.agreed is None:
                self.answer = struct.pack(">BH", no | ANSWER, ASKING)
                return 0
        if self.stopped or self.state == GOING and not self.agreed:
            self.have = None                                    # stays refused: the same file is not asked about again and again
            self.agreed = False
            return self.refuse(no)
        if self.state == GOING and self.have is None:
            self.have = {}
        return n

    def on_block(self, b):
        i = struct.unpack(">H", b[:2])[0]
        if self.have is not None and self.state == GOING and i < self.count and block(self.no, i, b[4:]) == b:
            self.have[i] = b[4:]

    def report(self):
        if self.answer:
            return self.answer
        if self.state == GOING and self.have is not None and len(self.have) == self.count:
            f = b"".join(self.have[i] for i in range(self.count))[:self.key[1]]
            if zlib.crc32(f) == self.key[2]:
                self.files.append(f)
                self.state = COMPLETE
            else:
                self.state = WRONG
            self.have = {} if self.state == WRONG else None     # COMPLETE: nothing open any more, but the answer stays the same
        have = self.have or {}
        base = next((i for i in range(self.count) if i not in have), self.count) if self.state == GOING else 0
        bits = bytearray(WINDOW // 8)
        for i in have:
            if i > base:
                bits[(i - base - 1) >> 3] |= 1 << (i - base - 1 & 7)
        return struct.pack(">BH", self.no | ANSWER, self.state << 14 | base) + bytes(bits).rstrip(b"\0")

    def closed(self, now):
        """nothing open: the file is complete, or the sender was not heard for so long"""
        return self.have is None or now - self.last >= FORGET


class Gone(Exception):
    """the computer has lost its radio"""


def send(io, data, no, levels=4, name=b""):
    """io: now(), air(head, blocks) -> report or None, wait(s), clear(s) waits for a clear channel, port(s) waits for the radio to come back -> bool,
    stop() -> True: the user does not want any more.
    -> (what happened, transmissions, blocks sent)"""
    size, crc = len(data), zlib.crc32(data)
    count = -(-size // DATA)
    missing, now = list(range(count)), []                       # the first HEAD only asks whether anybody is there and wants it
    no &= 127
    start = heard = io.now()
    met, quick = False, True
    asked = sent = turns = wrong = empty = tried = 0
    while True:
        r = None
        try:
            if io.stop():
                io.air(head(no, 0, 0, size, crc), [])
                return "stopped", turns, sent
            if not quick:
                io.clear(GAP)
            turns += 1
            sent += len(now)
            r = io.air(head(no, levels, len(now), size, crc) + (b"" if now else name[:NAME]), [block(no, i, data[i * DATA:(i + 1) * DATA].ljust(DATA, b"\0")) for i in now])
        except Gone:
            if not io.port(GIVE_UP):
                return "the radio is gone", turns, sent
            heard = io.now()                                    # nobody could have been heard meanwhile
        quick = False
        if r is None or len(r) < 3 or r[0] != no | ANSWER:
            if io.now() - heard > (GIVE_UP if met else NOBODY):
                return "no answer", turns, sent
            if asked >= ASK:
                io.wait(ASK_LATER)
            asked += 1
            now = []
            continue
        v = struct.unpack(">H", r[1:3])[0]
        state, base = v >> 14, v & 0x3FFF
        if state == COMPLETE:
            return "complete", turns, sent
        if state == REFUSED:
            return "refused", turns, sent
        if state == GOING and base == ASKING:
            if io.now() - start > ASK_USER:
                return "the other user did not answer", turns, sent
            heard, asked = io.now(), 0
            io.wait(ASK_LATER)
            now = []
            continue
        if state == WRONG:
            wrong += 1
            if wrong == 2:
                return "wrong checksum twice", turns, sent
            missing, base, tried = list(range(count)), 0, 0
        else:
            have = {base + 1 + i for i in range(8 * (len(r) - 3)) if r[3 + (i >> 3)] >> (i & 7) & 1}
            left = [i for i in range(base, count) if i not in have]
            if now:                                             # too weak?
                through = len(missing) - len(left)
                empty = 0 if through > 0 else empty + 1
                if empty == 3:
                    return "too weak", turns, sent
                if through < len(now) / 2 and levels == 4:
                    levels, empty = 2, 0
            missing = left
        quick, met = not met, True                              # the first burst follows at once, as an answer does
        heard, asked = io.now(), 0
        now = [i for i in missing if i < base + WINDOW][:most(levels)]
        new = [i for i in now if i >= tried]                    # what was lost goes into the middle: the first block is the one lost most often
        old = [i for i in now if i < tried]
        now = new[:len(new) // 2] + old + new[len(new) // 2:]
        tried = max([tried] + [i + 1 for i in new])
