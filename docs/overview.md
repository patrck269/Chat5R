# Chat5R on one page

Chat5R sends short text messages (up to 100 characters) directly from one FM handheld to another. There is no network, no
repeater and no internet in between, unless you choose a repeater channel. It runs on the Quansheng UV-K1 with the firmware of
this project. You type on the radio's keypad, on an Android phone plugged into the radio, or on a PC.

You can write to one station or to everyone on the channel (`CQ`). A message to one station is confirmed by that station, so
you see whether it arrived. A ping asks a station, or everyone, to answer. Every message carries the sender's callsign, and
nothing is encrypted: anyone can build a receiver from the [published protocol](../spec/PROTOCOL.md).

How to install and use it: [README](../README.md).

## Four modes

Slower sending puts more energy into each bit, so a weaker signal is enough. That is why there is more than one mode.

| Mode | Use it for | 40 characters appear after | Signal needed (C/N0) |
|---|---|---|---|
| `STRD` | everyday chat | about 0.5 s | about 35 dB-Hz |
| `FAST` | strong signals, close by | about 0.35 s | about 46 dB-Hz, but see below |
| `LR` | long range | about 8 s | about 24 to 25 dB-Hz |
| `LEGACY` | repeaters and satellites | about 1.5 s | about 47 to 50 dB-Hz |

**C/N0** is the strength of the carrier compared with the noise in 1 Hz. It does not depend on the width of a filter, so it
allows a fair comparison of modes. Smaller is better: 10 dB less means that a tenth of the power is enough. The numbers are for
about 9 of 10 messages arriving at the first try, with a steady signal. A moving station fades in and out and needs more.

So `STRD` gets by with 13 to 15 dB less signal than `LEGACY` and about 11 dB less than `FAST`, and `LR` with about 10 dB less
than `STRD`. How many miles that is depends on the terrain. `FAST` also lost about 1 message in 7 at signals well above its
limit, and the reason is not known yet; a message to one station is then repeated.

The radio listens for all four modes at the same time, so two stations need not agree on one beforehand. It answers in the mode
of the message it received. `LEGACY` uses audio tones and therefore passes through repeaters and satellites. The other three
shift the carrier itself, which a repeater does not pass on.

## How errors are repaired

Noise turns some bits of a message around. Chat5R deals with that in three steps.

1. **Extra bits.** Each message is sent with about as many check bits as message bits. They let the receiver work out which
   bits were wrong and put them right. `LEGACY` and `FAST` use a Golay code, which repairs up to 3 wrong bits in every 24.
   `STRD` and `LR` use a convolutional code, and their receiver also takes into account how certain each bit is: a clear bit counts
   more than a doubtful one. That alone is a good part of their lead.
2. **Mixing.** Neighbouring bits of the message are sent far apart. A short click then damages a few bits in many places, which
   can be repaired, and not many bits in one place.
3. **Checking and repeating.** A checksum shows whether the repaired message is right. If it is, the receiver confirms a
   message that was sent to it alone. Without a confirmation the sender repeats: twice in `STRD` and `FAST`, once in `LR`, three
   times in `LEGACY`. Messages to `CQ` are sent once, because nobody confirms them.

## Compared with APRS and FX.25

APRS at 1200 baud sends AX.25 packets as audio tones. AX.25 finds errors but cannot repair them: one wrong bit, and the
packet is thrown away. FX.25 is an addition to AX.25 that does repair. It sends the normal AX.25 packet and puts Reed-Solomon
check bytes behind it. Old stations still read the packet and take the rest for noise.

| | AX.25 (APRS) | FX.25 | Chat5R `LEGACY` | Chat5R `STRD` | Chat5R `LR` |
|---|---|---|---|---|---|
| Signal on the air | audio tones, 1200 baud | the same | audio tones, 1200 baud | carrier shift, 2400 baud | carrier shift, 8 tones |
| Repairs | nothing | 8, 16 or 32 bytes per block | 3 bits in every 24 | convolutional code, soft decisions | the same |
| Signal needed (C/N0), dB-Hz | about 51 | about 48 to 49 | about 47 to 50 | about 35 | about 24 to 25 |
| Where the number comes from | simulated | calculated | measured | measured | measured |
| Works with packet radio stations | yes | yes | no | no | no |
| Passes an FM repeater | yes | yes | yes | no | no |

What FX.25 does better:

- **Compatibility.** It works beside existing stations, and software such as Dire Wolf already has it. Chat5R is not compatible
  with packet radio at all: an APRS station cannot read it, and Chat5R does not read APRS.
- **Long blocks and bursts.** An FX.25 block holds 32 to 239 bytes of packet, and it does not matter how the errors lie within a
  damaged byte. With the largest block, 255 bytes, 16 check bytes are only 6 percent extra. Chat5R always sends about twice the message.
- **Any radio.** AX.25 and FX.25 need only a radio's audio input and output. `STRD`, `FAST` and `LR` need firmware inside the radio.

What Chat5R does better:

- **Weak signals**, in `STRD` and `LR`. Most of that comes from shifting the carrier itself and from a receiver made for it, not
  only from the code. At the same 1200 baud with audio tones, `LEGACY` and FX.25 need about the same signal, within the accuracy of
  this comparison.
- **Short chat.** `STRD` shows a line in about half a second, and the sender sees that it arrived less than a second after sending.

They are for different jobs. APRS distributes positions and short news over digipeaters to everyone. Chat5R is a conversation
between stations that hear each other directly.

## What is measured and what is calculated

- All four modes: measured on the air between two UV-K1s in different rooms of a house, with the sender's power reduced step by
  step. 90 percent of the messages arrived at 35.3 dB-Hz in `STRD`, 24.1 in `LR` and 50.1 in `LEGACY`. `FAST` got half through at
  about 45 and stayed at 119 of 138 between 48 and 56. The numbers of `LEGACY` and `FAST` are uncertain by another 1 to 2 dB against the
  other two, because their level was measured in a different way.
- `LEGACY`: the project's receiver on the PC decoded 19 of 20 recorded messages at 47 dB-Hz with noise added. That is the lower end in
  the table.
- `STRD` and `LR`: simulations with the radio's own decoder agree with the measurement within about 1 dB.
- Not measured: range in the field, fading and moving stations.
- AX.25: simulated, a packet with 40 characters, tones of 1200 and 2200 Hz at 3 kHz deviation, the same filter width as for
  `LEGACY`, and a receiver that knows where each bit begins. A real one needs a little more. The script is not part of this
  repository.
- FX.25: calculated from the bit errors of that simulation, with 16 check bytes: 2 to 3 dB better than AX.25.
- Times: medians between two UV-K1s, from sending to the text at the other station. `LR` takes 6.4 to 8 s on the air for 40
  characters, depending on how well the text can be compressed.

Details and tables: [measurements](../spec/phy-measurements.md#summary).

Sources for FX.25: the [specification](http://www.stensat.org/docs/FX-25_01_06.pdf) (Stensat Group, document version 0.01.06) and
[AX.25 + FEC = FX.25](https://github.com/wb2osz/direwolf/blob/dev/doc/AX25_plus_FEC_equals_FX25.pdf) from the Dire Wolf project,
which also shows how many packets each of them gets through at a given bit error rate.
