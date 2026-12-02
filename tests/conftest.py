"""A fake /sys with one iPad on port 1-1 (IDAM offered, configuration 4 active)."""

import os
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
SERIAL = "00008103001E744E14D3001E"


class FakeSys:
    def __init__(self, base: Path):
        self.base = base
        self.devices = base / "bus/usb/devices"
        self.devices.mkdir(parents=True)
        self.drivers = base / "bus/usb/drivers"
        self.drivers.mkdir(parents=True)
        (base / "class/sound").mkdir(parents=True)

    def add_device(self, port="1-1", vendor="05ac", product="12ab", serial=SERIAL,
                   config="4", blob=None, driver=None):
        d = self.devices / port
        d.mkdir()
        (d / "idVendor").write_text(vendor + "\n")
        (d / "idProduct").write_text(product + "\n")
        (d / "serial").write_text(serial + "\n")
        (d / "product").write_text("iPad\n")
        (d / "bConfigurationValue").write_text(config + "\n")
        if blob is None:
            blob = (FIXTURES / "ipad13_7-ios27-idam-offered.bin").read_bytes()
        (d / "descriptors").write_bytes(blob)
        if driver:
            drv = self.drivers / driver
            drv.mkdir(exist_ok=True)
            (drv / "unbind").write_text("")
            os.symlink(drv, d / "driver")
        return d

    def add_card(self, number, port="1-1", iface="1-1:5.1", card_id="iPad"):
        iface_dir = self.devices / port / iface
        iface_dir.mkdir(exist_ok=True)
        card = self.base / "class/sound" / f"card{number}"
        card.mkdir()
        os.symlink(iface_dir, card / "device")
        (card / "id").write_text(card_id + "\n")


@pytest.fixture
def fakesys(tmp_path, monkeypatch):
    monkeypatch.setenv("IDAMCTL_SYSFS_ROOT", str(tmp_path))
    return FakeSys(tmp_path)
