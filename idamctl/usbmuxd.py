"""Minimal, timeout-bounded usbmuxd client: ask which devices it serves.

usbmuxd can deadlock while a device changes USB configuration underneath it;
it then keeps its socket open but never accepts, and a plain connect() blocks
forever. Every operation here has a hard timeout, so callers can tell
"usbmuxd does not see the device" from "usbmuxd is not responding".

Wire format: 16-byte little-endian header (length incl. header, version 1,
type 8 = plist, tag) followed by an XML plist.
"""

from __future__ import annotations

import os
import plistlib
import socket
import struct
import time

SOCKET_PATH = os.environ.get("IDAMCTL_USBMUXD_SOCKET", "/var/run/usbmuxd")
TIMEOUT = 3.0
_HEADER = struct.Struct("<IIII")
_VERSION, _PLIST = 1, 8


class Unresponsive(Exception):
    """usbmuxd is not running, or is running but not answering."""


def _recv_exact(sock: socket.socket, n: int, deadline: float) -> bytes:
    buf = b""
    while len(buf) < n:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout("usbmuxd reply timed out")
        sock.settimeout(remaining)
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("usbmuxd closed the connection")
        buf += chunk
    return buf


def list_usb_udids(timeout: float = TIMEOUT) -> list[str]:
    """UDIDs of devices usbmuxd currently serves over USB.

    Raises Unresponsive if usbmuxd can't be reached or doesn't answer in time.
    """
    deadline = time.monotonic() + timeout
    payload = plistlib.dumps({
        "MessageType": "ListDevices",
        "ClientVersionString": "idamctl",
        "ProgName": "idamctl",
    })
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(SOCKET_PATH)
            sock.sendall(_HEADER.pack(_HEADER.size + len(payload), _VERSION, _PLIST, 1) + payload)
            length, _, _, _ = _HEADER.unpack(_recv_exact(sock, _HEADER.size, deadline))
            if length < _HEADER.size or length > 1 << 20:
                raise ValueError(f"bad usbmuxd reply length {length}")
            reply = plistlib.loads(_recv_exact(sock, length - _HEADER.size, deadline))
    except (OSError, ValueError, plistlib.InvalidFileException) as e:
        raise Unresponsive(str(e) or type(e).__name__) from e

    udids = []
    for entry in reply.get("DeviceList", []):
        props = entry.get("Properties", {})
        if props.get("ConnectionType") == "USB" and props.get("SerialNumber"):
            udids.append(props["SerialNumber"])
    return udids


def is_responsive(timeout: float = TIMEOUT) -> bool:
    try:
        list_usb_udids(timeout)
        return True
    except Unresponsive:
        return False
