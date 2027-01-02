# Chat5R protocol, version 2

Chat5R is a text-chat protocol for FM handheld radios. It is publicly documented so that any
station can decode it. It carries no encryption: every field below is sent in the clear and
the scrambling step (whitening) is a fixed, published sequence used only to keep the bit
stream balanced.

There are four modes, called speeds on the host line protocol. LEGACY passes through the audio path of any FM
radio. The other three shift the carrier itself and need firmware in the radio.

| Mode | Signal | Rate | Code | Lead-in | Repeats | Section | Test vectors |
|---|---|---|---|---|---|---|---|
| STRD | 2-tone FSK of the carrier, 1200 Hz apart, 3200 Hz above the channel's centre | 2400 baud | convolutional, K = 7, rate 1/2 | 15 ms | 2 | [9](#9-strd) | [`vectors-strd.json`](vectors-strd.json) |
| FAST | 2-tone FSK of the carrier, 4.7 kHz apart, centred | 4800 baud | Golay(24,12) | 40 ms | 2 | [7](#7-fast) | [`vectors.json`](vectors.json) |
| LR | 8-tone FSK of the carrier, 40 Hz apart, 1440 Hz above the channel's centre | 40 symbols/s, 3 bits each | as STRD | none | 1 | [8](#8-long-range) | [`vectors-longrange.json`](vectors-longrange.json) |
| LEGACY | FFSK, audio tones 1200 and 1800 Hz on an FM carrier | 1200 baud | Golay(24,12) | 300 ms, 700 ms on a repeater channel | 3 | [1](#1-physical-layer-legacy), [4](#4-link-layer) | [`vectors.json`](vectors.json) |

"Repeats" are for a TEXT to one station that is not acknowledged. The UV-K1 has all four modes and starts in STRD. The
UV-K5 V1, the PC with a sound card and the ESP32-C3 have LEGACY only. Sections 1 to 4 describe LEGACY; names (2.1), text
encodings (3), addresses, duplicates and the shared clock (4.1) hold for all modes. Frames of section 2 are also used by FAST.
Repeater mode (4.2) is LEGACY only.

Reference implementations: `core/` (C, all modes) and `py/chat5r` (Python: LEGACY both ways, reception of LR from an SDR,
and the STRD and LR signals for the test vectors).

Notation: byte values are hexadecimal; multi-byte integers are big-endian; bit 7 is the most
significant bit of a byte.

## 1. Physical layer (LEGACY)

LEGACY is deprecated on simplex channels, where sections 7 (FAST), 8 (long range) and 9 (STRD) replace it, and stays for
repeaters and satellites, which pass audio but not a shifted carrier.

- FM voice channel, wide (25 kHz) setting. FFSK, 1200 baud, tones 1200 Hz and 1800 Hz,
  continuous phase.
- A transmission is: lead-in, preamble, sync, coded bytes, fill.
  - Lead-in: `TXD` ms (default 300, 700 in repeater mode (section 4.2), range 100–1000) of
    unmodulated carrier (transmitter keyed, no audio). Alternating bits here make the
    BK4829 receiver miss about one frame in four (`spec/phy-measurements.md`).
  - Preamble: 16 bytes `55`.
  - Sync: 4 bytes `1A CF FC 1D`, always transmitted in full. Receivers should tolerate bit
    errors in it. The reference chip receivers synchronise on `1A CF` and accept `FC 1D`
    with at most 2 bit errors; the soundcard receiver accepts at most 4 of 32 bits wrong.
  - Fill: 0–7 bytes after the frame so that 2 + frame + fill is a multiple of 8. Fill
    bytes are `00` whitened with the PN9 sequence continued from the frame (section 2).
    Receivers ignore them. Reason: chip receivers read `FC 1D` and the frame from their
    receive FIFO in 4-word (8-byte) groups and would otherwise never see the last bytes.
- Deviation: 2.0 kHz peak (±0.3 kHz). The BK4829 FFSK receiver loses the sync at 2.8 kHz.
- Bit mapping (measured on air from a BK4819 and a BK4829 with `REG_58=0x3F03` and the
  `REG_59` inversion bits clear; `spec/phy-measurements.md`):
  - bit 1 = 1200 Hz, bit 0 = 1800 Hz;
  - bytes are sent most significant bit first, in order;
  - the preamble is `55` bytes (`01010101`), so the bit just before the sync is 1.

## 2. Frame (after sync)

```
[ header block: 42 coded bytes ][ payload block: 0 or 2*N3 coded bytes ]
```

All bytes after sync are XORed with the PN9 whitening sequence:
a 9-bit LFSR, initial value `1FF`; for each byte, output the low 8 bits of the register,
then shift 8 times, each time computing `new = bit0 XOR bit5`, shifting right by one and
inserting `new` at bit 8. The first 16 bytes are
`FF E1 1D 9A ED 85 33 24 EA 7A D2 39 70 97 57 0A`. The sequence restarts for every frame
(it starts at the first header byte).

### 2.1 Header (18 bytes and a time)

| Byte | Bits | Field |
|---|---|---|
| 0 | 7–6 | version = 2 |
| 0 | 5–3 | type: 0 TEXT, 1 ACK, 2 PING, 3 PONG, 4 TIME (section 4.1); 5–7 reserved |
| 0 | 2–1 | text encoding: 0 raw 8-bit, 1 packed 7-bit, 2 Huffman v1, 3 reserved |
| 0 | 0 | ack requested |
| 1 | 7 | S: the sender is synchronized (section 4.1) and the time field is valid |
| 1 | 6–0 | payload length in bytes, 0–100 (before CRC) |
| 2 | | message id (0–255, per-station counter) |
| 3 | 7–4 / 3–0 | source SSID / destination SSID (0–14; 15 as destination = any SSID) |
| 4–17 | | source name (54 bits), destination name (54 bits), time bits 15–12; MSB first |

- **Time**: 16 bits, the low 16 bits of the sender's shared time (section 4.1) at the
  reference instant of this transmission, computed as for a TIME frame's payload. Bits
  15–12 are the last 4 bits of byte 17; bits 11–0 are header word 12 (below). When S = 0
  the time is 0.

- A station name is a callsign or, on bands that need none, a username: 1–10 characters
  from the base-40 alphabet, index 0–39: space, `A`–`Z`, `0`–`9`, `-`, `/`, `.`. Names are
  not case-sensitive (lower case is sent as upper case) and contain no spaces. The name
  is right-padded with spaces to 10 characters and sent as two 27-bit halves, each
  Σ index(cᵢ)·40^(4−i) over 5 characters: characters 0–4 first, then characters 5–9
  (each half is below 40⁵ < 2²⁷).
  `N0CALL` = `11EA87A1D4C000` (halves `23D50F4`, `1D4C000`); `CQ` = `42E5000000000`
  (halves `85CA00`, `0`). Destination `CQ` = broadcast.
- Header information = 14 twelve-bit words (21 bytes by the byte-to-word rule of 2.2): the
  18 header bytes form words 0–11, time bits 11–0 are word 12, the check is word 13.
- Header check = low 12 bits of CRC-16/CCITT-FALSE (poly `1021`, init `FFFF`, no
  reflection, no final XOR; `"123456789"` → `29B1`) over the first 20 bytes of the header
  information with the check's place zero: the 18 header bytes, time bits 11–4, then time
  bits 3–0 followed by four zero bits.
  Example: TEXT, Huffman, ack requested, length 5, id `2A`, from `N0CALL-1` to `N0CALL-5`,
  synchronized, time `BEEF`: information
  `85 85 2A 15 47 AA 1E 87 53 00 01 1E A8 7A 1D 4C 00 0B EE F1 9B` (check `19B`).
- A receiver rejects a header whose check fails, whose version is not 2, whose length
  exceeds 100, whose S bit is 0 with a time that is not 0, or whose names are empty (first
  character a space) or have a half of 40⁵ or more.
- Versions 0 (6-character callsigns, 12-byte header) and 1 (13-word header without the
  time) are obsolete; version 2 stations do not decode them.

### 2.1.1 Text form of an address

`NAME-ssid`, as on the host line protocol and on screens. A trailing `-` followed by 1 or 2
digits is the SSID (0–15); without one the SSID is 0 and the whole text is the name, so
names may contain `-`: `N0CALL-5` is `N0CALL` SSID 5, `N0CALL-PC` and `R2-D2` are names
with SSID 0, `N0CALL-PC-3` is `N0CALL-PC` SSID 3. A name that itself ends in `-` and digits
needs an explicit SSID: `BOB-12-0` is the name `BOB-12`, while `BOB-12` is `BOB` SSID 12.
Devices always display the SSID, so displayed addresses read back unchanged.

### 2.2 Payload block

Absent when length = 0 (ACK, PING and PONG always have length 0).

information = payload ‖ CRC-16/CCITT-FALSE(header 18 bytes ‖ payload), big-endian ‖ zero
padding to a multiple of 3 bytes (call that size N3). The CRC covers the header bytes with
the time cleared (byte 1 bit 7 and the last 4 bits of byte 17 zero), so every transmission
of a frame carries the same payload block (retry combining, section 4).

Every 3 bytes `b0 b1 b2` form two 12-bit words: `w0 = b0<<4 | b1>>4`,
`w1 = (b1&0xF)<<8 | b2`.

### 2.3 Golay(24,12)

Generator polynomial `C75` (x¹¹+x¹⁰+x⁶+x⁵+x⁴+x²+1).
`cw23 = (d<<11) | (d<<11 mod C75)`; `cw24 = (cw23<<1) | parity(cw23)` (even overall parity).
Each codeword is sent as 3 bytes, most significant bit first (before interleaving).

| data | codeword |
|---|---|
| `001` | `0018EB` |
| `800` | `800C75` |
| `ABC` | `ABC23C` |
| `4B4` | `4B4ADC` |
| `FFF` | `FFFFFF` |

A decoder corrects up to 3 bit errors per codeword and reports the word as failed otherwise.

### 2.4 Interleaver

Per block of W codewords: coded bit `k = w*24 + b` (word w, bit b, b = 0 is the codeword's
most significant bit) is transmitted at position `p = b*W + w`; position p is bit
`7 − (p mod 8)` of byte `p div 8`. Header block W = 14 (42 bytes). Payload block
W = 2·N3/3 (2·N3 bytes).

Maximum frame after sync: 42 + 204 = 246 bytes. A 44-character message is 108 bytes
(0.85 s with preamble and sync, plus the lead-in); ACK, PING and PONG are 42 bytes. With
the fill of section 1 both take as long on air as in version 1 (110 and 46 bytes).

## 3. Text encodings

- 0: bytes as is.
- 1: 7-bit characters packed most significant bit first, zero padded to a byte; a trailing
  NUL character is dropped on decode.
- 2: canonical Huffman v1 over 96 symbols: index 0–94 = ASCII `20`–`7E`, index 95 = END.
  Codes are assigned in order of (length, index), counting up, most significant bit first
  (the first code is all zeros; each next code is previous + 1, shifted left when the
  length grows). The text is followed by END, then zero padding to a byte. Code lengths by
  index:

```
3,8,9,11,13,13,11,8,10,9,11,10,7,8,6,8,8,8,8,7,8,8,8,7,8,8,8,11,12,11,12,7,
10,8,9,8,8,7,9,9,8,8,9,9,8,8,8,8,9,9,8,8,7,8,9,9,9,9,9,12,12,12,12,11,
12,4,7,6,5,4,6,6,5,4,10,8,5,6,5,4,6,11,5,5,4,6,7,6,10,6,11,12,12,12,12,5
```

| text | Huffman v1 |
|---|---|
| `hello` | `79 C2 0B 40` |
| `CQ CQ de N0CALL` | `EA FA 0E AF A0 71 8F 0E 0E AE 9E EE EA 00` |
| `Running late, be there in 10 min. 73` | `F2 C2 31 48 DA 20 4C 79 86 C3 0C F3 91 84 88 E1 E0 17 24 6A 1A 33 D0` |

- A sender encodes with every encoding it supports and sends the shortest; ties go to the
  lower number. Text is printable ASCII (`20`–`7E`), 1–100 characters, and the encoded
  payload must be ≤ 100 bytes. Every device decodes all three encodings; a device may send
  only encoding 1.

## 4. Link layer

The delays and repeats here are those of LEGACY. Sections 7 to 9 give the ones of the other modes; the rest holds for all.

- Accept a frame if destination name+SSID equals the station's own, or destination SSID
  is 15 with the station's own name, or the destination name is `CQ`.
- TEXT to a station sets "ack requested". The receiver sends ACK (same id, source and
  destination swapped, length 0) 250 ms after the frame ends. The sender waits 2.5 s after
  its own transmission ends; with no ACK it retries after a random 0.5–1.5 s, up to 3
  retries, then reports failure. TEXT to `CQ` is sent once, without "ack requested", and is
  not acknowledged.
- PING is answered by PONG (same id) with the same timing; no retries.
- Broadcast PING (destination `CQ`, SSID 0): every station that hears it answers with a
  PONG addressed to the sender. Because all of them answer, each picks a random `k` in
  0–111 and starts at 250 ms + k × 50 ms after the PING ends, so starts are staggered and a
  later station hears the earlier one's carrier. Before transmitting it checks the channel;
  if busy, it waits 100 ms plus a random 0–7 × 50 ms and checks again. An answer that cannot
  start within 7 s of the PING is dropped. The sender listens for 8 s after its PING ends,
  reports every PONG with the PING's id, then reports the PING as sent. Stations answer at
  most once per PING (no retries).
- Duplicate filter: the last 8 (name, SSID, id) received, each kept 60 s. A duplicate
  TEXT is acknowledged again but not shown again.
- Channel access: wait until the channel has been clear for 100 ms, then a random 0–7 slots
  of 50 ms; if the channel is busy again, repeat. Give up after 10 s ("BUSY").
- Retry combining (optional for receivers, LEGACY and FAST only): when a TEXT arrives whose header matches a
  previously failed TEXT (same source, SSID, id, length), each payload Golay word that
  failed is replaced by the stored copy if that one decoded, before the CRC check. Retries
  carry a new header time but the same payload block (section 2.2).

### 4.1 Shared clock

Stations keep a shared millisecond clock in step with each other. It is not the time of
day and starts from no particular epoch; it gives every station the same time base.

- Every station has a free-running local clock in milliseconds, counted from power-on, an
  offset that starts at 0, and a rate correction that starts at 0.
  Shared time = local + offset + rate × (local − anchor), where anchor is the local time of
  the last time received (TIME frame or header time). Times are 32-bit values that wrap;
  two shared times are compared by their difference taken as a signed 32-bit number.
- **Reference instant** of a transmission: the end of the last bit of the sync word on air.
- **TIME frame**: type 4, destination `CQ` SSID 0, ack not requested, encoding 0, payload 4
  or 8 bytes: the sender's shared time at the reference instant of this transmission,
  big-endian, followed, if the sender knows the time of day, by the time of day at that
  instant in milliseconds since midnight (0–86,399,999), big-endian.
  The sender computes the shared time as its shared time when it starts the transmission,
  plus the lead-in, plus the preamble and sync (20 bytes, 133.3 ms), plus the delay its own
  hardware adds between starting and the signal leaving the antenna (a measured constant
  per device type).
- **Time of day**: the shared clock carries no date or time of day; stations that have a
  clock of their own (the PC program) put theirs, in their local time zone, into every TIME
  frame they send. A station without one learns it from the last 8-byte TIME frame received:
  time of day = (received time of day + (shared time now − received shared time)) mod
  86,400,000, the difference taken as an unsigned 32-bit number (good for 48 days), and puts
  it into its own TIME frames from then on. A host can also set it with `!CLOCK TOD` (section 5);
  that changes neither the shared clock nor whether the station is synchronized, and a later
  8-byte TIME frame replaces it. A station that knows the time of day answers a
  TIME frame without one with its TIME, timed like a broadcast PING answer, as it does for a
  sender behind (below), so a station switched on later learns it within seconds. Displays
  show it as hours and minutes; nothing else depends on it.
- **A station with STRD sends every TIME in STRD**, answers too, except in repeater mode (section 9). Stations that
  know only LEGACY do not hear it. They get that station's time from the headers of its LEGACY frames, within the
  limits below, and never its time of day.
- **Synchronized**: a station counts as synchronized once it has received a time (a TIME
  frame, or a header time as below) or sent a TIME frame (the others adopt or answer it).
  A station that becomes synchronized by sending takes its own reference instant as the
  base the rate is measured from (below). Every frame's header says whether its sender is
  (S bit) and carries the low 16 bits of the sender's shared time (section 2.1), so every
  frame heard keeps the clocks in step, not only TIME frames.
- **Receiving a TIME frame**: the receiver notes its local clock at the reference instant
  (corrected by the measured receive delay of its hardware), then takes
  `d = T − (local at reference instant + offset)`, signed, where `T` is the received time.
  - `d > 5 ms`: the sender is ahead; set offset = offset + d.
  - `d < −5 ms`: the sender is behind; answer with a TIME frame of its own, timed like a
    broadcast PING answer (section 4: start 250 ms + k × 50 ms after the frame, k random in
    0–111, check the channel first, drop the answer if it cannot start within 7 s).
  - In every case the station now counts as synchronized.
- **Receiving any other frame with S = 1** (any destination, including frames for other
  stations): the station takes `d16` = (header time − low 16 bits of its own shared time at
  the reference instant), as a signed 16-bit number. If |`d16`| ≤ 2000 ms it handles
  `T` = its own shared time at the reference instant + `d16` exactly like a TIME frame,
  except that it answers a sender behind only beyond 50 ms (`d < −50 ms`); an ACK or PONG it
  sends for the same frame takes the place of that answer. In LEGACY and FAST it carries the station's own
  time. In STRD it does not, so a TIME follows it, as when one is due (below). Beyond ±2000 ms the header time is ignored: 16 bits cannot tell clocks whole periods
  of 65.536 s apart; TIME frames (power-on, `!CLOCK SYNC`) bring such clocks together.

  Before applying `d`, the station re-anchors: offset becomes its current shared time at the
  reference instant minus the local time there, and anchor becomes that local time.

  The rate is measured from a **base**: the local time and the shared time (after applying
  `d`) at the first time received, or at its own first TIME frame. With span = local time
  at this reference instant − base local time, if the span is at least 20 s the station sets
  rate = ((T − base shared time) − span) / span, limited to ±8000 ppm. Measured over the whole
  span, the error from a few milliseconds of stamping jitter shrinks as TIME frames keep
  coming; a correction from the previous TIME alone stayed up to about 170 ppm off
  (spec/phy-measurements.md). Exceptions:
  - A sender behind by more than the station's own overshoot could explain
    (d < −(5 ms + 244 ppm × time since the previous TIME)) leaves the rate alone: it may
    have restarted with a clock that jumped, and the station answers it anyway, so the
    sender follows.
  - A sender ahead by more than any drift explains (d > 20 ms + 7800 ppm × time since the
    previous TIME), a span over 2²⁵ ms (9.3 hours), or the first time received by a station
    not yet synchronized: the station keeps its rate and makes this reference instant the
    new base.

  A station whose rate overshoots runs ahead and the others follow it, so the network's
  shared time may run slightly fast; it still agrees, which is what it is for. The reference
  implementations keep the rate in units of 2⁻²⁰ (about 1 ppm), compute it as
  (|error| × 2¹³) / (span / 128) in unsigned 32-bit arithmetic, and compute the correction as
  (Δ / 256 ms, rounded down) × rate / 2¹², with Δ capped at 18 hours.
  A station may keep the rate while it is switched off, once it was measured over 5 minutes, and start
  with it: it then needs no correction in the first minutes.

  **A local clock from a crystal.** The UV-K1's processor has no crystal; it counts the periods of a tone that the radio chip
  makes from its own. When a station's local clock changes to a crystal it re-anchors without a step, and everything learned about rates starts anew
  from that moment: rate 0, a new base. From then on a measured rate counts as 0 if the error it comes from is less than
  12 ms + 122 ppm of the span: that is another crystal, or a computer's clock with some ms of error from USB. More than that is a station
  without a crystal, and its rate is learned as above, because the fastest clock leads.

  So every station converges on the fastest clock it hears, with no master, and shared time
  never steps backwards. Cheap radios' processor clocks are off by up to about 0.1 %
  (spec/phy-measurements.md); the rate correction keeps them in step between TIME frames
  once two have been heard.
- **When to send TIME**: when the host asks (`!CLOCK SYNC`), once after power-on if no
  time (TIME frame or usable header time) has been heard within 30 s, and as an answer to a sender that is
  behind or does not know the time of day (above). Without STRD stations send no periodic TIME: while they exchange any
  frames, the header times keep them in step (spec/phy-measurements.md). With STRD (section 9):
  - at the latest 3 minutes after the last time it sent or heard, TIME or header, a station sends a TIME in STRD: 162 to 172 s
    after it, at random, and then timed like a broadcast PING answer. So chat takes its place, and in a group the first
    one to send does it for all.
    Known limit: header times more than 2 s off are ignored, but what a station sends puts its own TIME off all the same. Two stations
    that were switched on apart and then meet keep two shared clocks as long as they chat without a pause of 3 minutes (measured:
    229.7 s apart through 5 minutes of chat, together 6 s after the first TIME).
  - only where it has heard another station since it was tuned to this channel, and less than 30 minutes ago; not in repeater
    mode, with LEGACY chosen, or where it may not transmit. No sound, light or message on either side.
    A TIME that is not allowed when it is due is left out, not sent later: the next one is due 3 minutes on. The same conditions hold for
    the TIME a station sends because its computer has set the time (below), not for answers and for passing on.
  - **TIMEs at low power**: a transmission above low power can end the UV-K1's USB link. While a program uses it and the chosen power
    is above low, every TIME in STRD goes out at the lowest step, everything else at the chosen power. Far stations then
    hear its messages but not its TIMEs. So its messages carry no header time, in any speed: the far ones could not place it and would leave
    the time they have in common. And it answers a TIME or header time 7 s later than others would, not at all if one that follows the same source has
    answered: that one may be heard farther away.
  - a station whose shared clock just jumped by more than 2 s, or that begins to follow a computer's time (below), passes it on
    with a TIME, and drops it if another station says the same first.
- TIME frames are not acknowledged, not retried and not passed through the duplicate filter.
- A step of more than 2 s is never drift: the station keeps its rate and measures from there, however long ago it
  heard the last time.
- Through a repeater (section 4.2) every receiver hears a frame D ms after the sender sent
  it. The sender therefore adds D to the time it puts in a TIME frame and in every header,
  so that it matches the receivers' reference instant.

#### A computer's time (STRD)

The time of day a computer or phone gives its station (`!CLOCK TOD`, `!CLOCK BY`, section 5) counts for every station, also where
it lies behind theirs. Only TIME in STRD says so (section 9); legacy and fast TIME frames stay as they are.

- A TIME carries the **source**, the SSID of the station with the computer, the **age** of its setting in steps of 90 s, rounded up, and the
  number of **stations between** (0: the source itself sends; 3: three or more). Age 7 means nobody's computer, or one that
  last set the time more than 10.5 minutes ago: then everything works as above. Because every station rounds up, an old
  setting ends, however often it is passed on.
- **Whose counts**: the lower SSID; of the same source the later setting (by more than 135 s, as the ages are rounded); of the
  same setting the one with fewer stations between. A station whose own computer sets the time is the source, unless
  it follows a lower SSID: then its computer's settings have no effect.
- **A TIME that counts more** is followed: shared time and time of day are taken, forward or back, and source, setting and stations
  between + 1 are kept. The rate is measured anew when the source is a new one. Later, if the received time is off by more than 20 ms
  and 1000 ppm of the time since the last one, the rate is corrected by what that interval shows, else measured from the
  base as above, over no shorter a span than before (up to 10 minutes). "That interval" is the one between the last two TIMEs followed, by their own
  shared times: the station's clock may have gone by others in between.
- **The shared clock never goes back by more than 2 s.** Its value has no meaning, only that it is the same everywhere. A station
  whose shared time is further ahead takes the time of day, keeps its shared clock and answers; every station, the source too, that hears a shared time more
  than 2 s ahead takes it and keeps its time of day.
- **A TIME that counts less**, or a header time from another station, does not move the clock. The station answers with its
  own if the sender is off by more than 5 ms (header time: 50 ms, either way), or follows nobody, another source or an older setting. Header
  times of the source itself, heard directly, are followed.
- Same source, same setting, same number between: as without a computer, the faster clock leads.
- A time of day more than an hour away from the station's own is taken only when it is heard twice within 60 s and the two agree
  within 1 s; after the first the station answers, so that the source says it again. 86,400,000 and above is no time of day.
- The source sends its TIME 15 s sooner than others would, so that they hear it first hand. In the first 200 s, and whenever its computer corrects
  it by more than 20 ms, it also sends one at once, if it may send by itself (section 4.1). If not, the others get the computer's
  time with its answers: to their TIME, at the latest every 3 minutes, and to header times more than 50 ms off. Its own header times
  count only for stations that have had a TIME from it.
- **Rate**: a source first followed, or not heard for 10.5 minutes, is measured from a new base.

**What the computer does**, over USB or the phone's cable:

1. `!CLOCK TOD`. `!ERR BADCMD`: an older radio, send `!CLOCK TOD <ms>` once and stop here. An answer without a time of day, or the first
   time after connecting: `!CLOCK TOD <ms since local midnight>`.
2. Measure: eight times note t0, send `!CLOCK TOD`, note t1 when the answer is there. Use the one with the smallest t1 - t0: the radio is off by
   (t0 + t1) / 2 - answer, modulo a day, in -43,200,000 to 43,200,000.
3. `!CLOCK BY <that, in ms>`, also when it is 0: this also renews the setting. It is a difference, so its own way over USB does not matter. What is left is half
   the difference between the two ways of the best try, a few ms with a round trip of 11 ms.
4. Steps 2 and 3 again after 30 s, 1, 2 and 3 minutes (the station learns how fast its clock runs), then every 5 minutes while
   connected. After 10 minutes without one the time counts as nobody's.

### 4.2 Repeater mode

A station is in repeater mode when it transmits on a different frequency from the one it
receives on: radios decide this from the current channel at every channel change; other
stations are told (PC program flag `--repeater`, ESP32 `!RPT 1`). In repeater mode:

- **Identification**: Chat5R sends no CW identification; the operator identifies by voice
  before and after conversations, as for any repeater contact.
- **Tones**: the channel's CTCSS or DCS stays on during data transmissions, so the repeater
  opens.
- **Lead-in**: 700 ms by default (`!TXD` sets it), so the repeater has opened before the
  preamble.
- **Channel busy** means audio activity (tones or voice) on the received signal within the
  last 1 s, not squelch or carrier: a repeater's silent hang carrier counts as clear. The 1 s
  bridges the pauses inside speech and CW (a word gap at 12 wpm is 700 ms), which would
  otherwise look clear.
- **Repeater tails and IDs**: after any transmission a repeater may send a courtesy beep,
  hang for several seconds, or read its own identification (CW or voice, up to about 15 s),
  and not necessarily every time. So these timers count from the end of channel activity
  instead of the end of the station's own frame:
  - the 2.5 s ACK/PONG wait of the sender (capped at the BUSY limit);
  - the 8 s window of a broadcast PING at the sender (capped at the BUSY limit), and the
    7 s limit of each station's answer to it (paused while the channel is busy, at most
    30 s after the PING).
- **Answers**: ACK and directed PONG listen first: at least 250 ms after the received frame,
  then 100 ms of clear channel, then a random 0–7 slots of 50 ms; if the channel is busy
  again, repeat. An answer whose channel stays busy for more than 30 s is dropped; the
  sender's retries cover it. (On simplex the fixed 250 ms delay without listening stays: the
  responder has just received the frame, so the channel is its own.) Broadcast PONG and TIME
  answers already listen first and are unchanged.
