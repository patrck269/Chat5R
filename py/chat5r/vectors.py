"""Generate spec/vectors.json (complete frames), vectors-longrange.json (section 8) and
vectors-strd.json (section 9) for
cross-implementation tests.

Run: python -m chat5r.vectors ../spec/vectors.json ../spec/vectors-longrange.json ../spec/vectors-strd.json
"""
import json
import sys

import numpy as np

from . import frame as f
from . import huff
from . import longrange, strd

_CASES = [
    # (type, src, src_ssid, dst, dst_ssid, id, text, forced encoding or None)
    (f.T_TEXT, "N0CALL", 0, "N0CALL", 5, 1, "hello", None),
    (f.T_TEXT, "N0CALL", 1, "CQ", 0, 2, "CQ CQ de N0CALL", None),
    (f.T_TEXT, "N0CALL", 5, "N0CALL", 1, 3, "Running late, be there in 10 min. 73", None),
    (f.T_TEXT, "N0CALL", 0, "N0CALL", 1, 4, "The quick brown fox jumps over the lazy dog.", None),
    (f.T_TEXT, "N0CALL", 3, "N0CALL", 15, 5, "x", None),
    (f.T_TEXT, "N0CALL", 0, "N0CALL", 0, 6, "~{|}^", None),
    (f.T_TEXT, "N0CALL", 1, "N0CALL", 5, 7, "ABCDEFGH", 0),
    (f.T_TEXT, "N0CALL", 1, "N0CALL", 5, 8, "ABCDEFGH", 1),
    (f.T_TEXT, "N0CALL", 1, "N0CALL", 5, 9, "ABCDEFGH", 2),
    (f.T_TEXT, "W1AW", 0, "N0CALL", 0, 10, "!@#$%^&*()_+-=[]{};':\",./<>?`~\\|", None),
    (f.T_TEXT, "N0CALL", 0, "N0CALL", 5, 11, "Z" * 100, None),
    (f.T_TEXT, "N0CALL", 0, "CQ", 0, 12, "0123456789" * 10, None),
    (f.T_TEXT, "VE3/K1", 2, "N0CALL", 1, 13, "73 es gl", None),
    (f.T_TEXT, "N0CALL", 14, "N0CALL", 0, 255, "Meet at the north gate at 14:30, bring the spare battery.", None),
    (f.T_TEXT, "N0CALL", 5, "N0CALL", 1, 0, " ", None),
    (f.T_ACK, "N0CALL", 5, "N0CALL", 0, 1, None, None),
    (f.T_ACK, "N0CALL", 1, "N0CALL", 5, 3, None, None),
    (f.T_PING, "N0CALL", 0, "N0CALL", 1, 40, None, None),
    (f.T_PONG, "N0CALL", 1, "N0CALL", 0, 40, None, None),
    (f.T_PING, "N0CALL", 3, "N0CALL", 15, 41, None, None),
    (f.T_TEXT, "N0CALL-PC", 0, "ABCDEFGHIJ", 3, 42, "usernames up to 10", None),
    (f.T_PONG, "ABCDEFGHIJ", 3, "N0CALL-PC", 0, 42, None, None),
    # TIME (spec 4.1): text = None, the payload is the shared time in the last field
    (f.T_TIME, "N0CALL", 1, "CQ", 0, 43, None, 0x0123ABCD),
]


def _hdr_time(mid):
    """Header time of a case (spec 2.1): none (sender not synchronized) for ids 5 and 40,
    0 for id 0, otherwise spread over all 16 bits."""
    if mid in (5, 40):
        return None
    return (mid * 0x9E37) & 0xFFFF


def make():
    out = []
    for typ, src, ss, dst, ds, mid, text, forced in _CASES:
        if typ == f.T_TIME:
            hdr, payload = f.make_time(src, ss, mid, forced)
        elif text is None:
            hdr, payload = f.Header(typ, 0, False, 0, mid, src, ss, dst, ds), b""
        else:
            allowed = (forced,) if forced is not None else (0, 1, 2)
            hdr, payload = f.make_text(src, ss, dst, ds, mid, text, allowed)
        if typ != f.T_TIME:
            hdr.time = _hdr_time(mid)
        data = f.build(hdr, payload)
        out.append({
            "type": f.TYPE_NAMES[typ],
            "enc": hdr.enc,
            "ack_req": hdr.ack_req,
            "id": mid,
            "src": src, "src_ssid": ss,
            "dst": dst, "dst_ssid": ds,
            "text": text,
            "time": hdr.time,
            "header": hdr.pack().hex().upper(),
            "info": hdr.info().hex().upper(),
            "payload": payload.hex().upper(),
            "frame": data.hex().upper(),
            "tx": f.pad_tx(data).hex().upper(),
        })
    return out


