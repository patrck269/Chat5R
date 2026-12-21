# Chat5R physical-layer measurements

On-air characterisation for `spec/PROTOCOL.md` section 1, 2026-12-19, N0CALL.

## Setup

- 146.580 MHz simplex, wide FM, lowest power, radios a few metres apart.
- UV-K5 V1 (BK4819, F4HWN v4.3 + Chat5R probe build) on COM8; UV-K1 (BK4829, F4HWN Fusion
  v7.0.0 + Chat5R probe build) on COM7. Probe builds add `!PTX <hex>` (send raw bytes after
  the sync, no coding) and print `!PRX <hex>` for every received sync.
- PC receive: RTL-SDR (R820T) through `rtl_fm -M fm -s 48000`, no de-emphasis, into the
  Chat5R soundcard demodulator (`py/chat5r/sdr.py`).
- PC transmit: Digirig (CM108 audio, PTT on RTS) into a QYT KT-8900D.
- Probe pattern `00 FF 55 AA 01 02 04 08 10 20 40 80` (+20 zero bytes).
- Tools: `tools/phy_probe.py`, `tools/phy_matrix.py`; raw results in `spec/phy-results.json`.
  Every run ended with a Chat5R `CQ DE N0CALL` frame from each transmitter it used.

## Bit conventions (both chips, `REG_58` TX mode FFSK 1200/1800, `REG_59` inversion bits clear)

| Item | Result |
|---|---|
| Tone for bit 1 | 1200 Hz (bit 0 = 1800 Hz) |
| Bit order | most significant bit first |
| Byte order in `REG_5F` words | low byte first, both directions |
| Preamble | `55` bytes; the bit before the sync is 1 |
| `REG_5D` length | `(n-1)<<8` sends all n bytes; the chip then idles on `0` bits |
| Bit rate with `REG_72=0x3065` | 1200.0 baud on both chips (SDR, 400-bit fit: K5 1199.98, K1 1200.08, PC 1200.02) |

## Deviation (`REG_40<11:0>`, not linear; same on both chips)

| `REG_40` | Peak deviation | K5 receives |
|---|---|---|
| 800 | 0.7 kHz | 0/8 |
| 950 | 1.1 kHz | 8/8 |
| 1100 | 1.7 kHz | 8/8 |
| 1150 | 1.9 kHz | 6/6 |
| 1200 | 2.2 kHz | 6/6 |
| 1250 | 2.4 kHz | 6/6 |
| 1300 | 2.8 kHz | 8/8 |

The K1 (BK4829) lost most syncs at 2.8 kHz (the value inherited from the kamilsss655
messenger) and decoded 2.1 kHz reliably. Chat5R transmitters use `REG_40=1150` (1.9 kHz);
the spec says 2.0 kHz ±0.3 kHz.

### Deviation at the edge of range (`tools/margin.py`)

Weak signals on the bench: the K5's 2 m low-power calibration (EEPROM `0x1EF0`) was lowered so
power level 1 drives the PA at bias 4–15 (normally 15), then restored and read back. The K1
receiving: bias 12 and up full signal, bias 6 10/10, bias 5 7/10, bias 4 1/10 (about 5 dB per
step near the edge). At bias 5, with the deviation rotating frame by frame (40 frames each)
plus two earlier sequential runs:

| `REG_40` | Peak deviation (SDR) | K1 decoded |
|---|---|---|
| 1150 | 1.91 kHz | 50/80 (63%) |
| 1200 | 2.16 kHz | 28/60 (47%) |
| 1250 | 2.41 kHz | 14/60 (23%) |
| 1300 | 2.76 kHz | 45/60 (75%) |

No consistent gain from more deviation: 1250 was the worst in every run (unexplained), and
1300 sits at the deviation where the BK4829 loses the sync on strong signals. `REG_40` stays
1150.

## BK4829 receive settings

With the BK4819 settings (`REG_58=0x3F03`, RX `REG_59=0x0008`) the K1 found the sync in about
15% of transmissions while its registers read back correctly. Sweeps (PC and K5 as sources):

| Change | Effect on the K1 |
|---|---|
| RX invert, RX gain 0–2, RX bandwidth, AF filters (`REG_2B`) | no improvement |
| RX `REG_59` preamble field 0 → 15 (4-byte sync) | 1/8 → 6/8 |
| `REG_58` bits 7:6 = 01 (undocumented), 4-byte sync | 20/20 from the PC |
| 2-byte sync, RX `REG_59` preamble field 0xF | K5→K1 6–12/25 |
| 2-byte sync, RX `REG_59` preamble field 0x7 / 0x9 / 0xB | K5→K1 25/25, 19/20, 20/20 |

The BK4829 receiver is also sensitive to bit-rate mismatch: from the PC, 19/20 at 1200 baud,
16/20 at +0.2%, 1/20 at +0.4%, 8/20 at −0.3%.

Final values: BK4819 `REG_58=0x3F03`, RX `REG_59=0x0000`; BK4829 `REG_58=0x3F43`, RX
`REG_59=0x0090`. Both: `REG_70=0x00E0`, `REG_72=0x3065`, `REG_5A/5B=1ACF/FC1D`,
`REG_5C=0x5625`, `REG_5E=(64<<3)|4`.

## Firmware interactions found

