# Chat5R

Text chat between FM handheld radios, without a network or the internet. It runs on the Quansheng UV-K1 with the
firmware in this repository: you type on the radio's keypad, on a phone plugged into the radio, or on a PC.

- Four modes: `STRD` for everyday chat, `FAST` for strong signals nearby, `LR` for long range, `LEGACY` for
  repeaters and satellites.
- Errors are repaired with the Golay(24,12) code in `LEGACY` and `FAST`, and in `STRD` and `LR` with a convolutional
  code (K = 7, rate 1/2) decoded with soft decisions.
- A message to one station is confirmed by that station, and repeated if the confirmation does not come.
- Text is compressed (Huffman code or 7-bit characters) where that makes it shorter.
- Nothing is encrypted. The protocol is public and every message carries the sender's callsign in the clear.

**New here?** [`docs/overview.md`](docs/overview.md) explains on one page, without programming, what Chat5R does and how
it compares with APRS and FX.25.

Contents: [Install](#install-on-a-uv-k1) · [Chat on the radio](#chat-on-the-radio) · [Modes](#modes) ·
[Known limits](#known-limits) · [Channels](#channels-and-radio-settings) · [Android app](#android-app) ·
[PC program](#pc-program) · [Clock](#clock-and-time-of-day) · [Repeaters and satellites](#repeaters-and-satellites) ·
[For developers](#for-developers) · [Deprecated devices](#deprecated-devices)

## Install on a UV-K1

You need a Windows PC with WSL, a USB-A to USB-C data cable and a checkout with submodules
(`git clone --recurse-submodules`).

1. Put your callsign into a new file `local.env` at the repository root. Git ignores this file. Without it the radio calls
   itself `N0CALL-1`.

   ```
   C5R_CALL=YOURCALL
   ```

2. Build. The script needs rsync, CMake, Ninja and the Arm GCC toolchain (`/opt/toolchain/bin` or the `PATH`) inside WSL:

   ```
   wsl -d Ubuntu-22.04 --exec bash -lc '"/path/to/Chat5R/tools/wsl-build.sh" k1'
   ```

3. Save the radio's calibration, as the [firmware's README](fw-k1/README.md) recommends.

4. Flash. `tools/k1flash.py` needs Python with `pyserial` and the `quansheng_toolkit` package in `%TEMP%\k1`. The first
   time, switch the radio off, hold PTT, switch it on, and run

   ```
   python tools/k1flash.py dfu
   ```

   Later updates need no buttons: leave the radio on, with its cable in, and run `python tools/k1flash.py update`.

Each K1 reports its own USB serial number (from its chip), so Windows gives every radio a COM port of its own. Older builds
all report the same number. The first update from such a build moves the radio to a new port; the tool follows it. Update
several K1s one after the other.

### Your callsign

A station name has up to 10 characters (`A`–`Z`, `0`–`9`, `-`, `/`, `.`, not case-sensitive): a callsign, a callsign with
a tag such as `N0CALL-PC`, or a username on bands that need no callsign. On amateur bands the name must carry your
callsign. A trailing `-` with 1–2 digits is the device number, also called SSID (`N0CALL-PC-3`); see
[section 2.1.1](spec/PROTOCOL.md#211-text-form-of-an-address) of the protocol.

`!ME CALL-ssid` on the radio's serial port changes the address until power-off.

## Chat on the radio

F then MENU opens the chat screen. The header shows your address, the destination, the time of day when it is known, and
the last status. A message that arrives while the radio is idle on the main screen opens the chat.

| Key | Press | Hold |
|---|---|---|
| 0–9 | type, multi-tap (`2` = a b c) | the key's digit |
| `*` | upper case / lower case / digits (on release) | ping the conversation; on CQ every station answers |
| `F` | backspace | clear the line |
| `MENU` | send the line (on release) | make the typed `CALL-ssid` (or `CQ`) the destination; with nothing typed: the next mode |
| `UP` / `DOWN` | scroll messages | |
| `EXIT` | back to the main screen | destination back to CQ |

A station that writes to you directly becomes the destination, so `MENU` replies to it.

A ping shows as `>CALL:(ping)` and each answer as `CALL-ssid:(pong)`.

**Beep.** A message beeps three times, 0.3 s after it arrived (`LEGACY`: at once). A new signal stops the beep, so the next
message is not lost. Only a signal less than 5 dB above the noise does not stop it; an `LR` message that weak which begins
during the beep is lost. `BEEP` off in the radio's menu silences messages too.

## Modes

Hold `MENU` with nothing typed to go to the next mode: `STRD`, `FAST`, `LR`, `LEGACY`, and `STRD` again. The left of the
input line shows the mode, all but `LEGACY` in white on black. The radio starts in `STRD`.

| Mode | For | 40 characters on the other screen | confirmed after |
|---|---|---|---|
| `STRD` | everyday chat: works with signals about 10 dB weaker than `FAST` and `LEGACY` need | 0.5 s | 0.9 s |
| `FAST` | strong signals, close by | 0.35 s | 0.5 s |
| `LR` | long range: works with signals about 10 dB weaker than `STRD` needs, 20 dB weaker than `FAST` and `LEGACY` need | 8 s | 11.5 s |
| `LEGACY` | **repeaters and satellites**, which pass audio and nothing else, and the [deprecated devices](#deprecated-devices) | 1.5 s | 2.6 s |

Times are rounded and for a clear channel. Where the numbers come from: [`spec/phy-measurements.md`](spec/phy-measurements.md#summary).

- A K1 receives all four modes, whatever it is set to, and answers in the mode of the message. The exceptions are under
  [Known limits](#known-limits).
- A message to one station that is not confirmed is repeated in the same mode: twice in `STRD` and `FAST`, once in `LR`,
  three times in `LEGACY`. After that it counts as not delivered. The radio never changes the mode by itself: if a
  station is out of reach, choose `LR`.
- Messages and pings to `CQ` go out once.
- On a repeater channel the radio always uses `LEGACY` and shows it.
- `LEGACY` on simplex channels is deprecated.
- Planned: `FAST` is likely to become a mode for data transfer.

## Known limits

- **Keys during an `LR` message.** Pressing keys in the first half second of an incoming `LR` message often loses it: 35 of
  60 arrived while somebody typed without a pause, 60 of 60 without keys. `STRD` and `FAST` are hardly affected.
- **High power and USB.** A transmission at high power can end the K1's USB link. The link comes back by itself within about
  12 s; at low power this does not happen. The Android app connects again by itself. The PC program does not:
  start it again. Messages that arrive meanwhile are on the radio's screen, which keeps the last 8.
- **Two clocks after a change of channel.** Two radios that were switched on apart, or were on different channels, keep
  separate shared clocks until the first pause of 3 minutes in their chat. Messages are not affected.
- **`STRD` and `LR` need the speaker off.** The radio does not hear them while it plays or sends voice, with the monitor
  open, while scanning, in an app, on a repeater channel or on a channel that is not FM.
- **One message at a time.** While an `LR` message arrives the radio does not notice a `STRD` message, and the
  other way round.
- **Voice on the channel.** When the other station's frequency is 1 to 1.8 kHz off, the speaker may open up to 0.1 s late.

## Channels and radio settings

Two memory channels, simplex, FM wide, high power, no tones:

| Name | Frequency | Why |
|---|---|---|
| `C5R PRI` | 144.930 MHz | T-MARC (Maryland/DC) "Simplex / Packet" segment 144.91–144.95; clear of APRS (144.390), the 145.01–145.09 packet segment used by the Maryland Winlink network (e.g. K3DO on 145.090) and the 144.97–144.99 hotspot segment |
| `C5R SEC` | 145.570 MHz | T-MARC FM simplex segment 145.50–145.76, away from the 146.52 calling frequency and the 145.77–145.79 hotspot and 145.80+ satellite segments |

Other regions have other band plans. A 17-minute RTL-SDR scan of 144.9–147.6 MHz found no activity on either channel (nor on
the rest of the simplex and packet segments) apart from our own transmissions; a short scan from one indoor antenna is weak
evidence, so listen before using them.

`python tools/channels.py program K1 --port COMx` writes them into the first free memory channels and never overwrites a
used one.

- The radio listens to one channel all the time. Dual watch, Full Watch, battery save, deep sleep, the spectrum analyzer
  and the RF log are removed, and settings of the original firmware that turn them on are ignored.
- Receiving does not depend on the squelch setting (`LEGACY` decoded the same at squelch 0 and 9). On simplex Chat5R uses
  the squelch to see a busy channel, so leave it at a normal level, not 0.
- The radio also transmits with the battery above 8.9 V, where F4HWN refuses with `VOLT HIGH`: a connected charger can read
  that high. Nothing stops a transmission at a much higher voltage either, so check the reading on your charger first.
  The low-battery lock is unchanged.

## Android app

`android/` holds the app, version 1.5. It chats through a UV-K1 plugged into the phone (Android 11 or later, USB host mode).
It needs a USB-C OTG adapter (USB-C plug to USB-A socket) in the phone and a USB-A to USB-C data cable. The K1's socket lacks
the CC resistors a phone looks for, so a plain USB-C to USB-C cable does nothing. OnePlus phones need "OTG connection" switched
on in Settings first, and switch it off after 10 minutes without use.

The app keeps a conversation per station and one for CQ, shows for each message whether it was sent, delivered or failed,
and pings a station or everyone. While a radio is plugged in it also receives with the screen off. Android offers to open
the app when a K1 is plugged in; allowing that also gives it permission to use the radio.

The app takes its address from the radio. Text typed on the radio's own keypad does not show up in the app. While connected,
the app keeps the radio's [time of day](#clock-and-time-of-day) on the phone's local time and shows whose time the radio
follows. Firmware that does not know `!CLOCK BY` gets the time once per connection and when the phone's clock jumps. The UV-K5
is not supported.

**Range test** in a conversation's menu sends the phone's GPS position to that conversation at once and then every 30 s,
also with the screen off, until stopped in the app or in its notification:

```
RANGE 12 12.34567,-98.76543 8m      number, latitude, longitude, accuracy
RANGE 13 NOFIX                      no GPS position from the last 15 s
```

- The position goes out unencrypted with the station's address. To CQ each message is sent once; to a station it is repeated
  until confirmed, and the conversation shows which ones arrived.
- The app switches the radio to `LEGACY` during the test, because a base station on a PC sound card hears only that, and
  back to the mode it had afterwards.
- A gap in the numbers means messages that did not arrive: when one takes longer than 30 s, the next turn is left out
  without using a number.
- The test ends by itself when the radio does not switch to `LEGACY` or is disconnected for 60 s, when another radio is
  connected, or when location is turned off.
- It needs the precise location permission, asked for at the first test. Android's battery saver may turn GPS off with
  the screen.
- Record the messages on a PC with [`--range-log`](#pc-program).

Building needs JDK 17 and the Android SDK (platform 35, build-tools 35.0.0). With `JAVA_HOME` and `ANDROID_HOME` pointing at
them, in `android/`:

```
gradlew.bat testDebugUnitTest assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

## PC program

It chats through a K1 on USB, in a browser or in a terminal. It needs Python 3.10 or later.

```
cd py
pip install -e .
python -m chat5r web --link serial:COMx
python -m chat5r chat --link serial:COMx
```

`COMx` is the radio's port in the Windows Device Manager. For `web`, open http://127.0.0.1:7388.

- The radio keeps its own address; `--call N0CALL-1` gives it another one until power-off.
- Ping on the CQ conversation (or `/ping CQ` in `chat`) asks every station on the channel to answer. Answers arrive over
  about 8 s, in `LR` over about 36 s.
- While connected, the program keeps the radio's [time of day](#clock-and-time-of-day) on the PC's local time.
- `--range-log FILE` also writes the [range test messages](#android-app) of the Android app into a CSV file as they arrive:
  `time` (local, with UTC offset), `from`, `to`, `n`, `lat`, `lon`, `accuracy_m`. It appends to an existing file. The last
  three are empty when the phone had no position.
- `--link sdr --lr MHZ` listens for `LR` messages with an RTL-SDR on that frequency and sends nothing. It needs `rtl_sdr`.

Any program can use the radio through the text lines of [section 5](spec/PROTOCOL.md#5-host-line-protocol-serial-usb-cdc-ble)
of the protocol, for example `!SEND N0CALL-5 hello`.

## Clock and time of day

The radio needs no clock to send and receive messages. It has one to show the time of each message, and for programs that
need the same time at several stations. The exact rules are in [section 4.1](spec/PROTOCOL.md#41-shared-clock) of the
protocol.

**Time of day.** A phone or PC connected to a K1 sets the radio's time of day, and with the Android app or the PC program this
time leads for all K1s in reach. With more than one computer, the radio with the lowest device number leads. The chat screen
then shows `HH:MM` in the header and before every message; until then it shows neither. About 10 minutes after the computer's
last setting nobody leads any more, and the radios keep the time by themselves. A radio loses the time when it is switched off
and gets it back from any station that knows it.

**Shared clock.** Underneath, stations keep a common count of milliseconds, which is not the time of day. Without a computer
every station follows the fastest clock it hears. The K1 counts by the crystal of its radio chip, from a few seconds after
power-on. While the speaker is open, the voice scrambler is on or a repeater channel is chosen, it goes on with the last
rate it measured.

**What a K1 sends for it.** Messages and pings in `STRD`, and everything in `FAST` and `LEGACY`, carry a time stamp.
In addition the radio sends a short TIME message in `STRD`, which does not show up as a message anywhere:

- 30 s after power-on, if it has heard no time until then;
- at the latest 3 minutes after the last time it sent or heard, if another station was heard on the channel in the last
  30 minutes, and not with `LEGACY` chosen or on a repeater channel.

While a program uses the radio, TIME goes out at the lowest power, whatever is chosen, so that it cannot end the
[USB link](#known-limits). Messages go out at the chosen power, and above low power without a time stamp. Stations nearby
follow the computer. Far ones keep their own time in common, or get the computer's from a station in between.

`!CLOCK` on the serial port (`/clock` in `chat`) shows the shared clock, and on the serial port also the minute of the day.
`!CLOCK TOD <ms>` sets the time of day (ms since midnight), `!CLOCK SYNC` (`/clock sync`) sends a TIME, and
`!CLOCK TRACE 1` (`/trace on`) prints `!SYNCT <shared ms> <from> <id>` for every message received.

## Repeaters and satellites

On a repeater channel (transmit and receive frequencies differ) the radio switches to repeater mode by itself. Repeater mode
uses `LEGACY` with a 700 ms lead-in, keeps the channel's CTCSS/DCS on, treats only audio (not the repeater's silent hang
carrier) as a busy channel, and waits out courtesy beeps and repeater IDs before answering. Chat5R sends no CW ID of its own:
identify by voice before and after the conversation.

A repeater channel can be set over the serial port. The values are receive Hz, bandwidth, power, squelch, `RPT`, transmit Hz,
and the tone: CTCSS in Hz, DCS as `D023N`, or `-`. `SAVE` at the end also stores it.

```
!RADIO 146580000 W 1 3 RPT 146430000 88.5
```

Through a repeater the shared clock needs the repeater's delay D: `!RPT DELAY <ms>`. Slow repeaters (store-and-forward,
digital) let a station hear its own message come back, and it then measures D itself (`!RPT` shows it).

`tools/sat_track.py` attempts the amateur FM satellite passes over the station: it follows the Doppler shift, records the
downlink on the RTL-SDR, sends short messages through the satellite with a UV-K5 and logs which come back (`passes`,
`calibrate`, `selftest`, `run`, `status`, `stop`, `report`; needs `pip install skyfield` and `C5R_LAT`/`C5R_LON` in
`local.env`). A K1 on USB listens on the downlink as a second receiver (`run --no-k1` leaves it alone). Only signals that
move with the satellite's Doppler shift count as heard; ones that stay on one frequency are reported as ground signals, and
the K5's own transmissions are left out.

## For developers

| Directory | Contents |
|---|---|
| `docs/` | [overview](docs/overview.md) for users |
| `spec/` | [protocol](spec/PROTOCOL.md), test vectors, [measurements](spec/phy-measurements.md) |
| `core/` | shared C99 core (frame, codes, text, link layer, clock, `STRD` and `LR` decoders, host line protocol) used by all firmware |
| `fw-k1/` | UV-K1 firmware (fork of F4HWN Fusion v7.0.0) |
| `android/` | Android app |
| `py/` | Python reference implementation and PC program |
| `tools/` | build, flash, bench and measurement tools |
| `fw-k5/` | UV-K5 V1 firmware (fork of F4HWN v4.3), deprecated |
| `esp32/` | ESP32-C3 audio modem, deprecated |

Test vectors, complete messages with every bit or tone on the air:
[`vectors.json`](spec/vectors.json) for `LEGACY` and `FAST`,
[`vectors-strd.json`](spec/vectors-strd.json) for `STRD`,
[`vectors-longrange.json`](spec/vectors-longrange.json) for `LR`.

- `local.env` also gives the PC program and the tools their station address. `$CHAT5R_CALL` overrides it.
- Tests: `python -m pytest` in `py/` (needs `pip install pytest`), `tools/wsl-build.sh core` for the C core (through WSL,
  like the firmware).
- `tools/k1screen.py` presses keys and saves the K1's screen over USB.
- `python -m chat5r` can also write a `LEGACY` message as a WAV file (`wav-encode`), decode one (`wav-decode`) and decode
  `LR` from an SDR recording (`lr-decode`).
- Debug builds of the Android app contain a simulated radio, so everything but the USB connection can be tried without
  transmitting. It takes the place of the USB port from the first command until `off` or until the app is closed (all
  commands: [`Sim.kt`](android/app/src/debug/java/io/github/patrck269/chat5r/Sim.kt)):

  ```
  adb shell am broadcast -n io.github.patrck269.chat5r/.SimReceiver --es do plug
  adb shell "am broadcast -n io.github.patrck269.chat5r/.SimReceiver --es do msg --es from N0CALL-5 --es text 'hello there'"
  ```

- `tools/sw_repeater.py` turns an RTL-SDR plus a Digirig and a KT-8900D into a test repeater with configurable delay, hang
  time, courtesy beep and ID. `tools/rpt_test.py` runs a K1 and a K5 through it: messages both ways with IDs in between,
  and shared-clock agreement measured on messages the repeater sends itself.

## Deprecated devices

The UV-K5 V1, the PC with a sound card, the ESP32-C3 modem and K1 firmware from before 2026-12-31 know `LEGACY` and nothing
else. They go on working with each other and with a K1 set to `LEGACY`, but nothing new is built for them. A K1 receives them
whatever mode it is set to, and answers in `LEGACY`.

**Their clock.** These stations send a TIME message in `LEGACY` only 30 s after power-on if they heard no time, when asked
(`!CLOCK SYNC`), and as an answer to a station whose clock is behind or that does not know the time of day. Every message
also carries the low 16 bits of its sender's clock, so stations that exchange any messages stay in step. Each follows the
fastest clock it hears. Cheap radios' clocks run up to about 0.1 % off and wander; after times at least 20 s apart the
stations correct their rate too. The sound card program puts its local time into every TIME it sends; radios
learn it, show it and pass it on. On simplex a K1 sends TIME in `STRD`, which these devices cannot hear, so they do not get the
time of day from a K1. Messages in `LEGACY` keep clocks together that are already less than 2 s apart.

### UV-K5 V1

The chat screen and keys are [those of the K1](#chat-on-the-radio), without modes. Two short beeps follow a message at once.

Build it with `tools/wsl-build.sh k5`. `python tools/k5flash.py update --port COMx` updates a radio that is switched on
normally. The radio needs the PTT-at-power-on combination once (`k5flash.py dfu`), for a build that has the bootloader
reset; after that the tool holds PTT through the cable (on the K-plug the radio's serial input doubles as external PTT) while
the radio restarts into its bootloader. `python tools/channels.py program K5 --port COMx` writes the two channels. The PC
program needs `--baud 38400` with the K5's cable.

The firmware leaves out what the radio does not need in the field, to make room for Chat5R and for what is useful there.

- **No scanner:** no channel, frequency or tone scan. Holding `*` and F then `*` do nothing, and a side button set to scan is
  ignored. `*` still starts typing a DTMF code.
- **Weather (NOAA):** F then 5, or hold 5, switches to the weather channels and back to where you were. Up/down or two digits
  (01 to 10) choose the channel: 162.550, .400, .475, .425, .450, .500, .525, 161.525, 161.775, 163.275 MHz. With NOAA-S on in
  the menu the radio steps through all ten and stops on one it hears. **There is no chat on a weather channel** (the screen
  says so), and the radio does not transmit on it. Opening the chat (F then MENU), A/B (F then 2) and switching the radio off
  also go back.
- **Flashlight:** F then 4, or hold 4.
- **Wide receive:** 18 to 630 and 840 to 1300 MHz, by typing the frequency or band by band with F then 1. Transmitting is not
  wider: F Lock as before, and even with TXLock off only 50 to 76 and 108 to 600 MHz.
- **Signal bar** while receiving and **voice bar** while you talk (MicBar in the menu), in the empty line of the main screen. A
  DTMF code being typed or received has priority there.
- **AM fix** is always on and only acts in AM.
- **Not built in:** the FM broadcast radio (F then 0), the more sensitive squelch table, the inverted display and
  `!CLOCK TRACE` (test builds have it).
- **Short menu**, same keys as before (up/down or the entry's number, MENU, EXIT): Step, Power, RxDCS, RxCTCS, TxDCS, TxCTCS,
  TxODir, TxOffs, W/N, BusyCL, Mode, TXLock, ChSave, ChDele, ChName, KeyLck, TxTOut, Mic, ChDisp, BLTime, BLMin, BLMax, Beep,
  STE, RP STE, PTT ID, RxMode (main only or cross band), Sql, MicBar, NOAA-S. Holding PTT and the upper side button while
  switching on adds F Lock, BatCal, BatTyp and Reset.
- **Every other setting** (side buttons, DTMF codes and timing, roger beep, power-on message and so on) keeps its stored value
  and still works; change it from the PC with CHIRP.
- **Stored dual watch and battery save** are read as off and written back as off. A radio set to "main TX, dual RX" comes up
  on main only.
- It transmits above 8.9 V, [like the K1](#channels-and-radio-settings).

### PC with a sound card

```
python -m chat5r web --link soundcard --audio "USB Audio Device" --ptt COMx --call N0CALL-0
```

`--audio` is part of the sound card's name, `--ptt` the serial port whose RTS line keys the radio (Digirig). The PC hears only what the
radio's squelch lets through, so weak stations may hear the PC without being heard (see
[the measurements](spec/phy-measurements.md#squelch-and-range)). On a repeater channel add `--repeater`, and the delay
with `--repeater-delay <ms>`. `--lr MHZ` adds an RTL-SDR as receiver for `LR`; the confirmation goes out in `LEGACY`.

### ESP32-C3 modem

It turns any FM radio into a Chat5R station. It speaks the host line protocol on its USB port and over Bluetooth LE
(Nordic UART Service, device name `Chat5R-<CALL-ssid>`, default `N0CALL-3`), so a phone with a BLE serial terminal app can
chat through it. On a repeater channel send `!RPT 1`.

Wiring, with a 3.5 mm TRRS socket laid out like a Digirig's so the same radio cables fit:

| Socket | Circuit |
|---|---|
| Tip (audio from radio) | 10 kΩ to node A; A to GND through 10 kΩ; A through 100 nF to GPIO3; GPIO3 to 3V3 and to GND through 100 kΩ each |
| Ring 1 (audio to radio) | GPIO5 through 1 kΩ to node B; B to GND through 33 nF; B through 1 µF to a 10 kΩ trimmer (other end GND); wiper to ring 1 |
| Ring 2 (PTT) | GPIO6 through 1 kΩ to the base of a 2N3904, emitter to GND, collector to ring 2 |
| Sleeve | GND |

GPIO8 drives a status LED (on while transmitting).

Build and flash (ESP-IDF via PlatformIO; the script builds from a copy in `%TEMP%` because ESP-IDF rejects paths with
spaces): `bash tools/esp32-build.sh upload`. `python esp32/test/check_modem.py` checks the modem code on the PC against the
Python modem.

Setup commands, besides the protocol's `!INFO`, `!ME`, `!TXD`, `!SEND`, `!CQ`, `!PING` (settings, including the address,
are kept in flash):

| Command | Effect |
|---|---|
| `!LEVEL` | prints `!LEVEL <audio> <busy> <amp>`: the current audio level (mean deviation in ADC counts), the busy threshold and the transmit amplitude |
| `!BUSY <1-4095>` | channel-busy threshold: set it above the `!LEVEL` reading with squelch closed and below the reading with a signal |
| `!AMP <1-127>` | transmit tone amplitude; set the trimmer and this for about 2 kHz deviation |

## Licence

Apache-2.0. The firmware forks keep their upstream Apache-2.0 licences.