- **BUSY limit** (giving up on channel access): 60 s (10 s on simplex). `!BUSYLIM <s>` sets
  it for the current mode.
- **Repeater delay D** (section 4.1): 0 ms by default (analog repeaters add a few ms); set
  with `!RPT DELAY <ms>`. When a station hears its own frame come back (same source
  address and id, within 2 s), D is measured from it: the local time of the echo's
  reference instant minus that of its own transmission. That needs a repeater that delays
  the signal by more than the rest of the frame after the sync (store-and-forward and
  digital repeaters), since a station cannot receive while still transmitting. A station
  otherwise ignores its own frames.

## 5. Host line protocol (serial, USB CDC, BLE)

ASCII lines, each starting with `!`, ending with `\n` (`\r` ignored), at most 160 bytes.
Bytes outside a line are ignored. `CALL-ssid` below is an address in the `NAME-ssid` form of
section 2.1.1 (a name of up to 10 characters).

| Host → device | Immediate reply | Later |
|---|---|---|
| `!INFO` | `!INFO Chat5R 2 <K5V1\|K1\|ESP32\|PC> <version> <CALL-ssid>` | |
| `!ME <CALL-ssid>` | `!OK`, or `!ERR BADCALL`, also for an SSID above 14 | |
| `!TXD <ms>` | `!OK`; `!ERR BADCMD` outside 100–1000. Lead-in of LEGACY in the current mode (simplex or repeater) | |
| `!SEND <CALL-ssid> <text>` | `!QUEUED <id>` | `!ACK <id>` or `!FAIL <id> NOACK\|BUSY` |
| `!CQ <text>` | `!QUEUED <id>` | `!SENT <id>` or `!FAIL <id> BUSY` |
| `!PING <CALL-ssid>` | `!QUEUED <id>` | `!PONG <id> <CALL-ssid>` or `!FAIL <id> NOACK\|BUSY` |
| `!PING CQ` | `!QUEUED <id>` | one `!PONG <id> <CALL-ssid>` per station that answers, then `!SENT <id>` (or `!FAIL <id> BUSY`) |
| `!SPEED [STRD\|FAST\|LR\|LEGACY]` | `!SPEED <mode>`: the mode in use, after choosing one if given (until power-off, sections 7 to 9). `LEGACY` in repeater mode whatever was chosen. Stations with LEGACY only answer `!SPEED LEGACY` and refuse to choose another (`!ERR BADCMD`) | |
| `!CLOCK` | `!CLOCK <shared ms> <synced 0\|1> [<minute of day, 0–1439>]` (the last field when the time of day is known, section 4.1) | |
| `!CLOCK SYNC` | `!QUEUED <id>` | `!SENT <id>` or `!FAIL <id> BUSY` |
| `!CLOCK TOD <ms>` | `!OK`; `!ERR BADCMD` if malformed or above 86399999. Sets the time of day, ms since local midnight, as of now. With STRD other stations follow it (section 4.1), and the station may send a TIME | |
| `!CLOCK TOD` (STRD) | `!CLOCK TOD <ms, or -> <age in steps of 90 s> <SSID of the source> <stations between>`, or `!CLOCK TOD <ms, or -> -` when no computer's time is followed. Without STRD `!ERR BADCMD` | |
| `!CLOCK BY <ms>` (STRD) | `!OK`; `!ERR BADCMD` while the time of day is not known. Puts the time of day forward, or back with a minus sign, by up to 43200000 ms; counts as a setting, also with 0 | |
| `!CLOCK TRACE <0\|1>` | `!OK` | |
| `!RPT` | `!RPT <0\|1> <D ms>` (repeater mode, delay) | |
| `!RPT <0\|1>` | `!OK`; on radios the channel decides, so `!ERR BADCMD` | |
| `!RPT DELAY <ms>` | `!OK` | |
| `!BUSYLIM <s>` | `!OK` (1–600, current mode) | |

