#!/usr/bin/env python3
"""Passive CAN logger and decoder for a Volvo P3 (V60 2012) on the mongoose-socketcan bridge.

Never transmits: it opens a receive-only raw CAN socket, and refuses to start while any
mongoose-socketcan bridge is running with --transmit. Run the bridge listen-only first:
  sudo modprobe -a vcan can-isotp
  sudo ip link add dev mongoose0 type vcan && sudo ip link set mongoose0 up
  ./build/mongoose-socketcan --stats 10 mongoose0

Live:    tools/v60_passive.py                    # log every frame, show rpm/speed/tank/fuel
         tools/v60_passive.py --log drive.log    # choose the log name
Replay:  tools/v60_passive.py --replay drive.log --csv drive.csv
IDs:     tools/v60_passive.py --replay drive.log --ids   # per-ID counts and rates

Slow bus:  bridge with --pins 3,11 --bitrate 125000 (pin-switching build), then tools/v60_passive.py --bus slow

Logs are in candump -l format, so can-utils (canplayer, log2asc) and SavvyCAN can read them.

Engine speed, vehicle speed and wheel speeds come from commaai/opendbc volvo_v60_2015_pt.dbc (MIT).
The other signals were found on a 2012 V60 D3; see README.md for the evidence behind each one.
"""
import argparse, collections, csv, os, socket, struct, sys, time

CAN_EFF_FLAG, CAN_RTR_FLAG, CAN_ERR_FLAG = 0x80000000, 0x40000000, 0x20000000
CAN_EFF_MASK, CAN_SFF_MASK = 0x1FFFFFFF, 0x7FF
FRAME = struct.Struct("=IB3x8s")

# name: (CAN id, start bit, length, big_endian, scale, offset). Same notation as a DBC "SG_" line.
SIGNALS = {
    "rpm":           (0x12A, 52, 13, True, 1.0,  0.0),       # EngineData.EngineRpm
    "speed_kmh":     (0x148, 55, 16, True, 0.01, 0.0),       # VehicleSpeed1.VehicleSpeed
    "wheel_lf_kmh":  (0x235, 55, 16, True, 0.01, -327.68),   # wheelspeed0.WhlSpdLF
    "wheel_rf_kmh":  (0x235, 39, 16, True, 0.01, -327.68),   # wheelspeed0.WhlSpdRF
    "wheel_lr_kmh":  (0x220, 55, 16, True, 0.01, -327.68),   # wheelspeed1.WhlSpdLR
    "wheel_rr_kmh":  (0x220, 39, 16, True, 0.01, -327.68),   # wheelspeed1.WhlSpdRR
    "tank_a":        (0x496, 47, 8,  True, 1.0,  0.0),       # byte 5: tank sender A, 0-170 (swings when accelerating)
    "tank_b":        (0x496, 63, 8,  True, 1.0,  0.0),       # byte 7: tank sender B, 0-170
}
# Fuel: 0x391 byte 2 is an 8-bit rolling counter whose rate follows engine load (found in drive1.log, not
# from any DBC). Units unknown until calibrated: pass --ml-per-count once a calibration drive gives it.
FUEL_ID, FUEL_BYTE = 0x391, 2

class Fuel:
    def __init__(self, ml_per_count=None):
        self.last = None; self.total = 0; self.ml = ml_per_count
        self.hist = collections.deque()          # (time, total) for a rate over the last few seconds
    def update(self, ts, data, state):
        b = data[FUEL_BYTE]
        if self.last is not None:
            self.total += (b - self.last) % 256
        self.last = b
        self.hist.append((ts, self.total))
        while self.hist and ts - self.hist[0][0] > 3.0:
            self.hist.popleft()
        state["fuel_counts"] = self.total
        if len(self.hist) > 1 and self.hist[-1][0] > self.hist[0][0]:
            rate = (self.hist[-1][1] - self.hist[0][1]) / (self.hist[-1][0] - self.hist[0][0])
            state["fuel_counts_per_s"] = rate
            if self.ml:
                state["fuel_lph"] = rate * self.ml * 3.6
                state["fuel_used_l"] = self.total * self.ml / 1000

# Medium-speed body bus on pins 3/11 at 125 kbit/s (needs the pin-switching driver build, --bus ms).
# Found in this car's own recordings, not from any DBC.
SIGNALS_MS = {
    "odometer_km":   (0x315, 47, 24, True, 1.0, 0.0),        # bytes 5-7; confirmed against the dashboard
    "range_km":      (0x3C0, 1, 10, True, 1.0, 0.0),         # low 2 bits of byte 0 + byte 1, 10 km steps; confirmed (230, 830)
    "trip1_km":      (0x4E5, 37, 14, True, 0.1, 0.0),        # T1: low 14 bits of bytes 4-5 (top 2 bits are flags); confirmed
    "trip2_km":      (0x4E5, 53, 14, True, 0.1, 0.0),        # T2: low 14 bits of bytes 6-7; confirmed
    "clock_h":       (0x201, 39, 8,  True, 1.0, 0.0),        # byte 4; confirmed
    "clock_min":     (0x201, 31, 8,  True, 1.0, 0.0),        # byte 3; confirmed
    "tank_a":        (0x496, 31, 8,  True, 1.0, 0.0),        # byte 3: tank sender A, 0-170 (swings when accelerating)
    "tank_b":        (0x496, 15, 8,  True, 1.0, 0.0),        # byte 1: tank sender B, 0-170
}
BUSES = {"fast": SIGNALS, "slow": SIGNALS_MS}
BY_ID = collections.defaultdict(list)

