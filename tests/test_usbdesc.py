from pathlib import Path

import pytest

from idamctl import usbdesc

FIXTURES = Path(__file__).parent / "fixtures"
OFFERED = (FIXTURES / "ipad13_7-ios27-idam-offered.bin").read_bytes()


def not_offered_blob() -> bytes:
    """The same iPad before IDAM is enabled: its first four configurations.

    Derived from the captured blob (configurations 1-4 are byte-identical
    before and after enabling, per the lsusb dumps in the research notes).
    """
    dev = bytearray(OFFERED[:18])
    dev[17] = 4
    pos, out = 18, bytes(dev)
    for _ in range(4):
        total = int.from_bytes(OFFERED[pos + 2 : pos + 4], "little")
        out += OFFERED[pos : pos + total]
        pos += total
    return out


def test_offered_ipad():
    dev = usbdesc.parse(OFFERED)
    assert (dev.vendor, dev.product) == (0x05AC, 0x12AB)
    assert dev.num_configurations == 5
    assert [c.value for c in dev.configurations] == [1, 2, 3, 4, 5]
    assert dev.idam_configuration == 5


def test_not_offered_ipad():
    dev = usbdesc.parse(not_offered_blob())
    assert dev.num_configurations == 4
    assert dev.idam_configuration is None


def test_ipod_accessory_config_is_not_idam():
    # Configuration 2 ("iPod USB Interface") has audio streaming but no MIDI
    # and no usbmux, so it must not be mistaken for IDAM.
    dev = usbdesc.parse(OFFERED)
    assert dev.configurations[1].has(usbdesc.CLASS_AUDIO, usbdesc.SUBCLASS_AUDIOSTREAMING)
    assert not dev.configurations[1].is_idam


@pytest.mark.parametrize("blob", [b"", OFFERED[:10], OFFERED[:-5]])
def test_truncated(blob):
    with pytest.raises(usbdesc.DescriptorError):
        usbdesc.parse(blob)
