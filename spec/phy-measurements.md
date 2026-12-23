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
- Drift after sync, K1 − PC, one PC frame a minute for 10–11 min (two runs; in minutes:
  ms): 0, −1, −3, +2, −3, −13, −30, −74, −48, −45, −43 and −3, −7, −17, −23, −32, −30,
  −27, −29, −28, −32, −30, −39. The rate correction removes the mean rate; what remains
  is the RC oscillator wandering by a few hundred ppm over minutes (temperature), not a
  steady rate. The PC's own stamps against the RTL-SDR's sample clock drifted 18 ms in
  11 min (27 ppm, the two crystals); `!CLOCK` over the K1's USB is too jittery (round trips
  11–92 ms) to resolve this.
- The K5's processor clock (DP32G030 RC) runs about 470 ppm slow, and its rate also wanders:
  3-min segments measured over the UART gave −790 to −1023 ppm in a row (with the same
  learned rate), whether or not the K5 was receiving.
- A K5 receiving after a silence of 60 s or more misses the first frame more often (1 to 4
  of 6 in different runs; the K1 heard all of them). The second frame, a few seconds later,
  was always heard, and a 1000 ms carrier lead-in did not help. Cause not found; the K5
  release build has no register access to look further. `clock_test.py` therefore sends
  TIME rounds 40 s apart and repeats a round a radio missed.
- A restarted station used to teach the others a wrong rate: the PC's clock follows the
  PC's uptime, so a restarted PC program comes back a little behind the network (−175 ms in
  one run), and every radio took that jump for its own drift (about −490 ppm). Since then
  only a sender ahead changes the rate (spec 4.1); the K5 keeps the old rule (one flash), so
  `clock_test.py` lets the PC join the network time from a radio's TIME first.
- Acceptance, K1, K5 and PC (`clock_test.py agree --radios K1,K5`, PC joins first, three
  TIME rounds 40 s apart, 20 PC frames): K1 − PC 19/20 frames, mean −7.2 ms, max 15 ms;
  K5 − PC 20/20, mean −5.3 ms, max 29 ms (one frame; the other 19 within 8 ms); K5 − K1
  mean −1.8 ms, max 24 ms.
- Oscillator stability limits the time between TIMEs. K1 against the PC's USB frame clock
  (probe build, `!UCK`, no radio traffic, 21 min, 60 s windows): −733 to −1199 ppm while
  the MCU temperature sensor stayed between 37.5 and 38.7 °C; a 40-CQ burst warmed it about
  0.8 °C with no consistent rate change. Tick increments form one smooth distribution, so
  no ticks are lost. On air (`clock_test.py profile`, 30 min quiet, one frame per 30 s),
  K1 − K5 wandered between about 0 and −240 ppm in 5–10 min stretches: both MCUs' RC
  clocks wander independently (neither MCU has a crystal).
  With the rate learned over the previous minute, two radios stay within 20 ms (95 %) for
  only 30–80 s after a TIME.

- Header time (protocol version 2, 2026-12-22; `clock_test.py profile --every 30`, 15 min,
  no TIME frames after the power-on ones): the PC sends a frame every 30 s and every radio
  stamps it. K1 − PC stayed within −9…+13 ms (one −33 ms at 65 s, before the rate was
  learned), K5 − PC within 0…+14 ms (on the 15 of 29 frames the K5 reported; it misses
  frames after silences, as above). The same run without header times had drifted to
  −177 ms (K1) and −1033 ms (K5) in 13 min. The first try showed a gap in the rules: a PC
  whose power-on TIME the radios adopted was never "synchronized", so its header times
  were ignored; sending a TIME now counts as synchronizing (spec 4.1).
- Cost on the UV-K5 V1 (60 KB flash): the header time first took 912 bytes; with the leaner
  rules, one frame builder and shared number parsing/printing, 528. The K5 release then fits
  by leaving `!CLOCK TRACE` to test builds and compiling the Chat5R sources with
  `-fno-ipa-sra -fno-inline-small-functions -fno-ipa-pure-const -fno-tree-tail-merge`
  (`tools/wsl-build.sh`; same behaviour, measured smallest), 20 bytes free. With LTO a small
  change elsewhere moves the total by ±30–70 bytes, so measure after every change.
- Time of day (2026-12-23): about 165 bytes in the core and 165 for the chat screen's clock
  and message times on the UV-K5 V1, 332 over. The release fits by leaving out wide RX, the
  more sensitive squelch table, the inverted display option and the Huffman encoder (no
  smaller set measured to fit; 76 bytes free). On air at 144.930 MHz the PC sent one TIME and
  both radios' `!CLOCK` then gave the PC's minute of the day.

## Repeater mode (spec 4.2)

