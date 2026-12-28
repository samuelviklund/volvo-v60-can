#!/usr/bin/env python3
"""Poll a fixed list of diagnostic identifiers on a Volvo V60 (P3) and log the answers.

This TRANSMITS on the vehicle bus. It sends only "read data by identifier" (service 0x22)
requests for the identifiers listed in IDENTIFIERS below, for the car configuration with --config
or for the identifiers in HEALTH with --health, and with --faults one "read fault codes" (service 0x19)
request per module, one at a time, and nothing else. It never clears fault codes.

Needs the can-isotp kernel module and the bridge running with --transmit on the bus to poll:

    sudo modprobe can-isotp
    ./build/mongoose-socketcan --transmit --stats 10 mongoose0                                # fast bus
    ./build/mongoose-socketcan --pins 3,11 --bitrate 125000 --transmit --stats 10 mongoose0   # slow bus

Run candump -l mongoose0 in another terminal to record the broadcast frames alongside.
The CSV this writes uses the same clock as candump, so the two can be lined up afterwards.

    tools/poll.py --dry-run            # print what would be sent, send nothing
    tools/poll.py mongoose0            # poll the fast-bus modules until Ctrl-C
    tools/poll.py --bus slow mongoose0 # poll the slow-bus modules instead
    tools/poll.py --only accelerator_pedal,wiper_outputs mongoose0   # poll only these, more often
    tools/poll.py --config mongoose0   # read the car configuration once, print it and exit (fast bus)
    tools/poll.py --health mongoose0   # read the health values once, print them and exit (also with --bus slow)
    tools/poll.py --faults mongoose0   # read the stored fault codes once, print them and exit (also with --bus slow)
"""
import argparse
import csv
import socket
import struct
import sys
import time

# module: (request ID, reply ID, bus); fast = 500 kbit/s on pins 6/14, slow = 125 kbit/s on pins 3/11
MODULES = {
    "CEM": (0x726, 0x72E, "fast"),
    "BCM": (0x760, 0x768, "fast"),
    "ECM": (0x7E0, 0x7E8, "fast"),
    "TCM": (0x7E1, 0x7E9, "fast"),
    "DIM": (0x720, 0x728, "slow"),
    "CCM": (0x733, 0x73B, "slow"),
}

