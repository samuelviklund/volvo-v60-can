#!/usr/bin/env python3
"""Passive CAN logger and decoder for a Volvo V60 D3 (2012, P3) on the mongoose-socketcan bridge.

Never transmits: it opens a receive-only raw CAN socket, and refuses to start while any
mongoose-socketcan bridge is running with --transmit (unless --allow-transmitting-bridge is given,
e.g. to record beside tools/poll.py). Run the bridge listen-only first:
  sudo modprobe vcan
  sudo ip link add dev mongoose0 type vcan && sudo ip link set mongoose0 up
  ./build/mongoose-socketcan --stats 10 mongoose0

Live:    tools/v60_passive.py                    # log every frame, show the main values
         tools/v60_passive.py --log drive.log    # choose the log name
Replay:  tools/v60_passive.py --replay drive.log --csv drive.csv
IDs:     tools/v60_passive.py --replay drive.log --ids   # per-ID counts and rates

Slow bus:  bridge with --pins 3,11 --bitrate 125000 (pin-switching build), then tools/v60_passive.py --bus slow

Signals are read from dbc/v60_2012_fast.dbc or dbc/v60_2012_slow.dbc (--dbc for another file). A signal
whose DBC comment starts with "candidate" is shown with a "?". Values worked out here, not in the DBC:
  TankLevel        (TankSenderA + TankSenderB) / 340, averaged over --tank-window seconds
  Distance         km, from VehicleSpeed (fast bus) or DistanceCounter (slow bus), since the start
  FuelCounts       fuel counter (0x391) counts since the start, unwrapped; fast bus only
  FuelCountsPerKm  FuelCounts / Distance; FuelCountsPerKmNow uses the last few seconds
  FuelRate, FuelUsed, FuelPer100km, FuelPer100kmNow   once --ml-per-count is given

Logs are in candump -l format, so can-utils (canplayer, log2asc) and SavvyCAN can read them.
"""
import argparse, collections, csv, os, re, socket, struct, sys, time

CAN_EFF_FLAG, CAN_RTR_FLAG, CAN_ERR_FLAG = 0x80000000, 0x40000000, 0x20000000
CAN_EFF_MASK, CAN_SFF_MASK = 0x1FFFFFFF, 0x7FF
FRAME = struct.Struct("=IB3x8s")

HERE = os.path.dirname(os.path.abspath(__file__))
DBC_FILES = {
    "fast": os.path.join(HERE, "..", "dbc", "v60_2012_fast.dbc"),   # 500 kbit/s, pins 6/14
    "slow": os.path.join(HERE, "..", "dbc", "v60_2012_slow.dbc"),   # 125 kbit/s, pins 3/11
}
SHOW = {  # what the live line shows, in order
    "fast": ["EngineSpeed", "VehicleSpeed", "GearSelector", "Gear", "TankLevel", "Distance", "FuelCountsPerKm", "FuelPer100km"],
    "slow": ["VehicleSpeed", "EngineSpeed", "Odometer", "Range", "Trip1", "Trip2", "ClockHours", "TankLevel", "Distance"],
}
DERIVED = ["TankLevel", "Distance", "FuelCounts", "FuelCountsPerS", "FuelCountsPerKm", "FuelCountsPerKmNow",
           "FuelRate", "FuelUsed", "FuelPer100km", "FuelPer100kmNow"]
UNITS = {"TankLevel": "%", "Distance": "km", "FuelCountsPerKm": "/km", "FuelPer100km": "L/100km", "FuelRate": "L/h"}
DECIMALS = {"TankLevel": 0, "Distance": 2, "FuelCountsPerKm": 0, "FuelPer100km": 1}

