"""Root-only half of idamctl, run by the idam-select@/idam-release@ units.

    python -m idamctl.root select-if-offered PORT
    python -m idamctl.root release PORT

select-if-offered never enables IDAM itself. The device only offers its IDAM
configuration after a user ran ``idamctl enable`` (and forgets it on unplug),
so selecting that configuration finishes the user's request. On a plain
plug-in it finds nothing offered and exits without touching the device.
"""

from __future__ import annotations

import sys
import time

from . import usbdesc
from .sysfs import UsbDevice, is_valid_port

# Driver whose disconnect path crashed after a configuration switch while it
# was bound (NULL dereference in power_supply_unregister); unbind it first.
MFI_FASTCHARGE = "apple-mfi-fastcharge"

SETTLE_SECONDS = 2.0     # configuration must be unchanged this long (usbmuxd done)
SETTLE_TIMEOUT = 15.0
POLL_SECONDS = 0.25
VERIFY_SECONDS = 2.0
ATTEMPTS = 3


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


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
            log(f"{dev.port}: unbound {MFI_FASTCHARGE}")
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
    if switch_to(dev, idam):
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
    if switch_to(dev, target):
        log(f"{port}: switched back to configuration {target}")
        return 0
    log(f"{port}: could not switch back to configuration {target}")
    return 1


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
