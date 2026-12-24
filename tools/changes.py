#!/usr/bin/env python3
"""List the bytes and bits that changed around a moment in a candump log: a way to find what a button,
switch or dashboard change looks like on the bus.

Press the button (or note when the dashboard changed), note the time, then:

    tools/changes.py drive.log 1766509200.5             # time as written in the log
    tools/changes.py drive.log +120.5                   # or seconds from the start of the log
    tools/changes.py drive.log +120.5 --before 30 --max 6
    tools/changes.py drive.log +120.5 --bits            # single bits that were quiet before, active in the window

Byte mode prints every byte that changed at most --max times in the --before seconds before the mark and
--after seconds after it, so rarely changing values (events) stand out from counters and sensors.
Bit mode prints bits that toggled in the window but never in the quiet period before it.
Reads the log only; sends nothing.
"""
import argparse, collections, sys

def frames(path):
    with open(path) as f:
        for line in f:
            try:
                ts, _iface, frame = line.split()
                ident, payload = frame.split("#", 1)
                yield float(ts.strip("()")), int(ident, 16), bytes.fromhex(payload)
            except ValueError:
                continue

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log")
    ap.add_argument("mark", help="log timestamp, or +seconds from the first frame")
    ap.add_argument("--before", type=float, default=35, help="window before the mark, seconds (default 35)")
    ap.add_argument("--after", type=float, default=5, help="window after the mark, seconds (default 5)")
    ap.add_argument("--max", type=int, default=6, help="byte mode: most changes a byte may have (default 6)")
    ap.add_argument("--bits", action="store_true", help="bit mode")
    a = ap.parse_args()

    mark = float(a.mark.lstrip("+"))
    if a.mark.startswith("+"):
        first = next(frames(a.log), None)
        if first is None:
            sys.exit("no frames in that log")
        mark += first[0]
    lo, hi = mark - a.before, mark + a.after

    last, byte_ev, quiet, bit_ev = {}, collections.defaultdict(list), collections.Counter(), collections.defaultdict(list)
    for ts, cid, data in frames(a.log):
        prev = last.get(cid)
        last[cid] = data
        if prev is None or ts > hi:
            continue
        for b in range(min(len(prev), len(data))):
            x = prev[b] ^ data[b]
            if not x:
                continue
            if ts >= lo:
                byte_ev[(cid, b)].append((ts - mark, prev[b], data[b]))
            for bit in range(8):
                if x >> bit & 1:
                    if ts < lo:
                        quiet[(cid, b, bit)] += 1
                    else:
                        bit_ev[(cid, b, bit)].append((ts - mark, data[b] >> bit & 1))

    if a.bits:
        for (cid, b, bit), ev in sorted(bit_ev.items()):
            if quiet[(cid, b, bit)] == 0:
                on = [t for t, v in ev if v]; off = [t for t, v in ev if not v]
                print(f"{cid:03X} byte {b} bit {bit}: {len(ev)} toggles"
                      + (f", first set {min(on):+.1f} s" if on else "") + (f", last cleared {max(off):+.1f} s" if off else ""))
    else:
        for (cid, b), ev in sorted(byte_ev.items()):
            if len(ev) <= a.max:
                print(f"{cid:03X} byte {b}: " + "; ".join(f"{t:+.1f} s {p:02x}->{n:02x}" for t, p, n in ev))

if __name__ == "__main__":
    main()
