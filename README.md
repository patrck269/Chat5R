# Chat5R

Text chat over FM handheld radios, today mainly the Quansheng UV-K1: a fast mode (4800 baud), a long-range
mode (8 tones, received in software) and, for repeaters and satellites, 1200-baud FFSK audio. Golay(24,12) error
correction with interleaving, or a convolutional code in long range; optional Huffman compression.

The protocol is published in [`spec/PROTOCOL.md`](spec/PROTOCOL.md) with reference frames in
[`spec/vectors.json`](spec/vectors.json). Nothing is encrypted; every frame carries the
sender's callsign in the clear.

| Directory | Contents |
|---|---|
| `spec/` | protocol specification, test vectors, on-air measurements |
| `core/` | shared C99 core (frame, Golay, text, link layer, host line protocol) used by all firmware |
| `py/` | Python reference + Windows program: soundcard modem (Digirig), serial link to radios, CLI, web chat |
| `fw-k5/` | Quansheng UV-K5 V1 firmware (fork of F4HWN v4.3), deprecated |
| `fw-k1/` | Quansheng UV-K1 firmware (fork of F4HWN Fusion v7.0.0) |
| `esp32/` | ESP32-C3 audio modem with USB and Bluetooth LE serial, deprecated |
| `android/` | Android app that chats through a UV-K1 on the phone's USB-C port |

## Your callsign

The repository uses the placeholder `N0CALL`. Put your own in an untracked `local.env` at the
repository root:

```
C5R_CALL=YOURCALL
```

The firmware build scripts (`tools/wsl-build.sh`, `tools/esp32-build.sh`) compile it in, and
the Windows program and tools use it as the default station address (`$CHAT5R_CALL`
overrides it). `!ME CALL-ssid` on a device's serial port also changes it: until power-off on
the radios, permanently on the ESP32 modem.

A station name is up to 10 characters (`A`–`Z`, `0`–`9`, `-`, `/`, `.`, not case-sensitive):
a callsign, a callsign with a tag such as `N0CALL-PC`, or a username on bands that need no
callsign. On amateur bands the name must carry your callsign. A trailing `-` with 1–2 digits
is the device number (`N0CALL-PC-3`); see `spec/PROTOCOL.md` section 2.1.1.

## Windows program

```
cd py
pip install -e .
python -m pytest
python -m chat5r chat --link serial:COM7 --call N0CALL-1
python -m chat5r web --link soundcard --audio "USB Audio Device" --ptt COM9 --call N0CALL-0
```

Then open http://127.0.0.1:7388. Ping on the CQ conversation (or `/ping CQ`, `!PING CQ` on a
radio's serial port) asks every station on the channel to answer; answers arrive over about 8 s.

`--range-log FILE` (for `chat` and `web`) also writes the range test messages of the Android app
into a CSV file as they arrive: `time` (local, with UTC offset), `from`, `to`, `n`, `lat`, `lon`,
`accuracy_m`. It appends to an existing file. The last three are empty when the phone had no
position.

## On the radio (K5 V1, K1)

F then MENU opens the chat screen. The header shows your address, the destination and the
last status. A message arriving while the radio is idle on the main screen opens it.

| Key | Press | Hold |
|---|---|---|
| 0–9 | type, multi-tap (`2` = a b c) | the key's digit |
| `*` | lower / upper / digits mode (on release) | ping the conversation; on CQ every station answers |
| `F` | backspace | clear the line |
| `MENU` | send the line (on release) | make the typed `CALL-ssid` (or `CQ`) the destination; with nothing typed: the next speed (below) |
| `UP` / `DOWN` | scroll messages | |
| `EXIT` | back to the main screen | destination back to CQ |

A station that writes to you directly becomes the destination, so `MENU` replies to it.

**Speeds (K1)**: hold `MENU` with nothing typed to change between `STRD`, `FAST`, `LR` and `LEGACY`; the speed in
use is shown at the left of the input line, all but `LEGACY` in white on black. The radio starts in `FAST`.

