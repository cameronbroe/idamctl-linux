# idamctl-linux

Use an iPad's **Inter-Device Audio and MIDI (IDAM)** on Linux, over the normal
USB cable: the iPad's audio output appears as an ALSA/PipeWire capture device
and its MIDI port as an ALSA MIDI port, the same way IDAM works on a Mac.

IDAM is **only ever turned on on request**. Plugging an iPad in leaves it
exactly as usbmuxd sets it up, so syncing, backups and `idevice*` tools work
as usual until you run `idamctl enable`.

```
$ idamctl enable
asking iPad (00008103-001E744E14D3001E) to turn on IDAM...
IDAM active on iPad (00008103-001E744E14D3001E)
  audio capture: hw:4,0  (ALSA card 4 'iPad')
  MIDI:          hw:4,0,0
```

## What you get

| | |
|---|---|
| Audio | iPad → computer only, stereo, 24-bit, fixed 44.1 kHz |
| MIDI | USB-MIDI 1.0, one port each way |
| Tested | iPad13,7 on iOS 27.2.1; Linux Mint 22 / Ubuntu 24.04 HWE kernel 6.14 |

## Requirements

- An Ubuntu-family kernel (the module source is fetched from Ubuntu's kernel
  git), **or** any kernel with `KERNEL_SRC=/path/to/linux` or
  `UPSTREAM_TAG=v6.x.y` set for the module build.
- `dkms`, kernel headers, `git`, `python3-venv`.
- `usbmuxd` (stock; it is not modified), and the iPad paired with this
  computer (`idevicepair pair`, then tap Trust).

## Install

```sh
sudo make install
sudo usermod -aG idam "$USER"       # for use over SSH; desktop sessions don't need it
sudo reboot                         # loads the patched module and applies the blacklist
```

Optional:

```sh
sudo make install-wireplumber       # clearer node name, no start-up silence
```

## Use

```sh
idamctl list                 # connected iOS devices and their IDAM state
idamctl enable [UDID]        # turn IDAM on; prints the ALSA devices
idamctl status [UDID]
idamctl disable [UDID]       # turn IDAM off without unplugging
```

Unplugging also turns IDAM off: the iPad forgets the setting, so the next
plug-in is a normal one. The UDID is only needed when several devices are
connected.

## How it works

1. `idamctl enable` (no root) sends `{"Set IDAM Configuration": true}` to the
   iPad's `com.apple.idamd` service through usbmuxd.
2. The iPad drops off the bus and re-enumerates, now offering an extra USB
   configuration, "Apple Mobile Device + Interdevice Audio": standard USB
   Audio Class 2.0, USB-MIDI 1.0, usbmux and CDC-NCM.
3. usbmuxd selects its usual configuration. The udev rule starts
   `idam-select@<port>.service` (root), which sees the IDAM configuration on
   offer, waits for usbmuxd to settle, and selects it. On a plain plug-in
   nothing is on offer and the service exits without touching the device.
4. `snd-usb-audio` binds. The stock driver can't read the sample rate: the
   iPad stalls the UAC2 `GET RANGE` request unless its length is exactly
   right, so without the patch you would only get MIDI. The DKMS module in
   `dkms/` is the distro's own `snd-usb-audio` with two patches: that fix,
   and one that stops it overwriting `apple_mfi_fastcharge`'s data (see
   Limitations).
5. `idamctl enable` waits for the ALSA card and prints it.

## Limitations

- **No usbmux while IDAM is active**: syncing and `idevice*` tools don't see
  the iPad until `idamctl disable` or an unplug.
- **One kernel at a time**: the module is built per kernel version. A kernel
  hook rebuilds it on kernel upgrades (needs network). If that fails, IDAM
  MIDI still works and audio doesn't (`/var/log/idamctl-dkms.log`).
- **`apple_mfi_fastcharge` is blacklisted**, so Apple devices charge at the
  default USB current on this computer. When the stock `snd-usb-audio` binds
  to the iPad's audio interfaces, it stores its own data in the USB device's
  driver data, which belongs to `apple_mfi_fastcharge`. Unplugging the iPad
  then crashes the kernel in that driver's disconnect, and the USB port stays
  wedged until a reboot. The patched module fixes this, but the stock one is
  what loads if the DKMS build fails, so idamctl keeps the blacklist and
  refuses to switch while the driver is bound.
- Any local user who can reach usbmuxd can send the enable request, and the
  root service then completes it. Starting `idam-select@`/`idam-release@`
  without a password (which `enable` and `disable` do when needed) is allowed
  for active local sessions and the `idam` group.
- **usbmuxd can hang** if the device is unconfigured underneath it. If it
  happens, `sudo systemctl restart usbmuxd` (idamctl does this itself when it
  notices).

## Uninstall

```sh
sudo make uninstall
```

## Development

```sh
make test        # unit tests against a fake sysfs and captured descriptors
```

`IDAMCTL_SYSFS_ROOT` points every sysfs access at another directory, which the
tests use. `python -m idamctl.root select-if-offered|release PORT` is the root
side; run it with `sudo` to test it by hand.

## License

GPL-3.0-or-later; see [LICENSE](LICENSE). The exceptions are the kernel patches
in `dkms/patches/`, and the module built from them: they are derived from the
Linux kernel and stay under the kernel's GPL-2.0-only license.