_LR_CASES = [
    # (type, src, src_ssid, dst, dst_ssid, id, text)
    (f.T_TEXT, "N0CALL", 6, "CQ", 0, 1, "CQ CQ de N0CALL"),
    (f.T_TEXT, "N0CALL", 6, "N0CALL", 0, 2, "The quick brown fox jumps over lazy dogs"),
    (f.T_TEXT, "N0CALL-PC", 14, "W1AW", 15, 255, "~{|}^"),
    (f.T_TEXT, "VE3/K1", 2, "N0CALL", 5, 77, "x"),
    (f.T_TEXT, "N0CALL", 1, "N0CALL", 2, 0, "Zq9@" * 25),
    (f.T_ACK, "N0CALL", 0, "N0CALL", 6, 2, None),
    (f.T_PING, "N0CALL", 6, "CQ", 0, 9, None),
    (f.T_PONG, "W1AW", 3, "N0CALL", 6, 9, None),
]


def make_longrange():
    """message: the bytes before the CRC; tones: every symbol on air, sync included"""
    out = []
    for typ, src, ss, dst, ds, mid, text in _LR_CASES:
        if text is None:
            hdr, payload = f.Header(typ, 0, False, 0, mid, src, ss, dst, ds), b""
        else:
            hdr, payload = f.make_text(src, ss, dst, ds, mid, text)
        m = longrange.pack(hdr, payload)
        out.append({"type": f.TYPE_NAMES[typ], "src": src, "src_ssid": ss, "dst": dst, "dst_ssid": ds, "id": mid,
                    "text": text, "message": m.hex().upper(), "tones": "".join(map(str, longrange.tones(m)))})
    return out


def make_strd():
    """message: the bytes before the CRC, with the header time in every second one that may have it;
    bits: everything the modem sends, the first bit on top, filled up with zeros"""
    out = []
    for i, (typ, src, ss, dst, ds, mid, text) in enumerate(_LR_CASES):
        if text is None:
            hdr, payload = f.Header(typ, 0, False, 0, mid, src, ss, dst, ds), b""
        else:
            hdr, payload = f.make_text(src, ss, dst, ds, mid, text)
        hdr.time = 0xA5F0 + i if i % 2 and typ in (f.T_TEXT, f.T_PING) else None
        m = strd.pack(hdr, payload)
        b = strd.bits(m)
        out.append({"type": f.TYPE_NAMES[typ], "src": src, "src_ssid": ss, "dst": dst, "dst_ssid": ds, "id": mid,
                    "time": hdr.time, "text": text, "message": m.hex().upper(), "nbits": len(b),
                    "bits": np.packbits(b).tobytes().hex().upper()})
    for t, tod, src, age, hops in ((0x12345678, 45296789, 0, 7, 0), (70000, None, 0, 7, 0), (3600000, 86399999, 12, 3, 2)):      # short TIME
        m = strd.pack_time(t, tod, 6, src, age, hops)
        b = strd.bits(m)
        out.append({"type": "TIME", "src": None, "src_ssid": 6, "dst": "CQ", "dst_ssid": 0, "id": 0, "time": t, "tod": tod, "source": src, "age": age, "hops": hops,
                    "text": None, "message": m.hex().upper(), "nbits": len(b), "bits": np.packbits(b).tobytes().hex().upper()})
    return out


def main():
    paths = sys.argv[1:] or ["spec/vectors.json", "spec/vectors-longrange.json", "spec/vectors-strd.json"]
    for path, data in zip(paths, (make(), make_longrange(), make_strd())):
        with open(path, "w", newline="\n") as fh:
            json.dump(data, fh, indent=1)
            fh.write("\n")
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