# (module, identifier, name, bytes, signed, scale function, unit)
IDENTIFIERS = [
    ("CEM", 0x4117, "fuel_level_sensor_a", 2, False, lambda x: x * 5 / 1023, "V"),
    ("CEM", 0x4118, "fuel_level_sensor_b", 2, False, lambda x: x * 5 / 1023, "V"),
    ("CEM", 0x402A, "battery_voltage", 1, False, lambda x: x / 20 + 6, "V"),
    ("CEM", 0x4028, "battery_state_of_charge", 1, False, lambda x: x, "%"),
    ("CEM", 0x4029, "battery_temperature", 1, False, lambda x: x - 40, "degC"),
    ("CEM", 0x4090, "battery_current", 2, False, lambda x: x / 16 - 512, "A"),
    ("BCM", 0xDD05, "outside_temperature", 1, False, lambda x: x - 40, "degC"),
    ("BCM", 0x3302, "steering_wheel_angle", 2, False, lambda x: x * 0.1 - 780, "deg"),
    ("BCM", 0x2B11, "longitudinal_acceleration", 2, True, lambda x: x * 0.001, "g"),
    # The scale and unit of the next two are uncertain; compare the raw value too.
    ("BCM", 0x2B0B, "yaw_rate", 2, True, lambda x: x * 0.2, "?"),
    ("BCM", 0x2B0C, "lateral_acceleration", 2, True, lambda x: x * 0.004, "?"),
    ("BCM", 0x2B0D, "brake_line_pressure", 2, True, lambda x: x / 3, "bar"),
    ("ECM", 0xD954, "coolant_temperature", 2, False, lambda x: (x - 2731.4) / 10, "degC"),
    ("ECM", 0xD9DC, "engine_oil_temperature", 2, False, lambda x: (x - 2731.4) / 10, "degC"),
    ("ECM", 0xD952, "engine_torque", 2, False, lambda x: x / 10, "Nm"),
    ("ECM", 0xD9BE, "injection_mass", 2, False, lambda x: x / 100, "mg/stroke"),
    ("ECM", 0xD929, "accelerator_pedal", 2, False, lambda x: x / 81.92, "%"),
    ("ECM", 0xD99C, "fuel_temperature", 2, False, lambda x: (x - 2731.4) / 10, "degC"),
    ("TCM", 0x1E3F, "gearbox_oil_temperature", 2, True, lambda x: x, "degC"),
    # 0 = P, 1 = R, 2 = N, 3 = D, higher values are the manual gears
    ("TCM", 0x6310, "gear_display", 1, False, lambda x: x, "code"),
    # 0 = key out, 1 = key in, 2 = accessory, 3 = ignition on, 4 = cranking
    ("CEM", 0x411F, "key_position", 1, False, lambda x: x, "code"),
    ("CEM", 0x711C, "high_beam_switch", 1, False, lambda x: x, "code"),
    # Bit flags, logged as hex only.
    ("CEM", 0xA460, "wiper_inputs", 0, False, None, "hex"),
    ("CEM", 0xA461, "wiper_outputs", 0, False, None, "hex"),
    ("CEM", 0x7151, "lamp_outputs", 0, False, None, "hex"),
    ("CEM", 0xC150, "doors_and_locks", 0, False, None, "hex"),
    ("CEM", 0x41A9, "start_stop_inhibit_reasons", 0, False, None, "hex"),
    # Counters in 36 bytes, logged as hex only; see README.md for the layout.
    ("CEM", 0x4191, "start_stop_counters", 0, False, None, "hex"),
    # Slow bus.
    ("DIM", 0xEE11, "fuel_level", 2, False, lambda x: x * 0.2, "L"),
    ("DIM", 0x61D1, "tank_sender_pump_side", 2, False, lambda x: x * 0.1, "L"),
    ("DIM", 0x61D0, "tank_sender_ejector_side", 2, False, lambda x: x * 0.1, "L"),
    ("DIM", 0xEE1D, "consumed_fuel", 2, False, lambda x: x, "?"),
    # First two bytes are the distance; months and engine hours follow in the raw value.
    ("DIM", 0x630E, "distance_since_service", 2, False, lambda x: x, "km"),
    ("CCM", 0xDD05, "outside_temperature", 1, False, lambda x: x - 40, "degC"),
]

