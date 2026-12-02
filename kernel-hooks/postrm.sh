#!/bin/sh
# idamctl: drop the patched snd-usb-audio built for a removed kernel.
# Installed as /etc/kernel/postrm.d/zz-idamctl-dkms; $1 is the kernel version.
KVER="$1"
[ -n "$KVER" ] || exit 0
dkms status idamctl-snd-usb-audio -k "$KVER" 2>/dev/null |
	sed -n 's#^idamctl-snd-usb-audio/\([^,]*\),.*#\1#p' | sort -u |
	while read -r version; do
		dkms remove "idamctl-snd-usb-audio/$version" --all >/dev/null 2>&1 &&
			rm -rf "/usr/src/idamctl-snd-usb-audio-$version"
	done
exit 0
