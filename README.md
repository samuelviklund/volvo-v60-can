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
- **Logging:** `candump` from [can-utils](https://github.com/linux-can/can-utils), reading the bridge's SocketCAN interface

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
| Vehicle speed | `0x148` | bytes 6–7 × 0.01 km/h | confirmed | matches the odometer distance; the dashboard shows about 4 km/h more (see below); same value in `0x1D1` and `0x299` bytes 6–7 |
| Steering wheel angle | `0x010` | 14 bits, start bit 53, × 0.0445°; direction in bit 6 (0 = left, 1 = right) | confirmed | matches the turning rate worked out from the rear wheel speeds; scale from the opendbc map |
| Steering rate | `0x010` | 15 bits, start bit 22, unsigned, scale unknown | confirmed | follows the rate of change of the steering angle (0.99 correlation), whichever way the wheel turns |
| Cruise set speed | `0x167` | 8 bits, start bit 0, km/h, true speed | confirmed | 56 with 60 on the dashboard, 96 with 100 |
| Cruise set/+ and − buttons | `0x127` | bit 63 = set/+, bit 48 = − | confirmed | each press after a set changed the set speed by 1 |
| Brake pressure | `0x20A` | 10 bits, start bit 17, unit unknown | confirmed | rises with harder braking; same value in `0x148`, 10 bits, start bit 33 |
| Odometer (copy) | `0x3D2` bytes 3–5; `0x3EE`, `0x415` bytes 5–7 | 3 bytes, km | confirmed | stepped by 1 km in all three at once |
| Tank level | `0x496` | byte 5 = sender A, byte 7 = sender B, each 0–170; level = (A + B) ÷ 340 | confirmed | 27–28% with the tank at 25%, 95% at 98%; sender A swings with acceleration while driving, so read it at standstill or average it |
| Fuel used | `0x391` | byte 2, 8-bit rolling counter | not calibrated | rate follows engine load (0.94 correlation) |
| Engine load | `0x475` | byte 0, unit unknown | candidate | follows the fuel counter's rate more closely than any other field (0.96–0.98 correlation); 0 to 118 seen; byte 1 follows engine speed |
| Wheel speeds | `0x220` (right rear, left rear), `0x235` (right front, left front) | 16 bits, start bits 39 and 55, × 0.01, offset −327.68 km/h | confirmed | all four within about 1% of vehicle speed; read positive in reverse too; which wheel is which is from the opendbc map, not checked |
| Brake pressed | `0x12A` | bit 38 | confirmed | set while the car slows down; `0x160` byte 7 bit 1 follows it |
| Accelerator pedal | `0x020` | 10 bits, start bit 17, scale unknown | confirmed | rests at 83–85, reached 336, at rest while braking, rises with acceleration; `0x115`, 12 bits, start bit 19, follows it |
| Gear | `0x063` | byte 5, low 4 bits: 8–13 = gears 1–6, 14 = reverse | confirmed | each forward gear has its own engine speed / vehicle speed ratio, from about 116 (1st, torque converter slipping) to 17.7 rpm per km/h (6th); in reverse the yaw sensor runs opposite to the turning rate from the rear wheel speeds; 8 is also shown at standstill; park and neutral not checked; `0x160` bit 12 is set in reverse in both drives, `0x148` bit 38 in one |
| Indicators | `0x40F` | 2 bits, start bit 33: 0 = off, 1 = left, 3 = right | confirmed | all nine uses matched the direction of the turn; on for 5–17 s at a time while driving; shows that an indicator is on, not each flash |
| High beam | `0x496` | bit 23 | confirmed | on twice in one drive, matching the two times it was used |
| Coolant temperature | `0x3D3` | byte 4 − 40 °C | candidate | warmed from 52 to 87 °C, then 82–83 °C at idle |
| Accelerator, zero-based | `0x3D3` | byte 0, scale unknown | candidate | follows `0x020`; 0 at rest, reached 118 |
| Yaw rate | `0x150` | 12 bits, start bit 3, about 0.038°/s per step, centre near 2048 | candidate | follows the turning rate from the rear wheel speeds; scale approximate |
| Sideways acceleration | `0x150` | 10 bits, start bit 17, about 0.04 m/s² per step, centre near 512 | candidate | follows speed × turning rate; scale approximate |
| Forward acceleration | `0x299` | 10 bits, start bit 25, about 0.038 m/s² per step, centre near 511 | candidate | follows the change in vehicle speed; scale approximate |
| Cruise on, cruise cancel | `0x127` | bit 58 = on, bit 60 = cancel | candidate | one press of each seen; the 2015 map has these at bits 59 and 61 |
| Cruise engaged | `0x12A` | bit 21 (same in `0x167` bit 53) | confirmed | on at each set, off at the cancel press, and off again 0.1 s after the brake was pressed |
| Start/stop function | `0x322` | byte 1, bit 0: 1 = on, 0 = switched off | confirmed | went to 0 when the start/stop button was pressed, about 6 s after an auto stop ended |
| Auto stop, meaning unclear | `0x322` | byte 0, bit 2 | candidate | went from 1 to 0 just before an auto stop and back to 1 just after the restart, but was also 0 for a whole earlier drive with the engine running; possibly "auto stop available" |

The speeds on the bus are true speeds. The dashboard adds about 4 km/h, checked at two cruise settings (60 and 100
shown); the offset at low speed is not known.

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

## Not found on the slow bus

- Which trip computer page is on display: only the thumbwheel clicks are sent.
- Outside temperature.

## Diagnostic identifiers

These are values the modules give when asked, with known scaling. They can serve as a reference for the broadcast
signals above. None has been read on this car yet, and reading them means sending requests to the car.

The modules answer "read data by identifier" (service `0x22`) on the bus they sit on.

| Module | Bus | Request ID | Reply ID |
|---|---|---|---|
| Central electronic module (CEM) | fast | `0x726` | `0x72E` |
| Brake control module (BCM) | fast | `0x760` | `0x768` |
| Engine control module (ECM) | fast | `0x7E0` | `0x7E8` |
| Transmission control module (TCM) | fast | `0x7E1` | `0x7E9` |
| Driver information module (DIM) | slow | `0x720` | `0x728` |

| Value | Module | Identifier | Size and scaling |
|---|---|---|---|
| Tank sender A | CEM | `0x4117` | 2 bytes, raw × 5 ÷ 1023 V |
| Tank sender B | CEM | `0x4118` | 2 bytes, raw × 5 ÷ 1023 V |
| Battery voltage | CEM | `0x402A` | 1 byte, raw ÷ 20 + 6 V |
| Wiper switch inputs | CEM | `0xA460` | bit flags |
| Wiper outputs | CEM | `0xA461` | bit flags |
| Lamp outputs | CEM | `0x7151` | bit flags, with low beam, high beam, position lamps and indicators separate |
| High beam switch | CEM | `0x711C` | 1 byte, code |
| Doors and locks | CEM | `0xC150` | bit flags: each door, tailgate, lock and unlock switches |
| Key position | CEM | `0x411F` | 1 byte: 0 = out, 1 = in, 2 = accessory, 3 = ignition on, 4 = cranking |
| Outside temperature | BCM | `0xDD05` | 1 byte, raw − 40 °C |
| Steering wheel angle | BCM | `0x3302` | 2 bytes, raw × 0.1 − 780° |
| Forward acceleration | BCM | `0x2B11` | 2 bytes signed, raw × 0.001 g |
| Yaw rate | BCM | `0x2B0B` | 2 bytes signed, scale uncertain |
| Sideways acceleration | BCM | `0x2B0C` | 2 bytes signed, scale uncertain |
| Coolant temperature | ECM | `0xD954` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Engine oil temperature | ECM | `0xD9DC` | 2 bytes, (raw − 2731.4) ÷ 10 °C |
| Engine torque | ECM | `0xD952` | 2 bytes, raw ÷ 10 Nm |
| Gearbox oil temperature | TCM | `0x1E3F` | 2 bytes signed, °C |
| Gear display | TCM | `0x6310` | 1 byte: 0 = P, 1 = R, 2 = N, 3 = D, higher = manual gears |
| Fuel level | DIM | `0xEE11` | 2 bytes, raw × 0.2 L |
| Consumed fuel | DIM | `0xEE1D` | 2 bytes, unit unknown |
| Distance since last service | DIM | `0x630E` | first 2 bytes, km; months and engine hours follow |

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

To read the diagnostic identifiers while recording, start the bridge with `--transmit` and run
`tools/poll.py mongoose0` beside `candump` (add `--bus slow` when the bridge is on the slow bus). This sends requests to the car; `tools/poll.py --dry-run` prints them
without sending. The script has not been run against the car yet.

## Open work

- **Fuel counter calibration:** log every drive between two fill-ups to the click; litres ÷ total counts gives
  millilitres per count. The tank level in `0x496` gives a rough check in between.
- **Tank level:** check the scale against the litres added at a fill-up, and whether the two senders count equally.
- **Unexplained at a fill:** `0x330` byte 0 (80 → 112) and `0x455` byte 3 (0 → 1) on the slow bus changed at the
  restart after refuelling.
- **Unidentified, fast bus:** `0x471` byte 6 rose steadily over an hour (65 → 114; 25 → 74 °C with a −40 offset, so
  possibly oil or gearbox temperature); `0x3EE` byte 4 also rose steadily (119 → 157).
- **Unidentified, slow bus:** `0x060` byte 5 and `0x48A` byte 5 fell together over 40 minutes (202 → 143, 167 → 120);
  `0x24B` byte 3 is 0 at idle and up to 180 while driving.
- **Gear:** find the values for park and neutral.
- **Diagnostic identifiers:** poll them while recording to settle the yaw and acceleration scales, the tank level in
  litres, the fuel counter, the park and neutral gear values, the engine load unit and the door, ignition and
  headlight candidates, and to find outside temperature, the wiper signal and what `0x471` byte 6 is.
- **Accelerator:** find the raw value at full pedal, with the ignition on and the engine off.
- **Doors, locking, ignition:** the slow-bus candidates come from one fuel stop with no notes. Record the slow bus
  while opening each door, locking, unlocking and switching the ignition on, noting the time of each.
- **Doors, parking brake (fast bus):** not operated in any recording so far; the 2015 V60 map has IDs to check (`0x3EE`, `0x2EE`).
- **Wipers:** used, but the signal is not found yet. The bits in the 2015 V60 map (`0x39B`) never changed in the
  fast-bus recordings.
- **Speedometer offset:** compare the dashboard with the bus at steady low speeds.
- **Distance to service:** compare with the value in VIDA.
- **Outside temperature:** not found; record across a change of several degrees.
- **Trip averages:** confirm by resetting the trip computer averages.

## Credits

- [dgcarr/Mongoose-USB-2-OBDII-Linux-Driver](https://github.com/dgcarr/Mongoose-USB-2-OBDII-Linux-Driver) (LGPL-2.1-or-later)
- [commaai/opendbc](https://github.com/commaai/opendbc) (MIT) for the 2015 V60 fast-bus signals

## Licence

MIT, see [LICENSE](LICENSE).