- Every beep (`AUDIO_PlayBeep`) ends with `REG_70=0`, which switches TONE2 and the FFSK modem
  off until the next `RADIO_SetupRegisters`. The Chat5R RF layer re-checks `REG_70`, `REG_58`
  and the `REG_3F` FSK bits every 100 ms and re-arms.
- Dual watch on the K1 made it miss frames (it alternates VFOs); `!RADIO` turns it off.
- BK4829 TX FIFO: it works in pairs of 16-bit words. After a transmission that loaded an odd
  number of words (every link frame: 2 + frame + fill is a multiple of 8, so the bytes after
  the sync are 6 mod 8), the next transmission began with a stray word `F8 00` (the `REG_59`
  value) and failed: every other K1 transmission was lost and only link retries got messages
  through (4/10 first-try deliveries). The firmware now always loads whole word pairs;
  `REG_5D` still limits the transmission to the frame. Since then: 30/30 messages delivered
  on the first try between K1 and K5 (`tools/msg_trace.py`), ACK received about 2.3 s after
  sending.
- Lead-in: with 300 ms of alternating bits before the preamble (the first soundcard modem),
  PC→K1 was 38/50; with a silent (unmodulated carrier) lead-in, like the chips send, 50/50.
  The spec now requires an unmodulated lead-in.

## Shared clock (spec 4.1)

- The K1's processor clock (PY32F071 internal RC oscillator) runs about 700–1100 ppm slow
  against the PC (about 1 ms/s): one TIME frame keeps two stations within 20 ms for only
  about 20 s. Hence the rate correction in spec 4.1.
- Radio receive stamps: the sync interrupt is polled every 10 ms (±5 ms alone). Each
  FIFO-almost-full interrupt (every 8 bytes, 53⅓ ms on the sender's crystal) bounds the sync
  instant again at another phase; intersecting the bounds (`chat5r_rf.c`) cut the scatter
  of K1 stamps from 3.4–5 ms to 2.2 ms (sd).
- PC stamps come from PortAudio's ADC/DAC buffer times, which are `time.perf_counter` (they
  agree to 0.01 ms). WASAPI's input times are about 55 ms late against its output times:
  `SoundcardLink(rx_delay_ms=54.7)`.
- Calibration (`tools/clock_test.py cal`, 12 PC/K1 frame pairs, SDR for the PC's own
  error): remaining error c (receive − transmit stamp error) PC 0.8 ms (sd 2.0),
  K1 −1.0 ms (sd 2.2 / 1.8). Constants: K1/K5 `C5R_RX_REF_MS 13`, `C5R_TX_LAT_MS 9`.
- Acceptance, K1 and PC (`clock_test.py agree`, sync rounds 120 s apart): K1 − PC over 19/20
  PC frames mean −5.7 ms, max 12 ms. After 10 min without TIME frames: −151 ms.

## Repeater mode (spec 4.2)

- Busy on a radio: `REG_6F<6:0>` falls with received audio: silent carrier 56–76, tones and
  voice 8–20, no carrier 16–22 (squelch closed, `REG_0C` bit 1 clear). `REG_64` stayed at
  384 throughout. Audio = squelch open and `REG_6F` < 40. A 12 wpm CW ID reads clear between
  letters and words (up to 700 ms), so activity is held 1 s; with 50 ms the K1 transmitted
  into a repeater ID, with 1 s it waited and sent 0.8 s after the ID, in the silent hang.
- Software repeater (`tools/sw_repeater.py`): `rtl_fm`'s default downsampling let the KT on
  146.580 MHz leak into the 146.430 MHz input (no-carrier noise 0.22 → 0.045 when keyed, read
  as a carrier: the repeater kept itself keyed); `-F 9` holds it at 0.37 either way. Its
  pipeline delay is 167 ms on top of `--delay` (K1 echo: 1170, 1165, 1168 ms at
  `--delay 1000`). Relayed K5 frames: K1 8/8.

## Sync tolerance

With a 4-byte chip sync, a single flipped sync bit made both chips miss the frame (0/50).
Chip receivers now synchronise on `1A CF` and check `FC 1D` in software with up to 2 bit
errors (spec section 1). K1 with errors placed in `FC 1D`: 29/30 clean, 25/30 one bit,
27/30 two bits.

## Acceptance matrix (50 frames each, final firmware settings)

| Direction | Intact |
|---|---|
| K5 → PC (SDR) | 50/50 |
| K5 → K1 | 48/50 |
| K1 → PC (SDR) | 50/50 |
| K1 → K5 | 49/50 |
| PC → K5 | 50/50 |
| PC → K1 | 50/50 |

All 100 `!PTX` commands returned `!OK`. Pass criterion (≥ 48/50 in each direction) met.

PC transmissions with sync bits inverted at random positions anywhere in the 32 bits (so
about half of the single-bit cases hit `1A CF`, which the chips must match exactly):

| Bits inverted | K5 | K1 |
|---|---|---|
| 1 | 20/50 | 22/50 |
| 2 | 12/50 | 13/50 |
| 3 | 0/50 | 0/50 |

One earlier matrix run measured K1 → PC and K1 → K5 at 0/50 (the K1 sent nothing
decodable) and could not be reproduced; replies to `!PTX` are now logged to tell a refused
transmission from a bad one.
