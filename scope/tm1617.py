"""Interpret the Rigol SPI decoder event table as TM16xx (TM1617) traffic.

The scope decoder (DEC1: CLK = CH3, MOSI = CH1/DIO, CS = CH2/STB, LSB first,
rising edge) decodes the bits. `:ETAB1:DATA?` returns its table as CSV:

    Decoder1,SPI,
    Time,MOSI,Info,
    2.173ms,40,,
    ...

The table does not show STB. Thus the bytes are put into frames by time.
Bytes in one STB frame are ~25 us apart. Frames are 35 us apart or more.
"""
from __future__ import annotations

from dataclasses import dataclass, field

FRAME_GAP_S = 32e-6

# The chip of the remote is an AiP1617 (TM1617 equivalent). Only modes 0 and 3 exist.
MODES = {0: "2 grid x 8 seg", 1: "mode 1?", 2: "mode 2?", 3: "3 grid x 7 seg"}
PULSE = ["1/16", "2/16", "4/16", "10/16", "11/16", "12/16", "13/16", "14/16"]


def _t(s: str) -> float:
    s = s.strip()
    for suf, k in (("ns", 1e-9), ("us", 1e-6), ("ms", 1e-3), ("s", 1.0)):
        if s.endswith(suf):
            return float(s[: -len(suf)]) * k
    return float(s)


def parse_etab(text: str) -> list[tuple[float, int]]:
    out = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2 or not parts[0] or parts[0] in ("Time",) or parts[0].startswith("Decoder"):
            continue
        try:
            out.append((_t(parts[0]), int(parts[1], 16)))
        except ValueError:
            continue
    return out


@dataclass
class Frame:
    t: float
    data: list[int] = field(default_factory=list)

    @property
    def hex(self) -> str:
        return " ".join(f"{b:02X}" for b in self.data)


def group_frames(events: list[tuple[float, int]], gap: float = FRAME_GAP_S) -> list[Frame]:
    frames: list[Frame] = []
    last_t = None
    for t, b in events:
        if last_t is None or t - last_t > gap:
            frames.append(Frame(t))
        frames[-1].data.append(b)
        last_t = t
    return frames


def describe(cmd: int) -> str:
    top = cmd >> 6
    if top == 0b00:
        return f"display mode: {MODES[cmd & 3]}"
    if top == 0b01:
        rw = {0: "write display RAM", 2: "READ KEYS"}.get(cmd & 3, f"rw={cmd & 3}?")
        inc = "fixed addr" if cmd & 4 else "auto-inc"
        test = ", TEST MODE" if cmd & 8 else ""
        return f"data cmd: {rw}, {inc}{test}"
    if top == 0b10:
        on = "ON" if cmd & 8 else "OFF"
        return f"display ctrl: {on}, pulse {PULSE[cmd & 7]}"
    return f"address 0x{cmd & 0x0F:02X}"


def seg_name(addr: int, bit: int) -> str:
    grid = addr // 2 + 1
    seg = (bit + 1) if addr % 2 == 0 else (bit + 9)
    return f"G{grid}S{seg}"


class Ram:
    """Display RAM image, made from the write traffic (14 bytes, 00H..0DH)."""

    def __init__(self) -> None:
        self.mem: list[int | None] = [None] * 14
        self.mode: int | None = None
        self.ctrl: int | None = None
        self.key_reads: list[list[int]] = []
        self.unknown: list[Frame] = []

    def feed(self, frames: list[Frame]) -> None:
        datacmd = 0x40
        for f in frames:
            c = f.data[0]
            top = c >> 6
            if top == 0b00:
                self.mode = c
            elif top == 0b10:
                self.ctrl = c
            elif top == 0b01:
                datacmd = c
                if c & 3 == 2:
                    self.key_reads.append(f.data[1:])
            else:  # Address and data.
                addr = c & 0x0F
                for b in f.data[1:]:
                    if addr < 14:
                        self.mem[addr] = b
                    if not datacmd & 4:
                        addr += 1

    def lit(self) -> list[str]:
        out = []
        for a, v in enumerate(self.mem):
            if v:
                out += [seg_name(a, i) for i in range(8) if v >> i & 1]
        return out

    def hex(self) -> str:
        return " ".join("--" if v is None else f"{v:02X}" for v in self.mem)


def keys_from_scan(data: list[int]) -> list[str]:
    """Key scan: byte n has KS(2n+1) in b0/b1 and KS(2n+2) in b3/b4 (K1/K2).

    TM1617 has only K1 (b0 and b3). The K2 bits stay 0.
    """
    out = []
    for n, b in enumerate(data[:5]):
        for bit, k in ((0, "K1"), (1, "K2")):
            if b >> bit & 1:
                out.append(f"KS{2 * n + 1}/{k}")
        for bit, k in ((3, "K1"), (4, "K2")):
            if b >> bit & 1:
                out.append(f"KS{2 * n + 2}/{k}")
    return out