def use_bus(bus):
    global SIGNALS_ACTIVE
    SIGNALS_ACTIVE = BUSES[bus]
    BY_ID.clear()
    for name, (cid, *rest) in SIGNALS_ACTIVE.items():
        BY_ID[cid].append((name, *rest))

def extract(data, start, length, big_endian):
    """Raw unsigned value of a DBC signal (Motorola '@0' or Intel '@1' bit numbering)."""
    if big_endian:
        v, bit = 0, start
        for _ in range(length):
            byte = bit // 8
            if byte >= len(data):
                return None
            v = (v << 1) | ((data[byte] >> (bit % 8)) & 1)
            bit = bit + 15 if bit % 8 == 0 else bit - 1
        return v
    if (start + length + 7) // 8 > len(data):
        return None
    return (int.from_bytes(data, "little") >> start) & ((1 << length) - 1)

def decode(can_id, data, state, ts=None, fuel=None):
    if fuel is not None and SIGNALS_ACTIVE is SIGNALS and can_id == FUEL_ID and len(data) > FUEL_BYTE:
        fuel.update(ts, data, state)
    for name, start, length, be, scale, offset in BY_ID.get(can_id, ()):
        raw = extract(data, start, length, be)
        if raw is not None:
            state[name] = raw * scale + offset
    if "tank_a" in state and "tank_b" in state:
        state["tank_pct"] = (state["tank_a"] + state["tank_b"]) / 340 * 100

def fmt_id(can_id, ext):
    return f"{can_id:08X}" if ext else f"{can_id:03X}"

def parse_log_line(line):
    """'(1700000000.123456) mongoose0 12A#0011223344556677' -> (ts, id, ext, data) or None."""
    try:
        ts, _iface, frame = line.split()
        ident, payload = frame.split("#", 1)
        if payload.startswith("R"):
            return None
        return float(ts.strip("()")), int(ident, 16), len(ident) > 3, bytes.fromhex(payload)
    except ValueError:
        return None

def id_table(counts, first, last):
    span = max(last - first, 1e-9)
    print(f"{'id':>8}  {'frames':>8}  {'Hz':>7}  last data")
    for key in sorted(counts):
        n, data = counts[key]
        print(f"{fmt_id(*key):>8}  {n:8d}  {n / span:7.1f}  {data.hex(' ')}")

def show(state, rate, nids, bus="hs"):
    if bus == "slow":
        parts = []
        if "odometer_km" in state: parts.append(f"odo={state['odometer_km']:.0f}km")
        if "range_km" in state: parts.append(f"range={state['range_km']:.0f}km")
        for k in ("trip1_km", "trip2_km"):
            if k in state: parts.append(f"{k[:5]}={state[k]:.1f}km")
        if "tank_pct" in state: parts.append(f"tank={state['tank_pct']:.0f}%")
        if "clock_h" in state and "clock_min" in state: parts.append(f"clock={state['clock_h']:02.0f}:{state['clock_min']:02.0f}")
        sys.stdout.write("\r" + "  ".join(parts or ["(no decoded frames yet)"]) + f"  bus={rate:5.0f} fr/s  ids={nids}   ")
        sys.stdout.flush()
        return
    vals = "  ".join(f"{k}={state[k]:.1f}" if k in state else f"{k}=-" for k in ("rpm", "speed_kmh", "tank_pct"))
    if "fuel_lph" in state:
        vals += f"  fuel={state['fuel_lph']:.2f}L/h used={state['fuel_used_l']:.3f}L"
    elif "fuel_counts_per_s" in state:
        vals += f"  fuel={state['fuel_counts_per_s']:.2f}/s total={state['fuel_counts']}"
    wheels = [state.get(k) for k in ("wheel_lf_kmh", "wheel_rf_kmh", "wheel_lr_kmh", "wheel_rr_kmh")]
    w = " ".join("-" if x is None else f"{x:.1f}" for x in wheels)
    sys.stdout.write(f"\r{vals}  wheels={w}  bus={rate:5.0f} fr/s  ids={nids}   ")
    sys.stdout.flush()

