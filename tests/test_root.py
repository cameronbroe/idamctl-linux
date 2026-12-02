import pytest

from idamctl import root, usbdesc
from idamctl.sysfs import UsbDevice

from .test_usbdesc import not_offered_blob


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(root, "SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(root, "POLL_SECONDS", 0.0)
    monkeypatch.setattr(root, "VERIFY_SECONDS", 0.0)


def config(port="1-1"):
    return UsbDevice(port).active_configuration


def test_plain_plug_in_is_untouched(fakesys):
    fakesys.add_device(config="4", blob=not_offered_blob(), driver="apple-mfi-fastcharge")
    assert root.main(["select-if-offered", "1-1"]) == 0
    assert config() == 4
    assert UsbDevice("1-1").driver() == "apple-mfi-fastcharge"


def test_offered_gets_selected(fakesys):
    fakesys.add_device(config="4", driver="apple-mfi-fastcharge")
    assert root.main(["select-if-offered", "1-1"]) == 0
    assert config() == 5
    assert (fakesys.drivers / "apple-mfi-fastcharge/unbind").read_text() == "1-1"


def test_already_active(fakesys):
    fakesys.add_device(config="5")
    assert root.main(["select-if-offered", "1-1"]) == 0
    assert config() == 5


def test_revert_is_retried_then_fails(fakesys, monkeypatch):
    fakesys.add_device(config="4")
    writes = []
    monkeypatch.setattr(UsbDevice, "set_configuration", lambda self, v: writes.append(v))
    assert root.main(["select-if-offered", "1-1"]) == 1
    assert writes == [5] * root.ATTEMPTS


def test_non_ios_device_ignored(fakesys):
    fakesys.add_device(vendor="1b1c", product="0a51", config="1")
    assert root.main(["select-if-offered", "1-1"]) == 0
    assert config() == 1


def test_missing_device(fakesys):
    assert root.main(["select-if-offered", "1-9"]) == 0


def test_release(fakesys):
    fakesys.add_device(config="5")
    assert root.main(["release", "1-1"]) == 0
    assert config() == 4


def test_release_when_not_active(fakesys):
    fakesys.add_device(config="4")
    assert root.main(["release", "1-1"]) == 0
    assert config() == 4


def test_normal_configuration():
    from .test_usbdesc import OFFERED
    assert root.normal_configuration(usbdesc.parse(OFFERED)) == 4


@pytest.mark.parametrize("argv", [[], ["select-if-offered"], ["bogus", "1-1"],
                                  ["release", "../../x"], ["release", "1-1:5.1"]])
def test_bad_arguments(fakesys, argv):
    assert root.main(argv) == 2
