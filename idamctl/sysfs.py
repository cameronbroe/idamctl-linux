"""USB device state through sysfs.

Every path is built from ``root()`` so tests can point ``IDAMCTL_SYSFS_ROOT``
at a fake tree.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import usbdesc

APPLE_VENDOR = 0x05AC
# iPhone / iPad / iPod in normal (non-recovery, non-DFU) mode.
IOS_PRODUCT_MASK, IOS_PRODUCT_VALUE = 0xFF00, 0x1200

_PORT_RE = re.compile(r"^[0-9]+-[0-9]+(\.[0-9]+)*$")


def root() -> Path:
    return Path(os.environ.get("IDAMCTL_SYSFS_ROOT", "/sys"))


def is_valid_port(name: str) -> bool:
    """A USB device name such as ``1-1`` or ``3-2.4`` (never an interface)."""
    return bool(_PORT_RE.match(name))


def udid_from_serial(serial: str) -> str:
    """usbmuxd UDID for a USB serial number.

    Newer devices report 24 hex digits over USB, while usbmuxd shows them as
    ``8-16`` with a dash; older devices use the 40-digit UDID unchanged.
    """
    s = serial.strip()
    if len(s) == 24:
        return f"{s[:8]}-{s[8:]}"
    return s


def same_udid(a: str, b: str) -> bool:
    return a.replace("-", "").upper() == b.replace("-", "").upper()


@dataclass(frozen=True)
class AlsaCard:
    number: int
    id: str

    @property
    def pcm(self) -> str:
        return f"hw:{self.number},0"

    @property
    def rawmidi(self) -> str:
        return f"hw:{self.number},0,0"


class UsbDevice:
    def __init__(self, port: str):
        if not is_valid_port(port):
            raise ValueError(f"not a USB device name: {port!r}")
        self.port = port
        self.path = root() / "bus/usb/devices" / port

    def __repr__(self) -> str:
        return f"UsbDevice({self.port!r})"

    def exists(self) -> bool:
        return (self.path / "idVendor").exists()

    def _attr(self, name: str) -> str:
        return (self.path / name).read_text().strip()

    @property
    def vendor(self) -> int:
        return int(self._attr("idVendor"), 16)

    @property
    def product(self) -> int:
        return int(self._attr("idProduct"), 16)

    @property
    def is_ios_device(self) -> bool:
        return self.vendor == APPLE_VENDOR and (self.product & IOS_PRODUCT_MASK) == IOS_PRODUCT_VALUE

    @property
    def serial(self) -> str:
        return self._attr("serial")

    @property
    def udid(self) -> str:
        return udid_from_serial(self.serial)

    @property
    def product_name(self) -> str:
        try:
            return self._attr("product")
        except OSError:
            return "?"

    @property
    def active_configuration(self) -> int | None:
        """bConfigurationValue, or None when unconfigured."""
        value = self._attr("bConfigurationValue")
        return int(value) if value else None

    def set_configuration(self, value: int) -> None:
        """Select a configuration (root only). The kernel rebinds interface drivers."""
        (self.path / "bConfigurationValue").write_text(f"{value}\n")

    def descriptors(self) -> usbdesc.Device:
        return usbdesc.parse((self.path / "descriptors").read_bytes())

    def driver(self) -> str | None:
        link = self.path / "driver"
        return os.path.basename(os.readlink(link)) if link.is_symlink() else None

    def unbind_driver(self, name: str) -> bool:
        """Unbind the device-level driver ``name`` if bound. Returns True if unbound."""
        if self.driver() != name:
            return False
        (root() / "bus/usb/drivers" / name / "unbind").write_text(self.port)
        return True

    def alsa_card(self) -> AlsaCard | None:
        """The ALSA card bound to one of this device's interfaces, if any."""
        sound = root() / "class/sound"
        if not sound.is_dir():
            return None
        mine = self.path.resolve()
        for entry in sorted(sound.glob("card[0-9]*")):
            try:
                iface = (entry / "device").resolve(strict=True)
            except OSError:
                continue
            if iface.parent == mine:
                number = int(entry.name[len("card"):])
                card_id = (entry / "id").read_text().strip() if (entry / "id").exists() else ""
                return AlsaCard(number, card_id)
        return None


def ios_devices() -> list[UsbDevice]:
    """Connected iOS devices, in port order."""
    devices = []
    base = root() / "bus/usb/devices"
    if not base.is_dir():
        return devices
    for entry in sorted(base.iterdir()):
        if not is_valid_port(entry.name):
            continue
        dev = UsbDevice(entry.name)
        try:
            if dev.exists() and dev.is_ios_device:
                devices.append(dev)
        except (OSError, ValueError):
            continue
    return devices


def find_by_udid(udid: str) -> UsbDevice | None:
    for dev in ios_devices():
        try:
            if same_udid(dev.udid, udid):
                return dev
        except OSError:
            continue
    return None
