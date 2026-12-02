#!/usr/bin/env bash
# Build a DKMS source tree for the patched snd-usb-audio module.
#
#   prepare-source.sh [KERNEL_RELEASE]          (default: running kernel)
#
# Source of sound/usb, in order of preference:
#   KERNEL_SRC=/path/to/linux        an existing kernel tree
#   Ubuntu kernels                   the matching tag in Ubuntu's kernel git
#   UPSTREAM_TAG=v6.14.11            a kernel.org stable tag
#
# Prints the path of the generated tree on its last line of output.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
KREL="${1:-$(uname -r)}"
PACKAGE=idamctl-snd-usb-audio
BASE_VERSION=1.0.0
WORK="${WORK:-$HERE/build}"

log() { echo "prepare-source: $*" >&2; }

ubuntu_version() {
	# e.g. 6.14.0-37.37~24.04.1 for 6.14.0-37-generic
	local pkg v
	for pkg in "linux-image-unsigned-$KREL" "linux-image-$KREL"; do
		v="$(dpkg-query -W -f='${Version}' "$pkg" 2>/dev/null || true)"
		[ -n "$v" ] && { echo "$v"; return; }
	done
	if [ "$KREL" = "$(uname -r)" ] && [ -r /proc/version_signature ]; then
		v="$(cut -d' ' -f2 /proc/version_signature)"
		echo "${v%-*}"
	fi
}

sparse_fetch() { # repo tag dest
	rm -rf "$3"
	git clone -q --depth 1 --sparse --no-checkout -b "$2" "$1" "$3"
	git -C "$3" sparse-checkout set --no-cone /sound/usb/
	git -C "$3" checkout -q
}

if [ -n "${KERNEL_SRC:-}" ]; then
	SRC="$KERNEL_SRC"
	SRC_ID="local"
elif UBV="$(ubuntu_version)" && [ -n "$UBV" ]; then
	SERIES="$(. /etc/os-release && echo "${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}")"
	if [[ "$UBV" == *"~"* ]]; then
		TAG="Ubuntu-hwe-$(echo "$UBV" | cut -d. -f1,2)-${UBV//\~/_}"
	else
		TAG="Ubuntu-$UBV"
	fi
	SRC="$WORK/src-$TAG"
	SRC_ID="${UBV//\~/.}"
	if [ ! -d "$SRC/sound/usb" ]; then
		log "fetching sound/usb from Ubuntu $SERIES tag $TAG"
		sparse_fetch "https://git.launchpad.net/~ubuntu-kernel/ubuntu/+source/linux/+git/$SERIES" "$TAG" "$SRC"
	fi
elif [ -n "${UPSTREAM_TAG:-}" ]; then
	SRC="$WORK/src-$UPSTREAM_TAG"
	SRC_ID="${UPSTREAM_TAG#v}"
	if [ ! -d "$SRC/sound/usb" ]; then
		log "fetching sound/usb from kernel.org stable tag $UPSTREAM_TAG"
		sparse_fetch "https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git" "$UPSTREAM_TAG" "$SRC"
	fi
else
	log "cannot find source for $KREL: set KERNEL_SRC or UPSTREAM_TAG"
	exit 1
fi

VERSION="$BASE_VERSION+$SRC_ID"
OUT="$WORK/$PACKAGE-$VERSION"
rm -rf "$OUT"
mkdir -p "$OUT"
# The top-level sound/usb sources make up snd-usb-audio (subdirectories are
# other drivers). midi.c is copied but not built: snd-usbmidi-lib stays stock.
cp "$SRC"/sound/usb/*.c "$SRC"/sound/usb/*.h "$OUT"/

for p in "$HERE"/patches/*.patch; do
	log "applying $(basename "$p")"
	patch -d "$OUT" -p3 --quiet --forward < "$p"
done

cp "$HERE/Makefile" "$OUT/Makefile"
KREL_RE="$(printf '%s' "$KREL" | sed 's/[.]/\\\\./g')"   # doubled for the sed below
sed -e "s/@PACKAGE@/$PACKAGE/" -e "s/@VERSION@/$VERSION/" -e "s/@KREL_RE@/$KREL_RE/" \
	"$HERE/dkms.conf.in" > "$OUT/dkms.conf"

log "kernel $KREL -> $PACKAGE/$VERSION"
echo "$OUT"
