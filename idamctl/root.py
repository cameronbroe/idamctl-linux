"""Root-only half of idamctl, run by the idam-select@/idam-release@ units.

    python -m idamctl.root select-if-offered PORT
    python -m idamctl.root release PORT

select-if-offered never enables IDAM itself. The device only offers its IDAM
configuration after a user ran ``idamctl enable`` (and forgets it on unplug),
so selecting that configuration finishes the user's request. On a plain
plug-in it finds nothing offered and exits without touching the device.
"""

from __future__ import annotations

import subprocess
import sys
import time

from . import usbdesc, usbmuxd
from .sysfs import UsbDevice, is_valid_port, same_udid

# Driver whose disconnect path crashed after a configuration switch while it
# was bound (NULL dereference in power_supply_unregister); unbind it first.
MFI_FASTCHARGE = "apple-mfi-fastcharge"

SETTLE_SECONDS = 2.0     # configuration must be unchanged this long (usbmuxd done)
SETTLE_TIMEOUT = 15.0
POLL_SECONDS = 0.25
VERIFY_SECONDS = 2.0
ATTEMPTS = 3
# Unbinding apple-mfi-fastcharge (a generic-subclass device driver) makes the
# kernel unconfigure the device. Selecting a configuration while usbmuxd was
# still handling that removal deadlocked usbmuxd ("Cannot find device entry
# while removing USB device"), so each configuration change waits for usbmuxd
# to finish with the previous one.
USBMUX_ATTACH_TIMEOUT = 10.0
USBMUX_DROP_TIMEOUT = 10.0
USBMUX_GRACE_SECONDS = 1.0
USBMUX_RECOVER_TIMEOUT = 10.0


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def usbmuxd_active() -> bool:
    return subprocess.run(["systemctl", "is-active", "--quiet", "usbmuxd.service"]).returncode == 0


def restart_usbmuxd() -> None:
    subprocess.run(["systemctl", "restart", "usbmuxd.service"], check=False)


def usbmuxd_sees(udid: str) -> bool | None:
    """True/False whether usbmuxd lists the device; None if it is unresponsive."""
    try:
        return any(same_udid(u, udid) for u in usbmuxd.list_usb_udids())
    except usbmuxd.Unresponsive:
        return None


def wait_for_usbmuxd(udid: str, timeout: float) -> bool | None:
    """Poll until usbmuxd lists the device. Last answer on timeout."""
    deadline = time.monotonic() + timeout
    while True:
        seen = usbmuxd_sees(udid)
        if seen or time.monotonic() >= deadline:
            return seen
        time.sleep(POLL_SECONDS)


def wait_for_usbmuxd_drop(udid: str, timeout: float) -> bool:
    """Poll until usbmuxd answers without listing the device (or isn't running)."""
    deadline = time.monotonic() + timeout
    while True:
        seen = usbmuxd_sees(udid)
        if seen is False or (seen is None and not usbmuxd_active()):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)


def ensure_usbmuxd_alive(port: str) -> bool:
    """Restart usbmuxd if it is running but no longer answers.

    Returns False if a restart was needed. A fresh usbmuxd puts the device back
    on its own configuration, so that undoes whatever was just selected.
    """
    if usbmuxd.is_responsive() or not usbmuxd_active():
        return True
    log(f"{port}: usbmuxd stopped responding; restarting it")
    restart_usbmuxd()
    return False


def wait_until_settled(dev: UsbDevice) -> bool:
    """Wait for bConfigurationValue to stop changing. False if the device left."""
    deadline = time.monotonic() + SETTLE_TIMEOUT
    last, since = None, time.monotonic()
    while time.monotonic() < deadline:
        if not dev.exists():
            return False
        current = dev.active_configuration
        if current != last:
            last, since = current, time.monotonic()
        elif time.monotonic() - since >= SETTLE_SECONDS:
            return True
        time.sleep(POLL_SECONDS)
    return dev.exists()


def switch_to(dev: UsbDevice, value: int) -> bool:
    for attempt in range(1, ATTEMPTS + 1):
        if dev.unbind_driver(MFI_FASTCHARGE):
            log(f"{dev.port}: unbound {MFI_FASTCHARGE} (device unconfigured); "
                "waiting for usbmuxd to drop it")
            if not wait_for_usbmuxd_drop(dev.udid, USBMUX_DROP_TIMEOUT):
                log(f"{dev.port}: usbmuxd still lists the device; switching anyway")
            time.sleep(USBMUX_GRACE_SECONDS)
        dev.set_configuration(value)
        time.sleep(VERIFY_SECONDS)
        if not dev.exists():
            log(f"{dev.port}: device went away")
            return False
        if dev.active_configuration == value:
            return True
        log(f"{dev.port}: configuration reverted to {dev.active_configuration} "
            f"(attempt {attempt}/{ATTEMPTS})")
    return False


