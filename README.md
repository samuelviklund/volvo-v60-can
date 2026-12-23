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
| Vehicle speed | `0x148` | bytes 6–7 × 0.01 km/h | confirmed | matches the odometer distance; the dashboard shows about 4 km/h more (see below) |
| Steering wheel angle | `0x010` | 14 bits, start bit 53, × 0.0445°; direction in bit 6 (0 = left, 1 = right) | confirmed | matches the turning rate worked out from the rear wheel speeds; scale from the opendbc map |
| Cruise set speed | `0x167` | 8 bits, start bit 0, km/h, true speed | confirmed | 56 with 60 on the dashboard, 96 with 100 |
| Cruise set/+ and − buttons | `0x127` | bit 63 = set/+, bit 48 = − | confirmed | each press after a set changed the set speed by 1 |
| Brake pressure | `0x20A` | 10 bits, start bit 17, unit unknown | confirmed | rises with harder braking |
| Odometer (copy) | `0x3D2` bytes 3–5; `0x3EE`, `0x415` bytes 5–7 | 3 bytes, km | confirmed | stepped by 1 km in all three at once |
| Fuel used | `0x391` | byte 2, 8-bit rolling counter | not calibrated | rate follows engine load (0.94 correlation) |
| Wheel speeds | `0x220` (right rear, left rear), `0x235` (right front, left front) | 16 bits, start bits 39 and 55, × 0.01, offset −327.68 km/h | confirmed | all four within about 1% of vehicle speed; read positive in reverse too; which wheel is which is from the opendbc map, not checked |
| Brake pressed | `0x12A` | bit 38 | confirmed | set while the car slows down |
| Accelerator pedal | `0x020` | 10 bits, start bit 17, scale unknown | confirmed | rests at 83–85, reached 336, at rest while braking, rises with acceleration |
| Gear | `0x063` | byte 5, low 4 bits: 8–13 = gears 1–6, 14 = reverse | confirmed | each forward gear has its own engine speed / vehicle speed ratio, from about 116 (1st, torque converter slipping) to 17.7 rpm per km/h (6th); in reverse the yaw sensor runs opposite to the turning rate from the rear wheel speeds; 8 is also shown at standstill; park and neutral not checked |
| Indicators | `0x40F` | 2 bits, start bit 33: 0 = off, 1 = left, 3 = right | confirmed | all nine uses matched the direction of the turn; on for 5–17 s at a time while driving; shows that an indicator is on, not each flash |
| High beam | `0x496` | bit 23 | confirmed | on twice in one drive, matching the two times it was used |
| Coolant temperature | `0x3D3` | byte 4 − 40 °C | candidate | warmed from 52 to 87 °C, then 82–83 °C at idle |
| Accelerator, zero-based | `0x3D3` | byte 0, scale unknown | candidate | follows `0x020`; 0 at rest, reached 118 |
| Yaw rate | `0x150` | 12 bits, start bit 3, about 0.038°/s per step, centre near 2048 | candidate | follows the turning rate from the rear wheel speeds; scale approximate |
| Sideways acceleration | `0x150` | 10 bits, start bit 17, about 0.04 m/s² per step, centre near 512 | candidate | follows speed × turning rate; scale approximate |
| Forward acceleration | `0x299` | 10 bits, start bit 25, about 0.038 m/s² per step, centre near 511 | candidate | follows the change in vehicle speed; scale approximate |
| Cruise on, cruise cancel | `0x127` | bit 58 = on, bit 60 = cancel | candidate | one press of each seen; the 2015 map has these at bits 59 and 61 |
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
| Vehicle speed | `0x310` | bytes 3–4 × 0.01 km/h | confirmed | gives 0.99 and 1.00 km between odometer steps, 0 when parked |
| Engine speed | `0x0FD` | 13 bits, start bit 44, 1 rpm | confirmed | idles at 750 like `0x12A` on the fast bus, reads 0 with the engine off, and gives the same rpm per km/h as gears 4–6 |
| Odometer | `0x315` | bytes 5–7, km (same value in `0x455`, `0x4C0`) | confirmed | matched the dashboard, steps once per km |
| Range | `0x3C0` | 10 bits: low 2 bits of byte 0 + byte 1, km | confirmed | matched 230 km and 830 km |
| Trip meter T1 | `0x4E5` | bytes 4–5, low 14 bits × 0.1 km | confirmed | matched, and went to 0.0 on reset |
| Trip meter T2 | `0x4E5` | bytes 6–7, low 14 bits × 0.1 km | confirmed | matched the dashboard |
| Clock | `0x201` | byte 4 = hours, byte 3 = minutes | confirmed | matched the dashboard clock |
| Clock with seconds | `0x2E7` | byte 4 = hours, byte 3 = minutes, byte 2 = seconds | confirmed | stayed 11–12 s ahead of the laptop clock in five recordings |
| Headlights | `0x153` | byte 1, bit 0 | confirmed | set and cleared with the switch |
| Indicator flash | `0x023` | byte 3: bit 6 = left, bit 7 = right | confirmed | toggles 0.3 s on / 0.3 s off while an indicator is on |
| Trip computer thumbwheel | `0x110` | byte 5, bits 1–5, click counter | confirmed | one step per click, wraps after 31 |
| Outside temperature | `0x4A0` | byte 4, raw ÷ 2 − 82 °C | weak candidate | 166 at 1 °C, 164 at 0 °C; scale from two points. Barely moved for over 30 minutes, then dropped within seconds at a fuel stop, so it may be something else |
| Average fuel use | `0x3C0` | byte 3 × 0.1 L/100 km | candidate | matched the trip computer once |
| Average speed | `0x4E5` | byte 1, km/h | candidate | matched the trip computer once |
| Distance to service | `0x3C0` | bytes 4–5, low 14 bits, km | candidate | counts down 1 per km (3010 to 3003); not compared with the service interval |