Unsolicited: `!MSG <FROM-ssid> <TO-ssid or CQ> <id> <text>`. The TIME frame a station sends by
itself after power-on reports `!SENT <id>` like one the host asked for.
`!LOST <n>` (UV-K1): the computer took nothing for a while, and n texts did not get to it; the radio's screen shows them.
With trace on, every received frame whose header decodes also gives
`!SYNCT <shared ms> <FROM-ssid> <id>`: the receiver's shared time at that frame's reference
instant (section 4.1). Trace is off at power-on, except in test builds. Devices short of
flash may leave `!CLOCK TRACE` to test builds (the UV-K5 V1 release does; it answers
`!ERR BADCMD`).
Errors: `!ERR BADCMD|BADCALL|TOOLONG|QFULL` (one outgoing message at a time).

Default station addresses used by the reference build: PC/Digirig `N0CALL-0`, UV-K1
`N0CALL-1`, ESP32 modem `N0CALL-3`, UV-K5 V1 `N0CALL-5`.

## 6. Identification

Chat5R does not carry a separate station identification. The source name is sent in the
clear in every frame header and is decodable with this document. On bands that require
identification, such as amateur bands, the source name must carry the station's callsign
(for example `N0CALL` or `N0CALL-PC`); usernames are for bands that need no callsign.

