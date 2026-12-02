#!/bin/sh
# idamctl: build the patched snd-usb-audio for a newly installed kernel.
# Installed as /etc/kernel/postinst.d/zz-idamctl-dkms; $1 is the kernel version.
# Never fails the kernel installation: without the module, IDAM MIDI still
# works and only audio is missing.
KVER="$1"
[ -n "$KVER" ] || exit 0
if ! @PREFIX@/dkms/install.sh "$KVER" >/var/log/idamctl-dkms.log 2>&1; then
	echo "idamctl: could not build snd-usb-audio for $KVER (IDAM audio unavailable on it);" \
	     "see /var/log/idamctl-dkms.log" >&2
fi
exit 0