- Busy on a radio: `REG_6F<6:0>` follows received audio, in opposite directions on the two
  chips. K1 (BK4829): falls with audio: silent carrier 56–76, tones and voice 8–20, no carrier
  16–22 (squelch closed, `REG_0C` bit 1 clear); `REG_64` stayed at 384. K5 (BK4819, measured
  with a diagnostic build printing the registers every 100 ms, `ENABLE_C5R_AFMON=1`): rises
  with audio: silent carrier 41–53, 1 kHz tones from 0.03 to 0.3 amplitude, courtesy beeps
  and CW 80–88, no carrier 91 behind a closed squelch; `REG_64` stayed at 3–4. Audio =
  squelch open and `REG_6F` < 40 (K1) or ≥ 64 (K5), `C5R_AF_ACTIVE` in each platform header.
  With that, the K5 counted tones, beeps and CW as busy (84–100 % of samples) and a silent
  carrier never; the KT's squelch tail after unkeying adds about 1 s. A 12 wpm CW ID reads clear between
  letters and words (up to 700 ms), so activity is held 1 s; with 50 ms the K1 transmitted
  into a repeater ID, with 1 s it waited and sent 0.8 s after the ID, in the silent hang.
- Software repeater (`tools/sw_repeater.py`): `rtl_fm`'s default downsampling let the KT on
  146.580 MHz leak into the 146.430 MHz input (no-carrier noise 0.22 → 0.045 when keyed, read
  as a carrier: the repeater kept itself keyed); `-F 9` holds it at 0.37 either way. Its
  pipeline delay is 167 ms on top of `--delay` (K1 echo: 1170, 1165, 1168 ms at
  `--delay 1000`). Relayed K5 frames: K1 8/8. Frames the repeater sends itself
  (`--inject-every`) are played out sample by sample from one anchor, like the relay:
  indexing them by each audio callback's DAC time broke their FFSK phase (0 decoded).