## 7. FAST

FAST carries the frames of section 2, unchanged, at 4800 baud, between stations that have it (the UV-K1) and hear each other
well. It needs about as strong a signal as LEGACY. The user chooses the mode a station sends in. A station without FAST
needs nothing of this section.

- **Physical layer**: binary FSK of the carrier itself, not of an audio tone: 4800 baud, bit 1 = the
  higher frequency, tone spacing 4.7 kHz (±0.5 kHz) between steady tones, centred on the channel, 8 kHz wide. Preamble,
  sync, frame and fill are those of section 1 and take 1/4 of the time (preamble and sync 33.3 ms).
  Lead-in: 40 ms of unmodulated carrier.
- **What is sent in the chosen mode**: the TEXT and PING a station starts itself, to a station or to `CQ`. ACK and PONG go back in
  the mode of the frame they answer, whatever the answering station's own choice.
- **Repeater mode** (section 4.2) is always LEGACY, because repeaters pass audio. The user's choice
  applies again on the next simplex channel.
- **TIME**, also as an answer, is always sent in STRD (section 9), whatever the user's choice, except in repeater mode. A
  station that has FAST but not STRD sends it in FAST.
- **Channel access**: a TEXT or PING goes out at once when the channel has been clear for 500 ms, without the
  wait and the random slot of section 4; otherwise as there. TIME always waits as in section 4.
