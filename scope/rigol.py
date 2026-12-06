"""Minimal Rigol DS1000Z access over USB (USBTMC with pyusb, see usbtmc.py).

Use uv to run the scripts. You do not need a venv:
  uv run --with pyusb --with numpy python scope/<script>.py
"""
from __future__ import annotations

import time

import numpy as np

from usbtmc import UsbTmc

CHUNK = 250_000  # Maximum points for each :WAV:DATA? in BYTE format.


class Rigol:
    def __init__(self, timeout_ms: int = 20_000):
        self.s = UsbTmc(vid=0x1AB1, timeout_ms=timeout_ms)
        self.idn = self.q("*IDN?")

    # --- Basic I/O -------------------------------------------------------
    def w(self, cmd: str) -> None:
        self.s.write(cmd)

    def q(self, cmd: str) -> str:
        return self.s.query(cmd)

    def qf(self, cmd: str) -> float:
        return float(self.q(cmd))

    def block(self, cmd: str) -> bytes:
        return self.s.query_block(cmd)

    # --- State -------------------------------------------------------------
    def snapshot(self) -> dict:
        """Return the settings to keep with a capture (and to set back later)."""
        st = {
            "trig_status": self.q(":TRIG:STAT?"),
            "tb_scale": self.qf(":TIM:MAIN:SCAL?"),
            "tb_offset": self.qf(":TIM:MAIN:OFFS?"),
            "mdepth": self.q(":ACQ:MDEP?"),
            "srate": self.qf(":ACQ:SRAT?"),
            "trig_mode": self.q(":TRIG:MODE?"),
            "trig_sweep": self.q(":TRIG:SWE?"),
            "trig_edge_src": self.q(":TRIG:EDGE:SOUR?"),
            "trig_edge_slope": self.q(":TRIG:EDGE:SLOP?"),
            "trig_edge_level": self.qf(":TRIG:EDGE:LEV?"),
        }
        for ch in range(1, 5):
            st[f"ch{ch}"] = {
                "on": self.q(f":CHAN{ch}:DISP?") == "1",
                "scale": self.qf(f":CHAN{ch}:SCAL?"),
                "offset": self.qf(f":CHAN{ch}:OFFS?"),
                "probe": self.qf(f":CHAN{ch}:PROB?"),
            }
        return st

    def screenshot(self, path: str) -> None:
        """Save the screen. The script gets a BMP, because the PNG output of
        this firmware has a defective deflate stream. If Pillow is
        available, the script converts the BMP locally."""
        data = self.block(":DISP:DATA? ON,OFF,BMP24")
        if not path.lower().endswith(".bmp"):
            try:
                import io

                from PIL import Image

                Image.open(io.BytesIO(data)).save(path)
                return
            except ImportError:
                path = path.rsplit(".", 1)[0] + ".bmp"
        with open(path, "wb") as f:
            f.write(data)

    # --- Waveform memory ---------------------------------------------------
    def read_raw(self, ch: int) -> tuple[np.ndarray, dict]:
        """Read the full acquisition memory of one channel. Stop the scope first.

        Returns volts (float32) and the preamble.
        """
        self.w(f":WAV:SOUR CHAN{ch}")
        self.w(":WAV:MODE RAW")
        self.w(":WAV:FORM BYTE")
        pre = self.q(":WAV:PRE?").split(",")
        fmt, typ, npts, count = (int(float(x)) for x in pre[:4])
        xinc, xorg, xref, yinc, yorg, yref = (float(x) for x in pre[4:10])
        buf = bytearray()
        start = 1
        while start <= npts:
            stop = min(start + CHUNK - 1, npts)
            self.w(f":WAV:STAR {start}")
            self.w(f":WAV:STOP {stop}")
            buf += self.block(":WAV:DATA?")
            start = stop + 1
        raw = np.frombuffer(bytes(buf), dtype=np.uint8)
        volts = ((raw.astype(np.float32) - yorg - yref) * yinc).astype(np.float32)
        meta = dict(points=npts, xinc=xinc, xorg=xorg, xref=xref, yinc=yinc, yorg=yorg, yref=yref)
        return volts, meta

    def event_table(self, n: int = 1) -> str:
        """Return the decoder event table as CSV (the data of the scope Event Table)."""
        return self.block(f":ETAB{n}:DATA?").decode(errors="replace")

    def single(self, timeout_s: float = 5.0, settle_s: float = 0.25) -> bool:
        """Start a single acquisition. Wait until the scope captures and decodes it."""
        self.w(":SING")
        time.sleep(0.05)
        ok = self.wait_stopped(timeout_s)
        time.sleep(settle_s)  # Give the decoder time to update its table.
        return ok

    def wait_stopped(self, timeout_s: float = 30.0) -> bool:
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            if self.q(":TRIG:STAT?") == "STOP":
                return True
            time.sleep(0.05)
        return False
