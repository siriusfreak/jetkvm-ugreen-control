"""Monitor the bus while you push the remote buttons. Uses the scope decoder.

The script makes two single captures in turn, at 100 us/div (the scope
decoder operates correctly at this scale):
  * display: edge trigger on STB fall. Shows the data in the display RAM.
  * keys:    SPI trigger on byte 0x42. Shows the 5 key-scan bytes.
The script adds each capture to a JSONL log and prints each change.
At the end, it sets the trigger and timebase back to their initial values.

  uv run --with pyusb --with numpy python scope/keywatch.py 180 captures/keywatch.jsonl
"""
from __future__ import annotations

import json
import sys
import time

from rigol import Rigol
from tm1617 import Ram, group_frames, keys_from_scan, parse_etab

SPI_SETUP = (
    ":TRIG:SPI:SCL CHAN3", ":TRIG:SPI:SDA CHAN1", ":TRIG:SPI:SLOP POS", ":TRIG:SPI:WHEN CS",
    ":TRIG:SPI:CS CHAN2", ":TRIG:SPI:MODE LOW", ":TRIG:SPI:WIDT 8",
    ":TRIG:SPI:CLEV 2.2", ":TRIG:SPI:DLEV 2.2", ":TRIG:SPI:SLEV 2.0", ":TRIG:SPI:DATA 66",
)


def grab(r: Rigol, timeout_s: float):
    r.w(":SING")
    t0 = time.time()
    time.sleep(0.05)
    while time.time() - t0 < timeout_s:
        if r.q(":TRIG:STAT?") == "STOP":
            time.sleep(0.3)
            return parse_etab(r.event_table())
        time.sleep(0.03)
    r.w(":STOP")
    return None


def main() -> None:
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 120
    log_path = sys.argv[2] if len(sys.argv) > 2 else "captures/keywatch.jsonl"
    r = Rigol()
    orig = r.snapshot()
    log = open(log_path, "a")
    for c in SPI_SETUP:
        r.w(c)
    t0 = time.time()
    last_ram = last_keys = None
    print(f"watching {secs:.0f}s -> {log_path}", flush=True)
    try:
        while time.time() - t0 < secs:
            # Display RAM.
            r.w(":TRIG:MODE EDGE")
            r.w(f":TIM:MAIN:OFFS {orig['tb_offset']}")
            ev = grab(r, 2.0)
            now = time.time() - t0
            if ev is not None:
                log.write(json.dumps({"t": round(now, 2), "mode": "display", "events": ev}) + "\n")
                ram = Ram()
                ram.feed(group_frames(ev))
                if ram.hex() != last_ram:
                    print(f"{now:6.1f}s  RAM {ram.hex()}  lit: {' '.join(ram.lit()) or '-'}", flush=True)
                    last_ram = ram.hex()
            # Key scan.
            r.w(":TRIG:MODE SPI")
            r.w(":TIM:MAIN:OFFS 0.0005")
            ev = grab(r, 2.0)
            now = time.time() - t0
            if ev is None:
                log.write(json.dumps({"t": round(now, 2), "mode": "keys", "events": None}) + "\n")
                if last_keys != "none":
                    print(f"{now:6.1f}s  no 0x42 within 2 s", flush=True)
                    last_keys = "none"
                continue
            log.write(json.dumps({"t": round(now, 2), "mode": "keys", "events": ev}) + "\n")
            # 0x42, then 5 key bytes. The first byte is ~80 us later, the others ~35 us apart.
            reads = []
            for i, (t, b) in enumerate(ev):
                if b == 0x42:
                    k, tp = [], t
                    for t2, b2 in ev[i + 1 : i + 6]:
                        if t2 - tp > 100e-6:
                            break
                        k.append(b2)
                        tp = t2
                    reads.append(k)
            sig = json.dumps(reads[:1])
            if sig != last_keys:
                ks = [keys_from_scan(k) for k in reads]
                hexs = [" ".join(f"{b:02X}" for b in k) for k in reads]
                print(f"{now:6.1f}s  KEYS {hexs[:3]}  -> {ks[:1]}", flush=True)
                last_keys = sig
            log.flush()
    finally:
        r.w(":STOP")
        r.w(":TRIG:MODE EDGE")
        r.w(f":TRIG:EDGE:SOUR {orig['trig_edge_src']}")
        r.w(f":TRIG:EDGE:SLOP {orig['trig_edge_slope']}")
        r.w(f":TRIG:EDGE:LEV {orig['trig_edge_level']}")
        r.w(f":TIM:MAIN:SCAL {orig['tb_scale']}")
        r.w(f":TIM:MAIN:OFFS {orig['tb_offset']}")
        r.w(f":TRIG:SWE {orig['trig_sweep']}")
        log.close()
        print("restored trigger/timebase", flush=True)


if __name__ == "__main__":
    main()
