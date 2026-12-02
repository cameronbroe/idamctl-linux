"""idamctl: turn an iPad's Inter-Device Audio and MIDI on or off.

IDAM is only ever turned on by ``idamctl enable``. The command needs no root:
it asks the device over usbmuxd, the device re-enumerates offering its IDAM
configuration, and the idam-select@ service (root) selects it.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import time
from dataclasses import dataclass

from . import __version__, lockdown, root, sysfs, usbdesc
from .lockdown import IdamError
from .sysfs import UsbDevice

POLL = 0.25


class CliError(Exception):
    pass


@dataclass
class State:
    port: str
    udid: str
    name: str
    active: int | None
    idam: int | None          # IDAM configuration number, if offered
    card: sysfs.AlsaCard | None

    @property
    def idam_active(self) -> bool:
        return self.idam is not None and self.active == self.idam

    @property
    def summary(self) -> str:
        if self.idam_active:
            if self.card:
                return f"IDAM active ({self.card.pcm})"
            return "IDAM active, no ALSA card (is the patched snd-usb-audio loaded?)"
        if self.idam is not None:
            return f"IDAM offered, not selected (config {self.active})"
        return "IDAM off"


def read_state(dev: UsbDevice) -> State | None:
    """Snapshot of a device, or None if it is mid re-enumeration / gone."""
    try:
        return State(
            port=dev.port,
            udid=dev.udid,
            name=dev.product_name,
            active=dev.active_configuration,
            idam=dev.descriptors().idam_configuration,
            card=dev.alsa_card(),
        )
    except (OSError, ValueError, usbdesc.DescriptorError):
        return None


def resolve(udid: str | None) -> UsbDevice:
    if udid:
        dev = sysfs.find_by_udid(udid)
        if dev is None:
            raise CliError(f"no connected iOS device with UDID {udid}")
        return dev
    devices = sysfs.ios_devices()
    if not devices:
        raise CliError("no iOS device connected over USB")
    if len(devices) > 1:
        listing = "\n".join(f"  {d.udid}  ({d.product_name}, port {d.port})" for d in devices)
        raise CliError(f"several iOS devices connected; pass a UDID:\n{listing}")
    return devices[0]


def wait_for(predicate, timeout: float):
    """Poll predicate() until it returns something truthy, or None on timeout."""
    deadline = time.monotonic() + timeout
    while True:
        result = predicate()
        if result:
            return result
        if time.monotonic() >= deadline:
            return None
        time.sleep(POLL)


def state_of(udid: str) -> State | None:
    dev = sysfs.find_by_udid(udid)
    return read_state(dev) if dev else None


async def wait_for_usbmuxd(udid: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if any(sysfs.same_udid(u, udid) for u in await lockdown.usb_udids()):
            return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(POLL)


def print_active(state: State) -> None:
    print(f"IDAM active on {state.name} ({state.udid})")
    if state.card:
        print(f"  audio capture: {state.card.pcm}  (ALSA card {state.card.number} '{state.card.id}')")
        print(f"  MIDI:          {state.card.rawmidi}")


# --- commands -------------------------------------------------------------

def cmd_list(args) -> int:
    devices = sysfs.ios_devices()
    if not devices:
        print("no iOS devices connected over USB")
        return 0
    for dev in devices:
        st = read_state(dev)
        if st is None:
            print(f"{dev.port:8} (re-enumerating)")
        else:
            print(f"{st.port:8} {st.udid:42} {st.name:10} {st.summary}")
    return 0


def cmd_status(args) -> int:
    dev = resolve(args.udid)
    st = read_state(dev)
    if st is None:
        raise CliError(f"{dev.port}: device is re-enumerating; try again")
    print(f"device:        {st.name} ({st.udid})")
    print(f"USB port:      {st.port}")
    print(f"configuration: {st.active}")
    print(f"IDAM config:   {st.idam if st.idam is not None else 'not offered'}")
    print(f"state:         {st.summary}")
    if st.card:
        print(f"audio capture: {st.card.pcm}")
        print(f"MIDI:          {st.card.rawmidi}")
    if not st.idam_active:
        try:
            reply = asyncio.run(lockdown.inquiry(st.udid))
            print(f"idamd:         {reply}")
        except IdamError as e:
            print(f"idamd:         unavailable ({e})")
    return 0


def cmd_enable(args) -> int:
    dev = resolve(args.udid)
    st = read_state(dev)
    if st is None:
        raise CliError(f"{dev.port}: device is re-enumerating; try again")
    udid = st.udid

    if st.idam_active and st.card:
        print_active(st)
        return 0

    if dev.driver() == root.MFI_FASTCHARGE:
        raise CliError(
            "apple_mfi_fastcharge is bound to this device, and it crashes the kernel "
            "if the USB configuration changes under it. Blacklist it (`sudo make "
            "install` does) and reboot, or unplug the device, run `sudo modprobe -r "
            "apple_mfi_fastcharge` and plug it back in.")

    if st.idam is None:
        async def send() -> None:
            if not await wait_for_usbmuxd(udid, args.timeout):
                raise CliError("usbmuxd does not see the device; unlock it and check the cable")
            await lockdown.set_idam(udid, True)
        print(f"asking {st.name} ({udid}) to turn on IDAM...")
        asyncio.run(send())

        offered = wait_for(lambda: (s := state_of(udid)) and s.idam is not None and s, args.timeout)
        if offered is None:
            raise CliError(
                "the device did not come back offering IDAM; this iOS version or "
                "model may not support it")
    elif not st.idam_active:
        # IDAM was already requested but nothing selected it (no re-enumeration
        # to trigger udev, e.g. after usbmuxd restarted): finish it now.
        print(f"IDAM is already on for {st.name}; selecting its USB configuration...")
        run_root("idam-select", "select-if-offered", st.port)

    selected = wait_for(lambda: (s := state_of(udid)) and s.idam_active and s, args.timeout)
    if selected is None:
        st = state_of(udid)
        port = st.port if st else dev.port
        raise CliError(
            "IDAM is offered but the configuration was not selected. Is idamctl "
            f"installed (`make install`)? See: journalctl -u idam-select@{port}.service")

    final = wait_for(lambda: (s := state_of(udid)) and s.card and s, args.timeout)
    if final is None:
        raise CliError(
            "IDAM is active but no ALSA card appeared: is the patched snd-usb-audio "
            "loaded? Check `modinfo -n snd-usb-audio` and `journalctl -k`.")

    # idam-select may still be working (unbinding apple-mfi-fastcharge and
    # re-selecting, or recovering usbmuxd); only report once it has finished.
    unit = f"idam-select@{final.port}.service"
    wait_for(lambda: not unit_busy(unit), 3 * args.timeout)
    final = state_of(udid)
    if not (final and final.idam_active and final.card):
        raise CliError(f"IDAM was selected but did not stay active; see: journalctl -u {unit}")
    print_active(final)
    return 0


def unit_busy(unit: str) -> bool:
    """True while a systemd unit is starting or stopping."""
    proc = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True)
    return proc.stdout.strip() in ("activating", "deactivating", "reloading")


def run_root(unit_prefix: str, command: str, port: str) -> None:
    """Run a root-side command: directly as root, else via its systemd unit (polkit)."""
    if os.geteuid() == 0:
        if root.COMMANDS[command](port) != 0:
            raise CliError(f"{command} failed; see the messages above")
        return
    unit = f"{unit_prefix}@{port}.service"
    proc = subprocess.run(["systemctl", "start", "--no-ask-password", unit],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        err = proc.stderr.strip()
        if "access denied" in err.lower() or "interactive authentication" in err.lower():
            raise CliError(
                f"not allowed to start {unit}: add yourself to the `idam` group "
                "(and log in again), run with sudo, or unplug the device")
        raise CliError(f"systemctl start {unit} failed: {err}\n"
                       f"see: journalctl -u {unit}")


def run_release(port: str) -> None:
    run_root("idam-release", "release", port)


def cmd_disable(args) -> int:
    dev = resolve(args.udid)
    st = read_state(dev)
    if st is None:
        raise CliError(f"{dev.port}: device is re-enumerating; try again")
    if not st.idam_active and st.idam is None:
        print(f"IDAM is already off on {st.name} ({st.udid})")
        return 0

    if st.idam_active:
        print(f"switching {st.name} back to its normal USB configuration...")
        run_release(st.port)

    async def send() -> None:
        if not await wait_for_usbmuxd(st.udid, args.timeout):
            raise CliError(
                "usbmuxd did not pick the device up again; unplug it to finish turning IDAM off")
        await lockdown.set_idam(st.udid, False)
    asyncio.run(send())
    print(f"IDAM off on {st.name} ({st.udid})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="idamctl", description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=f"idamctl {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="list connected iOS devices and their IDAM state")
    for name, helptext in [("status", "show IDAM state of a device"),
                           ("enable", "turn IDAM on and wait for the ALSA devices"),
                           ("disable", "turn IDAM off without unplugging")]:
        p = sub.add_parser(name, help=helptext)
        p.add_argument("udid", nargs="?", help="device UDID (needed with several devices)")
        if name in ("enable", "disable"):
            p.add_argument("--timeout", type=float, default=20.0,
                           help="seconds to wait for each step (default: 20)")

    args = parser.parse_args(argv)
    handler = {"list": cmd_list, "status": cmd_status,
               "enable": cmd_enable, "disable": cmd_disable}[args.command]
    try:
        return handler(args)
    except (CliError, IdamError) as e:
        print(f"idamctl: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
