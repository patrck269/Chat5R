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
    assert f.call_encode("N0CALL") == 0x5994A62C
    assert f.call_encode("CQ") == 0x14E79000
    for c in ("N0CALL", "CQ", "VE3/K1", "A", "9Z9-./"):
        assert f.call_decode(f.call_encode(c)) == c


def test_header_check():
    assert f.header_check(bytes.fromhex("05052A5994A62C155994A62C")) == 0x276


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
    assert len(data) == f.MAX_FRAME == 232
    assert f.parse(data) == (hdr, payload)


def test_frame_survives_burst():
    hdr, payload = f.make_text("N0CALL", 1, "N0CALL", 5, 7, "The quick brown fox jumps over the lazy dog.")
    data = bytearray(f.build(hdr, payload))
    # A 3-byte burst inside the payload block spreads to <= 1 bit per codeword.
    for i in range(30, 33):
        data[i] ^= 0xFF
    # A 2-byte burst in the header block (16 bits over 9 words -> <= 2 per word).
    data[5] ^= 0xFF
    data[6] ^= 0xFF
    assert f.parse(bytes(data)) == (hdr, payload)


def test_vectors_file():
    vectors = json.loads((SPEC / "vectors.json").read_text())
    assert len(vectors) == 20
    types = {v["type"] for v in vectors}
    encs = {v["enc"] for v in vectors if v["type"] == "TEXT"}
    assert types == {"TEXT", "ACK", "PING", "PONG"} and encs == {0, 1, 2}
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
