"""Parse the raw descriptors sysfs exposes for a USB device.

``/sys/bus/usb/devices/<port>/descriptors`` holds the device descriptor followed
by every configuration's full descriptor set, as read at enumeration. That is
enough to tell whether an iOS device is offering its IDAM configuration,
without any control transfer.
"""

from __future__ import annotations

from dataclasses import dataclass, field

DT_DEVICE = 0x01
DT_CONFIG = 0x02
DT_INTERFACE = 0x04

CLASS_AUDIO = 0x01
SUBCLASS_AUDIOSTREAMING = 0x02
SUBCLASS_MIDISTREAMING = 0x03
CLASS_VENDOR = 0xFF
SUBCLASS_APPLE_MUX = 0xFE


class DescriptorError(ValueError):
    """The descriptor blob is truncated or malformed."""


@dataclass(frozen=True)
class Interface:
    number: int
    alt: int
    cls: int
    subclass: int
    protocol: int


@dataclass
class Configuration:
    value: int
    interfaces: list[Interface] = field(default_factory=list)

    def has(self, cls: int, subclass: int) -> bool:
        return any(i.cls == cls and i.subclass == subclass for i in self.interfaces)

    @property
    def is_idam(self) -> bool:
        """Audio streaming + MIDI streaming next to Apple's usbmux interface."""
        return (
            self.has(CLASS_AUDIO, SUBCLASS_AUDIOSTREAMING)
            and self.has(CLASS_AUDIO, SUBCLASS_MIDISTREAMING)
            and self.has(CLASS_VENDOR, SUBCLASS_APPLE_MUX)
        )


@dataclass
class Device:
    vendor: int
    product: int
    num_configurations: int
    configurations: list[Configuration]

    @property
    def idam_configuration(self) -> int | None:
        """bConfigurationValue of the IDAM configuration, if offered."""
        for c in self.configurations:
            if c.is_idam:
                return c.value
        return None


def parse(blob: bytes) -> Device:
    if len(blob) < 18 or blob[1] != DT_DEVICE:
        raise DescriptorError("missing device descriptor")
    vendor = int.from_bytes(blob[8:10], "little")
    product = int.from_bytes(blob[10:12], "little")
    num_configs = blob[17]

    configs: list[Configuration] = []
    pos = blob[0]
    while pos < len(blob):
        if pos + 9 > len(blob) or blob[pos + 1] != DT_CONFIG:
            raise DescriptorError(f"expected configuration descriptor at offset {pos}")
        total = int.from_bytes(blob[pos + 2 : pos + 4], "little")
        end = pos + total
        if total < 9 or end > len(blob):
            raise DescriptorError(f"configuration at offset {pos} overruns the blob")
        config = Configuration(value=blob[pos + 5])
        p = pos + blob[pos]
        while p < end:
            length, dtype = blob[p], blob[p + 1]
            if length < 2 or p + length > end:
                raise DescriptorError(f"bad descriptor length at offset {p}")
            if dtype == DT_INTERFACE and length >= 9:
                # bInterfaceNumber, bAlternateSetting, (bNumEndpoints),
                # bInterfaceClass, bInterfaceSubClass, bInterfaceProtocol
                config.interfaces.append(
                    Interface(blob[p + 2], blob[p + 3], blob[p + 5], blob[p + 6], blob[p + 7])
                )
            p += length
        configs.append(config)
        pos = end

    return Device(vendor, product, num_configs, configs)
