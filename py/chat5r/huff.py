"""Chat5R text encodings: 0 raw 8-bit, 1 packed 7-bit, 2 canonical Huffman v1."""

ENC_RAW, ENC_PACK7, ENC_HUFF = 0, 1, 2
MAX_TEXT = 100
MAX_PAYLOAD = 100

LENGTHS = (
    3, 8, 9, 11, 13, 13, 11, 8, 10, 9, 11, 10, 7, 8, 6, 8, 8, 8, 8, 7, 8, 8, 8, 7, 8, 8, 8, 11, 12, 11, 12, 7,
    10, 8, 9, 8, 8, 7, 9, 9, 8, 8, 9, 9, 8, 8, 8, 8, 9, 9, 8, 8, 7, 8, 9, 9, 9, 9, 9, 12, 12, 12, 12, 11,
    12, 4, 7, 6, 5, 4, 6, 6, 5, 4, 10, 8, 5, 6, 5, 4, 6, 11, 5, 5, 4, 6, 7, 6, 10, 6, 11, 12, 12, 12, 12, 5,
)
END = 95
assert len(LENGTHS) == 96


def _canonical(lengths):
    codes = [0] * len(lengths)
    code = 0
    prev = 0
    for idx in sorted(range(len(lengths)), key=lambda i: (lengths[i], i)):
        code <<= lengths[idx] - prev
        prev = lengths[idx]
        codes[idx] = code
        code += 1
    return codes


CODES = _canonical(LENGTHS)
_DECODE = {(LENGTHS[i], CODES[i]): i for i in range(96)}


class _BitWriter:
    def __init__(self):
        self.acc = 0
        self.n = 0

    def put(self, value, nbits):
        self.acc = (self.acc << nbits) | value
        self.n += nbits

    def bytes(self):
        pad = (-self.n) % 8
        return (self.acc << pad).to_bytes((self.n + pad) // 8, "big") if self.n else b""


def _check_text(text: str):
    if not 1 <= len(text) <= MAX_TEXT:
        raise ValueError("text must be 1-100 characters")
    for ch in text:
        if not 0x20 <= ord(ch) <= 0x7E:
            raise ValueError("text must be printable ASCII")


def encode_raw(text: str) -> bytes:
    return text.encode("ascii")


def encode_pack7(text: str) -> bytes:
    w = _BitWriter()
    for ch in text:
        w.put(ord(ch), 7)
    return w.bytes()


def encode_huff(text: str) -> bytes:
    w = _BitWriter()
    for ch in text:
        i = ord(ch) - 0x20
        w.put(CODES[i], LENGTHS[i])
    w.put(CODES[END], LENGTHS[END])
    return w.bytes()


_ENCODERS = (encode_raw, encode_pack7, encode_huff)


def encode(text: str, allowed=(ENC_RAW, ENC_PACK7, ENC_HUFF)):
    """Return (encoding, payload): shortest of the allowed encodings, ties to the lower number."""
    _check_text(text)
    best = None
    for enc in sorted(allowed):
        p = _ENCODERS[enc](text)
        if best is None or len(p) < len(best[1]):
            best = (enc, p)
    if len(best[1]) > MAX_PAYLOAD:
        raise ValueError("encoded text exceeds 100 bytes")
    return best


def decode(enc: int, payload: bytes) -> str:
    if enc == ENC_RAW:
        return payload.decode("latin-1")
    if enc == ENC_PACK7:
        n = len(payload) * 8 // 7
        v = int.from_bytes(payload, "big") >> (len(payload) * 8 - n * 7)
        chars = [(v >> (7 * (n - 1 - i))) & 0x7F for i in range(n)]
        if chars and chars[-1] == 0:
            chars.pop()
        return "".join(map(chr, chars))
    if enc == ENC_HUFF:
        out = []
        code = 0
        length = 0
        for byte in payload:
            for b in range(7, -1, -1):
                code = (code << 1) | ((byte >> b) & 1)
                length += 1
                sym = _DECODE.get((length, code))
                if sym is not None:
                    if sym == END:
                        return "".join(out)
                    out.append(chr(sym + 0x20))
                    code = length = 0
                elif length > 13:
                    raise ValueError("invalid Huffman code")
        raise ValueError("missing Huffman END")
    raise ValueError("unknown text encoding")