- **Answer to one station**: 10 ms after the frame ends, without listening first.
- **Repeats**: the sender of a TEXT or PING to one station waits 400 ms after its transmission. Without an ACK it sends a TEXT
  (same frame, same id) again after a random 200 to 1000 ms, twice at most, always in FAST. A PING is not repeated.
  There is no change to another mode. A receiver whose ACK was lost sees a duplicate and
  acknowledges it again.
- **`CQ`**: nobody confirms a broadcast, so it is sent once, in the chosen mode.
- **Broadcast PING**: answers are spread out as in section 4, and the sender listens for 8 s.
- **Beeps**: a radio whose chip makes the message beep is deaf meanwhile. The K1 beeps with its processor instead, on the pin
  where it hears STRD and long range (sections 8 and 9): its beep starts only on a clear channel and ends when a carrier
  appears.
- **Receiving both**: a chip modem hears one modulation at a time. Receivers listen for LEGACY frames
  and for FAST ones only in the first 140 ms after a carrier appears on a channel that was quiet for
  80 ms. A LEGACY frame's lead-in is long enough for that; a station whose `!TXD` is below 250 ms may be
  missed by them. While a station waits for FAST answers (400 ms, or 8 s after a broadcast PING) it
  listens for FAST frames all the time, and for LEGACY ones when a carrier has lasted 140 ms without a
  FAST frame.

