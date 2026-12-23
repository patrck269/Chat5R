"""Chat5R frame layer: base-40 station names, CRC, Golay blocks, interleaving, PN9 whitening."""
import re
from dataclasses import dataclass
from typing import Optional

from . import golay, huff

SYNC = bytes((0x1A, 0xCF, 0xFC, 0x1D))
NAME_LEN = 10           # station name: callsign or username
HEADER_BYTES = 18
HEADER_WORDS = 14       # 12 from the header bytes, the low 12 time bits, the check
HEADER_CODED = 3 * HEADER_WORDS
HEADER_SPAN = HEADER_CODED  # the payload block follows the header block
MAX_FRAME = HEADER_SPAN + 204
VERSION = 2
_HALF = 40 ** 5         # each 5-character half is < 2^27

T_TEXT, T_ACK, T_PING, T_PONG, T_TIME = 0, 1, 2, 3, 4
TYPE_NAMES = ("TEXT", "ACK", "PING", "PONG", "TIME")
SSID_ANY = 15
PRE_SYNC_MS = 133       # preamble + sync, 20 bytes at 1200 baud (133.3 ms); spec 4.1


def time_payload(t: int, tod=None) -> bytes:
    """TIME payload: shared ms at the reference instant (end of sync), 32-bit big-endian, then
    the time of day there (ms since midnight) if known (spec 4.1)."""
    p = (int(t) & 0xFFFFFFFF).to_bytes(4, "big")
    return p if tod is None else p + int(tod).to_bytes(4, "big")


ALPHABET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/."


def call_encode(call: str) -> int:
    """Station name (1-10 characters of the base-40 alphabet, any case) -> 54-bit value:
    characters 0-4 in the high 27 bits, characters 5-9 in the low 27 bits."""
    call = call.upper()
    if not 1 <= len(call) <= NAME_LEN:
        raise ValueError(f"name must be 1-{NAME_LEN} characters")
    v = 0
    for ch in call.ljust(NAME_LEN):
        i = ALPHABET.find(ch)
        if i < 0:
            raise ValueError(f"invalid name character {ch!r}")
        v = v * 40 + i
    if " " in call:
        raise ValueError("name must not contain spaces")
    hi, lo = divmod(v, _HALF)
    return (hi << 27) | lo


def call_decode(v: int) -> str:
    n = (v >> 27) * _HALF + (v & ((1 << 27) - 1))
    chars = []
    for _ in range(NAME_LEN):
        n, r = divmod(n, 40)
        chars.append(ALPHABET[r])
    return "".join(reversed(chars)).rstrip()


CQ = call_encode("CQ")

_SSID_SUFFIX = re.compile(r"(.+)-(\d{1,2})")


def parse_addr(text: str):
    """'NAME-ssid' -> (NAME, ssid). A trailing '-' with 1-2 digits is the SSID (0-15);
    otherwise the whole text is the name and the SSID is 0:
    'N0CALL-5' -> ('N0CALL', 5); 'N0CALL-PC' -> ('N0CALL-PC', 0); 'R2-D2' -> ('R2-D2', 0);
    'BOB-12-0' -> ('BOB-12', 0); 'CQ' -> ('CQ', 0)."""
    text = text.upper()
    m = _SSID_SUFFIX.fullmatch(text)
    call, s = (m.group(1), int(m.group(2))) if m else (text, 0)
    if not 0 <= s <= 15:
        raise ValueError("SSID must be 0-15")
    call_encode(call)
    return call, s


def fmt_addr(call: str, ssid: int) -> str:
    return f"{call}-{ssid}"


def crc16(data: bytes, crc: int = 0xFFFF) -> int:
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def pn9(n: int) -> bytes:
    state = 0x1FF
    out = bytearray()
    for _ in range(n):
        out.append(state & 0xFF)
        for _ in range(8):
            fb = (state ^ (state >> 5)) & 1
            state = (state >> 1) | (fb << 8)
    return bytes(out)


_PN9 = pn9(MAX_FRAME + 8)


def whiten(data: bytes, offset: int = 0) -> bytes:
    return bytes(b ^ _PN9[offset + i] for i, b in enumerate(data))


