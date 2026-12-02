#!/usr/bin/env bash
# Prepare, register and install the patched snd-usb-audio for one kernel.
#   sudo dkms/install.sh [KERNEL_RELEASE]     (default: running kernel)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
KREL="${1:-$(uname -r)}"

[ "$(id -u)" -eq 0 ] || { echo "dkms/install.sh: run as root" >&2; exit 1; }

TREE="$("$HERE/prepare-source.sh" "$KREL" | tail -n1)"
NAME="$(basename "$TREE")"                 # idamctl-snd-usb-audio-<version>
PACKAGE=idamctl-snd-usb-audio
VERSION="${NAME#"$PACKAGE"-}"

rm -rf "/usr/src/$NAME"
cp -r "$TREE" "/usr/src/$NAME"
dkms remove "$PACKAGE/$VERSION" --all >/dev/null 2>&1 || true
dkms install "$PACKAGE/$VERSION" -k "$KREL"
echo "installed $PACKAGE/$VERSION for $KREL"
