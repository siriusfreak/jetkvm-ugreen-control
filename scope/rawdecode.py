"""Decode TM16xx frames (STB/CLK/DIO, LSB first) from raw scope memory.

The Rigol decoder uses the screen data only. At 0.5 ms/div and more, its
output is not correct. Thus this script decodes long captures. It uses the
same settings as DEC1: STB = CH2 (active low), CLK = CH3 (rising edge),
DIO = CH1, LSB first.

Signal problems at the KVM end of the cable:
  * The KVM releases CLK to the pull-up. Thus some CLK rises are slow.
  * After a rise, CLK can fall for 0.1-0.6 us (a short dip).
  * DIO edges couple into CLK, and all edges ring.
This script uses these countermeasures:
  * Schmitt thresholds and a glitch filter.
  * It ignores CLK low pulses shorter than CLK_LOW_MIN_S. Real lows are
    0.9 us or longer.
  * It samples DIO just before the CLK rise (the setup time of the chip).
The output agrees with the scope decoder on one 1.2 ms capture. But the
margin is small: 0.6 us and 0.8 us both give errors there. Do a check on
new captures before you use long decodes.

At the Pro Micro pins (after the 100 ohm resistors) these dips do not occur.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field

import numpy as np

LO, HI = 1.0, 2.2          # Schmitt thresholds, volts.
GLITCH_S = 60e-9           # Ignore pulses shorter than this (all lines).
CLK_LOW_MIN_S = 0.7e-6     # A CLK low shorter than this is not a clock pulse.
SETUP_S = 30e-9            # Sample DIO this time before the CLK rise.


def schmitt(v: np.ndarray, lo: float = LO, hi: float = HI) -> np.ndarray:
    s = np.full(v.shape, -1, np.int8)
    s[v >= hi] = 1
    s[v <= lo] = 0
    idx = np.where(s >= 0, np.arange(len(v)), 0)
    np.maximum.accumulate(idx, out=idx)
    d = s[idx]
    first = int(np.argmax(s >= 0))
    d[:first] = max(s[first], 0)
    return d.astype(bool)


def edges(d: np.ndarray) -> np.ndarray:
    """Return the indices where the level changes (first sample of the new level)."""
    return np.flatnonzero(d[1:] != d[:-1]) + 1


def fill_short(d: np.ndarray, level: bool, min_len: int) -> np.ndarray:
    """Remove runs of `level` shorter than min_len. They get the other level."""
    out = d.copy()
    e = np.concatenate(([0], edges(d), [len(d)]))
    for a, b in zip(e[:-1], e[1:]):
        if d[a] == level and b - a < min_len and a > 0 and b < len(d):
            out[a:b] = not level
    return out


def deglitch(d: np.ndarray, min_len: int) -> np.ndarray:
    keep: list[int] = []
    for x in edges(d):
        if keep and x - keep[-1] < min_len:
            keep.pop()
        else:
            keep.append(int(x))
    out = np.empty_like(d)
    level, prev = bool(d[0]), 0
    for x in keep:
        out[prev:x] = level
        level, prev = not level, x
    out[prev:] = level
    return out


@dataclass
class RawFrame:
    t: float                      # Seconds on the scope time axis (0 = trigger).
    t_end: float
    data: list[int] = field(default_factory=list)
    byte_t: list[float] = field(default_factory=list)
    extra_bits: int = 0           # Bits after the last full byte.

    @property
    def hex(self) -> str:
        return " ".join(f"{b:02X}" for b in self.data)


def decode(dio: np.ndarray, stb: np.ndarray, clk: np.ndarray, xinc: float, xorg: float) -> list[RawFrame]:
    g = max(1, round(GLITCH_S / xinc))
    k = max(1, round(SETUP_S / xinc))
    D = deglitch(schmitt(dio), g)
    S = deglitch(schmitt(stb), g)
    # Real CLK lows are 0.9 us or longer. Shorter dips are not clocks. They
    # come from the KVM pin just after a rise, and from ringing.
    C = fill_short(deglitch(schmitt(clk), g), False, max(1, round(CLK_LOW_MIN_S / xinc)))

    se = edges(S)
    starts = [int(e) for e in se if not S[e]]          # STB falls.
    ends = [int(e) for e in se if S[e]]                # STB rises.
    if not S[0]:
        starts = [0] + starts
    ce = edges(C)
    rises = np.array([e for e in ce if C[e]], dtype=np.int64)

    frames: list[RawFrame] = []
    ei = 0
    for s in starts:
        while ei < len(ends) and ends[ei] <= s:
            ei += 1
        e = ends[ei] if ei < len(ends) else len(S)
        rr = rises[(rises > s) & (rises < e)]
        if len(rr) == 0:
            continue
        bits = D[np.maximum(rr - k, 0)].astype(int)
        f = RawFrame(t=xorg + s * xinc, t_end=xorg + e * xinc)
        for i in range(0, len(bits) - 7, 8):
            f.data.append(int(sum(int(b) << j for j, b in enumerate(bits[i:i + 8]))))
            f.byte_t.append(xorg + int(rr[i]) * xinc)
        f.extra_bits = len(bits) % 8
        frames.append(f)
    return frames


def load(path: str):
    z = np.load(path)
    meta = json.loads(str(z["meta1"]))
    return z["ch1"], z["ch2"], z["ch3"], meta


def decode_file(path: str) -> list[RawFrame]:
    dio, stb, clk, m = load(path)
    return decode(dio, stb, clk, m["xinc"], m["xorg"])


if __name__ == "__main__":
    from tm1617 import describe

    for f in decode_file(sys.argv[1]):
        bad = f" (+{f.extra_bits} stray bits)" if f.extra_bits else ""
        print(f"{f.t * 1e3:9.3f}ms  {f.hex:<24} {describe(f.data[0]) if f.data else '?'}{bad}")