# --- DBC reading (the subset the files here use: standard IDs, plain signals, comments, value tables) ---
Signal = collections.namedtuple("Signal", "name start length big_endian signed scale offset unit candidate choices")
BO_RE = re.compile(r"^BO_\s+(\d+)\s+\w+\s*:")
SG_RE = re.compile(r'^\s+SG_\s+(\w+)\s*(?:[Mm]\d*\s*)?:\s*(\d+)\|(\d+)@([01])([+-])\s*\(([^,]+),([^)]+)\)\s*\[[^\]]*\]\s*"([^"]*)"')
CM_RE = re.compile(r'^CM_\s+SG_\s+(\d+)\s+(\w+)\s+"([^"]*)"')
VAL_RE = re.compile(r"^VAL_\s+(\d+)\s+(\w+)\s+(.*);")

def load_dbc(path):
    raw, notes, choices, cur = collections.defaultdict(list), {}, {}, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            if m := BO_RE.match(line):
                cur = int(m[1]) & CAN_EFF_MASK
            elif (m := SG_RE.match(line)) and cur is not None:
                raw[cur].append((m[1], int(m[2]), int(m[3]), m[4] == "0", m[5] == "-", float(m[6]), float(m[7]), m[8]))
            elif m := CM_RE.match(line):
                notes[(int(m[1]) & CAN_EFF_MASK, m[2])] = m[3]
            elif m := VAL_RE.match(line):
                choices[(int(m[1]) & CAN_EFF_MASK, m[2])] = {int(k): v for k, v in re.findall(r'(-?\d+)\s+"([^"]*)"', m[3])}
    db, seen = {}, {}
    for cid, sigs in raw.items():
        db[cid] = []
        for s in sigs:
            if s[0] in seen:
                sys.exit(f"{path}: signal name {s[0]} is in both 0x{seen[s[0]]:03X} and 0x{cid:03X}; names must be unique")
            seen[s[0]] = cid
            db[cid].append(Signal(*s, notes.get((cid, s[0]), "").startswith("candidate"), choices.get((cid, s[0]))))
    if not db:
        sys.exit(f"{path}: no signals found")
    return db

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

class Derived:
    """Values worked out from several frames: averaged tank level, distance and fuel per km."""
    def __init__(self, ml_per_count=None, tank_window=30.0, distance_counter=False):
        self.ml, self.tank_window, self.use_counter = ml_per_count, tank_window, distance_counter
        self.tank = collections.deque()                       # (time, A + B)
        self.fuel_last, self.fuel = None, 0
        self.fuel_hist = collections.deque()                  # (time, counts) over the last few seconds
        self.km, self.speed_ts, self.dc_last = 0.0, None, None

    def update(self, names, ts, state):
        if "TankSenderA" in names or "TankSenderB" in names:
            if "TankSenderA" in state and "TankSenderB" in state:
                self.tank.append((ts, state["TankSenderA"] + state["TankSenderB"]))
                while ts - self.tank[0][0] > self.tank_window:
                    self.tank.popleft()
                state["TankLevel"] = sum(v for _, v in self.tank) / len(self.tank) / 340 * 100
        if "VehicleSpeed" in names and not self.use_counter:
            if self.speed_ts is not None and 0 < ts - self.speed_ts < 1.0:   # skip gaps in the log
                self.km += state["VehicleSpeed"] * (ts - self.speed_ts) / 3600
            self.speed_ts = ts
            state["Distance"] = self.km
        if "DistanceCounter" in names and self.use_counter:    # slow bus: about 1 m per count
            c = int(state["DistanceCounter"])
            if self.dc_last is not None:
                self.km += ((c - self.dc_last) % 256) / 990
            self.dc_last = c
            state["Distance"] = self.km
        if "FuelCounter" in names:
            c = int(state["FuelCounter"])
            if self.fuel_last is not None:
                self.fuel += (c - self.fuel_last) % 256
            self.fuel_last = c
            self.fuel_hist.append((ts, self.fuel))
            while ts - self.fuel_hist[0][0] > 3.0:
                self.fuel_hist.popleft()
            state["FuelCounts"] = self.fuel
            (t0, f0), (t1, f1) = self.fuel_hist[0], self.fuel_hist[-1]
            rate = (f1 - f0) / (t1 - t0) if t1 > t0 else None
            speed = state.get("VehicleSpeed")
            if rate is not None:
                state["FuelCountsPerS"] = rate
            if self.km > 0.5:
                state["FuelCountsPerKm"] = self.fuel / self.km
            if rate is not None and speed and speed > 5:
                state["FuelCountsPerKmNow"] = rate / (speed / 3600)
            else:
                state.pop("FuelCountsPerKmNow", None)
                state.pop("FuelPer100kmNow", None)
            if self.ml:
                state["FuelUsed"] = self.fuel * self.ml / 1000
                if rate is not None:
                    state["FuelRate"] = rate * self.ml * 3.6
                if "FuelCountsPerKm" in state:
                    state["FuelPer100km"] = state["FuelCountsPerKm"] * self.ml / 10
                if "FuelCountsPerKmNow" in state:
                    state["FuelPer100kmNow"] = state["FuelCountsPerKmNow"] * self.ml / 10