| Speed | For | 40 characters |
|---|---|---|
| `STRD` | everyday use: as good as at once, and about 10 dB more reach than `LEGACY` | shown after about half a second |
| `FAST` | strong signals, nearby | shown after about 0.4 s |
| `LR` | long range: still readable about 20 dB below the point where the others stop | 8 s, confirmed after 11.5 s |
| `LEGACY` | **repeaters and satellites**, which pass audio and nothing else, and the older devices below | 1.5 s |

- A K1 receives all four at any time, whatever it is set to, and answers in the speed of the message.
- A message to one station that is not confirmed is repeated in the same speed: twice in `STRD` and `FAST`, once in `LR`,
  three times in `LEGACY`. After that it counts as not delivered. A message to a station out of reach does
  not switch to another speed by itself: choose `LR`.
- Messages and pings to `CQ` go out once, in the chosen speed.
- On a repeater channel the radio always uses `LEGACY` and shows it.
- `STRD` and `LR` are heard while the speaker is off: not during a voice transmission, on a repeater channel, while scanning or
  in an app. On a channel with voice the speaker may open up to 0.1 s later than before when the other station's
  frequency is 1 to 1.8 kHz off.

**Deprecated**: `LEGACY` on simplex channels, and the devices that know nothing else: the UV-K5, the PC with a sound
card, the ESP32-C3 modem and K1 firmware from before 2026-12-31. They go on working with each other, and with a
K1 set to `LEGACY`, but nothing new is built for them. The UV-K5 shows no speed and has no speed key. `LEGACY` itself stays for repeaters and satellites.

A ping shows as `>CALL:(ping)` and each answer as `CALL-ssid:(pong)`.

**Beep (K1)**: a message beeps three times, 0.3 s after it. While it does the radio hears only `FAST` and `LEGACY`, so
the beep waits until the channel is clear and stops at once when a signal arrives: the next message is not lost. Only a
signal less than 5 dB above the noise does not stop it; an `LR` message that weak which begins in those 0.3 s is lost.
`BEEP` off in the radio's menu silences messages too.

### Channels and radio settings

Two memory channels, simplex, FM wide, high power, no tones:

| Name | Frequency | Why |
|---|---|---|
| `C5R PRI` | 144.930 MHz | T-MARC (Maryland/DC) "Simplex / Packet" segment 144.91–144.95; clear of APRS (144.390), the 145.01–145.09 packet segment used by the Maryland Winlink network (e.g. K3DO on 145.090) and the 144.97–144.99 hotspot segment |
| `C5R SEC` | 145.570 MHz | T-MARC FM simplex segment 145.50–145.76, away from the 146.52 calling frequency and the 145.77–145.79 hotspot and 145.80+ satellite segments |

A 17-minute RTL-SDR scan of 144.9–147.6 MHz at home found no activity on either (nor on the
rest of the simplex and packet segments) apart from our own transmissions; a short scan
from one indoor antenna is weak evidence, so listen before using them.
`python tools/channels.py program K5|K1` writes them into the first free memory channels
(K5: 45 and 46; K1: 1 and 2) and never overwrites a used one.

The Chat5R firmware listens to one channel all the time: dual watch and battery save are removed
on both radios, on the K1 also Full Watch, deep sleep, the spectrum analyzer and the RF log. Settings
of the original firmware that turn them on are ignored. The radios' FFSK receiver does not depend on the squelch
setting (decoding was the same at squelch 0 and 9), but simplex Chat5R uses squelch to see a
busy channel, so leave it at a normal level (not 0). On the PC side the KT-8900D's squelch
does matter: the PC only hears what the KT lets through (see `spec/phy-measurements.md`).

Both forks also transmit with the battery above 8.9 V, where F4HWN refuses with `VOLT HIGH`:
a connected charger can read that high. Nothing stops a transmission at a much higher voltage
either, so check the reading on your charger first. The low-battery lock is unchanged.

### The K5 without the PC

The K5 firmware leaves out what the radio does not need in the field, to make room for Chat5R
and for what is useful there.