def bytes_to_words(data: bytes):
    assert len(data) % 3 == 0
    words = []
    for i in range(0, len(data), 3):
        b0, b1, b2 = data[i:i + 3]
        words.append((b0 << 4) | (b1 >> 4))
        words.append(((b1 & 0xF) << 8) | b2)
    return words


def words_to_bytes(words) -> bytes:
    out = bytearray()
    for i in range(0, len(words), 2):
        w0, w1 = words[i], words[i + 1]
        out += bytes((w0 >> 4, ((w0 & 0xF) << 4) | (w1 >> 8), w1 & 0xFF))
    return bytes(out)


def interleave(cws) -> bytes:
    """Golay codewords -> interleaved coded bytes. Bit k=w*24+b goes to position p=b*W+w."""
    W = len(cws)
    nbits = W * 24
    out = bytearray(nbits // 8)
    for w, cw in enumerate(cws):
        for b in range(24):
            if (cw >> (23 - b)) & 1:
                p = b * W + w
                out[p >> 3] |= 0x80 >> (p & 7)
    return bytes(out)


def deinterleave(data: bytes, W: int):
    cws = [0] * W
    for w in range(W):
        cw = 0
        for b in range(24):
            p = b * W + w
            cw = (cw << 1) | ((data[p >> 3] >> (7 - (p & 7))) & 1)
        cws[w] = cw
    return cws


def payload_block_len(length: int) -> int:
    """Coded payload block size in bytes for a payload of `length` bytes (0 -> no block)."""
    if length == 0:
        return 0
    n3 = -(-(length + 2) // 3) * 3
    return 2 * n3


def frame_len(length: int) -> int:
    return HEADER_SPAN + payload_block_len(length)


@dataclass
class Header:
    type: int = T_TEXT
    enc: int = 0
    ack_req: bool = False
    length: int = 0
    msg_id: int = 0
    src: str = "N0CALL"
    src_ssid: int = 0
    dst: str = "CQ"
    dst_ssid: int = 0
    time: Optional[int] = None  # low 16 bits of the sender's shared time; None = not synchronized

    def pack(self) -> bytes:
        """18 header bytes without the time (byte 1 bit 7 and the last 4 bits zero): flags, length,
        id, SSIDs, then src and dst names (54 bits each). The payload CRC covers these."""
        if not 0 <= self.length <= 100:
            raise ValueError("payload length out of range")
        b0 = (VERSION << 6) | (self.type << 3) | (self.enc << 1) | int(self.ack_req)
        names = (call_encode(self.src) << 58) | (call_encode(self.dst) << 4)
        return (bytes((b0, self.length, self.msg_id & 0xFF, (self.src_ssid << 4) | self.dst_ssid))
                + names.to_bytes(14, "big"))

    def info(self) -> bytes:
        """Header information, 21 bytes = 14 twelve-bit words: the 18 header bytes with the time
        flag (byte 1 bit 7) and time bits 15-12 (byte 17 bits 3-0), time bits 11-0 as word 12,
        the check as word 13 (spec 2.1)."""
        hb = bytearray(self.pack())
        t = 0 if self.time is None else self.time & 0xFFFF
        if self.time is not None:
            hb[1] |= 0x80
            hb[17] |= t >> 12
        hb += bytes(((t >> 4) & 0xFF, (t & 0xF) << 4))
        chk = header_check(bytes(hb))
        hb[19] |= chk >> 8
        hb.append(chk & 0xFF)
        return bytes(hb)

    @classmethod
    def unpack(cls, b: bytes):
        if b[0] >> 6 != VERSION or (b[1] & 0x7F) > 100:
            return None
        names = int.from_bytes(b[4:18], "big")
        if names & 0xF:
            return None
        src, dst = names >> 58, (names >> 4) & ((1 << 54) - 1)
        for v in (src, dst):
            hi, lo = v >> 27, v & ((1 << 27) - 1)
            if not 40 ** 4 <= hi < _HALF or lo >= _HALF:   # empty name, or out of range
                return None
        return cls(
            type=(b[0] >> 3) & 7,
            enc=(b[0] >> 1) & 3,
            ack_req=bool(b[0] & 1),
            length=b[1] & 0x7F,
            msg_id=b[2],
            src=call_decode(src),
            src_ssid=b[3] >> 4,
            dst=call_decode(dst),
            dst_ssid=b[3] & 0xF,
        )


def pad_tx(data: bytes) -> bytes:
    """Frame + tail fill: whitened zeros so that 2 + frame + fill is a multiple of 8."""
    n = (-(len(data) + 2)) % 8
    return data + whiten(bytes(n), len(data))


def header_check(hb: bytes) -> int:
    return crc16(hb) & 0xFFF


def build(hdr: Header, payload: bytes = b"") -> bytes:
    """Header + payload -> bytes after sync (whitened)."""
    if hdr.length != len(payload):
        raise ValueError("header length does not match payload")
    hb = hdr.pack()
    out = interleave([golay.encode(w) for w in bytes_to_words(hdr.info())])
    if payload:
        info = payload + crc16(hb + payload).to_bytes(2, "big")
        info += bytes((-len(info)) % 3)
        out += interleave([golay.encode(w) for w in bytes_to_words(info)])
    return whiten(out)


def parse_header(data: bytes):
    """First HEADER_CODED bytes after sync -> (Header, header_bytes, corrected_bits) or None."""
    raw = whiten(data[:HEADER_CODED])
    words = []
    fixed = 0
    for cw in deinterleave(raw, HEADER_WORDS):
        r = golay.decode(cw)
        if r is None:
            return None
        words.append(r[0])
        fixed += r[1]
    info = words_to_bytes(words)
    if header_check(info[:19] + bytes((info[19] & 0xF0,))) != words[HEADER_WORDS - 1]:
        return None
    synced = info[1] >> 7
    t = (info[17] & 0xF) << 12 | info[18] << 4 | info[19] >> 4
    if not synced and t:
        return None
    hb = bytes((info[0], info[1] & 0x7F)) + info[2:17] + bytes((info[17] & 0xF0,))
    hdr = Header.unpack(hb)
    if hdr is None:
        return None
    hdr.time = t if synced else None
    return hdr, hb, fixed


def payload_words(data: bytes, length: int):
    """Coded payload block (whitened, at frame offset HEADER_SPAN) -> list of (word or None)."""
    n = payload_block_len(length)
    raw = whiten(data[HEADER_SPAN:HEADER_SPAN + n], HEADER_SPAN)
    out = []
    for cw in deinterleave(raw, n // 3):
        r = golay.decode(cw)
        out.append(None if r is None else r[0])
    return out


def check_payload(hb: bytes, length: int, words):
    """Decoded payload words -> payload bytes, or None if any word failed or the CRC is wrong."""
    if any(w is None for w in words):
        return None
    info = words_to_bytes(words)
    payload = info[:length]
    crc = int.from_bytes(info[length:length + 2], "big")
    if crc16(hb + payload) != crc:
        return None
    return payload


def parse(data: bytes):
    """Full frame -> (Header, payload) or None."""
    h = parse_header(data)
    if h is None:
        return None
    hdr, hb, _ = h
    if hdr.length == 0:
        return hdr, b""
    if len(data) < frame_len(hdr.length):
        return None
    payload = check_payload(hb, hdr.length, payload_words(data, hdr.length))
    if payload is None:
        return None
    return hdr, payload


def make_time(src, src_ssid, msg_id, t, synced=True):
    """TIME frame header and payload (spec 4.1): to CQ, shared time t at the end of sync; the
    header carries t's low 16 bits when the sender is synchronized."""
    return (Header(T_TIME, 0, False, 4, msg_id, src, src_ssid, "CQ", 0, t & 0xFFFF if synced else None),
            time_payload(t))


def make_text(src, src_ssid, dst, dst_ssid, msg_id, text, allowed=(0, 1, 2)):
    enc, payload = huff.encode(text, allowed)
    hdr = Header(T_TEXT, enc, call_encode(dst) != CQ, len(payload), msg_id, src, src_ssid, dst, dst_ssid)
    return hdr, payload