def transmitting_bridges():
    """Command lines of running mongoose-socketcan bridges started with --transmit."""
    found = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
        except OSError:
            continue
        if args and os.path.basename(args[0]) == b"mongoose-socketcan" and b"--transmit" in args:
            found.append(f"pid {pid}: " + b" ".join(args).decode(errors="replace"))
    return found

def live(a):
    bad = transmitting_bridges()
    if bad:
        sys.exit("refusing to run: a bridge is running with --transmit, so frames written to the interface would "
                 "reach the car. Restart it without --transmit.\n  " + "\n  ".join(bad))
    try:
        s = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
        s.bind((a.interface,))
    except OSError as e:
        sys.exit(f"cannot open {a.interface}: {e}  (is the interface up and the bridge running?)")
    s.settimeout(0.5)
    log_name = a.log or time.strftime("v60-%Y%m%d-%H%M%S.log")
    log = open(log_name, "a")
    print(f"listening on {a.interface} (receive only), logging to {log_name}; Ctrl-C to stop")
    state, counts, fuel = {}, {}, Fuel(a.ml_per_count)
    window, last_show, first, last = 0, time.monotonic(), time.time(), time.time()
    try:
        while True:
            try:
                raw = s.recv(FRAME.size)
            except socket.timeout:
                raw = None
            now = time.time()
            if raw and len(raw) == FRAME.size:
                cid, dlc, data = FRAME.unpack(raw)
                if not cid & (CAN_ERR_FLAG | CAN_RTR_FLAG):
                    ext = bool(cid & CAN_EFF_FLAG)
                    cid &= CAN_EFF_MASK if ext else CAN_SFF_MASK
                    data = data[:dlc]
                    log.write(f"({now:.6f}) {a.interface} {fmt_id(cid, ext)}#{data.hex().upper()}\n")
                    key = (cid, ext)
                    counts[key] = (counts.get(key, (0, b""))[0] + 1, data)
                    if not ext and not a.no_decode:
                        decode(cid, data, state, now, fuel)
                    window += 1
                    last = now
            t = time.monotonic()
            if t - last_show >= 0.5:
                show(state, window / (t - last_show), len(counts), a.bus)
                window, last_show = 0, t
    except KeyboardInterrupt:
        pass
    finally:
        log.close()
    print(f"\n{sum(n for n, _ in counts.values())} frames, {len(counts)} ids, saved to {log_name}")
    if counts:
        id_table(counts, first, last)

def replay(a):
    state, counts, rows, fuel = {}, {}, [], Fuel(a.ml_per_count)
    first = last = None
    next_row = None
    with open(a.replay) as f:
        for line in f:
            p = parse_log_line(line)
            if not p:
                continue
            ts, cid, ext, data = p
            first = ts if first is None else first
            last = ts
            counts[(cid, ext)] = (counts.get((cid, ext), (0, b""))[0] + 1, data)
            if not ext and not a.no_decode:
                decode(cid, data, state, ts, fuel)
            if next_row is None:
                next_row = ts
            if ts >= next_row and state:
                rows.append({"time": round(ts - first, 3), **{k: round(v, 2) for k, v in state.items()}})
                next_row = ts + a.step
    if first is None:
        sys.exit("no frames in that log")
    if a.ids:
        id_table(counts, first, last)
    fields = ["time"] + list(SIGNALS_ACTIVE) + ["tank_pct"] + (["fuel_counts", "fuel_counts_per_s", "fuel_lph", "fuel_used_l"] if a.bus == "fast" else [])
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        print(f"{len(rows)} rows ({a.step} s apart) written to {a.csv}")
    elif not a.ids:
        for r in rows:
            print("  ".join(f"{k}={r.get(k, '-')}" for k in fields))
    if a.bus == "fast": print(f"fuel counter: {fuel.total} counts" + (f" = {fuel.total * a.ml_per_count / 1000:.3f} L" if a.ml_per_count else " (uncalibrated)"))

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--interface", default="mongoose0")
    ap.add_argument("--log", help="log file for live mode (default v60-<date>-<time>.log)")
    ap.add_argument("--replay", metavar="LOG", help="decode a saved log instead of listening")
    ap.add_argument("--csv", help="with --replay: write decoded values to this CSV")
    ap.add_argument("--step", type=float, default=0.1, help="with --replay: seconds between rows (default 0.1)")
    ap.add_argument("--ml-per-count", type=float, help="fuel calibration: millilitres per 0x391 count")
    ap.add_argument("--bus", choices=BUSES, default="fast",
                    help="which signals to decode: fast = 500k pins 6/14 (default), slow = 125k pins 3/11")
    ap.add_argument("--no-decode", action="store_true",
                    help="log only; do not decode any signals")
    ap.add_argument("--ids", action="store_true", help="with --replay: print per-ID counts, rates and last data")
    a = ap.parse_args()
    use_bus(a.bus)
    replay(a) if a.replay else live(a)

if __name__ == "__main__":
    main()
