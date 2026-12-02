# idamctl-linux

Use an iPad's Inter-Device Audio and MIDI (IDAM) on Linux: its audio output
appears as an ALSA capture device and its MIDI port as an ALSA MIDI port, over
the normal USB cable.

IDAM is only ever turned on on request (`idamctl enable`); plugging an iPad in
leaves it exactly as usbmuxd sets it up.

Work in progress.
