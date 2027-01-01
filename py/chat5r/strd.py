"""STRD (spec 9), sending side: 2400 baud FSK of the carrier with a quarter turn per bit. The message bytes and
the code are those of long range (longrange.py). The receiver exists in C only (core/c5r_strd.c)."""
import numpy as np

from . import frame as F
from . import golay
from . import longrange as LR

BAUD = 2400
CENTER_HZ = 3200        # above the channel's centre
SPACING_HZ = 1200
SYNC = bytes.fromhex("F60CD24E8F8AD670")
MAX_BYTES = LR.MAX_BYTES
TIME_BYTES = 9


def pack(hdr, payload=b""):
    """Header and payload -> bytes before the CRC. A TEXT or PING with a header time carries it at the end
    where it fits."""
    m = LR.pack(hdr, payload)
    if hdr.time is not None and hdr.type in (F.T_TEXT, F.T_PING) and len(m) + 2 <= MAX_BYTES:
        m = bytes((m[0] | 1,)) + m[1:] + hdr.time.to_bytes(2, "big")
    return m


def pack_time(t, tod, ssid, src=0, age=7, hops=0):
    """Payload of a TIME, alone a short TIME: shared time, time of day in ms or None, SSID; SSID of the station whose
    computer set it, 90 s steps since then (7: nobody's), stations between"""
    return (t.to_bytes(4, "big") + ((0x7FFFFFF if tod is None else tod) << 5 | hops << 3 | age).to_bytes(4, "big") +
            bytes((src << 4 | ssid,)))


def bits(data):
    """All bits for the modem, sync included; 1 = the higher tone"""
    n = len(data)
    if n != TIME_BYTES and not LR.MIN_BYTES <= n <= MAX_BYTES:
        raise ValueError("message length")
    b = np.unpackbits(np.frombuffer(data + F.crc16(data).to_bytes(2, "big") + b"\0", np.uint8))[:(n + 2) * 8 + 6]
    c = LR.convolve(b)
    cw = golay.encode(n * 29 & 0xFFF)
    code = np.concatenate([[1], [cw >> i & 1 for i in range(23, -1, -1)], c[LR.interleaver(len(c))]])
    return np.concatenate([np.unpackbits(np.frombuffer(SYNC, np.uint8)), code[1:] == code[:-1]]).astype(np.uint8)


def airtime_s(n):
    """Seconds from the sync to the end of a message of n bytes before the CRC"""
    return (64 + 24 + ((n + 2) * 8 + 6) * 2) / BAUD