- **No scanner:** no channel, frequency or tone scan. Holding `*` and F then `*` do nothing, and
  a side button set to scan is ignored. `*` still starts typing a DTMF code.
- **Weather (NOAA):** F then 5, or hold 5, switches to the weather channels and back to where you
  were. Up/down or two digits (01 to 10) choose the channel: 162.550, .400, .475, .425, .450,
  .500, .525, 161.525, 161.775, 163.275 MHz. With NOAA-S on in the menu the radio steps through
  all ten and stops on one it hears. **There is no chat on a weather channel** (the screen says
  so), and the radio does not transmit on it. Opening the chat (F then MENU), A/B (F then 2)
  and switching the radio off also go back.
- **Flashlight:** F then 4, or hold 4.
- **Wide receive:** 18 to 630 and 840 to 1300 MHz, by typing the frequency or band by band with
  F then 1. Transmitting is not wider: F Lock as before, and even with TXLock off only 50 to 76
  and 108 to 600 MHz.
- **Signal bar** while receiving and **voice bar** while you talk (MicBar in the menu), in the
  empty line of the main screen. A DTMF code being typed or received has priority there.
- **AM fix** is always on and only acts in AM.
- **Planned:** the FM broadcast radio (F then 0). It builds, but is not in yet.
- **Short menu**, same keys as before (up/down or the entry's number, MENU, EXIT): Step, Power,
  RxDCS, RxCTCS, TxDCS, TxCTCS, TxODir, TxOffs, W/N, BusyCL, Mode, TXLock, ChSave, ChDele,
  ChName, KeyLck, TxTOut, Mic, ChDisp, BLTime, BLMin, BLMax, Beep, STE, RP STE, PTT ID, RxMode
  (main only or cross band), Sql, MicBar, NOAA-S. Holding PTT and the upper side button while
  switching on adds F Lock, BatCal, BatTyp and Reset.
- **Every other setting** (side buttons, DTMF codes and timing, roger beep, power-on message and
  so on) keeps its stored value and still works; change it from the PC with CHIRP.
- **Stored dual watch and battery save** are read as off and written back as off. A radio set to
  "main TX, dual RX" comes up on main only.

Updating without the PTT-at-power-on combination, radio on normally with its cable in:
`python tools/k1flash.py update` (K1) and `python tools/k5flash.py update` (K5 V1). The K5
needs the PTT combination once, for a build that has the bootloader reset; after that the
tool holds PTT through the cable (on the K-plug the radio's serial input doubles as external
PTT) while the radio restarts into its bootloader. Each K1 reports its own USB serial number (from its
chip), so Windows gives every radio a COM port of its own; older builds all report the same one, and
the first update from such a build moves the radio to a new port, which the tool follows. Update
several K1s one after the other. `tools/k1screen.py` presses keys and saves the K1's screen over USB.

## Shared clock

Stations keep a shared millisecond clock in step (spec section 4.1); it is not the time of day.
`!CLOCK` (or `/clock` in the PC chat) shows it, `!CLOCK TOD <ms>` sets a radio's time of day (ms since
midnight), `!CLOCK SYNC` (`/clock sync`) sends a TIME
frame, and every station moves to the fastest clock it hears. A station also sends one TIME
by itself 30 s after power-on if it heard none. Every frame also carries the low 16 bits of
its sender's clock, so stations that exchange any traffic stay in step without more TIME
frames. Cheap radios' clocks run up to about 0.1 % off and wander; after times at least
20 s apart they correct their rate too. The K1 takes its rate from the crystal of its radio chip, a few seconds after
power-on, and does not have to learn it (while the voice scrambler is on, in a repeater's mode or with the squelch open it goes on with the last rate). `!CLOCK TRACE 1` (`/trace on`) prints
`!SYNCT <shared ms> <from> <id>` for every frame received (the UV-K5 V1 release build leaves
this out: use a test build there).

**Time of day.** The PC program puts its local time into every TIME frame it sends; radios
learn it, keep it running with the shared clock and pass it on in their own TIME frames, so
a radio switched on later gets it within seconds (it sends a TIME 30 s after power-on, and
any station that knows the time answers). The chat screen then shows `HH:MM` in the header
and before every message; until then it shows neither. `!CLOCK` adds the minute of the day.
The time is lost at power-off and comes back with the next TIME from the PC.

**UV-K1 with STRD.** The stations send a short TIME in STRD at the latest 3 minutes after the last frame, as long as another
one was heard on the channel in the last 30 minutes, so their clocks also stay together when nobody writes. A radio
connected to the PC program gets the PC's time of day, corrected for the delay of USB, and **this time counts for all
stations in reach**, also where it lies behind theirs; with more than one computer the radio with the lowest SSID leads.
About 10 minutes after the last setting the fastest clock leads again. Above low power a transmission can end the radio's USB
link. So while a program uses it, TIMEs go out at the lowest power, whatever is chosen, and everything else at the chosen one: stations
nearby follow the computer, far ones keep their own time in common, or get the computer's from one in between.

To make room
on the UV-K5 V1 its release build leaves out F4HWN's more sensitive squelch table and the
inverted display option.

## Android app

`android/` chats through a UV-K1 with Chat5R plugged into the phone (Android 11 or later, USB
host mode). It needs a USB-C OTG adapter (USB-C plug to USB-A socket) in the phone and a USB-A to
USB-C data cable: the K1's socket lacks the CC resistors a phone looks for, so a plain USB-C to
USB-C cable does nothing. The app keeps a conversation per station and one for CQ, shows for
each message whether it was sent, delivered or failed, and pings a station or everyone. While a
radio is plugged in it also receives with the screen off. Android offers to open the app when a
K1 is plugged in; allowing that also gives it permission to use the radio. OnePlus phones need
"OTG connection" switched on in Settings first, and switch it off after 10 minutes without use.

**Range test** in a conversation's menu sends the phone's GPS position to that conversation at once
and then every 30 s, also with the screen off, until stopped in the app or in its notification:

```
RANGE 12 12.34567,-98.76543 8m      number, latitude, longitude, accuracy
RANGE 13 NOFIX                      no GPS position from the last 15 s
```

The position goes out unencrypted with the station's address. To CQ each message is sent once; to a
station it is repeated until confirmed, and the conversation shows which ones arrived. A radio with
two speeds is switched to `LEGACY` during the test, because PC base stations hear only that, and back
afterwards. A gap in the numbers means messages that did not arrive: when one takes longer than 30 s,
the next turn is left out without using a number. The test ends by itself when the radio does not
switch to `LEGACY` or is disconnected for 60 s, another radio is connected, or location is turned
off. It needs the precise location permission, asked for at the first test. Android's battery saver
may turn GPS off with the screen. Record the messages on a PC with `--range-log` (see above).

The app takes its address from the radio. Text typed on the radio's own keypad does not show up
in the app. While connected, the app keeps the radio's time of day on the phone's local time, to a few
milliseconds if the firmware knows `!CLOCK BY`: then the other stations follow this radio, unless one
with a lower device number has a computer's time too. Older firmware gets the time once per
connection and when the phone's clock jumps. The K5 is not supported.

Building needs JDK 17 and the Android SDK (platform 35, build-tools 35.0.0). With `JAVA_HOME` and
`ANDROID_HOME` pointing at them, in `android/`:

```
gradlew.bat testDebugUnitTest assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Debug builds contain a simulated radio, so everything but the USB connection can be tried without
transmitting. It takes the place of the USB port from the first command until `off` or until the
app is closed (all commands: `android/app/src/debug/java/io/github/patrck269/chat5r/Sim.kt`):

```
adb shell am broadcast -n io.github.patrck269.chat5r/.SimReceiver --es do plug
adb shell "am broadcast -n io.github.patrck269.chat5r/.SimReceiver --es do msg --es from N0CALL-5 --es text 'hello there'"
```

## Repeaters

On a repeater channel (transmit and receive frequencies differ) the radios switch to repeater
mode by themselves; for the PC program add `--repeater`, for the ESP32 send `!RPT 1`. Repeater
mode uses a 700 ms lead-in, keeps the channel's CTCSS/DCS on, treats only audio (not the
repeater's silent hang carrier) as a busy channel, and waits out courtesy beeps and repeater
IDs before answering. Chat5R sends no CW ID of its own: identify by voice before and after
the conversation. A repeater channel can be set over the serial port:
`!RADIO 146580000 W 1 3 RPT 146430000 88.5` (receive Hz, bandwidth, power, squelch, `RPT`,
transmit Hz, CTCSS Hz, `D023N` DCS or `-`).

Through a repeater the shared clock needs the repeater's delay D: `!RPT DELAY <ms>`
(`--repeater-delay`). Slow repeaters (store-and-forward, digital) let a station hear its own
frame come back, and it then measures D itself (`!RPT` shows it).

`tools/sw_repeater.py` turns the RTL-SDR plus the Digirig and KT-8900D into a test repeater
with configurable delay, hang time, courtesy beep and ID. `tools/rpt_test.py` runs the K1 and
K5 through it: messages both ways with IDs in between, and shared-clock agreement measured on
frames the repeater sends itself.

`tools/sat_track.py` attempts the amateur FM satellite passes over the station: it follows the
Doppler shift, records the downlink on the RTL-SDR, sends short frames through the satellite
with the K5 and logs which come back (`passes`, `calibrate`, `selftest`, `run`, `status`,
`stop`, `report`; needs `pip install skyfield` and `C5R_LAT`/`C5R_LON` in `local.env`). A K1
on USB listens on the downlink as a second receiver (`run --no-k1` leaves it alone). Only
signals that move with the satellite's Doppler shift count as heard; ones that stay on one
frequency are reported as ground signals, and the K5's own transmissions are left out.

## ESP32-C3 modem

Turns any FM radio into a Chat5R station. It speaks the host line protocol on its USB port
and over Bluetooth LE (Nordic UART Service, device name `Chat5R-<CALL-ssid>`, default
`N0CALL-3`), so a phone with a BLE serial terminal app can chat through it.

Wiring, with a 3.5 mm TRRS socket laid out like a Digirig's so the same radio cables fit:

| Socket | Circuit |
|---|---|
| Tip (audio from radio) | 10 kΩ to node A; A to GND through 10 kΩ; A through 100 nF to GPIO3; GPIO3 to 3V3 and to GND through 100 kΩ each |
| Ring 1 (audio to radio) | GPIO5 through 1 kΩ to node B; B to GND through 33 nF; B through 1 µF to a 10 kΩ trimmer (other end GND); wiper to ring 1 |
| Ring 2 (PTT) | GPIO6 through 1 kΩ to the base of a 2N3904, emitter to GND, collector to ring 2 |
| Sleeve | GND |

GPIO8 drives a status LED (on while transmitting).

Build and flash (ESP-IDF via PlatformIO; the script builds from a copy in `%TEMP%` because
ESP-IDF rejects paths with spaces): `bash tools/esp32-build.sh upload`.
`python esp32/test/check_modem.py` checks the modem code on the PC against the Python modem.

Setup commands, besides the protocol's `!INFO`, `!ME`, `!TXD`, `!SEND`, `!CQ`, `!PING`
(settings are kept in flash):

| Command | Effect |
|---|---|
| `!LEVEL` | prints `!LEVEL <audio> <busy> <amp>`: the current audio level (mean deviation in ADC counts), the busy threshold and the transmit amplitude |
| `!BUSY <1-4095>` | channel-busy threshold: set it above the `!LEVEL` reading with squelch closed and below the reading with a signal |
| `!AMP <1-127>` | transmit tone amplitude; set the trimmer and this for about 2 kHz deviation |

## Licence

Apache-2.0. The firmware forks keep their upstream Apache-2.0 licences.