## 8. Long range

For stations too far apart for the other modes (`LR` on the host line protocol): the same messages, sent slowly with 8 tones
and a stronger code, received in software.

**Signal.** FSK of the carrier with 8 tones, 40 symbols per second (25 ms each), 40 Hz between tones,
the phase need not be continuous. Tone t (0-7) lies at 1440 + (t - 3.5) x 40 Hz above the channel's
centre, that is 1300 to 1580 Hz: a receiver whose output is the distance from the tuned frequency
then hears audio tones and cannot confuse them with their mirror images. No lead-in. Receivers accept a carrier error of
300 Hz and a symbol clock error of 0.35 %.

**Message bytes** (n = 10 to 105):

| Byte | Content |
|---|---|
| 0 | bits 7-5 type, 4-3 encoding, 2 ack requested, 1 "to CQ", 0 zero |
| 1 | message id |
| 2 | source SSID (high half), destination SSID |
| 3-9 | source name, the 54 bits of section 2.1, then 2 zero bits |
| 10-16 | destination name likewise; left out when "to CQ" is set |
| then | the payload of section 3 (its length follows from n) |

Types and encodings are those of section 2. There is no header time, and TIME frames are not sent
in long range.

**Symbols on air**, in this order:

1. Sync: tones 0 7 3 5 1 6 2 4 7 0 5 3.
2. Length, 16 symbols: 48 bits, the Golay codeword (section 2.3) of (29 n) mod 4096, then the
   inverted codeword of ((37 n) xor 5A5h) mod 4096, most significant bit first. Symbol i (0-15) takes
   bits i, i + 16 and i + 32.
