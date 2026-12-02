import pytest

from idamctl import root, usbdesc, usbmuxd
from idamctl.sysfs import UsbDevice

from .test_usbdesc import not_offered_blob


UDID = "00008103-001E744E14D3001E"


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(root, "SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(root, "POLL_SECONDS", 0.0)
    monkeypatch.setattr(root, "VERIFY_SECONDS", 0.0)
    monkeypatch.setattr(root, "USBMUX_ATTACH_TIMEOUT", 0.0)
    monkeypatch.setattr(root, "USBMUX_RECOVER_TIMEOUT", 0.0)


@pytest.fixture(autouse=True)
def mux(monkeypatch):
    """Fake usbmuxd: 'devices' is what it lists, or None when hung."""
    state = {"devices": [UDID], "restarts": 0, "active": True, "after_restart": [UDID]}

    def list_usb_udids(timeout=0):
        if state["devices"] is None:
            raise usbmuxd.Unresponsive("hung")
        return list(state["devices"])

    def restart():
        state["restarts"] += 1
        state["devices"] = state["after_restart"]

    monkeypatch.setattr(usbmuxd, "list_usb_udids", list_usb_udids)
    monkeypatch.setattr(root, "restart_usbmuxd", restart)
    monkeypatch.setattr(root, "usbmuxd_active", lambda: state["active"])
    return state


def config(port="1-1"):
    return UsbDevice(port).active_configuration


def test_plain_plug_in_is_untouched(fakesys):
    fakesys.add_device(config="4", blob=not_offered_blob(), driver="apple-mfi-fastcharge")
    assert root.main(["select-if-offered", "1-1"]) == 0
    assert config() == 4
    assert UsbDevice("1-1").driver() == "apple-mfi-fastcharge"


def test_offered_gets_selected(fakesys):
    fakesys.add_device(config="4")
    assert root.main(["select-if-offered", "1-1"]) == 0
    assert config() == 5


def test_refuses_while_mfi_fastcharge_bound(fakesys):
    fakesys.add_device(config="4", driver="apple-mfi-fastcharge")
    assert root.main(["select-if-offered", "1-1"]) == 1
    assert config() == 4
    assert (fakesys.drivers / "apple-mfi-fastcharge/unbind").read_text() == ""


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


def test_select_restarts_hung_usbmuxd_and_reports_failure(fakesys, mux, monkeypatch):
    fakesys.add_device(config="4")
    real_set = UsbDevice.set_configuration

    def set_and_hang(self, v):
        real_set(self, v)
        mux["devices"] = None           # usbmuxd deadlocks on the switch
    monkeypatch.setattr(UsbDevice, "set_configuration", set_and_hang)
    assert root.main(["select-if-offered", "1-1"]) == 1
    assert mux["restarts"] == 1


def test_select_leaves_healthy_usbmuxd_alone(fakesys, mux):
    fakesys.add_device(config="4")
    assert root.main(["select-if-offered", "1-1"]) == 0
    assert mux["restarts"] == 0


def test_select_does_not_start_stopped_usbmuxd(fakesys, mux):
    fakesys.add_device(config="4")
    mux["devices"], mux["active"] = None, False
    assert root.main(["select-if-offered", "1-1"]) == 0
    assert config() == 5
    assert mux["restarts"] == 0


def test_release_restarts_usbmuxd_if_device_not_picked_up(fakesys, mux):
    fakesys.add_device(config="5")
    mux["devices"] = []                 # usbmuxd missed the switch back
    assert root.main(["release", "1-1"]) == 0
    assert config() == 4
    assert mux["restarts"] == 1


def test_release_no_restart_when_picked_up(fakesys, mux):
    fakesys.add_device(config="5")
    assert root.main(["release", "1-1"]) == 0
    assert mux["restarts"] == 0
