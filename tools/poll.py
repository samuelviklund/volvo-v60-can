#!/usr/bin/env python3
"""Poll a fixed list of diagnostic identifiers on a Volvo V60 (P3) and log the answers.

This TRANSMITS on the vehicle bus. It sends only "read data by identifier" (service 0x22)
requests for the identifiers listed in IDENTIFIERS below, one at a time, and nothing else.

Needs the can-isotp kernel module and the bridge running with --transmit on the bus to poll:

    sudo modprobe can-isotp
    ./build/mongoose-socketcan --transmit --stats 10 mongoose0                                # fast bus
    ./build/mongoose-socketcan --pins 3,11 --bitrate 125000 --transmit --stats 10 mongoose0   # slow bus

Run candump -l mongoose0 in another terminal to record the broadcast frames alongside.
The CSV this writes uses the same clock as candump, so the two can be lined up afterwards.

    tools/poll.py --dry-run            # print what would be sent, send nothing
    tools/poll.py mongoose0            # poll the fast-bus modules until Ctrl-C
    tools/poll.py --bus slow mongoose0 # poll the slow-bus module instead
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
}

# (module, identifier, name, bytes, signed, scale function, unit)
IDENTIFIERS = [
    ("CEM", 0x4117, "fuel_level_sensor_a", 2, False, lambda x: x * 5 / 1023, "V"),
    ("CEM", 0x4118, "fuel_level_sensor_b", 2, False, lambda x: x * 5 / 1023, "V"),
    ("CEM", 0x402A, "battery_voltage", 1, False, lambda x: x / 20 + 6, "V"),
    ("BCM", 0xDD05, "outside_temperature", 1, False, lambda x: x - 40, "degC"),
    ("BCM", 0x3302, "steering_wheel_angle", 2, False, lambda x: x * 0.1 - 780, "deg"),
    ("BCM", 0x2B11, "longitudinal_acceleration", 2, True, lambda x: x * 0.001, "g"),
    # The scale and unit of the next two are uncertain; compare the raw value too.
    ("BCM", 0x2B0B, "yaw_rate", 2, True, lambda x: x * 0.2, "?"),
    ("BCM", 0x2B0C, "lateral_acceleration", 2, True, lambda x: x * 0.004, "?"),
    ("ECM", 0xD954, "coolant_temperature", 2, False, lambda x: (x - 2731.4) / 10, "degC"),
    ("ECM", 0xD9DC, "engine_oil_temperature", 2, False, lambda x: (x - 2731.4) / 10, "degC"),
    ("ECM", 0xD952, "engine_torque", 2, False, lambda x: x / 10, "Nm"),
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
    # Slow bus.
    ("DIM", 0xEE11, "fuel_level", 2, False, lambda x: x * 0.2, "L"),
    ("DIM", 0xEE1D, "consumed_fuel", 2, False, lambda x: x, "?"),
    # First two bytes are the distance; months and engine hours follow in the raw value.
    ("DIM", 0x630E, "distance_since_service", 2, False, lambda x: x, "km"),
]

READ_DATA_BY_IDENTIFIER = 0x22
POSITIVE_REPLY = 0x62
NEGATIVE_REPLY = 0x7F

SOL_CAN_ISOTP = 106  # SOL_CAN_BASE + CAN_ISOTP
CAN_ISOTP_OPTS = 1
CAN_ISOTP_TX_PADDING = 0x004


def request_bytes(identifier):
    return bytes([READ_DATA_BY_IDENTIFIER, identifier >> 8, identifier & 0xFF])


def open_socket(interface, request_id, reply_id, timeout):
    s = socket.socket(socket.AF_CAN, socket.SOCK_DGRAM, socket.CAN_ISOTP)
    # pad requests to 8 bytes with zeros
    s.setsockopt(SOL_CAN_ISOTP, CAN_ISOTP_OPTS, struct.pack("=IIBBBB", CAN_ISOTP_TX_PADDING, 0, 0, 0x00, 0x00, 0))
    s.bind((interface, reply_id, request_id))
    s.settimeout(timeout)
    return s


def decode(data, size, signed, scale):
    if scale is None or len(data) < size:
        return ""
    return scale(int.from_bytes(data[:size], "big", signed=signed))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("interface", nargs="?", default="mongoose0")
    parser.add_argument("--bus", choices=["fast", "slow"], default="fast", help="which bus the bridge is on (default fast)")
    parser.add_argument("--dry-run", action="store_true", help="print the requests and send nothing")
    parser.add_argument("--gap", type=float, default=0.1, help="seconds between requests (default 0.1, minimum 0.05)")
    parser.add_argument("--timeout", type=float, default=0.5, help="seconds to wait for each reply")
    parser.add_argument("--output", default=None, help="CSV file (default: poll-<unix time>.csv)")
    args = parser.parse_args()
    gap = max(args.gap, 0.05)
    identifiers = [entry for entry in IDENTIFIERS if MODULES[entry[0]][2] == args.bus]

    if args.dry_run:
        for module, identifier, name, *_ in identifiers:
            request_id, reply_id, _ = MODULES[module]
            print(f"{module} {name}: send {request_id:03X}#03{request_bytes(identifier).hex().upper()}00000000, expect reply on {reply_id:03X}")
        return 0

    sockets = {m: open_socket(args.interface, tx, rx, args.timeout) for m, (tx, rx, bus) in MODULES.items() if bus == args.bus}
    path = args.output or f"poll-{int(time.time())}.csv"
    with open(path, "w", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(["time", "module", "identifier", "name", "raw_hex", "value", "unit", "error"])
        print(f"polling {len(identifiers)} {args.bus}-bus identifiers on {args.interface}, writing {path}; Ctrl-C to stop")
        try:
            while True:
                for module, identifier, name, size, signed, scale, unit in identifiers:
                    s = sockets[module]
                    raw, value, error = "", "", ""
                    try:
                        s.send(request_bytes(identifier))
                        reply = s.recv(4095)
                        stamp = time.time()
                        if len(reply) >= 3 and reply[0] == POSITIVE_REPLY and reply[1:3] == request_bytes(identifier)[1:]:
                            raw = reply[3:].hex().upper()
                            value = decode(reply[3:], size, signed, scale)
                        elif len(reply) >= 3 and reply[0] == NEGATIVE_REPLY:
                            error = f"negative reply 0x{reply[2]:02X}"
                        else:
                            error = f"unexpected reply {reply.hex().upper()}"
                    except TimeoutError:
                        stamp, error = time.time(), "no reply"
                    out.writerow([f"{stamp:.6f}", module, f"0x{identifier:04X}", name, raw, value, unit, error])
                    handle.flush()
                    time.sleep(gap)
        except KeyboardInterrupt:
            print("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