# Read once with --health: (module, identifier, name, first byte, bytes, signed, scale function, unit).
# Entries with the same identifier come from one reply. Unit "?" = not given in VIDA.
HEALTH = [
    ("ECM", 0xD9F2, "particulate filter: soot mass", 0, 2, True, lambda x: x / 100, "g"),
    ("ECM", 0xD9F3, "particulate filter: differential pressure", 0, 2, True, lambda x: x, "hPa"),
    ("ECM", 0xDB11, "particulate filter: distance since replacement", 2, 2, False, lambda x: x, "?"),
    ("ECM", 0xDB11, "particulate filter: oil ash mass", 8, 4, True, lambda x: x, "?"),
    ("ECM", 0xDB11, "particulate filter: operating time", 12, 4, True, lambda x: x, "?"),
    ("ECM", 0xDB11, "particulate filter: successful regenerations", 20, 2, False, lambda x: x, ""),
    ("ECM", 0xDB11, "particulate filter: demanded regenerations", 22, 2, False, lambda x: x, ""),
    ("ECM", 0xDB11, "particulate filter: partly successful regenerations", 24, 1, False, lambda x: x, ""),
    ("ECM", 0xDB11, "particulate filter: fuel used since last regeneration", 30, 2, True, lambda x: x, "?"),
    ("ECM", 0xDAE3, "particulate filter: time in regeneration mode", 0, 4, False, lambda x: x / 1000, "s"),
    ("ECM", 0xDB0B, "injector adjustment, cylinder 1", 0, 8, False, None, "hex"),
    ("ECM", 0xDB0B, "injector adjustment, cylinder 2", 8, 8, False, None, "hex"),
    ("ECM", 0xDB0B, "injector adjustment, cylinder 3", 16, 8, False, None, "hex"),
    ("ECM", 0xDB0B, "injector adjustment, cylinder 4", 24, 8, False, None, "hex"),
    ("ECM", 0xDB0B, "injector adjustment, cylinder 5", 32, 8, False, None, "hex"),
    ("ECM", 0xD9DB, "oil level, raw", 0, 2, False, lambda x: x / 10, "mm"),
    ("ECM", 0xDADE, "soot in oil", 0, 4, False, lambda x: x, "mm3"),
    ("ECM", 0xF421, "engine module: distance with the engine light on", 0, 2, False, lambda x: x, "km"),
    ("ECM", 0xF431, "engine module: distance since fault codes were cleared", 0, 2, False, lambda x: x, "km"),
    ("TCM", 0xF421, "gearbox module: distance with the engine light on", 0, 2, False, lambda x: x, "km"),
    ("TCM", 0xF431, "gearbox module: distance since fault codes were cleared", 0, 2, False, lambda x: x, "km"),
    ("CEM", 0x4027, "battery: time in service", 0, 2, False, lambda x: x, "days"),
    ("CEM", 0x402A, "battery: voltage", 0, 1, False, lambda x: x / 20 + 6, "V"),
    ("CEM", 0x4028, "battery: state of charge", 0, 1, False, lambda x: x, "%"),
    ("CEM", 0x4029, "battery: temperature", 0, 1, False, lambda x: x - 40, "degC"),
    ("CEM", 0x41A5, "battery: charge balance", 0, 2, False, lambda x: x / 128 - 100, "Ah"),
    ("CEM", 0x40D7, "battery: quiescent current 0-9 mA, count", 0, 2, False, lambda x: x, ""),
    ("CEM", 0x40D7, "battery: quiescent current 10-19 mA, count", 2, 2, False, lambda x: x, ""),
    ("CEM", 0x40D7, "battery: quiescent current 20-29 mA, count", 4, 2, False, lambda x: x, ""),
    ("CEM", 0x40D7, "battery: quiescent current 30-39 mA, count", 6, 2, False, lambda x: x, ""),
    ("CEM", 0x40D7, "battery: quiescent current 40-79 mA, count", 8, 2, False, lambda x: x, ""),
    ("CEM", 0x40D7, "battery: quiescent current 80-119 mA, count", 10, 2, False, lambda x: x, ""),
    ("CEM", 0x40D7, "battery: quiescent current 120 mA and up, count", 12, 2, False, lambda x: x, ""),
    # Slow bus.
    ("DIM", 0x630E, "service: distance since last", 0, 2, False, lambda x: x, "km"),
    ("DIM", 0x630E, "service: time since last", 2, 2, False, lambda x: x, "months"),
    ("DIM", 0x630E, "service: engine time since last", 4, 2, False, lambda x: x, "h"),
    ("DIM", 0x61CC, "service: odometer at last", 0, 3, False, lambda x: x, "km"),
    ("DIM", 0x61BB, "odometer", 0, 3, False, lambda x: x, "km"),
    # Bits from 0: DIM, CEM, DDM, PDM, SRS, ECM, BCM.
    ("DIM", 0xEE9D, "odometer tampered flags", 0, 1, False, None, "hex"),
]

