"""Client for the iOS ``com.apple.idamd`` service, reached through usbmuxd.

Protocol (each message is a 4-byte big-endian length followed by an XML plist):

    {"Configuration Inquiry": true}
        -> {"IDAM Configuration Active": bool, "Low End Hardware": bool}
    {"Set IDAM Configuration": bool}
        -> the device usually closes the connection and re-enumerates on USB

Needs no root: it only talks to usbmuxd with the existing pairing record.
"""

from __future__ import annotations

import asyncio

from pymobiledevice3 import exceptions as pmd3
from pymobiledevice3 import usbmux
from pymobiledevice3.lockdown import create_using_usbmux

SERVICE = "com.apple.idamd"
TIMEOUT = 10


class IdamError(Exception):
    """A failure with a message meant for the user."""


async def usb_udids() -> list[str]:
    """UDIDs of the devices usbmuxd currently serves over USB."""
    try:
        devices = await usbmux.list_devices()
    except pmd3.ConnectionFailedToUsbmuxdError as e:
        raise IdamError("cannot reach usbmuxd; is it installed and running?") from e
    return [d.serial for d in devices if d.is_usb]


async def _request(udid: str, request: dict, expect_reply: bool) -> dict:
    try:
        lockdown = await create_using_usbmux(serial=udid, autopair=False)
    except pmd3.ConnectionFailedToUsbmuxdError as e:
        raise IdamError("cannot reach usbmuxd; is it installed and running?") from e
    except pmd3.NoDeviceConnectedError as e:
        raise IdamError(f"usbmuxd does not see {udid}") from e
    except (pmd3.NotPairedError, pmd3.NotTrustedError, pmd3.InvalidHostIDError) as e:
        raise IdamError(
            "this computer is not trusted by the device: unlock it, then run "
            "`idevicepair pair` and tap Trust"
        ) from e
    except pmd3.PasswordRequiredError as e:
        raise IdamError("the device is locked: unlock it and try again") from e

    try:
        try:
            service = await lockdown.start_lockdown_service(SERVICE)
        except pmd3.PasswordRequiredError as e:
            raise IdamError("the device is locked: unlock it and try again") from e
        except (pmd3.InvalidServiceError, pmd3.LockdownError) as e:
            raise IdamError(f"the device does not offer {SERVICE} (IDAM unsupported?)") from e
        try:
            await service.send_plist(request)
            try:
                reply = await asyncio.wait_for(service.recv_plist(), TIMEOUT)
            except (pmd3.ConnectionTerminatedError, ConnectionError, asyncio.IncompleteReadError):
                # Expected for a set: the device drops off the bus to re-enumerate.
                if expect_reply:
                    raise IdamError(f"{SERVICE} closed the connection without replying")
                reply = {}
            except asyncio.TimeoutError as e:
                if expect_reply:
                    raise IdamError(f"no reply from {SERVICE}") from e
                reply = {}
        finally:
            try:
                await service.close()
            except Exception:
                pass
    finally:
        try:
            await lockdown.close()
        except Exception:
            pass
    return reply or {}


async def inquiry(udid: str) -> dict:
    return await _request(udid, {"Configuration Inquiry": True}, expect_reply=True)


async def set_idam(udid: str, enabled: bool) -> dict:
    return await _request(udid, {"Set IDAM Configuration": enabled}, expect_reply=False)
