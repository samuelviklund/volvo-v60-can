# Volvo V60 D3 (2012, P3) CAN signals, decoded by listening

Signals found by passively logging the CAN buses of a 2012 Volvo V60 D3 through the OBD-II port.
Nothing was sent to the car: every recording was listen-only.

> **Use at your own risk.** These findings come from one car. Byte positions and scaling may differ on
> other model years, engines or markets. Anything marked *candidate* is not yet confirmed.

## Hardware and software

- **Adapter:** Drew Technologies MongoosePro JLR (USB `18e1:0104`)
- **Driver:** [dgcarr/Mongoose-USB-2-OBDII-Linux-Driver](https://github.com/dgcarr/Mongoose-USB-2-OBDII-Linux-Driver),
  an unofficial Linux J2534 driver with a SocketCAN bridge (`mongoose-socketcan`)
- **Slow bus:** needs the driver's [pull request #2](https://github.com/dgcarr/Mongoose-USB-2-OBDII-Linux-Driver/pull/2)
  (MS-CAN pin switching)
- **Logging:** `candump` from [can-utils](https://github.com/linux-can/can-utils), reading the bridge's SocketCAN interface,
  or `tools/v60_passive.py` (below)

## The two buses on the OBD port

| Bus | OBD pins | Bit rate | Traffic | Contents |
|---|---|---|---|---|
| Fast (HS-CAN) | 6 / 14 | 500 kbit/s | about 2,150 frames/s, 61 IDs | engine and chassis |
| Slow (MS-CAN) | 3 / 11 | 125 kbit/s | about 600 frames/s, 68 IDs | body and instrument cluster |

All IDs seen are 11-bit. A 29-bit channel on the fast bus received nothing.

## Fast bus (500 kbit/s, pins 6/14)

Bit positions use DBC notation (Motorola / big-endian, start bit = most significant bit).

| Signal | CAN ID | Bits and scaling | Status | Evidence |
|---|---|---|---|---|
| Engine speed | `0x12A` | 13 bits, start bit 52, 1 rpm | confirmed | matched the tachometer |
| Vehicle speed | `0x148` | bytes 6–7 × 0.01 km/h | confirmed | matches the odometer distance; the dashboard shows 3.3–4.6 km/h more between 60 and 140 (see below); same value in `0x1D1` and `0x299` bytes 6–7 |
| Steering wheel angle | `0x010` | 14 bits, start bit 53, × 0.0445°; direction in bit 6 (0 = left, 1 = right) | confirmed | matches the turning rate worked out from the rear wheel speeds; scale from the opendbc map; read 15.8° while the brake module reported 16.7° in one poll, so the scale may be about 6% low |
| Steering rate | `0x010` | 15 bits, start bit 22, unsigned, scale unknown | confirmed | follows the rate of change of the steering angle (0.99 correlation), whichever way the wheel turns |
| Cruise set speed | `0x167` | 8 bits, start bit 0, km/h, true speed | confirmed | whole km/h, rounded down from the speed held: 56 with 60 on the display, 66 with 70, 76 with 80, 86 with 90, 96 with 100, 106 with 110, 115 with 119 and 120, 125 with 130, 135 with 140, 136 with 141 |
| Cruise set/+ and − buttons | `0x127` | bit 63 = set/+, bit 48 = − | confirmed | each press after a set changed the set speed by 1 |
| Brake pressure | `0x20A` | 10 bits, start bit 17, unit unknown | confirmed | rises with harder braking: deceleration is about 0.021 m/s² per step (0.87–0.93 correlation); reached 271; same value in `0x148`, 10 bits, start bit 33 |
| Odometer (copy) | `0x3D2` bytes 3–5; `0x3EE`, `0x415` bytes 5–7 | 3 bytes, km | confirmed | stepped by 1 km in all three at once |
| Tank level | `0x496` | byte 5 = sender A, byte 7 = sender B, each 0–170; level = (A + B) ÷ 340 | confirmed | 27–28% with the tank at 25%, 95% at 98%; sender A swings with acceleration while driving, so read it at standstill or average it; the senders run opposite to the voltages the central module reports for them (`0x4117`, `0x4118`), about 245 − raw ÷ 3, from one poll; even at standstill the level fell from about 78.5% to 76.4% over 9 minutes of idling, with sender B going from 115 to 90 while A went from 153 to 170 |
| Fuel used | `0x391` | byte 2, 8-bit rolling counter | not calibrated | rate follows engine load (0.94 correlation) |
| Engine load | `0x475` | byte 0, unit unknown | candidate | follows the fuel counter's rate more closely than any other field (0.96–0.98 correlation) and follows fuel per engine revolution (0.93–0.94 correlation over two 69 km drives), as torque would; 0 to 132 seen, apart from 255 for a moment at startup; reads 0 at idle, so it is not load in the usual sense, more like torque above idle; byte 1 follows engine speed |
| Wheel speeds | `0x220` (right rear, left rear), `0x235` (right front, left front) | 16 bits, start bits 39 and 55, × 0.01, offset −327.68 km/h | confirmed | all four within about 1% of vehicle speed; on straight motorway stretches the fronts read 0.6% above the rears in both drives, and vehicle speed follows the fronts; read positive in reverse too; which wheel is which is from the opendbc map, not checked |
| Brake pressed | `0x12A` | bit 38 | confirmed | set while the car slows down; `0x160` byte 7 bit 1 follows it |
| Accelerator pedal | `0x020` | 10 bits, start bit 17, scale unknown | confirmed | rests at 83–85, reached 462, at rest while braking, rises with acceleration; `0x115`, 12 bits, start bit 19, follows it |
| Gear | `0x063` | byte 5, low 4 bits: 8–13 = gears 1–6, 14 = reverse | confirmed | each forward gear has its own engine speed / vehicle speed ratio, from about 116 (1st, torque converter slipping) to 17.7 rpm per km/h (6th); in reverse the yaw sensor runs opposite to the turning rate from the rear wheel speeds; 8 is also shown at standstill and in P and N (see the selector lever below); `0x160` bit 12 is set in reverse in both drives, `0x148` bit 38 in one |
| Gear selector | `0x063` | 2 bits, start bit 54 (byte 6, bits 5–6): 0 = P, 1 = R, 2 = N, 3 = D | confirmed | gave the same codes as the gearbox module's gear display (`0x6310`) through a P → R → N → D poll, and followed both P → R → N → D shifts in a drive |
| Indicators | `0x40F` | 2 bits, start bit 33: 0 = off, 1 = left, 3 = right | confirmed | all nine uses matched the direction of the turn; on for 5–17 s at a time while driving; shows that an indicator is on, not each flash |
| High beam | `0x496` | bit 23 | confirmed | on twice in one drive, matching the two times it was used |
| Coolant temperature | `0x3D3` | byte 4 − 60 °C | candidate | read 82 while the engine module reported 82.3 °C in one poll; with this offset it starts at 29–38 °C and holds 84–88 °C on the motorway; 0.75 × raw − 24 fits that one point too, but −60 also fits the gearbox oil temperature below |
| Gearbox oil temperature | `0x471` | byte 6 − 60 °C | candidate | read 75 while the gearbox module reported 75 °C in one poll; climbs slowly through a drive (28 → 83 °C in 42 minutes) and was 32 °C after 3.5 hours parked |
| Accelerator, zero-based | `0x3D3` | byte 0, scale unknown | candidate | follows `0x020`; 0 at rest, reached 177 |
| Yaw rate | `0x150` | 12 bits, start bit 3, about 0.040°/s per step, centre 2048 | candidate | scale fitted against the rear wheel speed difference over two 69 km drives, assuming a 1.585 m rear track (0.90 correlation); reads 2048 at standstill |
| Sideways acceleration | `0x150` | 10 bits, start bit 17, about 0.04 m/s² per step, centre near 512 | candidate | follows speed × turning rate; scale approximate |
| Forward acceleration | `0x299` | 10 bits, start bit 25, 0.037 m/s² per step, centre 511 | confirmed | matches the change in vehicle speed over two 69 km drives (0.99 correlation; fits of 0.0369 and 0.0372) |
| Cruise cancel button | `0x127` | bit 60 | confirmed | 7 presses in each of two drives, every one took cruise from engaged to off; the 2015 map has it at bit 61 |
| Cruise on button | `0x127` | bit 58 | confirmed | one press at the start of each of two drives, each switching the armed bit on; the 2015 map has it at bit 59 |
| Cruise armed | `0x12A` | bit 37 | confirmed | switched on at the on-button press in both drives and stayed on to the end; cruise was never engaged while it was off |
| Cruise engaged | `0x12A` | bit 21 (same in `0x167` bit 53) | confirmed | on at each set, off at the cancel press, and off again 0.1 s after the brake was pressed |
| Wheel spin | `0x148` | bit 15 | candidate | on 16 times across two drives, about 2 s each, always while accelerating; the front wheels were 4–27% faster than the rears at the peak, against 0.6% normally; either traction control working or spin detected; the driver saw the wheel spin light come on a few times during these drives, times not matched |
| Start/stop function | `0x322` | byte 1, bit 0: 1 = on, 0 = switched off | confirmed | went to 0 when the start/stop button was pressed, about 6 s after an auto stop ended |
| Start/stop button | `0x070` | bit 18 (byte 2, bit 2) | candidate | one press in one recording: on for 0.18 s, starting 61 ms before the start/stop function above went to 0; not set in any other fast-bus recording (about 620,000 frames of this ID in all); nothing else in the frame changed with it |
| Auto stop, meaning unclear | `0x322` | byte 0, bit 2 | candidate | went from 1 to 0 just before an auto stop and back to 1 just after the restart, but was also 0 for a whole earlier drive with the engine running; in a later drive it cleared at 125 km/h and then changed 10 more times at 64–92 km/h, so it does not only mark an auto stop; possibly "auto stop available" |

The speeds on the bus are true speeds. The speedometer and the cruise control display, which agree with each other,
show more: 3.3 km/h more at 60, 3.7 at 70, 80 and 90, 3.9 at 100, 4.0 at 110, 4.1 at 120, 4.4 at 130 and 4.6 at 140.
These come from the speed the car held at each cruise setting in one drive. Below 60 is not measured.

Engine speed, vehicle speed, wheel speeds, steering angle, brake, brake pressure, accelerator, cruise set speed, cruise
set/+ and − buttons, indicators, high beam and the start/stop function come from
[commaai/opendbc](https://github.com/commaai/opendbc) `volvo_v60_2015_pt.dbc` (MIT licence). They were checked
against this car where marked.

## Slow bus (125 kbit/s, pins 3/11)

Start bits use the same DBC notation as the fast bus.

| Signal | CAN ID | Bits and scaling | Status | Evidence |
|---|---|---|---|---|
| Vehicle speed | `0x310` | bytes 3–4 × 0.01 km/h | confirmed | gives 0.99 and 1.00 km between odometer steps, 0 when parked; same value in `0x06F` bytes 1–2 |
| Engine speed | `0x0FD` | 13 bits, start bit 44, 1 rpm | confirmed | idles at 750 like `0x12A` on the fast bus, reads 0 with the engine off, and gives the same rpm per km/h as gears 4–6 |
| Tank level | `0x496` | byte 3 = sender A, byte 1 = sender B, each 0–170; level = (A + B) ÷ 340 | confirmed | 25–27% with the tank at 25%, 95% at 98%; during a fill sender A went to 170 first, then sender B climbed step by step; sender A swings with acceleration while driving |
| Coolant temperature | `0x458` | byte 0 − 40 °C (same value in `0x490` byte 2) | candidate | 72 °C, then 85 to 94 °C on a drive, then 81–82 °C parked, in step with the fast bus within a minute of each recording |
| Odometer | `0x315` | bytes 5–7, km (same value in `0x455`, `0x4C0`) | confirmed | matched the dashboard, steps once per km |
| Distance counter | `0x3C0` | byte 7, 8-bit rolling counter, about 1 m per count | confirmed | 986–994 counts per km in three recordings; stands still when the car does |
| Forward acceleration | `0x315` | 10 bits, start bit 25, centre near 511, scale not worked out | candidate | follows the change in vehicle speed (0.91 correlation); same layout as `0x299` on the fast bus |
| Brake pressed | `0x245` | byte 0, bit 2 (`0x0FD` byte 4 bit 2 moves with it) | candidate | set in 16 separate braking events on one drive and never while accelerating; not checked against the pedal |
| Range | `0x3C0` | 10 bits: low 2 bits of byte 0 + byte 1, km | confirmed | matched 230 km and 830 km |
| Trip meter T1 | `0x4E5` | bytes 4–5, low 14 bits × 0.1 km | confirmed | matched, and went to 0.0 on reset |
| Trip meter T2 | `0x4E5` | bytes 6–7, low 14 bits × 0.1 km | confirmed | matched the dashboard |
| Clock | `0x201` | byte 4 = hours, byte 3 = minutes | confirmed | matched the dashboard clock |
| Clock with seconds | `0x2E7` | byte 4 = hours, byte 3 = minutes, byte 2 = seconds | confirmed | stayed 11–12 s ahead of the laptop clock in five recordings |
| Headlights | `0x153` | byte 1, bit 0 | confirmed | set and cleared with the switch |
| Indicator flash | `0x023` | byte 3: bit 6 = left, bit 7 = right | confirmed | toggles 0.3 s on / 0.3 s off while an indicator is on |
| Driver door closed | `0x110` | byte 6, bit 0: 1 = closed | candidate | 0 for 5 s after the engine was stopped at a fuel stop and for 3 s just before the restart; 1 in every other recording |
| Ignition on | `0x153` | byte 0, bit 2 (about 25 bits in other IDs move with it, such as `0x100` byte 1 bit 7) | candidate | cleared 24 s after the engine stopped and set again 3 s before the restart; from timing alone |
| Locked or going to sleep | `0x2D5` | byte 0, bits 3–4 (`0x310` byte 1 bit 6 moves with them) | candidate | cleared 4 s before the bus went quiet and set again when it woke; from timing alone |
| Trip computer thumbwheel | `0x110` | byte 5, bits 1–5, click counter | confirmed | one step per click, wraps after 31 |
| Tank sender B, raw | `0x4A0` | 10 bits, start bit 33, falls as the tank fills; likely the sender voltage, raw × 5 ÷ 1023 V | candidate | 734 with that side empty, fell in step with sender B during a fill, 60–77 when full; bytes 6–7 (low 10 bits) look like the same for sender A, about 237 before and 60 after |
| Average fuel use | `0x3C0` | byte 3 × 0.1 L/100 km | candidate | matched the trip computer once |
| Average speed | `0x4E5` | byte 1, km/h | candidate | matched the trip computer once |
| Distance to service | `0x3C0` | bytes 4–5, low 14 bits, km | candidate | counts down 1 per km (3010 to 3003); not compared with the service interval |

The top 2 bits of each trip meter field are flags: they stayed set through a trip reset. The distance to service field
has the same layout.

## Ruled out

- `0x245` byte 1 as outside temperature: unchanged while the display went from 1 to 0 °C.
- `0x4A0` byte 4 as outside temperature: its low 2 bits are the top of the raw tank sender reading, so it only moved
  at a fill.
- `0x458`, `0x2A0`, `0x264` as tank level: none moved when the tank was filled.
- `0x322`, `0x325`, `0x4A3`, `0x140` (fast bus) as tank level: no byte followed the fill from 25% to 98%. `0x140` is
  identical; the others differ only in counters, status bits or a single step.
- `0x2C0` byte 1 as tank level: changed from 71 to 162 between two drives with no refuel in between. Bytes 0–5 hold a
  pattern that stays fixed within a recording and changes between sessions.
- `0x167` byte 0 (upper 7 bits) as engine oil temperature: matched the engine module's 87 °C in one poll, but it only
  takes the values 84–87: 86–87 at idle and 84–85 while driving, with a cool engine too.
- `0x1FF` byte 2 − 40 as gearbox oil temperature: matched the gearbox module's 75 °C in one poll, but it only steps
  between 82–83 (idling before a drive), 74–75 (driving and after) and −29 (engine off).

## Not found on the slow bus

- Which trip computer page is on display: only the thumbwheel clicks are sent.
- Outside temperature.

## Diagnostic identifiers

These are values the modules give when asked, with known scaling. They can serve as a reference for the broadcast
signals above. Reading them means sending requests to the car. The fast-bus ones in `tools/poll.py` were read on this car
on 24 December 2026: every request was answered. These have not been tried yet:

- **Fast bus, added afterwards:** battery charge, temperature and current, start/stop inhibit reasons
  and counters (CEM), brake line pressure (BCM), injection
  mass, accelerator pedal and fuel temperature (ECM).
- **Slow bus, all of them:** fuel level, the two tank senders in litres, consumed fuel and distance since service (DIM),
  and outside temperature (CCM).
- **Everything read by `--health`** (see [Health values](#health-values)), on both buses.
- **Fault codes (`--faults`)** (see [Fault codes](#fault-codes)), on both buses.

The modules answer "read data by identifier" (service `0x22`) on the bus they sit on. Values are big-endian and
unsigned unless marked signed. Some identifiers may not answer on every software version.

| Module | Bus | Request ID | Reply ID |
|---|---|---|---|
| Central electronic module (CEM) | fast | `0x726` | `0x72E` |
| Brake control module (BCM) | fast | `0x760` | `0x768` |
| Engine control module (ECM) | fast | `0x7E0` | `0x7E8` |
| Transmission control module (TCM) | fast | `0x7E1` | `0x7E9` |
| Steering angle sensor (SAS) | fast | `0x797` | `0x79F` |
| Power steering control module (PSCM) | fast | `0x730` | `0x738` |
| Park brake module (EPB) | fast | `0x756` | `0x75E` |
| Forward sensing module (FSM) | fast | `0x764` | `0x76C` |
| Closing velocity module (CVM) | fast | `0x793` | `0x79B` |
| Driver information module (DIM) | slow | `0x720` | `0x728` |
| Climate control module (CCM) | slow | `0x733` | `0x73B` |
| Infotainment control module (ICM) | slow | `0x784` | `0x78C` |
| Driver door module (DDM) | slow | `0x740` | `0x748` |
| Passenger door module (PDM) | slow | `0x741` | `0x749` |
| Keyless vehicle module (KVM) | slow | `0x731` | `0x739` |
| Park assist module (PAM) | slow | `0x736` | `0x73E` |
| Combustion preheater module (CPM) | slow | `0x7E3` | `0x7EB` |

The engine, transmission and brake modules can also stream chosen identifiers repeatedly after one request ("read
data by periodic identifier"), on IDs of their own: `0x6A0`–`0x6A2` for the ECM, `0x6A4`–`0x6A7` for the TCM and
`0x6B0`–`0x6B1` for the BCM. These IDs are silent in the recordings so far. The request format is not worked out.

### Central electronic module (CEM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Tank sender A | `0x4117` | 2 bytes, raw × 5 ÷ 1023 V |
| Tank sender B | `0x4118` | 2 bytes, raw × 5 ÷ 1023 V |
| Battery voltage | `0x402A` | 1 byte, raw ÷ 20 + 6 V |
| Battery current | `0x4090` | 2 bytes, raw ÷ 16 − 512 A |
| Battery state of charge, estimated | `0x4028` | 1 byte, % |
| Battery temperature, estimated | `0x4029` | 1 byte, raw − 40 °C |
| Support battery voltage | `0x417E` | 1 byte, raw ÷ 10 V |
| Requested charge voltage | `0x411D` | 1 byte, raw × 0.1 V |
| Key position | `0x411F` | 1 byte: 0 = out, 1 = in, 2 = accessory, 3 = ignition on, 4 = cranking |
| Doors and locks | `0xC150` | bit flags: each door, tailgate, lock and unlock switches |
| Start/stop inhibit reasons | `0x41A9` | 1 byte, bit flags, see below |
| Start/stop counters | `0x4191` | 36 bytes, see below |
| Lamp outputs | `0x7151` | bit flags, with low beam, high beam, position lamps and indicators separate |
| Lighting switch inputs | `0x7150` | bit flags: indicator switch left and right, hazard switch |
| High beam switch | `0x711C` | 1 byte, code |
| Brake light status | `0x2B1E` | 1 byte, bit flags |
| Cruise control switches | `0x4128` | 1 byte, bit flags |
| Wiper switch inputs | `0xA460` | bit flags |
| Wiper outputs | `0xA461` | bit flags |
| Clutch pedal | `0x2B26` | 1 byte, raw × 0.5 % |
| Ambient light sensor | `0x721C` | 2 bytes, raw × 5 ÷ 1023 V |
| Twilight sensor | `0x412A` | 2 bytes, V |
| Car configuration | `0xF106` | 254 bytes, see below |

#### Start/stop

`0x41A9` gives the battery-related reasons for blocking start/stop, one bit each (bit 7 = most significant):

| Bit | Reason |
|---|---|
| 7 | Support battery voltage too low |
| 6 | Support battery average voltage too low |
| 5 | Battery current too high |
| 4 | Battery voltage too low |
| 3 | Battery state of charge too low |
| 2 | Battery capacity too low |
| 1 | Battery voltage too low for a cold start |
| 0 | Battery predicted to become too weak for a restart too soon into an auto stop |

`0x4191` holds counters, big-endian and unsigned. "Standby" is taken to mean during an auto stop:

| Bytes | Counter |
|---|---|
| 0–3 | Engine in standby |
| 4–7 | Engine run requested while running |
| 8–9 | Engine run requested in standby |
| 10–11 | Engine run inhibited in standby |
| 12–13 | Current too high in standby |
| 14–15 | Voltage too low in standby |
| 16–17 | State of charge too low while running |
| 18–19 | State of charge too low in standby |
| 20–21 | Battery capacity too low |
| 22–23 | Cold crank capacity too low |
| 24–25 | Support battery voltage too low in standby |
| 26–27 | Support battery average voltage too low |
| 28–29 | Warm crank capacity too low |
| 30–31 | Driving cycles in battery refresh charging |
| 32–35 | Spare |

#### Car configuration

The reply to `0xF106` is 254 bytes. Byte 0 is the number of bytes after the checksum (252), byte 1 is the checksum
(the sum of the bytes after it, modulo 256), and the rest hold one parameter per byte, 203 of them numbered.
Counting from 0, parameter *n* is byte *n* + 1. The most useful ones:

| Byte | Parameter | Codes | This car |
|---|---|---|---|
| 6 | Engine | `0x1A` = D5204T3; others in `tools/poll.py` | `0x1A`, D5204T3 |
| 10 | Gearbox | `0x01` = M66 FWD, `0x02` = M66 AWD, `0x03` = TF-80SC, `0x04` = TF-80SC AWD, `0x08` = MPS6, `0x10` = MMT6 | `0x03`, TF-80SC |
| 12 | Fuel tank volume | `0x01` = 70 L, `0x02` = 80 L, `0x03` = 68 L, `0x04` = 75 L, `0x05` = 72 L; others in `tools/poll.py` | `0x03`, 68 L |
| 23 | Additional heater | `0x01` = no, `0x02` = yes, `0x03` and `0x04` = fuel-fired parking heater | `0x03`, fuel-fired parking heater |
| 24 | Cruise control | `0x01` = no, `0x02` = plain, `0x03` and up = adaptive | `0x02`, plain |
| 52 | Tyre circumference | one code per size in mm, listed in `tools/poll.py` | `0x03`, 1990 mm |
| 53 | Service interval | distance, months and engine hours, such as `0x08` = 30,000 km / 12 months / 1100 h | `0x01`, user defined |
| 55 | Heated front seats | `0x01` = no, `0x02` = yes | `0x02`, yes |
| 60 | Parking assistance | `0x01` = no, `0x02` = rear, `0x03` = front and rear | `0x02`, rear |
| 193 | City Safety | `0x01` = no, `0x02` and `0x03` = fitted | `0x03`, fitted |

`tools/poll.py --config` reads this once and prints these parameters.

### Health values

`tools/poll.py --health mongoose0` reads these once, prints them and exits. With `--bus slow`, and the bridge on the slow
bus, it reads the DIM ones instead. The scaling comes from VIDA; a `?` in the output means VIDA gives no unit.

| Value | Module | Identifier |
|---|---|---|
| Particulate filter: soot mass, differential pressure | ECM | `0xD9F2`, `0xD9F3` |
| Particulate filter: distance since replacement, oil ash, operating time, regeneration counts, fuel used since the last one | ECM | `0xDB11` |
| Particulate filter: time in regeneration mode | ECM | `0xDAE3` |
| Injector adjustment codes, one per cylinder | ECM | `0xDB0B` |
| Oil level (raw), soot in oil | ECM | `0xD9DB`, `0xDADE` |
| Distance with the engine light on, distance since fault codes were cleared | ECM, TCM | `0xF421`, `0xF431` |
| Battery: days in service, voltage, state of charge, temperature, charge balance | CEM | `0x4027`, `0x402A`, `0x4028`, `0x4029`, `0x41A5` |
| Battery: how often each range of quiescent current was measured | CEM | `0x40D7` |
| Distance, months and engine hours since the last service, odometer at that service | DIM | `0x630E`, `0x61CC` |
| Odometer, and flags for modules whose odometer was tampered with | DIM | `0x61BB`, `0xEE9D` |

### Fault codes

`tools/poll.py --faults mongoose0` asks the CEM, BCM, ECM and TCM for their stored fault codes ("read fault codes by
status mask", service `0x19`), prints them and exits; with `--bus slow` it asks the DIM and CCM. It lists codes that are
failing now, failed this drive cycle, pending, confirmed or requesting a warning light, as letter and digits with the
failure type after the dash (`U0100-00`), without a description. It only reads; it cannot clear codes. Run it before
and after a test that sends frames and compare the two lists.

### Brake control module (BCM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Wheel speed, left front | `0x2B06` | 1 byte, km/h |
| Wheel speed, right front | `0x2B07` | 1 byte, km/h |
| Wheel speed, left rear | `0x2B08` | 1 byte, km/h |
| Wheel speed, right rear | `0x2B09` | 1 byte, km/h |
| Vehicle speed | `0xF40D` | 1 byte, km/h |
| Brake line pressure | `0x2B0D` | 2 bytes signed, raw ÷ 3 bar |
| Brake pedal position | `0x2B35` | 2 bytes, raw × 0.04 mm |
| Steering wheel angle | `0x3302` | 2 bytes, raw × 0.1 − 780° |
| Forward acceleration | `0x2B11` | 2 bytes signed, raw × 0.001 g |
| Yaw rate | `0x2B0B` | 2 bytes signed, scale uncertain |
| Sideways acceleration | `0x2B0C` | 2 bytes signed, scale uncertain |
| Roll rate | `0x2800` | 2 bytes signed, raw × 0.2 °/s |
| Outside temperature | `0xDD05` | 1 byte, raw − 40 °C |
| Supply voltage | `0xDD02` | 1 byte, raw × 0.25 V |

### Engine control module (ECM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Engine speed, averaged | `0xD96F` | 2 bytes, rpm |
| Engine torque | `0xD952` | 2 bytes, raw ÷ 10 Nm |
| Accelerator pedal | `0xD929` | 2 bytes, raw ÷ 81.92 % |
| Vehicle speed | `0xDA2F` | 2 bytes, raw ÷ 100 km/h |
| Injection mass | `0xD9BE` | 2 bytes, raw ÷ 100 mg per stroke |
| Fuel mass set value | `0xD9C0` | 2 bytes signed, raw ÷ 100 mg per stroke |
| Air mass flow | `0xD915` | 2 bytes, raw ÷ 10 kg/h |
| Air mass per cylinder | `0xD916` | 2 bytes, raw ÷ 10 mg per stroke |
| Boost pressure | `0xD941` | 2 bytes signed, raw ÷ 10 kPa |
| Boost pressure, desired | `0xD9E4` | 2 bytes, raw ÷ 10 kPa |
| Rail pressure | `0xDA02` | 2 bytes signed, raw × 100 hPa |
| Rail pressure, setpoint | `0xD9FF` | 2 bytes, raw × 100 hPa |
| Atmospheric pressure | `0xD937` | 2 bytes, hPa |
| Throttle valve position | `0xDA18` | 2 bytes, raw ÷ 81.92 % |
| EGR valve duty cycle | `0xD96E` | 2 bytes, raw ÷ 81.92 % |
| Coolant temperature | `0xD954` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Engine oil temperature | `0xD9DC` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Intake air temperature | `0xD9AA` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Fuel temperature | `0xD99C` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Outside air temperature, as received | `0xD99B` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Exhaust temperature before the catalyst | `0xD9E3` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Exhaust temperature before the particulate filter | `0xD9F9` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Soot mass in the particulate filter | `0xD9F2` | 2 bytes signed, raw ÷ 100 g |
| Particulate filter differential pressure | `0xD9F3` | 2 bytes signed, hPa |
| Oil level | `0xD9DB` | 2 bytes, raw ÷ 10 mm |
| Alternator current | `0xD924` | 2 bytes, raw × 0.01 A |
| Battery voltage | `0xD93B` | 2 bytes, raw ÷ 51.15 V |

### Transmission control module (TCM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Gear display | `0x6310` | 1 byte: 0 = P, 1 = R, 2 = N, 3 = D, higher = manual gears |
| Gear ratio, measured | `0x1E16` | 2 bytes, raw ÷ 4096 |
| Gear ratio, commanded | `0x1E19` | 2 bytes, raw ÷ 1000 |
| Input shaft speed | `0x1E2F` | 2 bytes, rpm |
| Output shaft speed | `0x1E1B` | 2 bytes, rpm |
| Torque converter slip | `0x1E14` | 2 bytes signed, rpm |
| Torque converter lock-up | `0x1E24` | 1 byte: 0 = open, 1 = slipping, 3 = locked |
| Gearbox oil temperature | `0x1E3F` | 2 bytes signed, °C |
| Engine speed | `0xDD8C` | 2 bytes, rpm |
| Crankshaft torque | `0xDD8D` | 2 bytes signed, raw ÷ 10 Nm |
| Accelerator pedal | `0xDD8E` | 2 bytes, raw × 0.1 % |
| Calculated load | `0xE50F` | 1 byte, raw × 100 ÷ 255 % |
| Vehicle speed | `0xDD84` | 2 bytes, raw × 0.1 km/h |
| Coolant temperature | `0xF405` | 1 byte, raw − 40 °C |

### Steering angle sensor (SAS)

| Value | Identifier | Size and scaling |
|---|---|---|
| Steering wheel angle | `0x203A` | first 2 bytes, raw × 45 ÷ 1024°; rate and status follow |
| Steering wheel angle, sensor signals | `0xEE30` | first 2 bytes, raw × 0.04395°; velocity and status follow |

### Power steering control module (PSCM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Steering wheel rotation speed | `0x3301` | 1 byte, raw × 4 °/s |
| Pump motor current | `0x4139` | 1 byte, raw × 0.5 A |
| Pump motor speed | `0x413C` | 1 byte, raw × 20 rpm |
| Pump motor temperature | `0xD11C` | 1 byte, raw − 40 °C |

### Park brake module (EPB)

| Value | Identifier | Size and scaling |
|---|---|---|
| Park brake motor current, left | `0x2B33` | 2 bytes, raw × 0.01 A |
| Park brake motor current, right | `0x2B34` | 2 bytes, raw × 0.01 A |
| Rear brake disc temperature, left | `0x2B37` | 2 bytes, °C |
| Rear brake disc temperature, right | `0x2B38` | 2 bytes, °C |

### Driver information module (DIM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Fuel level | `0xEE11` | 2 bytes, raw × 0.2 L |
| Tank sender, pump side | `0x61D1` | 2 bytes, raw × 0.1 L |
| Tank sender, ejector side | `0x61D0` | 2 bytes, raw × 0.1 L |
| Tank sender, pump side, raw | `0x61CB` | 2 bytes, ohm |
| Tank sender, ejector side, raw | `0x61CA` | 2 bytes, ohm |
| Consumed fuel | `0xEE1D` | 2 bytes, unit unknown |
| Distance since last service | `0x630E` | first 2 bytes, km; months and engine hours follow |
| Odometer | `0x61BB` | 3 bytes, km |

### Climate control module (CCM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Cabin temperature | `0x9A1B` | 2 bytes, raw ÷ 64 − 100 °C |
| Evaporator temperature | `0xD998` | 2 bytes, raw ÷ 64 − 100 °C |
| Requested fan speed | `0xD950` | 2 bytes, raw ÷ 64 % |
| In-car temperature | `0xDD04` | 1 byte, raw − 40 °C |
| Outdoor temperature | `0xDD05` | 1 byte, raw − 40 °C |
| Seat level setting, left front | `0xD936` | 2 bytes: ventilation level, then heat level, each 0–3 |
| Seat level setting, right front | `0xD935` | 2 bytes: ventilation level, then heat level, each 0–3 |
| Seat level setting, second row left | `0xD938` | 2 bytes; second byte is the heat level, 0–3 |
| Seat level setting, second row right | `0xD937` | 2 bytes; second byte is the heat level, 0–3 |
| Seat settings, left front | `0x9A21` | 3 bytes: heat temperature in °C, then cushion and backrest ventilation speed, raw × 100 ÷ 255 % |
| Seat settings, right front | `0x9A22` | 3 bytes: heat temperature in °C, then cushion and backrest ventilation speed, raw × 100 ÷ 255 % |
| Seat heat timer, front | `0xD946` | 1 byte, minutes |
| Seat heat timer, rear | `0xD947` | 1 byte, minutes |
| Climate button states | `0xD973` | 2 bytes, bit flags: seat heat left and right, seat ventilation, auto, AC, defrost, recirculation and others |
| LIN sub-node status | `0x9A1E` | bit flags: whether each seat heat module, damper motor and sensor is detected |

The seat heat modules are LIN nodes under the climate control module, so the heaters are not commanded over CAN directly.

### Infotainment control module (ICM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Steering wheel button, volume up | `0xFD5A` | 1 byte: 0 = released, 1 = pressed |
| Steering wheel button, volume down | `0xFD5B` | 1 byte: 0 = released, 1 = pressed |
| Steering wheel button, skip forward | `0xFD5C` | 1 byte: 0 = released, 1 = pressed |
| Steering wheel button, skip back | `0xFD5D` | 1 byte: 0 = released, 1 = pressed |
| Steering wheel button, yes | `0xFD59` | 1 byte: 0 = released, 1 = pressed |
| Steering wheel button, no | `0xFD5E` | 1 byte: 0 = released, 1 = pressed |
| Steering wheel button, voice | `0xFD5F` | 1 byte: 0 = released, 1 = pressed |
| Power mode | `0xDD06` | 1 byte, code: key out, key recently out and further states |
| Power mode, extended | `0xDD07` | 1 byte, code |
| Engine status | `0xDD03` | 1 byte, bit flags: running, cranking |

### Driver door module (DDM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Front window position counter | `0x40BC` | 2 bytes, counts |
| Rear window position counter | `0x40F3` | 2 bytes, counts |
| Window position status | `0xA49F` | 2 bytes, front then rear: 0 = not learned, 1 = closed, 3 = fully open |
| Mirror position | `0x40BB` | 2 bytes, X then Y |
| Front door lock and mirror motor status | `0x4171` | 1 byte: 1 = no output active, 2 = locked, 3 = unlocked, 4 = double locked |
| Rear door lock motor status | `0x4172` | 1 byte: 1 = no output active, 2 = locked, 3 = unlocked, 4 = double locked |
| Door switches and indicators | `0x417F` | bit flags: lock and unlock switches, window switches, child safety switch and indicator |

### Passenger door module (PDM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Front window position counter | `0x40BC` | 2 bytes, counts |
| Rear window position counter | `0x40F3` | 2 bytes, counts |
| Window position status | `0xA49F` | 2 bytes, front then rear: 0 = not learned, 1 = closed, 3 = fully open |
| Mirror position | `0x40BB` | 2 bytes, X then Y |
| Front door lock and mirror motor status | `0x4171` | 1 byte: 1 = no output active, 2 = locked, 3 = unlocked, 4 = double locked |
| Rear door lock motor status | `0x4172` | 1 byte: 1 = no output active, 2 = locked, 3 = unlocked, 4 = double locked |
| Door switches and indicators | `0x4180` | bit flags: lock and unlock switches, window switch, child lock |

### Keyless vehicle module (KVM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Switch inputs | `0xA113` | bit flags: door handle lock and unlock switches, key-in switch |
| Power mode | `0xDD06` | 1 byte, code: key out, key recently out and further states |
| Engine status | `0xDD03` | 1 byte, bit flags: running, cranking |

### Park assist module (PAM)

| Value | Identifier | Size and scaling |
|---|---|---|
| Rear sensor distance, corner left | `0xB112` | 1 byte, unit not given; 150 = nothing detected |
| Rear sensor distance, corner right | `0xB113` | 1 byte, unit not given; 150 = nothing detected |
| Rear sensor distance, centre left | `0xB114` | 1 byte, unit not given; 150 = nothing detected |
| Rear sensor distance, centre right | `0xB115` | 1 byte, unit not given; 150 = nothing detected |
| Front sensor distance, outer left | `0xB116` | 1 byte, unit not given; 80 = nothing detected |
| Front sensor distance, outer right | `0xB117` | 1 byte, unit not given; 80 = nothing detected |
| Front sensor distance, inner left | `0xB118` | 1 byte, unit not given; 80 = nothing detected |
| Front sensor distance, inner right | `0xB119` | 1 byte, unit not given; 80 = nothing detected |
| Sensor detection status | `0xB104` | 1 byte, one flag per sensor |
| Park assist status | `0xB105` | bit flags |

### Combustion preheater module (CPM)

Only fitted with a fuel-burning heater.

| Value | Identifier | Size and scaling |
|---|---|---|
| Coolant temperature | `0x9A00` | 1 byte, raw − 40 °C |
| Operating voltage | `0x9A01` | 1 byte, raw × 127 ÷ 2000 V |
| Operating state | `0x9A08` | 1 byte, code |
| Heater component status | `0x9A06` | 1 byte, bit flags: air fan, fuel pump, glow plug and others |
| Burning time | `0x9A0B` | 2 bytes hours, then 1 byte minutes |
| Running time | `0x9A0C` | 2 bytes hours, then 1 byte minutes |
| Start count | `0x9A0D` | 2 bytes |

### Forward sensing module (FSM)

Only fitted with adaptive cruise control.

| Value | Identifier | Size and scaling |
|---|---|---|
| Yaw rate | `0xA222` | 2 bytes signed, raw ÷ 10 °/s |
| Primary target range | `0xA223` | 2 bytes, unit not given |
| Primary target range rate | `0xA224` | 2 bytes signed, unit not given |
| Primary target angle | `0xA225` | 2 bytes signed, unit not given |
| Vehicle speed | `0xD90C` | 2 bytes, unit not given |

### Closing velocity module (CVM)

Only fitted with City Safety.

| Value | Identifier | Size and scaling |
|---|---|---|
| Vehicle speed | `0xD115` | 2 bytes signed, raw × 0.01 km/h |
| Object range | `0xD901` | 2 bytes, unit not given |
| Object range rate | `0xD902` | 2 bytes signed, unit not given |
| System status | `0xD900` | 1 byte, bit flags |

## How to record

```sh
# once per boot
sudo modprobe -a vcan can-isotp
sudo ip link add dev mongoose0 type vcan
sudo ip link set mongoose0 up

# fast bus, listen-only (no --transmit)
./build/mongoose-socketcan --stats 10 mongoose0

# slow bus, listen-only, with the pull request #2 build
./build/mongoose-socketcan --pins 3,11 --bitrate 125000 --stats 10 mongoose0

# in a second terminal: log every frame to a candump-format file
candump -l mongoose0
# or watch changing bytes live, one line per ID
cansniffer -c mongoose0
```

The bridge prints `listen only` at startup, and its `to vehicle` count should stay at 0.
Use the right bit rate for each bus: a wrong bit rate makes the adapter flag every frame as an error and can disturb
the bus. In listen-only mode the adapter still acknowledges frames at the hardware level, as every CAN node does;
it sends no data.

## Tools

Python 3 scripts with no dependencies beyond the standard library. Logs are in candump `-l` format, so the tools read
`candump` recordings and `candump` tools read theirs.

| Script | Sends to the car | What it does |
|---|---|---|
| `tools/v60_passive.py` | no | Logs every frame and decodes every signal in the DBC file for the bus (`--bus fast` or `slow`). The live line shows the main values; candidates get a `?`. Tank level is averaged over 30 s (`--tank-window`), since sender A swings when accelerating. It adds up the distance (from vehicle speed on the fast bus, the distance counter on the slow bus) and, on the fast bus, the fuel counts and counts per km. `--replay LOG` decodes a saved log and prints those totals at the end, `--csv` writes every value to a CSV file, `--ids` lists each ID with its frame rate. It refuses to start if the `--log` file already exists, so a recording is never appended to or overwritten, and while a bridge is running with `--transmit`, unless `--allow-transmitting-bridge` is given (for recording beside `poll.py`; it prints a warning and still sends nothing). |
| `tools/changes.py` | no | Finds what changed in a log around a moment, such as a button press: `tools/changes.py drive.log +120` lists bytes that changed only a few times near 120 s, and `--bits` lists single bits that were quiet before and active then. |
| `tools/poll.py` | **yes** | Reads diagnostic identifiers (see below) and, with `--faults`, stored fault codes. |
| `tools/start_stop_button.py` | **yes** | Imitates one press of the start/stop button: 18 copies of the real `0x070` frame with bit 18 set, each right after a real one. An experiment, not tried on the car yet. It sends only at 0 km/h, in P, with the engine running, then says whether the start/stop function changed. `--dry-run` prints the frames without sending. |

```sh
tools/v60_passive.py --log drive-1.log                 # fast bus, live
tools/v60_passive.py --bus slow --log body-1.log       # slow bus, live
tools/v60_passive.py --replay drive-1.log --csv drive-1.csv --step 1
```

`--ml-per-count` turns the fuel counter into litres per hour, litres used and L/100 km, once it is calibrated.

## DBC files

`dbc/v60_2012_fast.dbc` and `dbc/v60_2012_slow.dbc` hold the signals in the tables above in the standard DBC format, so
SavvyCAN, cantools, Wireshark and similar tools can decode the logs too. Each signal's comment starts with its status:
confirmed, candidate or not calibrated. The few signals that only repeat another one (the odometer and vehicle speed
copies) are left out. When a finding changes, update both the table here and the DBC file.

To read the diagnostic identifiers while recording, start the bridge with `--transmit` and run
`tools/poll.py mongoose0` beside `candump` (add `--bus slow` when the bridge is on the slow bus). This sends requests to the car; `tools/poll.py --dry-run` prints them
without sending. It has been run against this car: all requests were answered, except the ones not
tried yet, listed under [Diagnostic identifiers](#diagnostic-identifiers), and the car configuration read
back as a D5204T3 engine, TF-80SC gearbox and 68 L tank.

Before driving off with it running, let it poll for about 10 seconds parked and check the `error` column of its CSV
file: `awk -F, 'NR>1 && $8 ~ /[^\r]/' poll-*.csv` should print nothing. Values that have not been tried yet are then first
asked for at standstill.

A full round of the fast-bus values takes 3 to 4 seconds. To follow something quicker, such as a pedal press, name the
values to poll: `tools/poll.py --only accelerator_pedal,wiper_outputs mongoose0` reads each of the two about 4 times a second.

## Open work

- **Fuel counter calibration:** log every drive between two fill-ups to the click; litres ÷ total counts gives
  millilitres per count. The tank level in `0x496` gives a rough check in between. So far: 390–396 counts per km over
  two 69 km motorway drives and about 1.3 counts per second at idle with a cold engine (coolant 29–41 °C),
  0.75 warm in P and about 1.1 warm in gear; the tank level fell 16 points over those 139 km,
  which would be roughly 0.2 ml per count if the senders span the full 68 L.
- **Tank level:** check the scale against the litres added at a fill-up, and whether the two senders count equally. Allow at least
  2 points of error: the level drifted that much while idling at standstill.
- **Unexplained at a fill:** `0x330` byte 0 (80 → 112) and `0x455` byte 3 (0 → 1) on the slow bus changed at the
  restart after refuelling.
- **Temperature offsets:** coolant (`0x3D3` byte 4) and gearbox oil (`0x471` byte 6) each rest on one poll with a warm
  engine; poll during a warm-up to confirm the −60 offsets.
- **Unidentified, fast bus:** `0x3EE` byte 4 behaves like a temperature: 124–126 at the start of two drives, levelling
  off at 160, slower than coolant and faster than gearbox oil. It was 160 while the engine module reported 87 °C oil;
  poll during a warm-up to find out what it is.
- **Unidentified, slow bus:** `0x060` byte 5 and `0x48A` byte 5 fell together over 40 minutes (202 → 143, 167 → 120);
  `0x24B` byte 3 is 0 at idle and up to 180 while driving.
- **Diagnostic identifiers:** poll them while recording to settle the yaw and acceleration scales, the tank level in
  litres, the fuel counter, the engine load unit and the door, ignition and headlight candidates, and to find outside
  temperature and the wiper signal.
- **Accelerator:** find the raw value at full pedal, with the ignition on and the engine off; 462 is the highest seen
  while driving.
- **Doors, locking, ignition:** the slow-bus candidates come from one fuel stop with no notes. Record the slow bus
  while opening each door, locking, unlocking and switching the ignition on, noting the time of each.
- **Doors, parking brake (fast bus):** not operated in any recording so far; the 2015 V60 map has IDs to check (`0x3EE`, `0x2EE`).
- **Wipers:** used, but the signal is not found yet. The bits in the 2015 V60 map (`0x39B`) never changed in the
  fast-bus recordings.
- **Start/stop button:** press it 4 times, 10 seconds apart, while recording the fast bus parked with the engine running,
  to confirm `0x070` bit 18. If all four match, run `tools/start_stop_button.py` once, still parked in P, to see whether
  the function (`0x322` byte 1, bit 0) can be switched over CAN. The real `0x070` frames keep coming in between, so it may not work.
  Run `tools/poll.py --faults` before and after, to see whether the press stored a fault code.
- **Auto stop flag:** poll the inhibit reasons (`0x41A9`) while recording, to see whether they change with `0x322`
  byte 0, bit 2.
- **Speedometer offset:** measured from 60 to 140 km/h; check below 60, and check the bus speed against GPS.
- **Distance to service:** compare with the value in VIDA.
- **Outside temperature:** not found; the brake module reported 1 °C (`0xDD05`) in a poll and no fast-bus byte stayed
  at the matching raw value (41). Poll it while recording the slow bus, or record across a change of several degrees.
- **Trip averages:** confirm by resetting the trip computer averages.

## Credits

- [dgcarr/Mongoose-USB-2-OBDII-Linux-Driver](https://github.com/dgcarr/Mongoose-USB-2-OBDII-Linux-Driver) (LGPL-2.1-or-later)
- [commaai/opendbc](https://github.com/commaai/opendbc) (MIT) for the 2015 V60 fast-bus signals

## Licence

MIT, see [LICENSE](LICENSE).