CONFIG_MODULE = "CEM"
CONFIG_IDENTIFIER = 0xF106
LONG_REPLY_TIMEOUT = 3.0  # seconds; the car configuration is about 37 frames, and fault codes can be many
# (parameter number, name, meaning of each code). The reply starts with a byte count and a checksum,
# then holds one byte per parameter, so parameter n is byte n + 1.
CONFIG_PARAMETERS = [
    (5, "engine", {
        0x02: "B6324S", 0x03: "B6324S2", 0x04: "B8444S", 0x07: "B6304T2", 0x08: "B5204T6", 0x09: "D5244T4",
        0x0D: "B6324S4", 0x0E: "B6324S5", 0x0F: "D5244T17", 0x10: "B4234S2, CNG", 0x12: "B6304T3",
        0x13: "B6304T4", 0x14: "D5244T5", 0x15: "D4204T", 0x16: "B4204S3", 0x17: "B5204T8", 0x18: "B5204T4",
        0x19: "B5254T6", 0x1A: "D5204T3", 0x1B: "D5244T11", 0x20: "B6284S", 0x23: "D4204T2",
        0x25: "B4164S4", 0x2C: "D4164T", 0x2D: "B4164T3", 0x2E: "D5204T2", 0x3F: "D5204T", 0x45: "B4204T6",
        0x48: "D5244T10", 0x4C: "B5254T10", 0x4D: "B5254T11", 0x4E: "D5244T19", 0x4F: "D5204T4",
        0x51: "D5244T14", 0x52: "B4204S4", 0x5F: "B4164T5", 0x62: "B4204T8", 0x65: "B4204S6",
        0x6B: "B5254T5", 0x6C: "B5204T9", 0x71: "B5254T8", 0x74: "B4204S7", 0x76: "D5244T16",
        0x78: "D4162T", 0x80: "B4164T", 0x8B: "D5244T15", 0x8F: "D5204T6", 0x9A: "B5254T12",
        0x9B: "D5204T7", 0xA0: "D4204T14", 0xAB: "B4204T7", 0xAE: "B4164T2",
    }),
    (9, "gearbox", {
        0x01: "M66 FWD", 0x02: "M66 AWD", 0x03: "TF-80SC", 0x04: "TF-80SC AWD",
        0x05: "Continuous variable gearbox CFT23", 0x06: "M56", 0x07: "Manual 5-speed FWD", 0x08: "MPS6",
        0x10: "MMT6", 0x11: "IB5", 0x44: "B6 FWD",
    }),
    (11, "fuel_tank_volume", {
        0x01: "70 L", 0x02: "80 L", 0x03: "68 L", 0x04: "75 L", 0x05: "72 L", 0x09: "70 L", 0x0A: "80 L",
        0x0B: "68 L", 0x0C: "75 L", 0x0D: "72 L", 0x11: "57 L", 0x12: "62 L", 0x13: "53 L", 0x14: "45 L",
    }),
    (22, "additional_heater", {0x01: "no", 0x02: "yes", 0x03: "fuel-fired parking heater", 0x04: "fuel-fired parking heater with timer"}),
    (23, "cruise_control", {
        0x01: "no", 0x02: "plain", 0x03: "adaptive", 0x04: "adaptive Stop & Go",
        0x06: "adaptive, brake limit 2", 0x07: "adaptive Stop & Go, brake limit 2",
        0x08: "adaptive, CC toggling", 0x09: "adaptive Stop & Go, ACC to CC toggling",
        0x10: "adaptive, brake limit 2, ACC to CC toggling",
        0x11: "adaptive Stop & Go, brake limit 2, ACC to CC toggling",
    }),
    (51, "tyre_circumference", {
        0x01: "1980 mm", 0x02: "1985 mm", 0x03: "1990 mm", 0x04: "1995 mm", 0x05: "2000 mm",
        0x06: "2005 mm", 0x07: "2010 mm", 0x08: "2015 mm", 0x09: "2020 mm", 0x0A: "2465 mm",
        0x0B: "2470 mm", 0x0E: "2475 mm", 0x0F: "2480 mm", 0x10: "2025 mm", 0x11: "2030 mm",
        0x12: "2035 mm", 0x13: "2040 mm", 0x14: "2045 mm", 0x15: "2050 mm", 0x16: "2055 mm",
        0x17: "2060 mm", 0x18: "2065 mm", 0x19: "2070 mm", 0x20: "2075 mm", 0x21: "2080 mm",
        0x22: "2085 mm", 0x23: "2090 mm", 0x24: "2095 mm", 0x25: "2100 mm", 0x26: "2105 mm",
        0x27: "2110 mm", 0x28: "2115 mm", 0x29: "2120 mm", 0x30: "2125 mm", 0x31: "2130 mm",
        0x32: "2135 mm", 0x33: "2140 mm", 0x34: "2145 mm", 0x35: "2150 mm", 0x36: "2155 mm",
        0x37: "2160 mm", 0x38: "2165 mm", 0x39: "2170 mm", 0x40: "2175 mm", 0x41: "2180 mm",
        0x42: "2185 mm", 0x43: "2190 mm", 0x44: "2195 mm", 0x45: "2200 mm", 0x46: "2205 mm",
        0x47: "2210 mm", 0x48: "2215 mm", 0x49: "2220 mm", 0x50: "2225 mm", 0x51: "2230 mm",
        0x52: "2235 mm", 0x53: "2240 mm", 0x54: "2245 mm", 0x55: "2250 mm", 0x56: "2255 mm",
        0x57: "2260 mm", 0x58: "1930 mm", 0x59: "1935 mm", 0x60: "1940 mm", 0x61: "1945 mm",
        0x62: "1950 mm", 0x63: "1955 mm", 0x64: "1960 mm", 0x65: "1965 mm", 0x66: "1970 mm",
        0x67: "1975 mm", 0x68: "1700 mm", 0x69: "1705 mm", 0x70: "1710 mm", 0x71: "1715 mm",
        0x72: "1720 mm", 0x73: "1725 mm", 0x74: "1730 mm", 0x75: "1735 mm", 0x76: "1740 mm",
        0x77: "1745 mm", 0x78: "1750 mm", 0x79: "1755 mm", 0x80: "1760 mm", 0x81: "1765 mm",
        0x82: "1770 mm", 0x83: "1775 mm", 0x84: "1780 mm", 0x85: "1785 mm", 0x86: "1790 mm",
        0x87: "1795 mm", 0x88: "1800 mm", 0x89: "1805 mm", 0x90: "1810 mm", 0x91: "1815 mm",
        0x92: "1820 mm", 0x93: "1825 mm", 0x94: "1830 mm", 0x95: "1835 mm", 0x96: "1840 mm",
        0x97: "1845 mm", 0x98: "1850 mm", 0x99: "1855 mm", 0xA0: "1860 mm", 0xA1: "1865 mm",
        0xA2: "1870 mm", 0xA3: "1875 mm", 0xA4: "1880 mm", 0xA5: "1885 mm", 0xA6: "1890 mm",
        0xA7: "1895 mm", 0xA8: "1900 mm", 0xA9: "1905 mm", 0xAA: "2445 mm", 0xAB: "2450 mm",
        0xAE: "2455 mm", 0xAF: "2460 mm", 0xB0: "1910 mm", 0xB1: "1915 mm", 0xB2: "1920 mm",
        0xB3: "1925 mm", 0xB4: "1980 mm", 0xB5: "1985 mm", 0xB6: "1990 mm", 0xB7: "1995 mm",
        0xB8: "2000 mm", 0xB9: "2005 mm", 0xBA: "2010 mm", 0xBB: "2015 mm", 0xBE: "2020 mm",
        0xBF: "2025 mm", 0xE0: "2440 mm", 0xE1: "2315 mm", 0xE2: "2320 mm", 0xE3: "2325 mm",
        0xE4: "2330 mm", 0xE5: "2335 mm", 0xE6: "2340 mm", 0xE7: "2345 mm", 0xE8: "2350 mm",
        0xE9: "2355 mm", 0xEA: "2360 mm", 0xEB: "2365 mm", 0xEE: "2370 mm", 0xEF: "2375 mm",
        0xF0: "2435 mm", 0xF1: "2380 mm", 0xF2: "2385 mm", 0xF3: "2390 mm", 0xF4: "2395 mm",
        0xF5: "2400 mm", 0xF6: "2405 mm", 0xF7: "2410 mm", 0xF8: "2415 mm", 0xF9: "2420 mm",
        0xFA: "2425 mm", 0xFB: "2430 mm",
    }),
    (52, "service_interval", {
        0x01: "user defined", 0x02: "15000 km / 12 months / 750 h", 0x03: "7500 miles / 12 months / 500 h",
        0x04: "12500 miles / 12 months / 750 h", 0x05: "12000 km / 12 months / 500 h",
        0x06: "5000 km / 12 months / 500 h", 0x07: "10000 km / 12 months / 500 h",
        0x08: "30000 km / 12 months / 1100 h", 0x09: "20000 km / 12 months / 750 h",
        0x10: "18000 miles / 12 months / 1100 h", 0x11: "20000 km / 12 months / 750 h",
        0x12: "9000 miles / 12 months / 500 h", 0x13: "12500 miles / 12 months / 750 h",
        0x14: "30000 km / 12 months / 650 h", 0x15: "18000 miles / 12 months / 650 h",
        0x17: "20000 km / 12 months / 500 h", 0x18: "6500 miles / 12 months / 500 h",
        0x19: "15000 km / 12 months / 500 h", 0x20: "10000 km / 6 months / 500 h",
        0x21: "20000 km / 12 months / 650 h",
    }),
    (54, "heated_front_seats", {0x01: "no", 0x02: "yes"}),
    (59, "parking_assistance", {0x01: "no", 0x02: "rear", 0x03: "front and rear"}),
    (192, "city_safety", {0x01: "no", 0x02: "mode 1", 0x03: "mode 2"}),
]

