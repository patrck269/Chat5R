"""Chat5R frame layer: base-40 callsigns, CRC, Golay blocks, interleaving, PN9 whitening."""
from dataclasses import dataclass

from . import golay, huff

SYNC = bytes((0x1A, 0xCF, 0xFC, 0x1D))
HEADER_CODED = 27
HEADER_SPAN = HEADER_CODED + 1  # coded header + filler
MAX_FRAME = HEADER_SPAN + 204

T_TEXT, T_ACK, T_PING, T_PONG = 0, 1, 2, 3
TYPE_NAMES = ("TEXT", "ACK", "PING", "PONG")
SSID_ANY = 15

ALPHABET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/."


def call_encode(call: str) -> int:
    call = call.upper()
    if not 1 <= len(call) <= 6:
        raise ValueError("callsign must be 1-6 characters")
    v = 0
    for ch in call.ljust(6):
        i = ALPHABET.find(ch)
        if i < 0:
            raise ValueError(f"invalid callsign character {ch!r}")
        v = v * 40 + i
    return v


def call_decode(v: int) -> str:
    chars = []
    for _ in range(6):
        v, r = divmod(v, 40)
        chars.append(ALPHABET[r])
    return "".join(reversed(chars)).rstrip()


CQ = call_encode("CQ")


def parse_addr(text: str):
    """'N0CALL-5' -> ('N0CALL', 5); 'N0CALL' -> ssid 0; 'CQ' -> ('CQ', 0)."""
    call, _, ssid = text.upper().partition("-")
    call_encode(call)
    s = int(ssid) if ssid else 0
    if not 0 <= s <= 15:
        raise ValueError("SSID must be 0-15")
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

    def pack(self) -> bytes:
        if not 0 <= self.length <= 100:
            raise ValueError("payload length out of range")
        b0 = (self.type << 3) | (self.enc << 1) | int(self.ack_req)
        return (
            bytes((b0, self.length, self.msg_id & 0xFF))
            + call_encode(self.src).to_bytes(4, "big")
            + bytes(((self.src_ssid << 4) | self.dst_ssid,))
            + call_encode(self.dst).to_bytes(4, "big")
        )

    @classmethod
    def unpack(cls, b: bytes):
        if b[0] >> 6 != 0 or b[1] & 0x80 or (b[1] & 0x7F) > 100:
            return None
        return cls(
            type=(b[0] >> 3) & 7,
            enc=(b[0] >> 1) & 3,
            ack_req=bool(b[0] & 1),
            length=b[1] & 0x7F,
            msg_id=b[2],
            src=call_decode(int.from_bytes(b[3:7], "big")),
            src_ssid=b[7] >> 4,
            dst=call_decode(int.from_bytes(b[8:12], "big")),
            dst_ssid=b[7] & 0xF,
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
    hwords = bytes_to_words(hb) + [header_check(hb)]
    out = interleave([golay.encode(w) for w in hwords]) + b"\x00"
    if payload:
        info = payload + crc16(hb + payload).to_bytes(2, "big")
        info += bytes((-len(info)) % 3)
        out += interleave([golay.encode(w) for w in bytes_to_words(info)])
    return whiten(out)


def parse_header(data: bytes):
    """First 27 bytes after sync -> (Header, header_bytes, corrected_bits) or None."""
    raw = whiten(data[:HEADER_CODED])
    words = []
    fixed = 0
    for cw in deinterleave(raw, 9):
        r = golay.decode(cw)
        if r is None:
            return None
        words.append(r[0])
        fixed += r[1]
    hb = words_to_bytes(words[:8])
    if header_check(hb) != words[8]:
        return None
    hdr = Header.unpack(hb)
    if hdr is None:
        return None
    return hdr, hb, fixed


def payload_words(data: bytes, length: int):
    """Coded payload block (whitened, at frame offset 28) -> list of (word or None)."""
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


def make_text(src, src_ssid, dst, dst_ssid, msg_id, text, allowed=(0, 1, 2)):
    enc, payload = huff.encode(text, allowed)
    hdr = Header(T_TEXT, enc, call_encode(dst) != CQ, len(payload), msg_id, src, src_ssid, dst, dst_ssid)
    return hdr, payload
