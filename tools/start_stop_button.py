#!/usr/bin/env python3
"""Imitate one press of the start/stop button on a Volvo V60 (P3).

This TRANSMITS on the vehicle bus. For 0.18 s, as long as the recorded real press, it answers each real
0x070 frame with a copy that has only the button bit set, and sends nothing else. It is an experiment:
the button bit is a candidate, and the real frames keep saying "not pressed" in between.

It sends only while the car stands still in P with the engine running, and stops as soon as that changes.

Needs the bridge on the fast bus, running with --transmit:

    ./build/mongoose-socketcan --transmit --stats 10 mongoose0

Run candump -l mongoose0 in another terminal to record what happens.

    tools/start_stop_button.py --dry-run mongoose0   # print the frames, send nothing
    tools/start_stop_button.py mongoose0             # one press
"""
import argparse
import socket
import struct
import sys
import time

BUTTON_ID = 0x070
BUTTON_BYTE, BUTTON_MASK = 2, 0x04
GEAR_ID = 0x063
ENGINE_ID = 0x12A
SPEED_ID = 0x148
FUNCTION_ID = 0x322
IDS = (BUTTON_ID, GEAR_ID, ENGINE_ID, SPEED_ID, FUNCTION_ID)

PRESS_FRAMES = 18  # 0x070 comes every 10 ms
MIN_ENGINE_SPEED = 500  # rpm
MAX_AGE = 0.5  # seconds before a value counts as missing
READY_TIMEOUT = 3.0  # seconds to wait for all values
RESULT_WAIT = 2.0  # seconds to watch the start/stop function after the press

FRAME = struct.Struct("=IB3x8s")


def open_socket(interface):
    s = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
    filters = b"".join(struct.pack("=II", i, socket.CAN_SFF_MASK | socket.CAN_EFF_FLAG | socket.CAN_RTR_FLAG) for i in IDS)
    s.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER, filters)
    s.bind((interface,))
    s.settimeout(0.1)
    return s


def receive(s, latest):
    """Store one frame in latest and return its ID, or None if nothing came."""
    try:
        can_id, length, data = FRAME.unpack(s.recv(FRAME.size))
    except TimeoutError:
        return None
    if length != 8:
        return None
    latest[can_id] = (time.monotonic(), data)
    return can_id


def blocked(latest):
    """Why a press must not be sent now; empty if it may."""
    now = time.monotonic()
    for can_id in IDS:
        if can_id not in latest or now - latest[can_id][0] > MAX_AGE:
            return f"no recent 0x{can_id:03X} frame"
    speed = int.from_bytes(latest[SPEED_ID][1][6:8], "big") * 0.01
    if speed > 0:
        return f"the car is moving ({speed:.2f} km/h)"
    if latest[GEAR_ID][1][6] >> 5 & 3 != 0:
        return "the selector is not in P"
    engine_speed = int.from_bytes(latest[ENGINE_ID][1][6:8], "big") & 0x1FFF
    if engine_speed < MIN_ENGINE_SPEED:
        return f"the engine is not running ({engine_speed} rpm)"
    return ""


def function_on(latest):
    return bool(latest[FUNCTION_ID][1][1] & 1)


def press(s, latest, dry_run):
    """Send the press and return why it stopped early; empty if all frames went out."""
    sent = 0
    while sent < PRESS_FRAMES:
        can_id = receive(s, latest)
        reason = blocked(latest)
        if reason:
            return f"stopped after {sent} frames: {reason}"
        # A frame with the bit already set is a real press or an echo of ours: do not answer it.
        if can_id != BUTTON_ID or latest[BUTTON_ID][1][BUTTON_BYTE] & BUTTON_MASK:
            continue
        data = bytearray(latest[BUTTON_ID][1])
        data[BUTTON_BYTE] |= BUTTON_MASK
        if dry_run:
            print(f"{BUTTON_ID:03X}#{data.hex().upper()}")
        else:
            s.send(FRAME.pack(BUTTON_ID, 8, bytes(data)))
        sent += 1
    return ""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("interface", nargs="?", default="mongoose0")
    parser.add_argument("--dry-run", action="store_true", help="print the frames and send nothing")
    args = parser.parse_args()

    s = open_socket(args.interface)
    latest = {}
    deadline = time.monotonic() + READY_TIMEOUT
    while (reason := blocked(latest)) and time.monotonic() < deadline:
        receive(s, latest)
    if reason:
        print(f"not sending: {reason}", file=sys.stderr)
        return 1

    before = function_on(latest)
    print(f"start/stop function before: {'on' if before else 'off'}")
    reason = press(s, latest, args.dry_run)
    if reason:
        print(reason, file=sys.stderr)
        return 1
    if args.dry_run:
        return 0

    deadline = time.monotonic() + RESULT_WAIT
    while function_on(latest) == before and time.monotonic() < deadline:
        receive(s, latest)
    after = function_on(latest)
    print(f"start/stop function after: {'on' if after else 'off'}")
    if after == before:
        print("no change; check that the bridge runs with --transmit and its \"to vehicle\" count went up")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
