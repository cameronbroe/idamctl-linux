import asyncio

import pytest

from idamctl import lockdown, usbmuxd


def test_unresponsive_usbmuxd_is_a_user_error(monkeypatch):
    def hung(timeout=usbmuxd.TIMEOUT):
        raise usbmuxd.Unresponsive("Resource temporarily unavailable")
    monkeypatch.setattr(usbmuxd, "list_usb_udids", hung)
    with pytest.raises(lockdown.IdamError, match="systemctl restart usbmuxd"):
        asyncio.run(lockdown.usb_udids())
    with pytest.raises(lockdown.IdamError, match="not responding"):
        asyncio.run(lockdown.set_idam("x", True))


def test_usb_udids(monkeypatch):
    monkeypatch.setattr(usbmuxd, "list_usb_udids", lambda timeout=0: ["a-b"])
    assert asyncio.run(lockdown.usb_udids()) == ["a-b"]
