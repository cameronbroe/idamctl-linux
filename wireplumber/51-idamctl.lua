-- idamctl (WirePlumber 0.4): name the IDAM capture node and keep it from
-- suspending, so recordings don't start with ~0.4 s of silence each time.
-- Only IDAM exposes an ALSA capture device from an Apple USB device.
table.insert(alsa_monitor.rules, {
  matches = {
    { { "node.name", "matches", "alsa_input.usb-Apple_Inc.*" } },
  },
  apply_properties = {
    ["node.description"] = "iOS IDAM audio",
    ["session.suspend-timeout-seconds"] = 0,
  },
})
