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
| Vehicle speed | `0x148` | bytes 6–7 × 0.01 km/h | confirmed | matched the speedometer |
| Odometer (copy) | `0x3D2`, `0x3EE`, `0x415` | 3 bytes, km | confirmed | stepped by 1 km in all three at once |
| Fuel used | `0x391` | byte 2, 8-bit rolling counter | not calibrated | rate follows engine load (0.94 correlation) |
| Tank level | `0x2C0` | byte 1, roughly 0.28 L per step | candidate | 71 at ~25%, 243 after adding 48.15 L |
| Wheel speeds | `0x220`, `0x235` | 16 bits × 0.01, offset −327.68 km/h | candidate | from the opendbc 2015 V60 map, not checked |

Engine speed, vehicle speed and wheel speeds come from
[commaai/opendbc](https://github.com/commaai/opendbc) `volvo_v60_2015_pt.dbc` (MIT licence). They were checked
against this car where marked.

## Slow bus (125 kbit/s, pins 3/11)

| Signal | CAN ID | Bits and scaling | Status | Evidence |
|---|---|---|---|---|
| Odometer | `0x315` | bytes 5–7, km (same value in `0x455`, `0x4C0`) | confirmed | matched the dashboard, steps once per km |
| Range | `0x3C0` | 10 bits: low 2 bits of byte 0 + byte 1, km | confirmed | matched 230 km and 830 km |
| Trip meter T1 | `0x4E5` | bytes 4–5, low 14 bits × 0.1 km | confirmed | matched, and went to 0.0 on reset |
| Trip meter T2 | `0x4E5` | bytes 6–7, low 14 bits × 0.1 km | confirmed | matched the dashboard |
| Clock | `0x201` | byte 4 = hours, byte 3 = minutes | confirmed | matched the dashboard clock |
| Headlights | `0x153` | byte 1, bit 0 | confirmed | set and cleared with the switch |
| Indicator stalk | `0x023` | byte 3: bit 6 = left, bit 7 = right | confirmed | set only while each position was held |
| Trip computer thumbwheel | `0x110` | byte 5, bits 1–5, click counter | confirmed | one step per click, wraps after 31 |
| Outside temperature | `0x4A0` | byte 4, raw ÷ 2 − 82 °C | candidate | 166 at 1 °C, 164 at 0 °C; scale from two points |
| Average fuel use | `0x3C0` | byte 3 × 0.1 L/100 km | candidate | matched the trip computer once |
| Average speed | `0x4E5` | byte 1, km/h | candidate | matched the trip computer once |
| Unknown countdown | `0x3C0` | byte 5, −1 per km | unknown | possibly distance to service |

The top 2 bits of each trip meter field are flags: they stayed set through a trip reset.

## Ruled out

- `0x245` byte 1 as outside temperature: unchanged while the display went from 1 to 0 °C.
- `0x458`, `0x2A0`, `0x264` as tank level: none moved when the tank was filled.
- `0x322`, `0x325`, `0x4A3`, `0x140` (fast bus) as tank level: identical at 25% and 98%.
- `0x020` as accelerator pedal (named so in the 2015 V60 map): reads 8.4% with the foot off the pedal.

## Not found on the slow bus

- The indicator lamps flashing: only the stalk position is sent.
- Which trip computer page is on display: only the thumbwheel clicks are sent.
- Tank level: nothing on the slow bus tracked a refuel.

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
- **Tank level:** confirm that `0x2C0` byte 1 falls steadily as fuel is used, and fix its scale.
- **Outside temperature:** confirm the scale at a temperature several degrees away.
- **Trip averages:** confirm by resetting the trip computer averages.

## Credits

- [dgcarr/Mongoose-USB-2-OBDII-Linux-Driver](https://github.com/dgcarr/Mongoose-USB-2-OBDII-Linux-Driver) (LGPL-2.1-or-later)
- [commaai/opendbc](https://github.com/commaai/opendbc) (MIT) for the 2015 V60 fast-bus signals

## Licence

MIT, see [LICENSE](LICENSE).