def has_counter(db):
    return any(s.name == "DistanceCounter" for v in db.values() for s in v)

def decode(db, can_id, data, state, ts, derived):
    names = []
    for s in db.get(can_id, ()):
        raw = extract(data, s.start, s.length, s.big_endian)
        if raw is None:
            continue
        if s.signed and raw >> (s.length - 1) & 1:
            raw -= 1 << s.length
        state[s.name] = raw * s.scale + s.offset
        names.append(s.name)
    if names:
        derived.update(names, ts, state)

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

def fmt_value(name, state, sigs):
    s = sigs.get(name)
    if name == "ClockHours" and "ClockMinutes" in state:
        return f"clock={state[name]:02.0f}:{state['ClockMinutes']:02.0f}"
    v = state[name]
    if s and s.choices and int(v) in s.choices:
        text = s.choices[int(v)]
    else:
        places = DECIMALS.get(name, 1 if s and s.scale < 1 else 0)
        text = f"{v:.{places}f}"
    unit = UNITS.get(name, s.unit if s else "")
    return f"{name}={text}{unit if unit not in ('', 'counts') else ''}{'?' if s and s.candidate else ''}"

def show(state, rate, nids, bus, sigs):
    parts = [fmt_value(n, state, sigs) for n in SHOW[bus] if n in state]
    if "FuelCountsPerS" in state and "FuelRate" not in state:
        parts.append(f"fuel={state['FuelCountsPerS']:.1f}/s total={state['FuelCounts']}")
    elif "FuelRate" in state:
        parts.append(f"fuel={state['FuelRate']:.2f}L/h used={state['FuelUsed']:.2f}L")
    sys.stdout.write("\r" + "  ".join(parts or ["(no decoded frames yet)"]) + f"  bus={rate:4.0f}fr/s ids={nids}   ")
    sys.stdout.flush()

def summary(state, ml, derived):
    km, n = state.get("Distance"), state.get("FuelCounts")
    if km is not None:
        print(f"distance: {km:.2f} km (from {'the distance counter' if derived.use_counter else 'vehicle speed'})")
    if n is not None:
        line = f"fuel counter: {n} counts"
        if km and km > 0.5:
            line += f", {n / km:.1f} counts/km"
        if ml:
            line += f" = {n * ml / 1000:.3f} L" + (f", {n / km * ml / 10:.2f} L/100 km" if km and km > 0.5 else "")
        else:
            line += " (uncalibrated: litres / counts at a fill-up gives --ml-per-count)"
        print(line)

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

