#!/usr/bin/env python3
"""Poll a fixed list of diagnostic identifiers on a Volvo V60 (P3) and log the answers.

This TRANSMITS on the vehicle bus. It sends only "read data by identifier" (service 0x22)
requests for the identifiers listed in IDENTIFIERS below, one at a time, and nothing else.

Needs the can-isotp kernel module and the bridge running with --transmit on the fast bus:

    sudo modprobe can-isotp
    ./build/mongoose-socketcan --transmit --stats 10 mongoose0

Run candump -l mongoose0 in another terminal to record the broadcast frames alongside.
The CSV this writes uses the same clock as candump, so the two can be lined up afterwards.

    tools/poll.py --dry-run            # print what would be sent, send nothing
    tools/poll.py mongoose0            # poll until Ctrl-C
"""
import argparse
import csv
import socket
import struct
import sys
import time

# module: (request ID, reply ID), both on the fast bus (500 kbit/s)
MODULES = {
    "CEM": (0x726, 0x72E),
    "BCM": (0x760, 0x768),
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
    # Wiper switch inputs and outputs: bit flags, logged as hex only.
    ("CEM", 0xA460, "wiper_inputs", 0, False, None, "hex"),
    ("CEM", 0xA461, "wiper_outputs", 0, False, None, "hex"),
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
    parser.add_argument("--dry-run", action="store_true", help="print the requests and send nothing")
    parser.add_argument("--gap", type=float, default=0.1, help="seconds between requests (default 0.1, minimum 0.05)")
    parser.add_argument("--timeout", type=float, default=0.5, help="seconds to wait for each reply")
    parser.add_argument("--output", default=None, help="CSV file (default: poll-<unix time>.csv)")
    args = parser.parse_args()
    gap = max(args.gap, 0.05)

    if args.dry_run:
        for module, identifier, name, *_ in IDENTIFIERS:
            request_id, reply_id = MODULES[module]
            print(f"{module} {name}: send {request_id:03X}#03{request_bytes(identifier).hex().upper()}00000000, expect reply on {reply_id:03X}")
        return 0

    sockets = {m: open_socket(args.interface, tx, rx, args.timeout) for m, (tx, rx) in MODULES.items()}
    path = args.output or f"poll-{int(time.time())}.csv"
    with open(path, "w", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(["time", "module", "identifier", "name", "raw_hex", "value", "unit", "error"])
        print(f"polling {len(IDENTIFIERS)} identifiers on {args.interface}, writing {path}; Ctrl-C to stop")
        try:
            while True:
                for module, identifier, name, size, signed, scale, unit in IDENTIFIERS:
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
