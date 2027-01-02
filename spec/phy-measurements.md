# Chat5R physical-layer measurements

The summary says what is believed today. Below it is the lab log, in the order of time. Entries that a later result replaced
are marked there and listed at the end of the summary.

## Summary

Between two UV-K1s, messages of about 40 characters. C/N0 is the carrier's power over the noise in 1 Hz; subtract 41 dB for the
signal-to-noise ratio in 12.5 kHz. "Simulated" means the radio's own decoder on computed samples, "on the air" two radios on the bench
or two rooms apart with the sender's drive reduced. Range in the field, fading on the air and moving stations have not been measured.

### Signal needed

| Mode | About 90 % of the messages at | How it is known |
|---|---|---|
| STRD | 35 dB-Hz | [on the air](#between-two-rooms-with-reduced-drive-2027-01-02): 288 messages, half at 33.6, 90 % at 35.3. [Simulated](#strd-2400-baud-decoded-by-the-processor-simulation-2026-12-31): 84 % at 34 and 96 % at 35 for a perfect signal; 81 % at 35 and 94 % at 36 with the carrier 300 Hz and the clock 0.45 % off |
| LR | 24 to 25 dB-Hz | [on the air](#between-two-rooms-with-reduced-drive-2027-01-02): 22 of 22 at 24.4, about half at 23.4; [earlier](#reach-on-the-air-2026-12-31) 48 of 48 at 25.4 to 27.4, 0 of 43 at about 18. [Simulated](#sensitivity-in-simulation): 87 % at 23, 100 % at 24 |
| LEGACY | 47 to 50 dB-Hz | [on the air](#between-two-rooms-with-reduced-drive-2027-01-02): 278 messages, half at 46.6, 90 % at 50. [SDR recordings](#rates-received-by-the-sdr) with noise added: 8 of 20 at 46, 19 of 20 at 47 |
| FAST | 46 dB-Hz for about 85 % | [on the air](#between-two-rooms-with-reduced-drive-2027-01-02): half at about 45, but single messages get lost up to at least 56. A `CQ` [reaches 1 to 2 dB less far](#broadcasts-in-fast-mode-2026-12-31) than LEGACY |

So LR is about 23 to 26 dB better than LEGACY, and about 10 dB better than STRD; STRD is 13 to 15 dB better than LEGACY and about 11 dB better than FAST.
Fading costs much more (simulated): STRD at walking speed gets 74 % at 40 dB-Hz and 89 % at 44; LR with fading of 1 Hz gets 55 of 60
at 30.

### Time

Medians, seconds from the command to send.

| Mode | Text at the other station | ACK at the sender | Source |
|---|---|---|---|
| STRD | 0.46 on a quiet channel, 0.59 with waiting | 0.85 with waiting | [on the air](#strd-between-two-uv-k1s-on-the-air-2027-01-01) |
| FAST | 0.34 on a quiet channel, 0.41 with waiting | 0.55 on a quiet channel, 0.62 with waiting | [where the time goes](#where-the-time-goes-in-fast-mode-and-what-was-cut-2026-12-31), [all modes](#strd-between-two-uv-k1s-on-the-air-2027-01-01) |
| LR | 7.6 | 11.3 to 11.5 | [all modes](#strd-between-two-uv-k1s-on-the-air-2027-01-01), [reach](#reach-on-the-air-2026-12-31) |
| LEGACY | 1.5 | 2.6 | [all modes](#strd-between-two-uv-k1s-on-the-air-2027-01-01) |

### Messages received at the first try

| Mode | Strong signal | Weak signal |
|---|---|---|
| STRD | [200 of 200](#strd-between-two-uv-k1s-on-the-air-2027-01-01) `CQ`, [420 of 420](#the-release-image-and-the-message-beep-again-2027-01-01) with the message beep on | [150 of 150](#strd-between-two-uv-k1s-on-the-air-2027-01-01) at 47 to 49 dB-Hz; [652 of 660](#what-the-looks-cost-2027-01-01) with the amplifier off, level not known |
| FAST | [100 of 100](#strd-between-two-uv-k1s-on-the-air-2027-01-01), [466 of 469 and 469 of 469](#broadcasts-in-fast-mode-2026-12-31) `CQ` | [128 of 150](#strd-between-two-uv-k1s-on-the-air-2027-01-01) at 47 to 49 |
| LR | [80 of 80](#the-release-image-and-the-message-beep-again-2027-01-01) with the message beep on, [30 of 30](#why-typing-cost-lr-messages-2027-01-01) while somebody types on the receiver | [70 of 70](#reach-on-the-air-2026-12-31) at 25.4 to 29 |
| LEGACY | [100 of 100](#strd-between-two-uv-k1s-on-the-air-2027-01-01) | [149 of 150](#strd-between-two-uv-k1s-on-the-air-2027-01-01) at 47 to 49 |

### Other results in use

- [Weak tests with the receive amplifier off](#weak-signals-with-the-receive-amplifier-off) compare STRD with LR, and LEGACY with FAST. They do
  not compare one pair with the other, and their levels are not C/N0 at the antenna.
- [Clock](#the-radio-chips-crystal-as-the-uv-k1s-clock-2027-01-01): the K1 counts by the crystal of its radio chip. Two radios with a TIME every
  3 minutes stayed [within 3 ms in an hour](#joint-version-on-two-uv-k1s-2027-01-01).
- [USB](#joint-version-on-two-uv-k1s-2027-01-01): each of 20 texts at power 7 ended the K1's USB link, which came back by itself within 12 s. None
  of 23 TIMEs at low power did.
- [Files at 9600 symbols a second](#fast-data-for-files-9600-symbols-a-second-with-the-processor-as-the-modem-2027-01-01), an experiment that is off in the release: 100 KB in
  61 s side by side on the bench. It needs 59 to 62 dB-Hz with 4 levels, 52 to 54 with 2.
- The message beep [ends when a carrier appears](#the-release-image-and-the-message-beep-again-2027-01-01), so the next message is not lost.
- The UV-K5 V1 has [no FAST](#fast-mode-on-the-uv-k5-v1-bk4819-2026-12-31): reception of it was not reliable, and the cause was not found.

### Results that later ones replaced

| Entry | What it says | Replaced by |
|---|---|---|
| [Shared clock](#shared-clock-spec-41) | the K1's clock runs up to 1100 ppm slow and wanders | [the chip's crystal](#the-radio-chips-crystal-as-the-uv-k1s-clock-2027-01-01); still true for the K5 |
| [Shared clock](#shared-clock-spec-41), time of day | the K5's release leaves out wide receive and the Huffman encoder | both are in the release |
| [What a K1 can receive](#what-a-k1-can-receive) | normal frames stop at about 38 dB-Hz, slow tones gain 15 to 17 dB | [47 dB-Hz and at least 20 dB](#reach-on-the-air-2026-12-31) |
| [Fast against legacy](#fast-against-legacy) | text after 0.63 s; repetition in LEGACY | [0.34 s](#where-the-time-goes-in-fast-mode-and-what-was-cut-2026-12-31); repeats stay in the mode chosen |
| [Broadcasts in fast mode](#broadcasts-in-fast-mode-2026-12-31) and [The message beep](#the-message-beep-2026-12-31) | the beep makes the radio deaf for 0.34 s, then: a beep from the processor costs nothing | that beep blocked STRD and LR; [a carrier ends it](#the-release-image-and-the-message-beep-again-2027-01-01) |
| [All three speeds at once](#all-three-speeds-at-once) | the "weakest level" row | [amplifier off](#weak-signals-with-the-receive-amplifier-off): LR was at a disadvantage there |
| [The release image](#the-release-image-and-the-message-beep-again-2027-01-01) | starts in FAST | the release starts in STRD; nothing else differs |

## Setup

On-air characterisation for `spec/PROTOCOL.md` section 1, 2026-12-19, N0CALL.

- 146.580 MHz simplex, wide FM, lowest power, radios a few metres apart.
- UV-K5 V1 (BK4819, F4HWN v4.3 + Chat5R probe build); UV-K1 (BK4829, F4HWN Fusion
  v7.0.0 + Chat5R probe build). Probe builds add `!PTX <hex>` (send raw bytes after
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

> **Replaced for the UV-K1:** it counts by the [crystal of its radio chip](#the-radio-chips-crystal-as-the-uv-k1s-clock-2027-01-01) now. Its rates
> below are those of the processor's oscillator. The K5 and the PC are as described.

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
  both radios' `!CLOCK` then gave the PC's minute of the day. **Replaced:** the K5's release has wide RX and the Huffman
  encoder again; what it leaves out today is in the README.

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

## Carrier shift (direct FSK of the carrier), 2026-12-30

Question: instead of FFSK tones through FM, shift the carrier itself, slowly for range or fast
for speed. Two UV-K1 (BK4829; radio A sends, radio B receives, inches apart), 145.570 MHz,
power level 1 or lower, RTL-SDR at gain 0.9 dB. Test build: `ENABLE_C5R_PROBE` +
`ENABLE_C5R_SHIFT` (`fw-k1/App/app/chat5r_shift.c`); with the flag off the release image is
byte-identical (same build date). Tools: `tools/shift_*.py`; captures in `build/shift/`.
To fit, the test build leaves out `ENABLE_FEAT_F4HWN_RXTX_LOG`, `.._RXTX_LOG_K5VIEWER`,
`.._AUDIO_SCOPE` and `.._MEM` (`-D..=OFF` in `K1_EXTRA`).

C/N0 = carrier power over noise density in dB-Hz; subtract 41 for the SNR in 12.5 kHz, 34 for
2.5 kHz. "Message" = 40 characters: 280 bits, 120 bits for addresses and ID, CRC-16, K=7
rate-1/2 convolutional code, 844 code bits (`tools/shift_modem.py`). A normal Chat5R
frame with the same text takes 1.1 s including the lead-in.

### Ways to shift the carrier (measured on the SDR)

| Method | Result |
|---|---|
| `REG_38`/`REG_39` written while keyed | no effect, in either order and with both written |
| the same, then `REG_30<15>` (VCO calibration) off and on | takes effect; exactly 10.0 Hz per step (slope 1.001 over 80 Hz); carrier gone for 0.05-0.07 ms (0.12-0.13 ms with the normal bus speed), then settled at once with a random phase |
| the same, then `REG_30` = 0 and back | also works, but 50 ms symbols were off by up to 35 Hz |
| `REG_3B` (crystal trim) | 28 Hz per step at 145.57 MHz, also only after a VCO calibration |
| `REG_51` sign (DCS modulator, code word 0) | direct, DC-coupled, no gap; about 3 ms transition; at least 390 Hz apart at the normal `REG_40`, less with a smaller one |
| **the chip's own FSK modem, `REG_58` TX mode 000 (`0x0001`)** | **real 2-FSK of the carrier**, DC-coupled, no gap, constant envelope, smooth transitions, bit clock from the crystal; baud = `REG_72` / 10.324; bit 1 = higher frequency |

Tone spacing of the chip's modem (plateau to plateau; `REG_2B` = 7):

| `REG_40` | `REG_70` | Spacing | | `REG_40` | `REG_70` | Spacing |
|---|---|---|---|---|---|---|
| 3000 | 82 | 49 Hz | | 3100 | E0 | 672 Hz |
| 3000 | 90 | 67 Hz | | 3200 | E0 | 1341 Hz |
| 3000 | B0 | 129 Hz | | 3300 | E0 | 2678 Hz |
| 3000 | D0 | 254 Hz | | 33C0 | E0 | 4684 Hz |
| 3000 | E0 | 338 Hz | | 347E | E0 | 7985 Hz |

One frequency change takes 246 us of register writes with the driver's bus timing and 37 us with
short delays (three writes); what remains is the 0.05-0.07 ms carrier gap of the VCO calibration.
The gaps are what widens the spectrum. MCU symbol timing came from the 48 MHz cycle counter:
no jitter seen, but that clock (internal RC) was 3400 ppm slow on one K1 and 2100 on the other, wandering by some
hundred ppm: a receiver must search for the symbol rate. The chip's modem has no such error.

Carrier: 29 s key-down drifted 0.9 Hz (radio A) and 2.2 Hz (radio B), at most 0.25 Hz in 0.5 s;
the radios were 46 Hz (0.3 ppm) apart. Level steady within 0.1 dB.

### Rates received by the SDR

Threshold: at least 90 % of 12 trials decoded, white noise added to the strong recording (2-tone
recordings carry 300 instead of 400 information bits, the radio's buffer limit; times are for 400). No
symbol errors in the strong recordings, one burst of 458 or 680 symbols per rate, except at 6000 baud (2.4 %). Normal frames through the PC's
present demodulator, same method, 20 trials: 8/20 at 46 dB-Hz, 19/20 at 47 (20/20 at 46 with a
5 kHz instead of 8 kHz channel filter, 10/20 at 45). The last column counts from 47.

Chip modem, 2-FSK (message time includes the chip's 160 preamble and sync bits, no lead-in):

| Baud | Spacing | 99 % bandwidth | 90 % at | Message | Against a normal frame |
|---|---|---|---|---|---|
| 50 | 49-67 Hz | 81-110 Hz | 23 dB-Hz | 20 s | 24 dB weaker |
| 100 | 129 Hz | 205 Hz | 26 | 10 s | 21 |
| 200 | 254 Hz | 403 Hz | 30 | 5.0 s | 17 |
| 300 | 338 Hz | 593 Hz | 31 | 3.3 s | 16 |
| 600 | 672 Hz | 1.2 kHz | 33-34 | 1.7 s | 13-14 |
| 1200 | 1341 Hz | 2.3 kHz | 37 | 0.84 s | 10 |
| 2400 | 2678 Hz | 4.3 kHz | 40 | 0.42 s | 7 |
| 4800 | 4684 Hz | 8.1 kHz | 46 | 0.21 s | 1 |
| 6000 | 4684 Hz | 7.8 kHz | not reliable | | |

Rewriting `REG_38` (fast bus), tone spacing = baud (30 Hz at 25 baud):

| Baud | 4 tones: 99 % / 90 % at / message | 2 tones: 99 % / 90 % at |
|---|---|---|
| 25 | 0.4 kHz / 21 / 18.3 s | |
| 50 | 0.7 kHz / 24 / 9.2 s | 0.5 kHz / 23 |
| 100 | 1.6 kHz / 27 / 4.6 s | 1.1 kHz / 27 |
| 200 | 3.0 kHz / 30 / 2.3 s | 1.9 kHz / 29 |
| 300 | 4.4 kHz / 32 / 1.5 s | 3.3 kHz / 31 |
| 600 | 8.0 kHz / 35 / 0.8 s | 5.5 kHz / 34 |
| 1200 | 14.6 kHz / 38 / 0.4 s | 11 kHz / 37 |
| 2400 | 22 kHz / 41 / 0.2 s | 17 kHz / 40 |
| 4800 | 29 kHz / 48 / 0.1 s | 25 kHz / 44 |

The carrier gaps make this method too wide: 2400 baud and up exceed 16 kHz (sent once each, not
used again), and from 200 baud 0.1 % of the power already lies more than 8 kHz off.

Reduced drive on the air, without added noise: 4-FSK 50 baud decoded 8/8 (weakest about 25 dB-Hz,
where normal frames need 47); chip modem 50 baud 2/2, 300 baud 3/3 at 31, 1200 baud 3/3 at 36-37,
2400 baud 3/3 at 39-40. Normal frames at the lowest four drive settings (36-42 dB-Hz): 0/24.

### What a K1 can receive

- **Direct FSK through its own modem** (`REG_58` = `0x00C1`, `REG_72` as the sender, `REG_59`
  preamble field `0x00B0`; the normal `0x0090` misses about a third at 1200 baud):
  4800, 2400 and 1200 baud with 0 errors in 240 bits, 600 most of the time, 300 with 3-9 errors,
  100 never.
- Complete Chat5R frames (40 characters, unchanged FEC and frame decoder) sent this way at 1200, 2400 and
  4800 baud arrive. Near the noise (receive amplifier off, fixed low gain), 10 frames each,
  normal frames with their 300 ms lead-in and the direct ones without any:

  | (S+N)/N from the RSSI | normal | direct 2400 | direct 4800 |
  |---|---|---|---|
  | 13 dB | 10 | 10 | 10 |
  | 10.5 dB | 10 | 10 | 10 |
  | 8 dB | 9 | 9 | 9 |
  | 7.5 dB | 3 | - | 8 |
  | 7 dB | 2 | 4 | 1 |

  So: the same range at four times the speed, not more range. 6300 baud: 1/8 on a strong signal.
  At 4800 baud a frame of 122 bytes takes 0.20 s instead of 0.81 s, plus the lead-in, which
  a protocol still needs for power save and slow receivers. Some strong 4800 baud frames were lost
  (3/4, 3/4 and 2/3, normal 4/4 and 3/3); not explained.
- **`REG_6D`**: signed frequency offset of the AFC, about 2 Hz per step, only with the AFC on;
  it follows with a time constant of about 60 ms.
- **Linear baseband at the MCU's ADC**: with `REG_47` AF mode 4 (or 5) and the AFC off
  (`REG_73<4>` = 1), PA4 carries the carrier's offset from the tuned frequency as a tone (tuned
  1000 Hz low: 958 Hz tone; both sides fold together; half amplitude at about 500 Hz). With the AFC on the tone vanishes within
  some 100 ms, which is probably why the CW app's notes say the chip cannot do this. ADC samples of
  radio B streamed over USB (`!CSCAP`) and decoded on the PC, antenna path and local noise as they are:

  | Signal at the K1 (C/N0 in that baseband) | normal frames | 4-FSK 50 baud | 4-FSK 25 baud |
  |---|---|---|---|
  | 48 dB-Hz | 5/5 | | (300 baud: 2/2) |
  | 27 (PA supply off or switches set wrong) | 0/12 | 4/4 | (300 baud: 0/2) |
  | 23 (the same, another run) | | 2/2 | |
  | 22 | | 0/2 | 2/2 |
  | 18-20 | | 0/2 | 1/2 |

  **Replaced:** the 38 dB-Hz and the gains in the next paragraph. See [Reach on the air](#reach-on-the-air-2026-12-31): 47 dB-Hz, at least 20 dB.

  Normal frames stop at (S+N)/N = 7.5 dB, about 38 dB-Hz on this scale (converted through
  the RSSI, which read 17 dB at 47-49.5 dB-Hz; +-2 dB). **Doubtful**: that level was found with the receive amplifier off, where
  PA4 is at a disadvantage (see "Weak signals with the receive amplifier off" below); 47 was measured twice without that. The gain of 50 baud between two K1s is
  therefore about 15 dB, of 25 baud about 17 dB. An on-radio decoder was not written.
- `REG_67` (RSSI): the keyed carrier at 24-27 dB-Hz read between 0 and 4 dB above idle, while idle itself
  moved by 5 dB: no use below the level where normal frames work. `REG_63` (glitch) goes to 0 and
  `REG_65` changes with a strong carrier; not measured near the noise. The narrower receive filters
  (`REG_43` = 2058 or 4048) made the chip's modem lose nearly every sync near the noise.

Not measured: fading, moving stations, real distance, a K5 (BK4819) in either role, 25 baud
through the chip's modem, 4 tones through the chip (it has two).

## Fast mode between two K1 (spec section 7), 2026-12-30

Two UV-K1 inches apart, 145.570 MHz, wide, power 1, test build with `ENABLE_C5R_FAST`,
`ENABLE_C5R_PROBE` and `ENABLE_C5R_SHIFT`. Tools: `tools/fast_test.py`, `tools/listen_cost.py`.

### Why strong 4800 baud frames were lost

The chip sometimes raises "RX FIFO almost full" twice for the same 4 words, about 1 ms apart. The
firmware then read 4 words that were not new: bytes repeated from earlier in the frame, and from
there on everything 8 bytes late. Seen directly in the raw bytes (`FC1D3340..C2FF` twice in a row)
and in the interrupt times (142, 155, 156, 168 ms after the sync at 13.3 ms per group). It happens at
1200 baud too: the clock's vernier had already met events "a whole 160/3 ms" early.

Fix: an event is ignored when that many bytes cannot have arrived since the sync. First tries with
messages of 2 to 66 characters, both directions:

| Receiver | First try |
|---|---|
| polled every 10 ms, repeated interrupts accepted (as in the study) | 20/30, 44/50 |
| read in a tight loop, repeated interrupts accepted | 27/30, 49/50, 48/50, 78/80 |
| polled every 10 ms, repeated interrupts ignored | 79/80 |
| tight loop, repeated interrupts ignored (used) | 79/80 |

In the last two rows no received frame had a wrong payload bit before error correction. The second cause was
the legacy receiver itself: after a false sync in noise it waited for a whole header, deaf for
about 0.3 s. Now the first 8 bytes decide, after 53 ms.

### Fast against legacy

> **Replaced:** the times, by [what was cut](#where-the-time-goes-in-fast-mode-and-what-was-cut-2026-12-31); and the repetition in legacy, as
> repeats stay in the mode of the message. The weak rows compare these two modes only
> ([amplifier off](#weak-signals-with-the-receive-amplifier-off)).

| | Fast | Legacy |
|---|---|---|
| Strong, 50 messages each way: first try | 100/100 | 98/100 |
| the same: delivered | 100/100 | 100/100 |
| Send command to `!MSG` at the receiver, median | 0.63 s | 1.52 s |
| Send command to `!ACK` at the sender, median | 0.85 s | 2.59 s |
| Weak (receive amplifier off, `REG_13` = 005F), drive 0C88, 25 each way: first try | 50/50 | 50/50 |
| the same, drive 0B88: first try | 25/50 | 22/50 |
| the same: delivered in the end | 48/50 | 47/50 |

So fast mode has the same range. The time includes listening before talking (0.1 to 0.45 s). A
lead-in of 20 and of 30 ms worked too (29/30 each, 40 ms 30/30); 40 ms is used.

To a K1 with the release firmware of the same day: 25/25 delivered through the repetition in legacy,
`!MSG` after 2.67 s and `!ACK` after 3.72 s (legacy: 1.64 and 2.69 s). From it: 50/50.

### What listening for fast frames costs legacy ones

Legacy CQ frames from one K1; the other switched the listening on and off (`!REG 82`) from frame to
frame. "Late": the receiver is retuned at a random moment, so it meets the carrier anywhere in the
lead-in.

| | Listening on | off |
|---|---|---|
| Strong | 49/50 | 50/50 |
| Weak, drives 0A88 and 0B88 | 23/50, 24/50 | 25/50, 26/50 |
| Late, strong | 48/50 | 45/50 |
| Late, drive 0C88 | 30/30 | 30/30 |

It started in every one of the strong and weak frames, also the weak ones, because each
transmission begins with 25 ms at the normal power. The same receiver without the fast code, half an hour
later: strong 46/50, drive 0B88 20/50, 0C88 49/50.

### Time stamps

A fast frame's sync end is known to about 1 ms from its FIFO events. Difference between the
receiver's stamp and the sender's, both directions averaged (which cancels the clocks' offset):
-1.0 ms, corrected by 1 ms in the firmware.

### Broadcasts in fast mode, 2026-12-31

Nothing repeats a CQ, so here the first try is all there is. Same bench; `tools/cq_test.py`. The test build
now also starts a transmission at the reduced drive (before, the first 25 ms at normal power told the
receiver to listen for a fast frame, which hid the next point).

- Strong signal: 466/469 and 469/469 fast CQs of 40 characters, one every 2 s for 15 minutes.
- A receiver has to notice the carrier before it listens for a fast frame. With a threshold of 10 dB above
  the idle RSSI it did not at the weakest level where legacy frames still arrive: fast 0/6, legacy 6/6.
  The threshold is now 5 dB: fast 31/40, legacy 39/40 there (signal 8 dB above idle), and 0/10 for both
  one step below. So a fast CQ reaches a little less far, about 1 to 2 dB.
- Cost for legacy frames at that level: 40/40 with the listening at 5 dB, 38/40 without any.
- False starts: none in 11 minutes on 144.930 MHz with the normal receive gain (idle RSSI within
  -1.5 and +2 dB of its median), none in 20 s on 145.570 even at 4 dB.
- Broadcast PING in fast mode: answered 11/12. Four answers in a row, 0, 30 or 100 ms apart plus the
  lead-in: 60/60 (at 0 and 30 ms only 21/40 before the receiver noticed gaps between carriers while listening).
  A legacy CQ during those 8 s: 10/10.
- Narrow channel, 10 each way: 20/20 fast (18 at the first try), 10/10 legacy. Longest message (96
  characters): 40/40 fast at the first try, wide and narrow; `!ACK` after 0.96 to 1.00 s, legacy 3.0 to 3.1 s.
- **Replaced** by a beep that [a carrier ends](#the-release-image-and-the-message-beep-again-2027-01-01):
  The message beep makes the radio deaf for 0.34 s, and a fast frame's lead-in is too short to
  survive that. Beeping 0.4 s after a fast message cost the second of two CQs in 4 to 9 of 10 cases and
  5 of 20 messages sent right after an ACK. Now it comes 1 s after the last fast message, later while the
  channel is busy: 10/10 and 20/20. A fast CQ that starts 1.0 to 1.3 s after another can still be lost.
- Two K1s restarted at the same moment, three times: each kept its COM port.

Not measured: real distance, moving stations, more than two stations.

### The message beep, 2026-12-31

> **Replaced:** the processor's beep does not disturb FAST and LEGACY, but it blocked STRD and LR. See
> [the message beep again](#the-release-image-and-the-message-beep-again-2027-01-01).

A beep of the radio chip makes the radio deaf for 0.34 s, then up to 0.1 s until the modem is switched on
again, and 0.08 s of quiet are needed before a fast frame is noticed. In a run with a frame every 0.9 to 1.6 s
that is about 20 % of the frames (calculated from recorded times). The K1 now beeps with the processor's DAC
instead (`chat5r_beep.c`), beside the receiver.

### How long to listen after a carrier appears, 2026-12-31

40-character CQs of a UV-K5, 1.2 s apart, to a K1 (power 1, inches apart), 100 and 140 ms taking turns:

| | 100 ms | 140 ms |
|---|---|---|
| Fast | 90/100 | 98/100 |
| Legacy (3.6 s apart) | 40/40 | 79/80 |

Every fast frame lost at 100 ms had been noticed 5 to 7 dB above the noise, at the very start of the sender's
power ramp, so the time ran out before the sync. With the message beep switched on 95/100, off 93/100.
A release image with 140 ms and the beep of the DAC: 48/50.

### Where the time goes in fast mode, and what was cut, 2026-12-31

A directed text of 40 characters between two K1, stamped by both radios (test builds, `!TL`), medians in ms:

| | before | now |
|---|---|---|
| command to channel free: 100 ms clear and a random slot of 0 to 350 ms, now none if clear for 500 ms | 349 | 7 |
| to carrier on (18 of it for the screen) | 47 | 47 |
| lead-in 40 ms, register writes | 48 | 48 |
| preamble, sync, frame, fill | 219 | 219 |
| text at the other computer, from the command | 682 | 337 |
| decoding | 10 | 10 |
| wait before the ACK | 30 | 10 |
| ACK on the air, with the way to the carrier | 200 | 180 |
| end of a transmission to receiving again | 26 | 10 |
| ACK at the sender's computer, from the command | 914 | 521, 546 with the lead-in below |

Lead-in of the text and of the ACK, 40 texts each in random turns, both ways, first try only: 40/40 ms: 40 texts and 40 ACKs of 40; 40/30: 40, 40;
40/20: 39, 39 of 39; 40/10: 39, 38 of 39; 30/30: 40, 38 of 40; 25/25: 40, 39 of 40; 20/20: 39, 39 of 39; before the cuts: 40, 40. So 40 ms stays
for both.

### Two units compared

Fast frames of two other K1s, recorded with the RTL-SDR: tone spacing 4078 and 4076 Hz, carriers 27 Hz
apart, bit edges 11 us rms on both, no wrong bit in 45,312 and 34,320 (`tools/fast_look.py`). The spacing is that of
data after the program's filters, which take the mean over half a bit: a calculated signal with the chip's pulse and tones
4684 Hz apart gives 4084 to 4105 Hz there. So it agrees with the 4684 Hz between steady tones above.

## Fast mode on the UV-K5 V1 (BK4819), 2026-12-31

One UV-K5 V1 and one UV-K1, inches apart, 145.570 MHz, wide, power 1. Broadcasts of 40 characters,
settings taking turns from frame to frame.

**Sending**: the K1's values work unchanged (`REG_58` = 0001, `REG_72` = C193, `REG_40` = 33C0, `REG_70`
= 00E0, `REG_2B` = 7). A ping takes 115 ms instead of 445. The K1 received 25/25 fast and 25/25 legacy.

**Receiving** needs three things of its own:

1. *Bandwidth*, `REG_58<3:1>` = 100 (`00C9`), which the datasheet gives for 2400 baud. The K1's `00C1`
   decoded none of 57 frames. Of the other codes only 101 found some syncs, and decoded none. Bits 7:6 =
   00 and 11 work, 01 and 10 do not.
2. *Bit clock 2 % fast*, `REG_72` = C572. At the sender's rate the received stream loses one bit in many
   frames and is shifted from there on; it practically never gains one. The places depend on the
   data, not on the length of a run or of the frame. Texts received (without item 3):

   | Receive rate | 0 % | +0.5 % | +2 % |
   |---|---|---|---|
   | first run | 25/43 | 24/43 | 37/43 |
   | second run | 27/50 | | 41/50 |

3. *A fresh receive chain*: `REG_30` to 0 and back when a carrier appears. A receiver that has been on for
   a while often finds no sync at all, although RSSI and noise look normal.

   | | restarted | not |
   |---|---|---|
   | Fast, strong, in one run | 50/50 | 40/50 |
   | Fast, strong, other runs | 98/100 | 85/100, 68/100 |
   | Legacy, strong | 25/25 | 25/25 |
   | Legacy near the noise (`REG_7E` = B2AE, `REG_13` = 0001) | 100/100, 99/100 | 34/100 |
   | Legacy, 2.5 and 3 kHz off frequency, both sides | 24/24 | 21/24 |
   | Squelch opens, after the carrier is seen (median) | 72 ms | 42 ms |

   In the legacy rows "restarted" means listening for fast frames, which includes the restart, and "not"
   no listening. 100/100 is with `FAST_RISE` 10, 99/100 with 20. Idle RSSI and noise stay the same through
   a restart, also with the reduced gain. This is probably also why a K5 misses the first frame after
   a long silence (see the shared clock's measurements).

Repeated FIFO interrupts (above) happen here too: 5 were ignored in 486 frames.

Without effect, 17 to 50 frames each: frequency control off, a narrower IF filter, a lead-in of 10, 20 or
30 ms instead of 40, a squelch that stays closed, starting the modem 10 to 40 ms later. Worse, without
the restart: a lead-in of 80 ms or more, 800 Hz off frequency.

**Messages with ACK**, 15 each way, all delivered: first try 15 (K1 to K5) and 14 (K5 to K1); text after 0.71
and 0.54 s, ACK after 0.88 and 0.86 s (medians). Legacy, 25 each way: text after 1.55, ACK after 2.6 s.

Not measured: fast near the noise with the final settings, a narrow channel, real distance, two K5s,
the K5 without the tight loop.

**It depends on the UV-K1.** All numbers above are with one UV-K1 (B). A second one (A), on another place of the
bench, loses about half of its fast frames at this K5, and only there. With the same release firmware on both the
K5 received 34/60 from A and 59/60 from B. Then, with a test build on B and the K5 (no message beep), each radio
sent 50 fast broadcasts, taking turns, 2 s of silence before each:

| Sender | at A | at B | at the K5 |
|---|---|---|---|
| UV-K1 A | | 48/50 | **27/50** |
| UV-K1 B | 50/50 | | 49/50 |
| UV-K5 | 49/50 | 49/50 | |

In other runs of the same day the K5 received 40 to 88 % of A's fast frames, B's 93 to 100 %. Legacy frames
of both arrive (79/80, lead-in 200 and 300 ms). About half of the lost frames have no sync, in the other half one
bit is missing soon after it. Release firmware on both ends, messages with ACK, 3 s apart: fast at the
first try 18/25 (A to K5) and 11/25 (K5 to A), all delivered.

What it is not:

- *The bits.* B sent the exact bytes of A's frames: 92/94 received, among them 13 of 13 that the K5 had just
  lost from A (36/50 in that run).
- *The signal, as far as an RTL-SDR shows.* Tones, clock, edges, level and start of lost and received
  frames are the same; no wrong bit in 44 frames.
- *Level.* B at three power steps 84/84, as strong as A. With the K5's gain reduced until A was at 92 instead of 315
  (`REG_67`): A 28/40, B 39/40.
- *The moment of the receive chain's restart.* In one run B 21/30 without, 30/30 and 29/30 with it 10 and 20 ms
  later; A 15/30 without, 17/30 and 18/30 with it.
- *The K5's settings*: tuning -1200 to +1200 Hz, receive rate +2 to +4 %, frequency control, audio filters, IF
  filter, AGC, a listening time of 100 to 180 ms. None got A above its usual spread.
- *The lead-in.* B with 40 and 20 ms 28/30 each, 10 ms 25/30, 0 ms 23/30, 0 ms and 40 more preamble bytes 24/30.

**It depends on the lead-in, like a wave.** Later the same day: a third UV-K1 (C), test firmware, same K5 settings, 12
frames each, in random turns:

| Lead-in, ms | 20 | 25 | 30 | 35 | 40 | 45 | 50 | 55 | 60 | 65 | 70 | 75 | 80 | 85 | 90 | 95 | 100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Received of 12 | 11 | 12 | 12 | 10 | 10 | 8 | 10 | 9 | 11 | 12 | 12 | 12 | 8 | 7 | 2 | 2 | 0 |

The bad range moves with the sender's firmware: with another image of the same UV-K1 40 ms was good (47/48) and 50 ms
bad (37/48). So the difference between A and B is probably where 40 ms falls on this wave, not the unit.
With the preamble itself as the sync word the chip shows its raw bits: at 70 ms all clean; at 100 ms the bits are
stretched from about 10 ms after its sync on; at 45 ms it found nothing in 5 of 10 frames. Not the cause, each compared in
turns: the squelch opening with its register writes (logged; 28/40 with, 27/40 and 31/40 without), reading a
register every 10 ms. Starting the modem 15 to 60 ms later was no cure (16 to 24 of 25 against 21 of 25). Whether
the chip raised an interrupt for the lost frames was not looked at.

**Outcome**: the cause inside the chip was not found. The UV-K5's firmware has no fast mode any more. It keeps what
helped legacy frames: the restart of the receive chain, ignoring repeated FIFO interrupts, and listening again
at once after a false sync.
Against the firmware with fast mode, in alternating blocks near the noise: 50/50 each; 6 dB weaker 10/24 against 6/24.

## Long range with 8 tones between two K1 (spec section 8), 2026-12-31

Two UV-K1 inches apart, 145.570 MHz, wide, power 1, test builds with `ENABLE_C5R_LR`. The receiver samples
PA4 at 20.5 kHz (AF mode 4, frequency control and audio filters off) and decodes in the main loop
(`core/c5r_lr.c`). Tools: `tools/lr_test.py`, `tools/lr_air.py`.

### All three speeds at once

CQ texts of 40 characters, the receiver with and without the long-range decoder running, taking turns:

| | LEGACY without, with | FAST without, with | LR |
|---|---|---|---|
| Strong | 20/20, 19/20 | 20/20, 20/20 | 2/2 |
| Weakest level at which LEGACY still works (receive amplifier off, `REG_13` = 001F, drive 0C80; LR is at a disadvantage there, see the next section) | 39/40, 38/40 | 26/40, 24/40 | 5/5 |

So nothing has to give way. The decoder takes about 30 % of the processor.

### Weak signals with the receive amplifier off

Two radios inches apart are hard to make weak for each other. Switching off one's receive amplifier (`!CSLNA 0`) does it, but
then the decoders on PA4 (LR, STRD) get less than the chip's own modem (LEGACY, FAST): what the ADC sees is mostly its own noise.

| Receive amplifier, `REG_13` | Peak to peak in 3 ms of noise, ADC steps |
|---|---|
| on, automatic | 45 to 335 |
| on, 01DF / 00DF / 005F / 001F / 0007 | 70 to 78 / 57 to 64 / 31 to 38 / 33 / 22 to 25 |
| off, or only its supply on | 7 to 10, whatever the audio gain `REG_48` |

LEGACY still got 48 of 50 through where LR measured 36 dB-Hz on PA4, though it needs about 47: the chip hears about 10 dB more then.
So with the amplifier off LR and STRD may be compared with each other, and LEGACY with FAST, but not one pair with the other. What
this means for the numbers in this file:

- LEGACY and FAST need about 47, LR works at 25.4 to 29 ("Reach on the air"): measured with the amplifier on, not touched. So is 47 from the SDR.
- "At least 20 dB" between LR and LEGACY: the same, not touched.
- FAST against LEGACY at weak levels (amplifier off): both through the chip, not touched; the level itself is not known.
- LR 5/5 at the weakest level of LEGACY (amplifier off): LR was at a disadvantage, its result can only get better.
- LEGACY at "about 38 dB-Hz" on the PA4 scale: touched, too low. 47 is the number to use.

### Sensitivity in simulation

The integer decoder on simulated ADC samples; 52 bytes are 40 characters to a station without compression, 8.0 s on air.
C/N0 of the real signal on PA4, where both sides of the channel fold together:

| C/N0, dB-Hz | 22 | 23 | 24 | 25 and up |
|---|---|---|---|---|
| Steady | 4/60 | 52/60 | 60/60 | 60/60 up to 70 |
| Carrier up to 200 Hz off, symbol clock 0.34 % off | | 46/60 | 60/60 | 60/60 |

Fading of 1 Hz: 33/60 at 26, 43/60 at 28, 55/60 at 30, 58/60 at 32, 60/60 at 34. ACK (17 bytes): 54/60 at 23, 60/60 at 24. The longest
message (105 bytes, 15.1 s): 58/60 at 24.

A false start is recognized by the length field (best match over the sum of the soft bits: at least 0.71
for real starts at 23 dB-Hz, at most 0.64 in 121 false ones; limit 0.65) or by 2 s of symbols in which the
strongest tone does not stand out (1.84 times the mean in noise, at least 2.08 at 23 dB-Hz; limit 1.9).

### STRD, 2400 baud decoded by the processor: simulation, 2026-12-31

`core/c5r_strd.c` on simulated ADC samples (`tools/strd_sim.py`), with the pulse shape measured on the chip's modem; on
the air: next section. 2-FSK of the carrier, tone spacing 1200 Hz (a quarter turn per bit), 3200 Hz above the channel's
centre; K = 7 rate 1/2 code of long range. C/N0 of the real signal on PA4; on that scale LEGACY gets 95 % at about 47
(45 to 49, between two K1s on the air).

| C/N0, dB-Hz: messages received, % | 33 | 34 | 35 | 36 | 37 | 38 | 40 | 44 | 48 |
|---|---|---|---|---|---|---|---|---|---|
| 40 characters (52 bytes) | 41 | 84 | 96 | 100 | 100 | 100 | 100 | 100 | 100 |
| Carrier 300 Hz off, clock 0.45 % off | 7 | 44 | 81 | 94 | 97 | 99 | 100 | 100 | 100 |
| Fading 0.7 Hz (walking) | 30 | 37 | 43 | 51 | 58 | 64 | 74 | 89 | 95 |
| Fading 6.5 Hz (driving) | 4 | 9 | 16 | 26 | 36 | 47 | 66 | 87 | 94 |
| ACK (17 bytes) | 61 | 88 | 97 | 100 | 100 | 100 | 100 | 100 | 100 |

Choice of the signal, floating point, sync known: 90 % at about 33.5 (spacing 1200 Hz, phase followed), 39.5 (2640 Hz, tones
compared by strength); the Golay frame of section 2 with soft decisions 1 to 1.5 dB worse in both. The phase has to be
steady for that: carriers between two K1s on PA4 scatter by 4 to 6 degrees, the same over 20 and 100 ms.

### STRD between two UV-K1s on the air, 2027-01-01

Side by side on the bench, lowest power, receive amplifier on, the speeds taking turns. "Strong": 48.6 to 50 dB-Hz as shown, the top of the scale.

| | STRD | FAST | LEGACY | LR |
|---|---|---|---|---|
| Strong, CQ of 21 characters received, both directions | 200 of 200 | | | |
| Strong, to the other station, received and acknowledged | 100 of 100 | 100 of 100 | 100 of 100 | 10 of 10 |
| median until the text is there / until the ACK, s | 0.59 / 0.85 | 0.41 / 0.62 | 1.5 / 2.6 | 7.6 / 11.3 |
| 47 to 49 dB-Hz, received | 150 of 150 | 128 of 150 | 149 of 150 | 30 of 30 |
| Same, this receiver's STRD decoder off | | 83 of 100 | 99 of 100 | |
| and on | | 84 of 100 | 100 of 100 | |

Times include waiting for the channel; on a quiet one the STRD text takes 0.46 s (CQ, 90 % within 0.51 s). Header times set by STRD, FAST and LEGACY
agree within 1 ms. Weaker signals have to come from a distance: see the amplifier-off note above.

The stations' sampling clocks were 0.3 to 0.5 % apart from nominal; replacing that by the exact rate changed nothing.

### TIME every 3 minutes and a computer's time: simulation, 2027-01-01

`core/test/time_sim.c`: the real link layer in two to six stations, oscillators up to 4100 ppm off (as the clocks of the
radios above) and wandering by up to 15 ppm in an hour, stamping errors, transmissions that collide or find the channel busy. Three hours each, without a chat message; the largest difference between any two
stations' clocks after the first 20 minutes.

| Stations | 0 % lost: clocks apart, transmissions and seconds on air per hour, all together | 50 % lost |
|---|---|---|
| 2 | 10 ms, 23, 3.9 s | 12 ms, 37, 5.7 s |
| 4 | 16 ms, 31, 5.5 s | 38 ms, 58, 9.3 s |
| 6 | 31 ms, 35, 6.5 s | 79 ms, 76, 12.4 s |

With a computer at one station, up to 30 % lost: all within 23 ms of each other and 20 ms of the computer. A computer 30 s behind everybody is followed after
its first TIME. Until the oscillator of its station is known, the first 2 minutes, up to 125 ms.

The source's TIMEs at low power (spec 4.1), everything else at full power: a source with a computer 30 s behind, one station near it, two far ones that hear
its messages but not its TIMEs. Oscillators at random up to 4000 ppm off, 60 runs of two hours after 20 minutes (`time_sim far 60`). Largest error
in the run, half of the runs / 90 %, ms:

| | The near two from the computer | The far two from each other | TIMEs per hour: source, near, far, far |
|---|---|---|---|
| Near and far ones do not hear each other, no chat: no computer | | 11 / 14 | 8, 17, 10, 10 |
| TIMEs at full power | 11 / 13 | 10 / 12 | 22, 7, 5, 5 |
| TIMEs at low power | 11 / 15 | 10 / 14 | 28, 6, 12, 12 |
| Same with a CQ every 2 minutes, low power | 10 / 12 | 10 / 13 | 31, 4, 9, 8 |
| The near one hears the far ones, no chat: no computer | | 11 / 15 | 7, 7, 7, 7 |
| TIMEs at full power | 11 / 15 | 11 / 13 | 22, 4, 4, 4 |
| TIMEs at low power | 11 / 14 | 11 / 13 | 24, 19, 15, 15 |
| Same with a CQ every 2 minutes, low power | 13 / 18 | 12 / 18 | 11, 16, 8, 8 |

With the header time left in the source's messages, the far two were 250 to 530 ms apart in one run of ten.

### Strong long-range signal or voice?

A signal opens the squelch before the start of a long-range message is recognized (0.35 s). The speaker waits as long as the signal
may be one (`c5r_lr_hold`): the strongest 20 Hz lie within 440 Hz of the tones' centre in every 25 ms window but one of the last 50 ms (87 ms
after 90 ms; what is left of the ADC's mean at 0 Hz does not count), they and their neighbours have at least 15 % of the power on average (12 % in the first 30 ms), and they moved by 340 Hz at most.
From 90 ms on they must also have moved by 140 Hz or more in the last 87 ms, at some moment of the last 40 ms.

| Signal (simulation, decoder's own windows) | Strongest tone in the range, % of the windows | its part of the power there, % (5th, 50th, 95th percentile) |
|---|---|---|
| LR, 32 / 36 / 50 dB-Hz | 100 | 18, 34, 50 / 27, 48, 67 / 39, 67, 89 |
| Speech on the channel, up to 300 Hz off | 9 to 33 | 6 to 7, 9 to 12, 17 to 21 |
| CTCSS / DCS | 13 / 27 | 10, 16, 26 / 17, 41, 79 |
| Plain carrier, fast, STRD | 1 to 20 | up to 15 |
| Legacy | 96 | 8, 12, 20 |
| Carrier 1 to 1.75 kHz off, with speech | 91 to 99 | 12 to 14, 62 to 73, 85 to 89 |

Until 2026-12-31 the share of the power between 1000 and 1880 Hz decided (limit 60 %). Below about 40 dB-Hz noise kept it under the limit
in LR messages too, and near the end of the sync their tones jump too little for the old condition with some message lengths. Messages lost
by the speaker opening, 768 of every length for each level: old rule 234 at 32 dB-Hz, 62 at 34, 40 at 36, 0 at 50; new rule 3, 0, 0, 0 (simulation).
A steady signal opens the squelch only from about 42 dB-Hz on, so this matters for signals that swing. Squelch taken as open all the time,
random lengths, 300 messages each, lost with the old and the new rule (simulation): swings of 10 Hz at 42 53 and 15 %, at 44 27 and 7 %, at 46 13 and 3 %; of 1 Hz at 42 28 and 18 %, at 44 22 and 12 %, at 46 18 and 13 %.

On the air between two K1s, the rules taking turns, CQs of random length. Levels below 44 dB-Hz only with the receive amplifier off: the signal is
then 2 to 4 ADC steps high, the squelch opens about 10 dB too early, and disturbances inside the radio count, so this is worse than real use
(first row: before one window was allowed to differ):

| C/N0 by the decoder, dB-Hz | squelch | old rule | new rule |
|---|---|---|---|
| 24.5 / 25 / 27 (squelch closed) | 3 | 20/20, 20/20, 16/20 | 20/20, 20/20, 19/20 |
| 32 | 3 | 3/20 | 12/20 |
| 33 | 3 | 3/20 | 16/20 |
| 36.5 | 3 | 16/20 | 13/20 |
| 41 | 3 | 15/20 | 19/20 |
| 35 | 1 | 13/20 | 17/20 |
| 32.5 | 6 | 1/20 | 11/20 |
| 36.7 | 6 | 15/20 | 18/20 |
| 48 and 50 (amplifier on) | 3 | 12/12 | 12/12 |

Delay of the speaker for speech (two synthetic voices, 2.5 and 4.5 kHz deviation, 36 to 60 dB-Hz, 600 cases per offset), old and new rule:

| Carrier off by | half of the cases, ms | 99 %, ms | longest, ms | over 100 ms, % | over 450 ms, of 600 |
|---|---|---|---|---|---|
| 0 Hz | 0, 0 | 30, 50 | 60, 100 | 0.0, 0.0 | 0, 0 |
| 1000 Hz | 90, 90 | 90, 100 | 180, 180 | 0.7, 0.7 | 0, 0 |
| 1125 Hz | 90, 90 | 100, 90 | 160, 180 | 0.8, 0.8 | 0, 0 |
| 1250 Hz | 90, 90 | 110, 150 | 140, 200 | 1.7, 2.3 | 0, 0 |
| 1375 Hz | 90, 90 | 150, 450 | 450, 710 | 2.0, 4.0 | 0, 1 |
| 1500 Hz | 90, 90 | 161, 400 | 620, 620 | 5.2, 3.8 | 2, 2 |
| 1625 Hz | 90, 90 | 170, 230 | 440, 440 | 4.5, 2.8 | 0, 0 |
| 1750 Hz | 90, 90 | 160, 140 | 250, 220 | 4.8, 2.3 | 0, 0 |
| -1000 Hz | 90, 90 | 140, 110 | 170, 310 | 3.3, 1.3 | 0, 0 |
| -1250 Hz | 90, 90 | 140, 160 | 200, 250 | 4.2, 3.0 | 0, 0 |
| -1500 Hz | 90, 90 | 210, 230 | 650, 650 | 4.5, 3.0 | 2, 2 |
| -1750 Hz | 90, 90 | 100, 90 | 450, 450 | 0.8, 1.0 | 0, 0 |

All offsets from 1 kHz on together: over 100 ms 3.0 % before, 2.3 % now; over 450 ms 4 and 5 of 6600, all near 1.4 to 1.5 kHz.

A steady carrier 1.25 to 1.5 kHz off also passed for the start of a message, through its side lobes, and the receiver
stayed with it for up to 15 s. Now a tone that clearly stands out must be the expected one in at least 10 of the 12 sync symbols;
the sensitivity is the same.

### Reach on the air, 2026-12-31

145.570 MHz, 40-character CQs, the sender's drive reduced, the receiver at its normal gain or a little below. C/N0 as the
decoder itself measures it (how far the strongest tone stands out, calibrated in simulation):

| C/N0, dB-Hz | LEGACY | FAST | LR |
|---|---|---|---|
| 49 | 20/20 | 17/20 | 4/4 |
| 47 | 16/20 | 16/20 | 4/4 |
| 44 to 45 | 33/40 | 33/40 | 8/8 |
| 29 | 0/20 | 0/20 | 22/22 |
| 25.4 to 27.4 | | | 48/48 |
| about 18 | | | 0/43 |

So at least 20 dB more, 23 dB with the limit from the simulation. Strong: 20/20 texts of 40 characters with ACK, 11.5 s from the
command to the ACK; 5/5 with 100 characters, 15.2 s; CQ 12/12; broadcast PING 8 of 10 answers.

**Too low at the top:** the decoder's C/N0 levels off below 50. Where it says 44 to 47, the signal strength says about 51, see the next section.

### Between two rooms with reduced drive, 2027-01-02

Radio A in the basement, radio B on a desk upstairs, both on a cable. 145.570 MHz, 40-character CQs without repeats, each counted by the
receiver's own lines. Test images on the rc8 code; 1345 messages in 75 minutes, no lost link. Each setting's level was measured again in every round.

Two scales. STRD, LR: C/N0 from the LR decoder, good up to about 42. LEGACY, FAST: how far `REG_67` rises above idle, turned into S/N, plus 38.5 dB;
that number comes from a level at which both scales work (39.5 dB-Hz, 10 messages; single ones gave 37 to 39). So LEGACY and FAST against STRD and LR are uncertain by 1 to 2 dB.
At normal drive the signal was 40 (B to A) and 43 to 45 dB (A to B) above the noise, roughly 80 dB-Hz.

| Scale | C/N0, dB-Hz | Received |
|---|---|---|
| STRD, B to A | 39.4 / 35.2 / 33.3 / 32.8 / 30.8 | 13 of 13 / 24 of 26 / 10 of 18 / 13 of 35 / 0 of 27 |
| STRD, A to B | 47 / 33.9 / 32.5 / 31.7 | 13 of 13 / 17 of 26 / 0 of 18 / 0 of 27 |
| LR, A to B | 24.4 / 23.4 / below | 22 of 22 / 10 of 22 / 2 of 18 |
| LR, B to A | 26.3 and more | 79 of 79 |
| LEGACY, B to A | 56 / 51.5 / 48.5 / 45.6 / 44.2 / 40.3 | 14 of 14 / 32 of 34 / 26 of 32 / 11 of 32 / 8 of 32 / 0 of 9 |
| LEGACY, A to B | 56 / 50.8 / 45.5 | 16 of 16 / 32 of 34 / 10 of 43 |
| FAST, B to A | normal drive / 56 / 51.5 / 48.5 / 45.6 / 44.2 | 10 of 10 / 19 of 21 / 28 of 36 / 17 of 21 / 16 of 21 / 2 of 21 |
| FAST, A to B | normal drive / 56 / 50.8 / 45.5 | 10 of 10 / 20 of 24 / 35 of 36 / 22 of 24 |

| Both directions, fitted | Half at (95 %) | 90 % at (95 %) |
|---|---|---|
| STRD | 33.6 (33.4 to 34.0) | 35.3 (34.8 to 36.0) |
| LR | about 23.4, rather less: a lost message shows no level | 24.1 (23.8 to 24.7) |
| LEGACY | 46.6 (46.0 to 47.1) | 50.1 (49.1 to 51.1) |
| FAST | about 45 | not reached between 48 and 56 dB-Hz: 119 of 138 |

- The drive has no step between 39 and 44 dB-Hz. The LEGACY and FAST levels 40 to 49 and 56 were made with the receive amplifier off.
- The receive gain (`REG_13`) changed nothing in S/N with the amplifier on: the noise comes from the antenna.
- **FAST is not heard for a while after the noise has risen**: the receiver listens for a fast frame when a carrier stands 5 dB above its idle level, and that
  level climbs only 6 dB a second. After switching the amplifier on (64 dB) no FAST message arrived for 10 s, 0 of 17, LEGACY at the same levels did. Those
  FAST counts are left out above. Not tested: how often noise rises like that in use.
- Not tested: fading, moving stations, other message lengths, the release image.

## The radio chip's crystal as the UV-K1's clock, 2027-01-01

The processor has only its RC oscillator. It is 0.1 to 0.44 % slow, and the rate jumps by about 100 ppm from one second to the
next, at times by 500 (`tools/xtal_probe.py`; the chip's tone and the USB frames show the same jumps, correlation 0.98). One K1 indoors against
the USB frames, 107 minutes: -1122 ppm on average, -1421 to -892 in windows of 60 s. With the rate of the last 5 minutes held the clock was 100 ms off after
7 minutes at the earliest and 16 in the median, and up to 788 ms after an hour.

- Tone 1 of the BK4829 (`REG_70<15>`, `REG_71`) comes out on PA4 with `REG_47` = `0x6242` (audio output 2, "tone out for RX") while the receiver
  runs: amplitude 67 steps at 500 Hz and gain 28, noise 1 step, clean 0.7 ms after switching. At 100 Hz it is too weak.
- **Its phase goes on while the output carries something else**: 100 looks 3 s apart fitted one frequency, 3.8 ppm from the PC's crystal. So its periods can
  be counted with short looks. The count is safe while the forecast is less than half a period (1 ms) wrong; the largest surprise
  with a look every second was 0.3 to 0.4 ms.
- The tone in other audio outputs with the generator on, averaged in phase over 250 captures: 0.44 steps in FM voice (error of the mean 0.56), 0.14 in the
  baseband that long range and STRD use (0.27).
- After a break the last rate goes on. Error after a gap, same log, median / 95 % / largest: 60 s 4 / 11 / 20 ms, 180 s 15 / 42 / 67, 300 s 27 / 71 / 121, 600 s 67 / 155 /
  241, 1800 s 209 / 490 / 744.

### What the looks cost, 2027-01-01

Two UV-K1s on 145.570 MHz, CQs of 40 characters, looks and no looks in random turns from message to message, **ten looks a second** instead of one,
so that a loss shows ten times as large. Weak: receive amplifier off.

| | with looks | without | 95 % range of the difference |
|---|---|---|---|
| STRD weak, the decoders hear the tone (first version) | 96/150 | 142/150 | -39 to -22 % |
| STRD weak, the decoders get silence | 637/660 | 652/660 | -3.9 to -0.6 % |
| FAST weak | 223/260 | 215/260 | -3 to +9 % |
| LEGACY weak | 257/260 | 254/260 | -1 to +4 % |
| LR weak, 29 to 32 dB-Hz | 100/100 | 99/100 | -2 to +4 % |
| STRD strong, amplifier on | 150/150 | 150/150 | -1 to +1 % |
| FAST strong | 150/150 | 150/150 | -1 to +1 % |
| LEGACY strong | 147/150 | 148/150 | -4 to +3 % |

With one look a second that is 0.2 % of the weak STRD messages, 0.4 % at most. The first version lost every message whose sync a look met: with the
amplifier off the receiver's noise is 8 steps and the tone 67. (With the amplifier on the noise is 118, and in the simulation the tone costs next to nothing.)
Now the decoders get a constant level for three halves of the sample buffer, 4.7 ms. In the simulation with such a gap in the sync of every message 1871 of
2000 arrived against 1883 at 38 dB-Hz, 1663 against 1703 at 36.

On the air nothing of the tone: `REG_70` is 0 in every voice transmission, with roger beep, CTCSS, DCS, DTMF and scrambler too (1750 Hz sets its own tone),
and the SDR sees nothing at 500 Hz above the noise of the demodulated signal, about 50 Hz of deviation, against 3900 Hz for the 1750 Hz tone. FAST, STRD, LR and LEGACY
have the same level and length. The chip's VOX detector with its threshold just above the noise did not respond to 20 looks a second (19834 readings).

**Clock under traffic** (same counts, against the USB frames): with a message every 2 s the clock gained or lost less than 25 ms in 13 to 34 minutes. With 200 LR messages in
23 minutes it gained 86 ms, 0.37 ms a message (standard error 0.07). That is the rate held while no look is possible, not the new start of
the tone after a message: 3247 short messages with as many new starts cost about 0.01 ms each, and the gain in the LR count was the same for each second of a
message (56 +- 22 ppm) and of the pauses without looks that the test made itself (52 +- 20 ppm). Why the rate held was too high in that count and not in the others is open.

**For a later version: say the time after a long break.** A radio that could not look for minutes (an app, long voice) is off by the error of the rate
it held: after 10 minutes 67 ms in the median, 241 at most. Simulation (`core/test/time_sim.c`, `BREAK=160`, crystals 5 ppm off, 2 to 6 stations, every 20 minutes one of them
up to 160 ms off): share of the time in which stations are more than 100 ms apart

| TIME every | nothing lost: as it is | nothing lost: the radio says its time after the break | 30 % lost: as it is | 30 % lost: says its time |
|---|---|---|---|---|
| 3 minutes | 2.2 to 3.3 % | 0.03 to 0.05 % | 3.5 to 12 % | 1.9 to 2.5 % |
| 6 minutes | 4.7 to 6.6 % | 0.04 to 0.06 % | 9.3 to 10 % | 3.1 to 3.6 % |
| 10 minutes | 13 to 18 % | 0.04 to 0.05 % | 13 to 18 % | 4.7 to 12 % |

Without breaks 6 minutes are as good as 3 (19 and 22 ms apart at most, up to half of the frames lost). From 6 minutes at 10 ppm and from 8 minutes at 5 ppm on, the lower SSID of two computers
no longer wins, because a computer's setting expires after 10.5 minutes.

### Joint version on two UV-K1s, 2027-01-01

145.570 MHz, power 1, test builds of the release candidate (probe functions in, some menus and scan extras out).

| Test | Result |
|---|---|
| One radio, 59 minutes without traffic and TIMEs, against the USB frames | 12 ms off at the end, a steady 3.3 ppm, never more than 1.0 ms from that line |
| Two radios side by side without traffic and TIMEs, 26 minutes, both against the same USB clock | never more than 1.6 ms apart |
| Two radios, an hour without chat, a TIME every 3 minutes | shared clocks at most 3 ms apart, median 1; 21 TIMEs in the hour (8 and 13) |
| A computer sets the time of day of one radio 21.6 s back | the other one has it 3 s later, 1 ms apart; in the next 20 minutes at most 11 ms apart and 9 ms from the computer |
| Two large apps (AF Spectro, APRS RX) started and left four times while the other radio sends in all speeds, twice with USB traffic | each time STRD, FAST, LEGACY 5/5, LR 2/2, 5/5 ACKs; callsign, channel and settings memory unchanged; clocks at most 27 ms apart |
| An hour at power 7 with a program asking over USB 9 times a second, 20 short texts | all 20 texts received; each one ended the USB link once, which came back by itself (usable again within 12 s, once without a new link); none of the 23 TIMEs the SDR saw ended it, they went out at low power, 9 dB below the texts on the SDR; power 7 stayed set |
| Receiver with CTCSS 100 Hz, with DCS 023 and without, voice carrier without a tone, with CTCSS, with DCS, four times each | speaker right 36/36, open 0.16–0.25 s (CTCSS), 0.28–0.38 s (DCS), 0.09–0.14 s (no tone) after the command to send |
| Chat with each of the three squelch settings | STRD 10/10, FAST 10/10, LEGACY 10/10, LR 2/2 each time |

### The release image, and the message beep again, 2027-01-01

The release image on two UV-K1s, 145.570 MHz, power 1. (That image started in FAST; the release starts in STRD, and nothing else differs.) The test images of the joint test do not beep for messages, so only this
run showed it: the beep holds the pin where STRD and long range are heard, 0.30 to 0.57 s after every message. CQs, each sent the given time after
the last one was shown, both ways:

| | STRD, pause 0.4 s | LR, pause 0.4 s |
|---|---|---|
| beep as it was | 31/60, every second one lost | 5/8 |
| `BEEP` off | 60/60 | 20/20 |
| a carrier ends the beep | 60/60 | 20/20 |

With that fix and `BEEP` on: STRD 420/420 (30 each way at 0.2, 0.3, 0.4, 0.5, 0.6, 0.8 and 1.2 s), LR 80/80 (10 each way at 0.3 to 0.6 s), FAST 80/80.
20 texts with ACK each way in STRD, FAST and LEGACY and 5 in LR: all shown, all confirmed, no repeat needed in STRD and FAST.

- The sync of a STRD message ends 47 to 63 ms after the beep has stopped and is 27 ms long, so the receiver has at least 20 ms before it.
- Long range looked for a sync only after 12 whole symbols; the 10 to 20 ms lost to the beep were enough to miss it (34/60 at 0.3 to 0.5 s, 60/60 without that rule).
- A signal 1 to 2 dB above the limit of STRD (test images, receive amplifier off), pause 0.4 s: 231/240 with the beep, 115/120 without.
  Before the speaker decision waited 100 ms after a stopped beep it was 62/90: with nothing heard yet the signal passed for voice.
- A voice carrier that begins during the beep opens the speaker after 0.17 s instead of 0.13 s (16 each).
- Typing in the chat meanwhile: STRD 80/80, FAST 38/40, without keys 80/80 and 40/40. LR 35/60, without keys 60/60: a key pressed
  0.1 to 0.45 s after the command to send, while the sync arrives, costs the message in 19 of 40 cases; before and after that none of 30. Valid keys
  make no sound in the chat.
- Radios switched on apart kept shared clocks 230 s apart through chat (spec 4.1, known limit).

### Why typing cost LR messages, 2027-01-01

Cause and fix were found by calculation: the real decoder in an ARM emulator, in a model of the main loop (samples arriving, 20 ms for each screen).
The radio confirmed them (end of this section).
From the squelch's opening to the end of the length field (about 0.05 to 0.7 s after the carrier) the processor has three things to do at once: the
search, which goes on because part of a strong sync matches before its end; the length field; and the decision between voice and message, which takes
another six spectra each time. The ring holds 90 ms. With a key's screen on top the length field waits too long, the message is given up, and 0.4 s
after the squelch opened the speaker gets the signal, as the radio showed (430 to 480 ms).

- The length field was found with the same code word computed 48 times: 36 ms in one piece by the emulator's count, more on the radio. Computed once it
  is 10 ms, with the same result in 300000 random cases.
- While more than 110 samples wait, the decision is put off: the decoder first.

Messages received in the model, 10 each, screens at 40, 130, 220, 310, 400 and 550 ms after the carrier; "load" scales the emulator's cycles and is not
known exactly. 1.1 is where the old code behaves as on the radio (nothing lost without keys):

| | load 1.1 | 1.2 | 1.3 |
|---|---|---|---|
| before, no key | 10/10 | 7/10 | 4/10 |
| before, with a key | 43/60 | 36/60 | 8/60 |
| now, no key | 10/10 | 10/10 | 10/10 |
| now, with a key | 60/60 | 52/60 | 38/60 |

Voice and carriers in the same model: the speaker opens as before without a key, and 0.01 to 0.05 s later (median) if a key is pressed just then.

On two UV-K1s, 145.570 MHz, power 1, a release image with the fix on the receiver, keys pressed in its chat:

| | before | with the fix |
|---|---|---|
| LR `CQ`, one key 0.1 to 0.45 s after the command to send | 21/40 | 28/28 |
| the same at all times from 0.05 to 0.75 s | | 56/56 |
| LR `CQ`, keys at random all the time | 35/60 | 30/30 |
| LR to the station with ACK, keys at random all the time | | 20/20, all at the first try |
| STRD `CQ`, keys at random all the time | 80/80 | 30/30 |
| FAST `CQ`, keys at random all the time | 38/40 | 28/30 |

Without keys everything arrived (LR 37/37, STRD and FAST 30/30 each). Only complete rounds are counted: three runs broke off because the sender's USB link
ended, at power 1, during about ten minutes of LR; it came back by itself, and in the 90 messages after that it stayed. Cause unknown.

## Fast data for files: 9600 symbols a second with the processor as the modem, 2027-01-01

An experiment (fw-k1 `ENABLE_C5R_WAVE` and `ENABLE_C5R_DATA`, `core/c5r_wave*.c`, `tools/fm_*.py`), not in a release. Two UV-K1s side by side, 145.570 MHz,
power 1, strong signal.

**Sending.** Both tone generators of the radio chip stand still, a quarter of a turn apart, so each one only shifts the carrier; the processor sets how far by
writing their gains (REG_70) three times in each 39.4 µs of the chip. The method is that of Paxon-Modem (Apache-2.0).

- The modulator's gain rises for about 250 ms after the chip has started: the lead-in has to be 350 ms.
- With the generators at 87 and 357 degrees up and down differ by less than 1 %, the same after every start, on both radios.
- The chip takes a new gain 26 MHz / 1024 = 25391 times a second.

**Width**, seen by the SDR, roll-off 0.5:

| Signal, 9600 symbols a second | 99 % of the power within |
|---|---|
| 2 levels, ±4.0 kHz | 15.6 kHz |
| 4 levels, ±4.8 kHz | 15.1 to 15.7 kHz |
| 8 levels, ±4.8 kHz | 13.9 to 14.3 kHz |

47 CFR 97.307(f)(5) allows 19.6 kilobauds and 20 kHz here. Bandwidth is defined in 97.3(a)(8): what lies outside must be at least 26 dB below the power within. By
that measure 4 levels take 17.9 and 18.5 kHz (two radios, SDR; simulated 18.3), 2 levels 18.1. The 99 % above are not the legal measure.

What a receiver on a neighbouring channel gets of it, against one on the same channel (4 levels; the SDR shows at most 34 to 46 dB, so the last two columns are limits):

| Receiver | 12.5 kHz away | 15 kHz | 20 kHz | 25 kHz |
|---|---|---|---|---|
| 16 kHz wide (wide FM) | -11 dB | -20 to -21 | -34 to -42; simulated -41 | below -37; simulated -53 |
| 12.5 kHz wide | -17 to -18 dB | -27 to -28 | -35 to -49; simulated -48 | below -39; simulated -54 |

So it belongs on a channel of its own, 25 kHz from the next ones. A strong station nearby is heard on channels 15 kHz away, and can be 20 kHz away.

**Receiving.** The processor samples the FM output (PA4) 4 times a symbol; an equaliser of 13 half-symbol taps and 3 taps of feedback learns from 256 known symbols
and goes on learning. Frames of 255 bytes, 16 of them a Reed-Solomon code that puts 8 wrong bytes right.

**Signal needed**, simulated with the receiver's own code, 98 % of the frames: 2 levels 52 dB-Hz, 4 levels 56, 6 levels 62 to 63, 8 levels 70 to 72; FAST about 47.

| 4 levels, on the air | Frames right at the first try |
|---|---|
| samples recorded, decoded on the computer | 72/72 and 72/72 (one direction, the other) |
| decoded in the radio, data streaming over USB at both ends | 40/40 and 40/40 |
| 10000 bytes, three times, one direction | 129/129, every byte right, 5.11 s with the lead-in: 15.7 kbit/s |

### Files, the computers decoding, 2027-01-01

The release firmware with `ENABLE_C5R_DATA` (two messages in STRD, a command that starts an app), the apps DATA TX and DATA RX, and `tools/fm_transfer.py`
on one computer for both radios. The receiving radio streams its samples over USB (77 KB/s), the computer decodes them. Power 1, strong signal. Time from the
first question to the last confirmation:

| Transfer, 4 levels | Time | Net rate | Blocks of 235 bytes right at the first try |
|---|---|---|---|
| 10240 bytes, 5 times | 6.96 to 7.20 s | 11.4 to 11.8 kbit/s | 220/220 |
| 102400 bytes, one direction | 60.8 s | 13.5 kbit/s | 436/437, one sent again |
| 102400 bytes, the other | 60.8 s | 13.5 kbit/s | 436/436 |
| 10240 bytes, 15 % of blocks and messages thrown away by the computer | 10.8 s | 7.6 kbit/s | |
| 10240 bytes, the sending computer hangs in the middle of a burst | 11.9 s | 6.9 kbit/s | |
| 10240 bytes, 2 levels, each direction | 13.7, 13.5 s | 6.0, 6.1 kbit/s | 88/88 |

Random bytes, and of the five 10240-byte ones three with only zeros, only ones and text. Every byte compared, all equal. All runs together, 4 levels at the first try: 638/639 and 807/809. During 102400 bytes the
battery went from 8.54 to 8.50 V, the mean error of a symbol stayed at 0.050 to 0.053 of the outer level. No radio lost USB.
The apps are ready 0.03 s (sending) and 0.09 s (receiving) after the command. Simulated before: 6.5 and 59.5 s. Chat in STRD right after a transfer: 6/6 with ACK; in FAST
5/5, the first one only after a repeat.

**Signal needed.** C/N0 from the noise during the unmodulated lead-in, 1.8 to 4.5 kHz. Three ways, blocks right at the first try:

| dB-Hz | 4 levels, noise added to good recordings (872 blocks each) | 4 levels, signal weakened on the bench (24 each) | 2 levels, noise added (240 each) | 2 levels, weakened (12 each) |
|---|---|---|---|---|
| 62 | 99.4 % | 24, 23, 24 of 24 (61.5 to 62.2) | | |
| 61 | | 20 of 24 | | |
| 60 | 99.0 % | | | |
| 59 | 98.2 % | 16 of 24 (58.6) | | |
| 58 | 94.7 % | 9 of 24 (58.1) | | 12 of 12 |
| 57 | 94.3 % | 5 of 24 (57.2) | | |
| 56 | 83.8 % | | 100 % | 24 of 24 (56.4, 56.5) |
| 55 | 56.8 % | | 100 % | 12 of 12 (55.5) |
| 54 | 26.5 % | | 100 % | 12 of 12 (54.2) |
| 52 to 53 | 2.2 % | | 100 % | 12 of 12 (52.6) |
| 51 | | | 100 % | 3 of 12 (50.7) |
| 49 | | | 100 % | 0 of 12 (49.4) |
| 48 | | | 66.7 % | 0 of 12 (47.5) |

- Weakened: the sender's drive at its lowest working step, the receiver's amplifier off, its gain fixed at 9 steps. In this state the noise during the data was 1 to 4 dB
  more than in the lead-in, where it was measured. Compared by the noise during the data, weakened and added noise cost about equally many blocks (54.3 to 54.7 dB-Hz: 5, 9 and 16 of 24
  weakened, 27 to 57 % with added noise). So the weakening makes the signal look better than it is; that it also loses blocks in another way does not show, with 24 blocks a step.
- Added noise is steady. A real weak signal below about 53 dB-Hz also makes clicks in an FM receiver this wide, which this column leaves out: too good for 2 levels.
- To be used: 98 % at **59 to 62 dB-Hz with 4 levels, 52 to 54 with 2**. Simulated were 56 and 52. FAST is at 47 for 80 to 85 % of texts ("Reach on the air"), measured on another
  scale; 98 % of FAST was never measured.
- One weakened burst lost all 24 blocks although its signal was good: the radios' clocks wander by several hundred ppm within a second, and the decoder followed only about 700.
  The computer now runs three decoders 1000 ppm apart until one reads a block: at least 1500 ppm, that recording 23 to 24 of 24, 1600 times faster than real time on one core.

What went wrong on the way, for whoever does this again:

- The receiver follows the sender's clock by changing its sampling rate. When the main loop was busy for longer than some 60 symbols (Reed-Solomon, USB), these
  corrections came too late and the loop ran away. Faster tables and a larger buffer cured it.
- The sender has 0.11 s for each frame, and the interrupt takes 70 % of the processor. The first Reed-Solomon encoder was too slow for that: the sender ran dry
  after 10 frames. With a table for each half of a byte it keeps up.
- Filling a buffer before the transmitter is on must stop when the buffer is full. With 2 levels it did not, and with the watchdog stopped for the time of the
  transfer the radio had to be switched off by hand. Since then every wait has a limit and the watchdog stays on.
- The chat's receiver for FAST and LEGACY keeps the second tone generator for itself: with the chip's data modem on (REG_58, REG_59), half of the levels are missing. With it off a gain
  gives 1.32 times the deviation.
- More than 256 bytes at once to a radio that is busy drawing its screen are lost: the app asks for every 64.
- What was lost must not be repeated as the first block of a burst.
- The number of symbols and the lead-in come from the computer. The first app believed them: in the test with a fake radio (`tools/fm_app_test.py`) it was still keyed after 60 s.
  Now it refuses more than 8 s of symbols or 0.5 s of lead-in, and the transmitter goes off 10 s after it was keyed whatever the symbols do.