READ_DATA_BY_IDENTIFIER = 0x22
POSITIVE_REPLY_OFFSET = 0x40
NEGATIVE_REPLY = 0x7F
RESPONSE_PENDING = 0x78

SOL_CAN_ISOTP = 106  # SOL_CAN_BASE + CAN_ISOTP
CAN_ISOTP_OPTS = 1
CAN_ISOTP_TX_PADDING = 0x004

# Status bits asked for with --faults; codes with none of these set are left out.
FAULT_STATUS = {
    0x01: "failing now",
    0x02: "failed this drive cycle",
    0x04: "pending",
    0x08: "confirmed",
    0x80: "warning light requested",
}
# "read fault codes by status mask"
FAULT_REQUEST = bytes([0x19, 0x02, sum(FAULT_STATUS)])


def request_bytes(identifier):
    return bytes([READ_DATA_BY_IDENTIFIER, identifier >> 8, identifier & 0xFF])


def open_socket(interface, request_id, reply_id, timeout):
    s = socket.socket(socket.AF_CAN, socket.SOCK_DGRAM, socket.CAN_ISOTP)
    # pad requests to 8 bytes with zeros
    s.setsockopt(SOL_CAN_ISOTP, CAN_ISOTP_OPTS, struct.pack("=IIBBBB", CAN_ISOTP_TX_PADDING, 0, 0, 0x00, 0x00, 0))
    s.bind((interface, reply_id, request_id))
    s.settimeout(timeout)
    return s