3. Message: the n bytes, their CRC-16 (as in section 2, start value FFFFh, high byte first) and 6 zero
   bits, coded at rate 1/2 with constraint length 7, polynomials 171 and 133 (octal, the newest bit on
   top, 171 first), then zeros up to a multiple of 3. With N the number of these bits, symbol j takes
   coded bits (3j + k) x m mod N, k = 0, 1, 2, where m is the smallest number from
   floor(25033 N / 65536) up that has no common factor with N.

Three bits b2 b1 b0 (b2 taken first) are sent as tone v xor (v >> 1), v = 4 b2 + 2 b1 + b0. A message
lasts (28 + N/3) x 25 ms: 6.4 to 8 s for 40 characters to a station, 15.1 s for the longest, 3.35 s
for an ACK.

**Link rules.** Channel access as in section 7: at once when the channel has been clear for 500 ms, otherwise as in section 4.
A long-range signal is usually too weak to open the squelch. A station counts the channel as busy from the moment it has
recognized the length of a long-range message (0.7 s after its start) to the end of it. An ACK or PONG goes out 250 ms after the
message, in long range, without listening first. The sender waits 6 s after its
transmission. With no answer it sends a TEXT once more, also in long range, after a random 0.5 to 4.5 s. Every station
that hears a PING to `CQ` answers in one of 8 slots, 250 ms + k x 4 s after it (k random), or not at all if the channel
is busy for the first second of its slot. The sender listens for 36 s.

