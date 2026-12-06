"""Small USBTMC client on pyusb.

pyvisa-py fails on the binary block replies of the Rigol DS1000Z. It gets an
empty bulk-IN packet and stops with an error. Thus this module uses USBTMC
directly.
"""
from __future__ import annotations

import struct
import time

import usb.backend.libusb1
import usb.core
import usb.util

_LIBUSB_CANDIDATES = (
    "/opt/homebrew/lib/libusb-1.0.dylib",
    "/usr/local/lib/libusb-1.0.dylib",
)

DEV_DEP_MSG_OUT = 1
REQUEST_DEV_DEP_MSG_IN = 2
DEV_DEP_MSG_IN = 2


def _backend():
    for path in _LIBUSB_CANDIDATES:
        be = usb.backend.libusb1.get_backend(find_library=lambda _n, p=path: p)
        if be is not None:
            return be
    return usb.backend.libusb1.get_backend()


class UsbTmc:
    def __init__(self, vid: int = 0x1AB1, pid: int | None = None, timeout_ms: int = 10_000):
        kw = {"idVendor": vid}
        if pid is not None:
            kw["idProduct"] = pid
        dev = usb.core.find(backend=_backend(), **kw)
        if dev is None:
            raise SystemExit(f"USB device {vid:04x}:{pid or 0:04x} not found")
        self.dev = dev
        try:
            cfg = dev.get_active_configuration()
        except usb.core.USBError:
            cfg = None
        if cfg is None:
            dev.set_configuration()
            cfg = dev.get_active_configuration()
        # USBTMC interface: class 0xFE, subclass 0x03.
        intf = None
        for i in cfg:
            if i.bInterfaceClass == 0xFE and i.bInterfaceSubClass == 0x03:
                intf = i
                break
        if intf is None:
            intf = cfg[(0, 0)]
        self.intf = intf
        try:
            if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                dev.detach_kernel_driver(intf.bInterfaceNumber)
        except (NotImplementedError, usb.core.USBError):
            pass
        usb.util.claim_interface(dev, intf.bInterfaceNumber)

        def ep(direction):
            return usb.util.find_descriptor(
                intf,
                custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == direction
                and usb.util.endpoint_type(e.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK,
            )

        self.ep_out = ep(usb.util.ENDPOINT_OUT)
        self.ep_in = ep(usb.util.ENDPOINT_IN)
        self.timeout = timeout_ms
        self.tag = 0
        self.drain()

    # ------------------------------------------------------------------
    def _next_tag(self) -> int:
        self.tag = self.tag % 255 + 1
        return self.tag

    def drain(self) -> None:
        """Discard the data that a failed client left in the IN pipe."""
        for _ in range(64):
            try:
                data = self.ep_in.read(1 << 16, timeout=200)
            except usb.core.USBTimeoutError:
                return
            except usb.core.USBError:
                return
            if len(data) == 0:
                continue

    def write(self, cmd: str | bytes) -> None:
        if isinstance(cmd, str):
            cmd = cmd.encode()
        if not cmd.endswith(b"\n"):
            cmd += b"\n"
        tag = self._next_tag()
        hdr = struct.pack("<BBBxIBxxx", DEV_DEP_MSG_OUT, tag, (~tag) & 0xFF, len(cmd), 1)
        pkt = hdr + cmd
        pkt += b"\0" * ((4 - len(pkt) % 4) % 4)
        self.ep_out.write(pkt, timeout=self.timeout)

    def read(self, max_len: int = 1 << 24) -> bytes:
        out = bytearray()
        while True:
            tag = self._next_tag()
            req = struct.pack("<BBBxIBxxx", REQUEST_DEV_DEP_MSG_IN, tag, (~tag) & 0xFF, max_len, 0)
            self.ep_out.write(req, timeout=self.timeout)
            # The first packet has the 12-byte header. Skip zero-length packets.
            resp = b""
            deadline = time.time() + self.timeout / 1000
            while len(resp) < 12:
                chunk = bytes(self.ep_in.read(max(self.ep_in.wMaxPacketSize, 1 << 20), timeout=self.timeout))
                resp += chunk
                if time.time() > deadline:
                    raise TimeoutError("no USBTMC header")
            msgid, btag, btaginv, size, attr = struct.unpack_from("<BBBxIBxxx", resp)
            if msgid != DEV_DEP_MSG_IN:
                raise IOError(f"unexpected MsgID {msgid}")
            body = resp[12:]
            while len(body) < size:
                chunk = bytes(self.ep_in.read(max(1 << 20, size - len(body) + 64), timeout=self.timeout))
                body += chunk
            out += body[:size]
            if attr & 1:  # End of message.
                return bytes(out)

    def query(self, cmd: str) -> str:
        self.write(cmd)
        return self.read().decode(errors="replace").strip()

    def query_block(self, cmd: str) -> bytes:
        """Send a query that returns an IEEE-488.2 definite-length block (#NLLLL<data>)."""
        self.write(cmd)
        data = self.read()
        if not data.startswith(b"#"):
            raise IOError(f"not a block: {data[:32]!r}")
        n = int(data[1:2])
        length = int(data[2 : 2 + n])
        payload = data[2 + n : 2 + n + length]
        # Some firmware versions send a long block in more than one read.
        while len(payload) < length:
            payload += self.read()
        return payload[:length]

    def close(self) -> None:
        usb.util.release_interface(self.dev, self.intf.bInterfaceNumber)
        usb.util.dispose_resources(self.dev)
