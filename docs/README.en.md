# Furdear Europa Pro for Home Assistant

[中文](../README.md) · [Entity IDs and data points](entities.md) · [Tests](testing.md)

A community integration for the **Furdear Europa Pro wet food feeder**. Useful when the official Tuya integration lists the device but exposes no feeding controls. This review build registers 22 entities under a single device. Tested in an isolated HA Core 2026.10.4 instance with a simulated feeder and TinyTuya 1.21.1.

## What runs locally?

- **LAN control** uses Tuya protocol 3.5 for mode, cooling, tray selection, the electronic lid, manual heating and camera settings. The coordinator serializes writes and polls every two seconds. After a failed query it can learn a new IP from LAN broadcasts and validate the device before saving that address.
- **Startup** requires the loaded [official Tuya integration](https://www.home-assistant.io/integrations/tuya/). The integration obtains the device ID and local key from the Tuya runtime. It does not ask you to paste the key into YAML. A cold start without cloud access is not guaranteed.
- **Live video and snapshots** require Tuya cloud access and temporary stream URLs. HA uses Stream and FFmpeg. The camera supports pan steps, volume, night vision, privacy, flip, watermark, motion detection and SD recording settings. No SD playback or archive downloads are included.

## Installation

1. Pair the feeder in the Tuya app. Confirm the official HA Tuya integration sees exactly one matching feeder.
2. Copy [`custom_components/furdear_europa`](../custom_components/furdear_europa) into your HA configuration directory under `custom_components/`. Check that `custom_components/furdear_europa/manifest.json` exists. Restart HA.
3. Go to **Settings → Devices & services → Add integration → Furdear Europa Pro**. Enter the feeder's LAN IPv4 address. A DHCP reservation is recommended.
4. Compare the reported tray, lid and mode with the app before using any control. The setup form supports English and Simplified Chinese. Most entity names, options and device errors are currently in Chinese.

Keep a single LAN controller connected to a feeder. The old test domain and the new integration have different identifiers. Back up HA and check automation references before migrating. The official Tuya integration should remain enabled.

## Operating the feeder

Cooling can be toggled in both modes. Select manual mode before operating the tray, lid or manual heater. Close the lid and wait for the current tray to match the requested tray before selecting a tray, opening the lid or starting manual heat. Close the lid before switching back to smart mode. The electronic rotating lid is separate from the mechanical outer cover.

Test movement with an empty tray and keep pets away from the mechanism. This integration does not enforce a heating timeout or monitor food temperature. A switch reports a device setting, not measured cooling or heating performance.

## Reading schedules

The `sensor.furdear_europa_pro_meal_plan` entity retains the last recognized report. If no schedule is shown, open an existing plan in the app, verify it and save it unchanged while the integration is connected. Check `last_synced` and `plans`. Normal polling may never return a schedule.

Records include local start time, tray, feeding window, repeat mask, enable flag and preheat settings. Only the daily mask has been verified. Disabled records are included. Unknown reports and outages can leave an older cached plan in place. A scheduled meal does not confirm that the feeding occurred. Schedule editing stays in the app.

For troubleshooting, include HA, firmware and integration versions and a minimal reproduction. Remove device IDs, LAN addresses, local keys, photos and stream URLs. Never post raw diagnostics or HA storage files.