def send_request(s, request, echoed):
    """Send one request and return (data, error); error is empty if the module answered.

    echoed = how many request bytes after the first the reply repeats; data is what follows them.
    """
    try:
        s.send(request)
        while True:
            reply = s.recv(4095)
            if len(reply) > echoed and reply[0] == request[0] + POSITIVE_REPLY_OFFSET:
                if reply[1:1 + echoed] != request[1:1 + echoed]:
                    continue  # late answer to an earlier request
                return reply[1 + echoed:], ""
            if len(reply) >= 3 and reply[0] == NEGATIVE_REPLY:
                if reply[2] == RESPONSE_PENDING:
                    continue
                return b"", f"negative reply 0x{reply[2]:02X}"
            return b"", f"unexpected reply {reply.hex().upper()}"
    except TimeoutError:
        return b"", "no reply"
    except OSError as error:
        return b"", f"socket error: {error}"


def read_identifier(s, identifier):
    return send_request(s, request_bytes(identifier), 2)


def print_request(module, request, name):
    request_id, reply_id, _ = MODULES[module]
    print(f"{module} {name}: send {request_id:03X}#03{request.hex().upper()}00000000, expect reply on {reply_id:03X}")


def print_config(s):
    data, error = read_identifier(s, CONFIG_IDENTIFIER)
    if error:
        print(f"car configuration: {error}", file=sys.stderr)
        return 1
    print(f"raw ({len(data)} bytes): {data.hex().upper()}")
    for number, name, codes in CONFIG_PARAMETERS:
        if number + 1 >= len(data):
            print(f"{name}: not in the reply")
            continue
        code = data[number + 1]
        print(f"{name}: {codes.get(code, 'unknown code')} (0x{code:02X})")
    return 0


def health_requests(bus):
    """The HEALTH entries for one bus, grouped by the request that reads them."""
    requests = {}
    for entry in HEALTH:
        if MODULES[entry[0]][2] == bus:
            requests.setdefault(entry[:2], []).append(entry[2:])
    return requests


def print_health(sockets, bus, gap):
    for (module, identifier), entries in health_requests(bus).items():
        data, error = read_identifier(sockets[module], identifier)
        for name, first, size, signed, scale, unit in entries:
            part = data[first:first + size]
            if error:
                text = error
            elif len(part) < size:
                text = "not in the reply"
            elif scale is None:
                text = part.hex().upper()
            else:
                text = f"{round(decode(part, size, signed, scale), 2)} {unit}".rstrip()
            print(f"{name}: {text}")
        time.sleep(gap)
    return 0


def fault_name(code):
    """Three bytes as the usual letter and digits, such as U0100-00."""
    return f"{'PCBU'[code[0] >> 6]}{code[0] & 0x3F:02X}{code[1]:02X}-{code[2]:02X}"


