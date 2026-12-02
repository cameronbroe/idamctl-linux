import pytest

from idamctl import sysfs

from .conftest import SERIAL


@pytest.mark.parametrize("name,ok", [
    ("1-1", True), ("3-2.4", True), ("10-1.2.3", True),
    ("1-1:5.1", False), ("usb1", False), ("../1-1", False), ("1-1/../..", False), ("", False),
])
def test_is_valid_port(name, ok):
    assert sysfs.is_valid_port(name) is ok


def test_rejects_invalid_port():
    with pytest.raises(ValueError):
        sysfs.UsbDevice("../../etc")


def test_udid_mapping():
    assert sysfs.udid_from_serial(SERIAL) == "00008103-001E744E14D3001E"
    old = "a" * 40
    assert sysfs.udid_from_serial(old) == old
    assert sysfs.same_udid("00008103-001e744e14d3001e", SERIAL)


def test_ios_devices_and_lookup(fakesys):
    fakesys.add_device("1-1")
    fakesys.add_device("1-4", vendor="1b1c", product="0a51", serial="x")   # not Apple
    fakesys.add_device("3-1", product="8600", serial="y")                 # Apple, not iOS
    assert [d.port for d in sysfs.ios_devices()] == ["1-1"]
    assert sysfs.find_by_udid("00008103-001E744E14D3001E").port == "1-1"
    assert sysfs.find_by_udid("nope") is None


def test_configuration_roundtrip(fakesys):
    fakesys.add_device("1-1", config="4")
    dev = sysfs.UsbDevice("1-1")
    assert dev.active_configuration == 4
    assert dev.descriptors().idam_configuration == 5
    dev.set_configuration(5)
    assert dev.active_configuration == 5


def test_unconfigured(fakesys):
    fakesys.add_device("1-1", config="")
    assert sysfs.UsbDevice("1-1").active_configuration is None


def test_unbind_driver(fakesys):
    fakesys.add_device("1-1", driver="apple-mfi-fastcharge")
    dev = sysfs.UsbDevice("1-1")
    assert dev.unbind_driver("usb") is False
    assert dev.unbind_driver("apple-mfi-fastcharge") is True
    assert (fakesys.drivers / "apple-mfi-fastcharge/unbind").read_text() == "1-1"


def test_alsa_card(fakesys):
    fakesys.add_device("1-1")
    fakesys.add_device("1-4", vendor="1b1c", product="0a51", serial="x")
    dev = sysfs.UsbDevice("1-1")
    assert dev.alsa_card() is None
    fakesys.add_card(3, port="1-4", iface="1-4:1.0", card_id="Gam")
    fakesys.add_card(4)
    card = dev.alsa_card()
    assert card == sysfs.AlsaCard(4, "iPad")
    assert (card.pcm, card.rawmidi) == ("hw:4,0", "hw:4,0,0")