def live(a, db):
    bad = transmitting_bridges()
    if bad and not a.allow_transmitting_bridge:
        sys.exit("refusing to run: a bridge is running with --transmit, so frames written to the interface would "
                 "reach the car. Restart it without --transmit, or pass --allow-transmitting-bridge to record "
                 "anyway (this script still sends nothing).\n  " + "\n  ".join(bad))
    if bad:
        print("WARNING: a bridge is running with --transmit; anything else writing to "
              f"{a.interface} reaches the car. This script only listens.\n  " + "\n  ".join(bad), file=sys.stderr)
    try:
        s = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
        s.bind((a.interface,))
    except OSError as e:
        sys.exit(f"cannot open {a.interface}: {e}  (is the interface up and the bridge running?)")
    s.settimeout(0.5)
    sigs = {x.name: x for v in db.values() for x in v}
    log_name = a.log or time.strftime("v60-%Y%m%d-%H%M%S.log")
    try:
        log = open(log_name, "x")  # never append to or overwrite an earlier recording
    except FileExistsError:
        sys.exit(f"refusing to run: {log_name} already exists. Choose a new name with --log.")
    except OSError as e:
        sys.exit(f"cannot create {log_name}: {e}")
    print(f"listening on {a.interface} (receive only), logging to {log_name}; Ctrl-C to stop")
    state, counts, derived = {}, {}, Derived(a.ml_per_count, a.tank_window, has_counter(db))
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
                        decode(db, cid, data, state, now, derived)
                    window += 1
                    last = now
            t = time.monotonic()
            if t - last_show >= 0.5:
                show(state, window / (t - last_show), len(counts), a.bus, sigs)
                window, last_show = 0, t
    except KeyboardInterrupt:
        pass
    finally:
        log.close()
    print(f"\n{sum(n for n, _ in counts.values())} frames, {len(counts)} ids, saved to {log_name}")
    summary(state, a.ml_per_count, derived)
    if counts:
        id_table(counts, first, last)

def replay(a, db):
    state, counts, rows, derived = {}, {}, [], Derived(a.ml_per_count, a.tank_window, has_counter(db))
    first = last = next_row = None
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
                decode(db, cid, data, state, ts, derived)
            if next_row is None:
                next_row = ts
            if ts >= next_row and state:
                rows.append({"time": round(ts - first, 3), **{k: round(v, 3) for k, v in state.items()}})
                next_row = ts + a.step
    if first is None:
        sys.exit("no frames in that log")
    if a.ids:
        id_table(counts, first, last)
    fields = ["time"] + [s.name for v in db.values() for s in v] + [d for d in DERIVED if any(d in r for r in rows)]
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        print(f"{len(rows)} rows ({a.step} s apart) written to {a.csv}")
    elif not a.ids:
        shown = ["time"] + [n for n in SHOW[a.bus] + ["FuelCounts", "FuelCountsPerKmNow"] if n in fields]
        for r in rows:
            print("  ".join(f"{k}={r.get(k, '-')}" for k in shown))
    summary(state, a.ml_per_count, derived)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("interface", nargs="?", default="mongoose0")
    ap.add_argument("--log", help="log file for live mode, which must not exist yet (default v60-<date>-<time>.log)")
    ap.add_argument("--replay", metavar="LOG", help="decode a saved log instead of listening")
    ap.add_argument("--csv", help="with --replay: write all decoded values to this CSV")
    ap.add_argument("--step", type=float, default=0.1, help="with --replay: seconds between rows (default 0.1)")
    ap.add_argument("--bus", choices=DBC_FILES, default="fast",
                    help="fast = 500k pins 6/14 (default), slow = 125k pins 3/11; picks the DBC file")
    ap.add_argument("--dbc", help="decode with this DBC file instead of the one for --bus")
    ap.add_argument("--ml-per-count", type=float, help="fuel calibration: millilitres per 0x391 count")
    ap.add_argument("--tank-window", type=float, default=30.0,
                    help="seconds to average the tank senders over (default 30); sender A swings when accelerating")
    ap.add_argument("--no-decode", action="store_true", help="log only; do not decode any signals")
    ap.add_argument("--allow-transmitting-bridge", action="store_true",
                    help="start even if a bridge runs with --transmit (e.g. beside tools/poll.py); prints a warning. "
                         "This script still never sends")
    ap.add_argument("--ids", action="store_true", help="with --replay: print per-ID counts, rates and last data")
    a = ap.parse_args()
    db = load_dbc(a.dbc or DBC_FILES[a.bus])
    replay(a, db) if a.replay else live(a, db)

if __name__ == "__main__":
    main()
