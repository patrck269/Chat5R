# Chat5R

Text chat over FM handheld radios: 1200-baud FFSK (1200/1800 Hz), Golay(24,12) error
correction with interleaving, optional Huffman compression. A 44-character message takes
0.76 s of airtime after the lead-in.

The protocol is published in [`spec/PROTOCOL.md`](spec/PROTOCOL.md) with reference frames in
[`spec/vectors.json`](spec/vectors.json). Nothing is encrypted; every frame carries the
sender's callsign in the clear.

| Directory | Contents |
|---|---|
| `spec/` | protocol specification, test vectors, on-air measurements |
| `core/` | shared C99 core (frame, Golay, text, link layer, host line protocol) used by all firmware |
| `py/` | Python reference + Windows program: soundcard modem (Digirig), serial link to radios, CLI, web chat |
| `fw-k5/` | Quansheng UV-K5 V1 firmware (fork of F4HWN v4.3) |
| `fw-k1/` | Quansheng UV-K1 firmware (fork of F4HWN Fusion v7.0.0) |
| `esp32/` | ESP32-C3 audio modem with USB and Bluetooth LE serial |

## Windows program

```
cd py
pip install -e .
python -m pytest
python -m chat5r chat --link serial:COM7 --call N0CALL-1
python -m chat5r web --link soundcard --audio "USB Audio Device" --ptt COM9 --call N0CALL-0
```

Then open http://127.0.0.1:7388.

## Licence

Apache-2.0. The firmware forks keep their upstream Apache-2.0 licences.
