"""Extended Golay(24,12) code, generator 0xC75 (Chat5R spec)."""

GEN = 0xC75


def _rem(v: int) -> int:
    """Remainder of a 23-bit value modulo the generator polynomial."""
    for i in range(22, 10, -1):
        if v & (1 << i):
            v ^= GEN << (i - 11)
    return v


def _parity(v: int) -> int:
    return bin(v).count("1") & 1


def encode(d: int) -> int:
    """12-bit data word -> 24-bit codeword."""
    if not 0 <= d < 4096:
        raise ValueError("data word out of range")
    cw23 = (d << 11) | _rem(d << 11)
    return (cw23 << 1) | _parity(cw23)


def _syndrome(cw: int) -> int:
    """12-bit syndrome: 11-bit cyclic syndrome of the 23-bit part, plus overall parity."""
    return (_rem(cw >> 1) << 1) | _parity(cw)


def _build_table():
    table = {}
    bits = range(24)
    pats = [0]
    pats += [1 << a for a in bits]
    pats += [(1 << a) | (1 << b) for a in bits for b in bits if a < b]
    pats += [(1 << a) | (1 << b) | (1 << c) for a in bits for b in bits for c in bits if a < b < c]
    for e in pats:
        table.setdefault(_syndrome(e), e)
    return table


_TABLE = _build_table()


def decode(cw: int):
    """24-bit word -> (data, corrected_bits) or None when more than 3 bits are in error."""
    e = _TABLE.get(_syndrome(cw & 0xFFFFFF))
    if e is None:
        return None
    return ((cw ^ e) >> 12) & 0xFFF, bin(e).count("1")
