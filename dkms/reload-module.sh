#!/usr/bin/env bash
# Load the snd-usb-audio that is installed on disk (the patched DKMS build)
# in place of the one running, if nothing holds the running one open.
# Otherwise say what holds it and how to load the new one.
#   sudo dkms/reload-module.sh
set -uo pipefail

MOD=snd-usb-audio
SYS=/sys/module/snd_usb_audio

[ "$(id -u)" -eq 0 ] || { echo "reload-module.sh: run as root" >&2; exit 1; }

file="$(modinfo -n "$MOD" 2>/dev/null)" || { echo "$MOD: no module installed" >&2; exit 1; }
want="$(modinfo -F srcversion "$MOD")"
loaded() { cat "$SYS/srcversion" 2>/dev/null; }

if [ ! -d "$SYS" ]; then
	modprobe "$MOD" && echo "$MOD: loaded $file"
	exit
fi
if [ "$(loaded)" = "$want" ]; then
	echo "$MOD: the installed module is already loaded ($file)"
	exit 0
fi
if modprobe -r "$MOD" 2>/dev/null; then
	modprobe "$MOD"
	if [ "$(loaded)" = "$want" ]; then
		echo "$MOD: reloaded; now running $file"
		exit 0
	fi
	echo "$MOD: reloaded, but the running module still isn't $file" >&2
	exit 1
fi

# In use: name the USB sound cards and the processes holding them.
cards=()
for c in /proc/asound/card[0-9]*; do
	[ -r "$c/usbid" ] || continue
	cards+=("${c##*card}")
done

user="${SUDO_USER:-$USER}"
{
	echo
	echo "*** $MOD is in use, so the newly installed module is NOT loaded yet. ***"
	echo "    running: srcversion $(loaded)"
	echo "    installed: srcversion $want ($file)"
	if [ "${#cards[@]}" -gt 0 ]; then
		echo "  USB sound cards using it:"
		for n in "${cards[@]}"; do
			printf '    card %s: %s (%s)\n' "$n" \
				"$(cat "/proc/asound/card$n/id")" "$(cat "/proc/asound/card$n/usbid")"
		done
		echo "  held open by:"
		pattern="/dev/snd/(controlC|pcmC|midiC|hwC)($(IFS='|'; echo "${cards[*]}"))(D|$)"
		held=""
		for fd in /proc/[0-9]*/fd/*; do
			target="$(readlink "$fd" 2>/dev/null)" || continue
			[[ "$target" =~ $pattern ]] || continue
			pid="${fd#/proc/}"; pid="${pid%%/*}"
			case " $held " in *" $pid "*) continue ;; esac
			held="$held $pid"
			printf '    %s (pid %s, user %s)\n' "$(cat "/proc/$pid/comm" 2>/dev/null)" \
				"$pid" "$(stat -c %U "/proc/$pid" 2>/dev/null)"
		done
		[ -n "$held" ] || echo "    (no process: a kernel user, or one that just closed it)"
	fi
	echo "  To load it, reboot, or stop the audio session, reload and restart it:"
	echo "    systemctl --user stop wireplumber pipewire pipewire-pulse pipewire.socket pipewire-pulse.socket   # as $user"
	echo "    sudo modprobe -r $MOD && sudo modprobe $MOD"
	echo "    systemctl --user start pipewire.socket pipewire-pulse.socket wireplumber                          # as $user"
	echo "  Check: cat $SYS/srcversion should print $want"
	echo
} >&2
exit 0   # not a failed install: the module is in place for the next boot