The top 2 bits of each trip meter field are flags: they stayed set through a trip reset. The distance to service field
has the same layout.

## Ruled out

- `0x245` byte 1 as outside temperature: unchanged while the display went from 1 to 0 °C.
- `0x458`, `0x2A0`, `0x264` as tank level: none moved when the tank was filled.
- `0x322`, `0x325`, `0x4A3`, `0x140` (fast bus) as tank level: no byte followed the fill from 25% to 98%. `0x140` is
  identical; the others differ only in counters, status bits or a single step.
- `0x2C0` byte 1 as tank level: changed from 71 to 162 between two drives with no refuel in between. Bytes 0–5 hold a
  pattern that stays fixed within a recording and changes between sessions.

## Not found on the slow bus

- Which trip computer page is on display: only the thumbwheel clicks are sent.
- Tank level: not identified. `0x330` byte 0 (80 → 112) and `0x455` byte 3 (0 → 1) changed across the fill and are
  unexplained.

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

## Open work

- **Fuel counter calibration:** log every drive between two fill-ups to the click; litres ÷ total counts gives
  millilitres per count.
- **Tank level:** not found yet. Record the fast bus across a refuel, from before switching off until a minute after
  restarting.
- **Tank level leads:** watch `0x330` byte 0 and `0x455` byte 3 on the slow bus across a second refuel.
- **Gear:** find the values for park and neutral.
- **Accelerator:** find the raw value at full pedal, with the ignition on and the engine off.
- **Doors, parking brake:** not operated in any recording so far; the 2015 V60 map has IDs to check (`0x3EE`, `0x2EE`).
- **Wipers:** used, but the signal is not found yet. The bits in the 2015 V60 map (`0x39B`) never changed in the
  fast-bus recordings.
- **Speedometer offset:** compare the dashboard with the bus at steady low speeds.
- **Distance to service:** compare with the value in VIDA.
- **Outside temperature:** confirm the scale at a temperature several degrees away.
- **Trip averages:** confirm by resetting the trip computer averages.

## Credits

- [dgcarr/Mongoose-USB-2-OBDII-Linux-Driver](https://github.com/dgcarr/Mongoose-USB-2-OBDII-Linux-Driver) (LGPL-2.1-or-later)
- [commaai/opendbc](https://github.com/commaai/opendbc) (MIT) for the 2015 V60 fast-bus signals

## Licence

MIT, see [LICENSE](LICENSE).