- K1 ↔ K5 through the software repeater (`tools/rpt_test.py msgs`, `--delay 0`, hang 3 s,
  courtesy beep, 13.4 s CW IDs after transmissions 0, 7, 13, 22, 30 and at random, 15 %):
  K1 → K5 20/20 acknowledged (3.7–5.1 s, 14.5–16.5 s when an ID came first); K5 → K1 16/20
  and, in a second run, 15/20. Broadcast ping: K5's answered by the K1, K1's not answered.
  The K1 decoded every K5 frame the repeater relayed; the K5 decoded the K1's ACKs but was
  already retrying when they arrived. Through this repeater an ACK reaches the sender
  3.2–3.5 s after its frame ends (the answering radio waits out the beep and its 1 s hold,
  then sends with a 700 ms lead-in), so the sender depends on extending its 2.5 s wait
  while the channel is busy. The K1 does; the K5 (BK4819) does not reliably: with its own
  message unanswered and courtesy beeps every 600 ms on its receive frequency, the K1 held
  its wait for the whole 24 s; the K5 retried after 10 s and then every 5 s. The same beeps
  and tones (down to 0.03 amplitude) do count as busy on both radios in simplex, where busy
  is the squelch, so the audio test (`REG_0C` bit 1 and `REG_6F` < 40, measured on the
  K1's BK4829) is what failed on the K5: the BK4819 moves `REG_6F` the other way (above).
  With the per-chip test: K1 → K5 20/20 and K5 → K1 20/20 acknowledged (5.1–5.7 s; 15.7–21.5 s
  when an ID came first, 11 and 5 messages), and each radio's broadcast ping answered by
  the other.
- Shared clock through the repeater (`rpt_test.py clock`; three TIME rounds from the K1,
  40 s apart; then the repeater's own frames, stamped by both radios): D ≈ 1075 ms
  (echo-measured, `--delay 900`): K5 − K1 mean −0.3 ms, max 7 ms over 9 frames. D ≈ 475 ms
  (`--delay 300`, 467 set, echo refined it to 471/479): mean +10.3 ms, max 13 ms. D = 167 ms
  (`--delay 0`, set by hand; echo cannot measure it): one run of three passed (mean +1.5 ms,
  max 5 ms); two ramped from −22 to −75 ms (about 590 ppm), consistent with the K5 still
  learning its rate from TIMEs that are behind it (old rule) while the K1 learns towards it.
  With the new rule on the K5, three more runs: mean −15.0 ms, max 30 ms (the first, just
  after the K5 was reflashed); mean +8.3 ms, max 14 ms; mean −1.5 ms, max 4 ms. After a plain
  restart of the K5 (learned rate cleared) the same: mean −17.7 ms, max 24 ms, then −0.9 ms,
  max 4 ms. The fresh runs were ramps (−4 → −23 and −9 → −24 ms over about 80 s, 190–230
  ppm): three TIMEs 25–40 s apart left the rate that far off, because each correction came
  from the previous TIME alone and a few ms of stamping jitter over 35 s is up to 170 ppm,
  and after an overshoot every sender looked behind, which never taught the rate.
- Rate measured from the first sync (spec 4.1), both radios reflashed, at D = 167 ms:

  | Run | K5 state | K5 − K1 per frame (ms) | Mean | Max |
  |---|---|---|---|---|
  | 6 | just reflashed | 9, 8, 8, 8, 4, 23, −4, −8 | +6.0 | 23 |
  | 7 | next run | −6, −5, −3, −8, −8, −10, −13, −13, −13, 11 | −6.8 | 13 |
  | 8 | just restarted | 6, 6, 8, 6, 8, 7, 7, 8, 11, 12 | +7.9 | 12 |

  The fresh runs no longer ramp. The single-frame jumps of 20–25 ms (run 6's 23, run 7's
  last frame, run 1's −1 between −23 and −30) are a separate stamping outlier on the K1
  (next item), not the rate.
- Single-frame stamping outliers (`rpt_test.py clock --frames 60/120`; each radio's stamps
  fitted against the repeater's scheduled DAC start of each frame, `at` in
  `build/repeater-log.jsonl`, and compared with the 3 frames before and after): all on the
  K1, none on the K5 in 355 frames. K1: −28.5 ms (run A, frame 43 of 69) and −24.4 ms (run C,
  frame 112 of 129), each between normal neighbours. The K1 probe build's `!VRN` line for
  frame 112 showed an empty vernier interval: lower bound −6.7 ms, upper −56.7 ms, one FIFO
  period (160/3 ms) apart, so one almost-full event had been timed against the wrong
  period (most likely re-fired while the FIFO still held a full block; no poll gap over
  11 ms, no clock read went backwards) and the middle landed about 27 ms early. Fix
  (`chat5r_rf.c`, both forks): an event whose interval misses the intersection so far is
  left out; the sync interrupt's interval comes first and is always right. Run D with the
  fix: no outlier in 128 frames; no event was rejected, so the fix has not fired on air yet.
  Other jumps in these runs were clock adoption, not stamping: the test's TIME rounds
  overlap its first frames, and the K1 adopted the K5's answering TIME (+15 ms).
- Over 9–17 min without TIME frames, K5 − K1 wandered to +102, −40, −307 and +148 ms. The
  K1's clock rate against the PC differed from run to run (−1006, −656, −554, −945 ppm; the
  K5's −879, −761, −857, −814 ppm), so a rate learned in the first 80 s does not hold for long
  on the K1's RC oscillator; slow common wander of both radios against the PC (up to
  ±25 ms) is the PC's audio clock.
- Bench artifact: the K1 transmitting a few centimetres from the K5 garbles the K5's UART
  output on its programming cable (the first ~20 bytes of a `!MSG` line, which the host
  then drops for lack of a leading `!`), and once left the CH340 refusing to open until it
  was restarted. Lines the K5 prints while the K1 is keyed (`!MSG`, `!ACK` of a K1 frame,
  at the K1's frame tail) are lost; on air the exchange is complete (K1 ↔ K5 simplex: every
  K5 → K1 message TEXT ×1 ACK ×1). K1 ↔ PC and K5 ↔ PC simplex: 10/10 first try each, the
  44-character message and its ACK in 2.72–2.94 s.

## Squelch and range

`tools/squelch_test.py` (2026-12-22): the K5 sends CQ frames at a lowered PA bias (low-power
calibration as in `tools/margin.py`, restored after); the K1 rotates its squelch level frame
by frame; the KT-8900D's audio (the PC's receiver) is recorded raw; the RTL-SDR (no squelch)
shows which frames were on the air.

| K5 bias | SDR saw | K1 squelch 0 | K1 squelch 9 | KT decoded | KT audio RMS |
|---|---|---|---|---|---|
| 7 | 23/24 | 6/12 | 7/11 | 0/23 | 0.0046 (muted) |
| 9 | 24/24 | 11/12 | 12/12 | 24/24 | 0.65 |
| 11 | 24/24 | 12/12 | 12/12 | 24/24 | 0.65 |
| 15 (normal) | 24/24 | 11/12 | 12/12 | 24/24 | 0.61 |

An earlier run at bias 7 with squelch 0/3/6/9 gave 5, 0, 4, 2 of 10: no trend.

- The radios' FFSK receiver does not depend on the squelch setting: squelch 9 decoded as
  well as squelch 0 at the edge of range. Squelch still matters on simplex for channel
  busy (listen before talk uses the squelch-open flag; squelch 0 reads as always busy, so
  broadcast answers and own messages wait).
- The PC's receive path is gated by the KT's squelch: at bias 7 the KT's audio stayed muted
  (RMS 0.0046 against 0.65 when open, idle 0.0011) for every frame the SDR received and the
  K1 decoded half of. Weak stations' frames never reach the PC's modem, while the stations
  hear the 50 W KT well: pings and messages from the PC to a distant radio arrive, its
  answers do not. Lowering the KT's squelch helps only as far as the PC's busy detector
  tolerates the noise it then passes (it treats audio as a busy channel); an unsquelched
  receive path (the RTL-SDR, or a discriminator output) avoids the trade-off.

## PC pings (2026-12-22)

On the bench every PC ping was answered: CQ and direct, both radios, 8/8 each, also after
90 s of silence (6/6), with the radios in their stored settings (K5 power 7, dual watch 2;
K1 dual watch 1, 6/6 direct and 6/6 CQ). No firmware fault reproduced; the failure the user
saw fits the KT squelch result above (answers too weak to open the PC side), and test runs
had left the radios at power level 1 in RAM (`!RADIO … W 1 3` in the tools) until a restart.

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