Test vectors: `spec/vectors-longrange.json` (message bytes and every tone).

## 9. STRD

The standard mode between stations whose processor receives the carrier's frequency itself (the UV-K1): 2400
baud, about as quick as FAST and 11 to 15 dB more sensitive than FAST and LEGACY. Stations that have it start up in it.

**Signal.** Binary FSK of the carrier, continuous phase, 2400 bits per second, bit 1 = the higher frequency. The
tones are 1200 Hz (±40 Hz) apart, so that every bit turns the phase by a quarter turn up or down. Their middle lies 3200 Hz above the
channel's centre: a receiver whose output is the distance from the tuned frequency then hears it apart from
long range and from its own mirror image, 2000 to 4400 Hz. Lead-in: 15 ms of plain carrier at that middle or longer. Then any bits (the
UV-K1's modem sends 8) and at once the message. Receivers accept a carrier error of 300 Hz and a bit clock error of 0.5 %.

**Message bytes** (n = 10 to 105; 9 is the short TIME below): those of section 8, with one addition. In a TEXT or PING of a synchronized station
(section 4.1) bit 0 of byte 0 is set and the header time follows the payload as 2 more bytes, high byte first,
if n stays within 105. The reference instant is the end of the sync. ACK, PONG and TIME never carry it.

**TIME** has a payload of its own in STRD, 9 bytes: shared time at the reference instant, 32 bits; time of day in ms, 27 bits (all ones: not
known); stations between, 2 bits; age, 3 bits; SSID of the source, 4 bits; SSID of the sender, 4 bits (section 4.1). Top bit first.

**Short TIME**, n = 9: these 9 bytes alone, without a callsign. It means the same. A station uses it for its periodic TIMEs
and its answers if it ended a transmission with its callsign less than 10 minutes ago (the UV-K1: 9 minutes 50 s). Otherwise,
after power-on, and when the host asks, it sends the long one. 0.13 s on air with the lead-in instead of 0.20 s. Hosts see it as from `CQ-ssid`, id 0.

**Bits on air**, in this order:

1. Sync, 64 bits, sent as they are: F6 0C D2 4E 8F 8A D6 70 (hex, top bit first).
2. Length, 24 code bits: the Golay codeword (section 2.3) of (29 n) mod 4096, top bit first.
3. Message, N code bits: the n bytes, their CRC-16 and 6 zero bits, coded and interleaved as in section 8 but without
   fill, one code bit after the other: bit p on air is coded bit p x m mod N, N = 16 n + 44, m as there.

Of 2 and 3 not the code bits go on air but whether they change: 1 for a code bit equal to the one before, 0 for
the opposite. Before the first one a 1 is assumed. The phase after a bit, turned back by a quarter turn per bit,
then is the code bit itself, and a receiver that follows the phase needs no difference of two noisy bits.

A message lasts (88 + N) / 2400 s: 0.32 to 0.42 s for 40 characters to a station, 0.76 s for the longest, 0.17 s for an ACK.

**Link rules.** As in section 7: at once on a channel that has been clear for 500 ms; ACK and PONG 10 ms after the message, in
STRD; a TEXT without an ACK for 500 ms is repeated twice at most, always in STRD, each time after a random 200 to
1000 ms; `CQ` once. A station that is receiving a STRD message counts the channel as busy. In repeater mode everything is LEGACY.
A station receives STRD, long range and the chip's two modes at the same time, but not a STRD message that begins while a
long-range one arrives, nor the other way round.

Test vectors: `spec/vectors-strd.json` (message bytes and every bit from the sync on).