def _device(port: str) -> UsbDevice | None:
    dev = UsbDevice(port)
    if not dev.exists():
        log(f"{port}: no such device")
        return None
    if not dev.is_ios_device:
        log(f"{port}: not an iOS device; ignoring")
        return None
    return dev


def select_if_offered(port: str) -> int:
    dev = _device(port)
    if dev is None:
        return 0
    idam = dev.descriptors().idam_configuration
    if idam is None:
        log(f"{port}: IDAM not offered; nothing to do")
        return 0
    if dev.active_configuration == idam:
        log(f"{port}: IDAM configuration {idam} already active")
        return 0

    log(f"{port}: IDAM configuration {idam} offered; waiting for usbmuxd to settle")
    if not wait_until_settled(dev):
        log(f"{port}: device went away")
        return 0
    if dev.active_configuration == idam:
        return 0

    # Let usbmuxd finish attaching the re-enumerated device first, so the
    # changes below don't land in the middle of its set-up.
    seen = wait_for_usbmuxd(dev.udid, USBMUX_ATTACH_TIMEOUT)
    if seen is None:
        log(f"{port}: usbmuxd is not responding; switching anyway")
    elif not seen:
        log(f"{port}: usbmuxd has not attached the device; switching anyway")
    if not dev.exists():
        log(f"{port}: device went away")
        return 0

    ok = switch_to(dev, idam)
    if not ensure_usbmuxd_alive(port):
        log(f"{port}: usbmuxd hung during the switch and was restarted, which "
            "put the device back on its normal configuration")
        return 1
    if ok:
        log(f"{port}: selected IDAM configuration {idam}")
        return 0
    log(f"{port}: could not select IDAM configuration {idam}")
    return 1


def normal_configuration(desc: usbdesc.Device) -> int | None:
    """The configuration to go back to: the highest non-IDAM one with usbmux."""
    candidates = [
        c.value for c in desc.configurations
        if not c.is_idam and c.has(usbdesc.CLASS_VENDOR, usbdesc.SUBCLASS_APPLE_MUX)
    ]
    return max(candidates) if candidates else None


def release(port: str) -> int:
    dev = _device(port)
    if dev is None:
        return 0
    desc = dev.descriptors()
    if desc.idam_configuration is None or dev.active_configuration != desc.idam_configuration:
        log(f"{port}: IDAM configuration not active; nothing to do")
        return 0
    target = normal_configuration(desc)
    if target is None:
        log(f"{port}: no usbmux configuration to return to")
        return 1
    if not switch_to(dev, target):
        ensure_usbmuxd_alive(port)
        log(f"{port}: could not switch back to configuration {target}")
        return 1
    log(f"{port}: switched back to configuration {target}")

    # usbmuxd only picks devices up on arrival or at start-up; if it doesn't
    # see this one again (or has hung), a restart makes it rescan.
    if not wait_for_usbmuxd(dev.udid, USBMUX_RECOVER_TIMEOUT):
        log(f"{port}: usbmuxd has not picked the device up; restarting it")
        restart_usbmuxd()
        if not wait_for_usbmuxd(dev.udid, USBMUX_RECOVER_TIMEOUT):
            log(f"{port}: usbmuxd still does not see the device")
    return 0


COMMANDS = {"select-if-offered": select_if_offered, "release": release}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] not in COMMANDS:
        log(f"usage: python -m idamctl.root {{{'|'.join(COMMANDS)}}} PORT")
        return 2
    if not is_valid_port(argv[1]):
        log(f"not a USB device name: {argv[1]!r}")
        return 2
    try:
        return COMMANDS[argv[0]](argv[1])
    except usbdesc.DescriptorError as e:
        log(f"{argv[1]}: unreadable descriptors: {e}")
        return 1
    except PermissionError as e:
        log(f"{argv[1]}: permission denied ({e.filename}); this must run as root")
        return 1


if __name__ == "__main__":
    sys.exit(main())