def print_faults(sockets, gap):
    for module, s in sockets.items():
        data, error = send_request(s, FAULT_REQUEST, 1)
        records = data[1:]  # after the byte that says which status bits the module supports
        if error:
            print(f"{module}: {error}")
        elif not records:
            print(f"{module}: no fault codes")
        for start in range(0, len(records) - 3, 4):
            status = records[start + 3]
            flags = ", ".join(text for bit, text in FAULT_STATUS.items() if status & bit)
            print(f"{module}: {fault_name(records[start:start + 3])}, status 0x{status:02X}: {flags}")
        time.sleep(gap)
    return 0


def decode(data, size, signed, scale):
    if scale is None or len(data) < size:
        return ""
    return scale(int.from_bytes(data[:size], "big", signed=signed))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("interface", nargs="?", default="mongoose0")
    parser.add_argument("--bus", choices=["fast", "slow"], default="fast", help="which bus the bridge is on (default fast)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--config", action="store_true", help="read the car configuration once, print it and exit")
    mode.add_argument("--health", action="store_true", help="read the values in HEALTH once, print them and exit")
    mode.add_argument("--faults", action="store_true", help="read the stored fault codes once, print them and exit")
    mode.add_argument("--only", metavar="NAMES", help="poll only these values, comma-separated names from IDENTIFIERS")
    parser.add_argument("--dry-run", action="store_true", help="print the requests and send nothing")
    parser.add_argument("--gap", type=float, default=0.1, help="seconds between requests (default 0.1, minimum 0.05)")
    parser.add_argument("--timeout", type=float, default=0.5, help="seconds to wait for each reply")
    parser.add_argument("--output", default=None, help="CSV file (default: poll-<unix time>.csv)")
    args = parser.parse_args()
    if args.config and args.bus != MODULES[CONFIG_MODULE][2]:
        parser.error("--config needs the fast bus")
    gap = max(args.gap, 0.05)
    identifiers = [entry for entry in IDENTIFIERS if MODULES[entry[0]][2] == args.bus]
    if args.only:
        wanted = {name.strip() for name in args.only.split(",")}
        unknown = wanted - {entry[2] for entry in identifiers}
        if unknown:
            parser.error(f"not on the {args.bus} bus: {', '.join(sorted(unknown))}; "
                         f"choose from {', '.join(entry[2] for entry in identifiers)}")
        identifiers = [entry for entry in identifiers if entry[2] in wanted]

    if args.dry_run:
        if args.config:
            print_request(CONFIG_MODULE, request_bytes(CONFIG_IDENTIFIER), "car_configuration")
        elif args.health:
            for (module, identifier), entries in health_requests(args.bus).items():
                print_request(module, request_bytes(identifier), "; ".join(entry[0] for entry in entries))
        elif args.faults:
            for module, (_, _, bus) in MODULES.items():
                if bus == args.bus:
                    print_request(module, FAULT_REQUEST, "fault_codes")
        else:
            for module, identifier, name, *_ in identifiers:
                print_request(module, request_bytes(identifier), name)
        return 0

    if args.config:
        request_id, reply_id, _ = MODULES[CONFIG_MODULE]
        return print_config(open_socket(args.interface, request_id, reply_id, max(args.timeout, LONG_REPLY_TIMEOUT)))

    timeout = max(args.timeout, LONG_REPLY_TIMEOUT) if args.faults else args.timeout
    sockets = {m: open_socket(args.interface, tx, rx, timeout) for m, (tx, rx, bus) in MODULES.items() if bus == args.bus}
    if args.faults:
        return print_faults(sockets, gap)
    if args.health:
        return print_health(sockets, args.bus, gap)
    path = args.output or f"poll-{int(time.time())}.csv"
    with open(path, "w", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(["time", "module", "identifier", "name", "raw_hex", "value", "unit", "error"])
        print(f"polling {len(identifiers)} {args.bus}-bus identifiers on {args.interface}, writing {path}; Ctrl-C to stop")
        try:
            while True:
                for module, identifier, name, size, signed, scale, unit in identifiers:
                    data, error = read_identifier(sockets[module], identifier)
                    stamp = time.time()
                    value = decode(data, size, signed, scale)
                    out.writerow([f"{stamp:.6f}", module, f"0x{identifier:04X}", name, data.hex().upper(), value, unit, error])
                    handle.flush()
                    time.sleep(gap)
        except KeyboardInterrupt:
            print("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
