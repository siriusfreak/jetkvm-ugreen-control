"""Make SINGLE captures again and again. Print TM16xx traffic and display RAM changes.

  uv run --with pyusb --with numpy python scope/watch.py            # one capture, full output
  uv run --with pyusb --with numpy python scope/watch.py 60         # watch 60 s, print changes
"""
from __future__ import annotations

import sys
import time

from rigol import Rigol
from tm1617 import Ram, describe, group_frames, keys_from_scan, parse_etab


def capture(r: Rigol):
    if not r.single():
        return None, None
    frames = group_frames(parse_etab(r.event_table()))
    ram = Ram()
    ram.feed(frames)
    return frames, ram


def show_frames(frames) -> None:
    prev = None
    for f in frames:
        dt = "" if prev is None else f"+{(f.t - prev) * 1e6:6.0f}us"
        print(f"  {f.t * 1e3:8.3f}ms {dt:>10}  {f.hex:<24} {describe(f.data[0])}")
        prev = f.t


def main() -> None:
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 0
    r = Rigol()
    frames, ram = capture(r)
    if frames is None:
        print("no trigger")
        return
    show_frames(frames)
    print(f"  RAM {ram.hex()}   lit: {' '.join(ram.lit()) or '-'}")
    if not secs:
        return
    last = (ram.hex(), tuple(map(tuple, ram.key_reads)))
    t0 = time.time()
    n = 0
    print(f"watching {secs:.0f}s, printing only changes ...", flush=True)
    while time.time() - t0 < secs:
        frames, ram = capture(r)
        n += 1
        if frames is None:
            print(f"{time.time() - t0:6.1f}s  no trigger", flush=True)
            continue
        cmds = sorted({f.data[0] for f in frames})
        sig = (ram.hex(), tuple(map(tuple, ram.key_reads)))
        if sig != last or any(c >> 6 == 1 and c & 3 == 2 for c in cmds):
            keys = [keys_from_scan(k) for k in ram.key_reads]
            print(f"{time.time() - t0:6.1f}s  RAM {ram.hex()}  lit: {' '.join(ram.lit()) or '-'}"
                  + (f"  keyscan {ram.key_reads} -> {keys}" if ram.key_reads else ""), flush=True)
            last = sig
    print(f"done, {n} captures")


if __name__ == "__main__":
    main()
