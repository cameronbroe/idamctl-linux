import pytest

from idamctl import cli, lockdown
from idamctl.sysfs import UsbDevice

from .conftest import SERIAL
from .test_usbdesc import OFFERED, not_offered_blob

UDID = "00008103-001E744E14D3001E"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(cli, "POLL", 0.0)
    monkeypatch.setattr(cli, "unit_busy", lambda unit: False)


@pytest.fixture
def mux(monkeypatch):
    """Fake usbmuxd: records set requests and calls a per-test hook."""
    calls = {"set": [], "visible": [UDID], "on_set": None}

    async def usb_udids():
        return list(calls["visible"])

    async def set_idam(udid, enabled):
        calls["set"].append((udid, enabled))
        if calls["on_set"]:
            calls["on_set"](enabled)
        return {}

    async def inquiry(udid):
        return {"IDAM Configuration Active": False, "Low End Hardware": False}

    monkeypatch.setattr(lockdown, "usb_udids", usb_udids)
    monkeypatch.setattr(lockdown, "set_idam", set_idam)
    monkeypatch.setattr(lockdown, "inquiry", inquiry)
    return calls


def test_list(fakesys, capsys):
    fakesys.add_device(config="4", blob=not_offered_blob())
    assert cli.main(["list"]) == 0
    out = capsys.readouterr().out
    assert UDID in out and "IDAM off" in out


def test_several_devices_need_udid(fakesys, capsys):
    fakesys.add_device("1-1")
    fakesys.add_device("1-2", serial="00008103001E744E14D3FFFF")
    assert cli.main(["status"]) == 1
    err = capsys.readouterr().err
    assert "several iOS devices" in err and UDID in err


def test_no_device(fakesys, capsys):
    assert cli.main(["enable"]) == 1
    assert "no iOS device" in capsys.readouterr().err


def test_enable_full_flow(fakesys, mux, capsys):
    dev_dir = fakesys.add_device(config="4", blob=not_offered_blob())

    def device_reenumerates_and_service_selects(enabled):
        (dev_dir / "descriptors").write_bytes(OFFERED)
        UsbDevice("1-1").set_configuration(5)     # what idam-select@ does
        fakesys.add_card(4)

    mux["on_set"] = device_reenumerates_and_service_selects
    assert cli.main(["enable", "--timeout", "1"]) == 0
    assert mux["set"] == [(UDID, True)]
    out = capsys.readouterr().out
    assert "audio capture: hw:4,0" in out and "MIDI:          hw:4,0,0" in out


def test_enable_already_active(fakesys, mux, capsys):
    fakesys.add_device(config="5")
    fakesys.add_card(4)
    assert cli.main(["enable"]) == 0
    assert mux["set"] == []
    assert "IDAM active" in capsys.readouterr().out


def test_enable_unsupported(fakesys, mux, capsys):
    fakesys.add_device(config="4", blob=not_offered_blob())
    assert cli.main(["enable", "--timeout", "0.05"]) == 1
    assert "did not come back offering IDAM" in capsys.readouterr().err


def test_enable_finishes_pending_request(fakesys, mux, monkeypatch, capsys):
    fakesys.add_device(config="4")            # offered, never selected
    started = []

    def run_root(unit, command, port):
        started.append((unit, command, port))
        UsbDevice(port).set_configuration(5)
        fakesys.add_card(4)
    monkeypatch.setattr(cli, "run_root", run_root)
    assert cli.main(["enable", "--timeout", "1"]) == 0
    assert started == [("idam-select", "select-if-offered", "1-1")]
    assert mux["set"] == []                   # no second enable request


def test_enable_service_does_nothing(fakesys, mux, monkeypatch, capsys):
    fakesys.add_device(config="4")
    monkeypatch.setattr(cli, "run_root", lambda *a: None)
    assert cli.main(["enable", "--timeout", "0.05"]) == 1
    assert "idam-select@1-1.service" in capsys.readouterr().err


def test_enable_no_card(fakesys, mux, capsys):
    fakesys.add_device(config="5")
    assert cli.main(["enable", "--timeout", "0.05"]) == 1
    assert "patched snd-usb-audio" in capsys.readouterr().err


def test_enable_usbmuxd_does_not_see_device(fakesys, mux, capsys):
    fakesys.add_device(config="4", blob=not_offered_blob())
    mux["visible"] = []
    assert cli.main(["enable", "--timeout", "0.05"]) == 1
    assert "usbmuxd does not see" in capsys.readouterr().err


def test_disable(fakesys, mux, monkeypatch, capsys):
    fakesys.add_device(config="5")
    released = []
    monkeypatch.setattr(cli, "run_release", lambda port: released.append(port))
    assert cli.main(["disable"]) == 0
    assert released == ["1-1"]
    assert mux["set"] == [(UDID, False)]


def test_disable_when_off(fakesys, mux, capsys):
    fakesys.add_device(config="4", blob=not_offered_blob())
    assert cli.main(["disable"]) == 0
    assert mux["set"] == []
    assert "already off" in capsys.readouterr().out


def test_run_root_permission_message(monkeypatch):
    class Proc:
        returncode = 1
        stderr = "Failed to start idam-release@1-1.service: Access denied"
    monkeypatch.setattr(cli.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: Proc())
    with pytest.raises(cli.CliError, match="`idam`"):
        cli.run_root("idam-select", "select-if-offered", "1-1")


def test_enable_waits_for_select_unit_and_detects_revert(fakesys, mux, monkeypatch, capsys):
    """The card can appear while idam-select is still running and later
    fails (e.g. usbmuxd restart moves the device back): don't report success."""
    fakesys.add_device(config="5")
    fakesys.add_card(4)
    calls = {"n": 0}

    def busy_then_reverted(unit):
        calls["n"] += 1
        if calls["n"] == 1:
            return True
        UsbDevice("1-1").set_configuration(4)    # service restarted usbmuxd
        return False
    monkeypatch.setattr(cli, "unit_busy", busy_then_reverted)
    # Start from "offered, not selected" so enable goes through idam-select.
    (fakesys.devices / "1-1/bConfigurationValue").write_text("4\n")

    def run_root(unit, command, port):
        UsbDevice(port).set_configuration(5)
    monkeypatch.setattr(cli, "run_root", run_root)
    assert cli.main(["enable", "--timeout", "1"]) == 1
    assert "did not stay active" in capsys.readouterr().err


def test_enable_refuses_while_mfi_fastcharge_bound(fakesys, mux, capsys):
    fakesys.add_device(config="4", blob=not_offered_blob(), driver="apple-mfi-fastcharge")
    assert cli.main(["enable"]) == 1
    assert mux["set"] == []                    # never asked the device
    assert "Blacklist it" in capsys.readouterr().err
