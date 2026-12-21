import json
import pathlib
import random

import pytest

from chat5r import frame as f
from chat5r import golay, huff

SPEC = pathlib.Path(__file__).resolve().parents[2] / "spec"


def test_pn9():
    assert f.pn9(16).hex(" ").upper() == "FF E1 1D 9A ED 85 33 24 EA 7A D2 39 70 97 57 0A"


def test_crc():
    assert f.crc16(b"123456789") == 0x29B1


def test_base40():
    assert f.call_encode("N0CALL") == 0x11EA87A1D4C000
    assert f.call_encode("CQ") == 0x42E5000000000
    assert f.call_encode("n0call") == f.call_encode("N0CALL")
    for c in ("N0CALL", "CQ", "VE3/K1", "A", "9Z9-./", "N0CALL-PC", "ABCDEFGHIJ", "R2-D2"):
        assert f.call_decode(f.call_encode(c)) == c
    for bad in ("", "ABCDEFGHIJK", "A B", "BAD!", "BOB_1"):
        with pytest.raises(ValueError):
            f.call_encode(bad)


@pytest.mark.parametrize("text,addr", [
    ("N0CALL-5", ("N0CALL", 5)), ("N0CALL", ("N0CALL", 0)), ("n0call-pc", ("N0CALL-PC", 0)),
    ("N0CALL-PC-3", ("N0CALL-PC", 3)), ("R2-D2", ("R2-D2", 0)), ("BOB-12", ("BOB", 12)),
    ("BOB-12-0", ("BOB-12", 0)), ("BOB-016", ("BOB-016", 0)), ("ABCDEFGHIJ-15", ("ABCDEFGHIJ", 15)),
    ("CQ", ("CQ", 0))])
def test_parse_addr(text, addr):
    assert f.parse_addr(text) == addr
    assert f.parse_addr(f.fmt_addr(*addr)) == addr   # what devices display reads back the same


@pytest.mark.parametrize("bad", ["ABCDEFGHIJK", "ABCDEFGHIJK-1", "BOB-16", "BAD!-1", ""])
def test_parse_addr_rejects(bad):
    with pytest.raises(ValueError):
        f.parse_addr(bad)


def test_header_layout_and_check():
    h = f.Header(f.T_TEXT, 2, True, 5, 0x2A, "N0CALL", 1, "N0CALL", 5)
    hb = h.pack()
    assert hb.hex(" ").upper() == "45 05 2A 15 47 AA 1E 87 53 00 01 1E A8 7A 1D 4C 00 00"
    assert f.header_check(hb) == 0xC04
    assert f.Header.unpack(hb) == h
    long = f.Header(f.T_PING, 0, False, 0, 7, "ABCDEFGHIJ", 15, "N0CALL-PC", 3)
    assert f.Header.unpack(long.pack()) == long


@pytest.mark.parametrize("d,cw", [(0x001, 0x0018EB), (0x800, 0x800C75), (0xABC, 0xABC23C),
                                  (0x4B4, 0x4B4ADC), (0xFFF, 0xFFFFFF)])
def test_golay_vectors(d, cw):
    assert golay.encode(d) == cw


def test_golay_weights():
    weights = {bin(golay.encode(d)).count("1") for d in range(4096)}
    assert weights == {0, 8, 12, 16, 24}


def test_golay_corrects_three():
    rng = random.Random(1)
    for _ in range(64):
        d = rng.randrange(4096)
        cw = golay.encode(d)
        for a in range(24):
            assert golay.decode(cw ^ (1 << a))[0] == d
            for b in range(a + 1, 24):
                assert golay.decode(cw ^ (1 << a) ^ (1 << b))[0] == d
                for c in range(b + 1, 24):
                    assert golay.decode(cw ^ (1 << a) ^ (1 << b) ^ (1 << c))[0] == d


def test_golay_flags_four():
    cw = golay.encode(0x123)
    assert golay.decode(cw ^ 0xF) is None


@pytest.mark.parametrize("text,hexs", [
    ("hello", "79 C2 0B 40"),
    ("CQ CQ de N0CALL", "EA FA 0E AF A0 71 8F 0E 0E AE 9E EE EA 00"),
    ("Running late, be there in 10 min. 73",
     "F2 C2 31 48 DA 20 4C 79 86 C3 0C F3 91 84 88 E1 E0 17 24 6A 1A 33 D0"),
])
def test_huffman_vectors(text, hexs):
    assert huff.encode_huff(text).hex(" ").upper() == hexs


def test_huffman_kraft_complete():
    assert sum(2.0 ** -n for n in huff.LENGTHS) == 1.0


def test_choose_shortest_tie_low():
    assert huff.encode("CQ CQ de N0CALL")[0] == huff.ENC_PACK7  # 14 bytes either way
    assert huff.encode("hello")[0] == huff.ENC_HUFF


@pytest.mark.parametrize("enc", [0, 1, 2])
def test_text_round_trip(enc):
    rng = random.Random(enc)
    for _ in range(1000):
        n = rng.randint(1, 100)
        text = "".join(chr(rng.randint(0x20, 0x7E)) for _ in range(n))
        payload = huff._ENCODERS[enc](text)
        assert huff.decode(enc, payload) == text


def test_frame_round_trip_and_max():
    hdr, payload = f.make_text("N0CALL", 1, "N0CALL", 5, 7, "Z" * 100, (0,))
    data = f.build(hdr, payload)
    assert len(data) == f.MAX_FRAME == 244
    assert f.parse(data) == (hdr, payload)


def test_frame_survives_burst():
    hdr, payload = f.make_text("N0CALL", 1, "N0CALL", 5, 7, "The quick brown fox jumps over the lazy dog.")
    data = bytearray(f.build(hdr, payload))
    # A 3-byte burst inside the payload block spreads to <= 1 bit per codeword.
    for i in range(f.HEADER_SPAN + 2, f.HEADER_SPAN + 5):
        data[i] ^= 0xFF
    # A 2-byte burst in the header block (16 bits over 13 words -> <= 2 per word).
    data[5] ^= 0xFF
    data[6] ^= 0xFF
    assert f.parse(bytes(data)) == (hdr, payload)


def test_vectors_file():
    vectors = json.loads((SPEC / "vectors.json").read_text())
    assert len(vectors) == 23
    types = {v["type"] for v in vectors}
    encs = {v["enc"] for v in vectors if v["type"] == "TEXT"}
    assert types == {"TEXT", "ACK", "PING", "PONG", "TIME"} and encs == {0, 1, 2}
    for v in vectors:
        data = bytes.fromhex(v["frame"])
        hdr, payload = f.parse(data)
        assert hdr.pack().hex().upper() == v["header"]
        assert payload.hex().upper() == v["payload"]
        assert f.build(hdr, payload) == data
        tx = bytes.fromhex(v["tx"])
        assert (len(tx) + 2) % 8 == 0 and tx[:len(data)] == data and f.pad_tx(data) == tx
        if v["text"] is not None:
            assert huff.decode(hdr.enc, payload) == v["text"]
