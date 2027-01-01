# Furdear Europa Pro for Home Assistant

[![Open Furdear Europa Pro in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=bigheadsnake&repository=ha-furdear-europa-pro&category=integration)

[中文](../README.md) · [Entity IDs and data points](entities.md) · [Tests](testing.md)

A community integration for the **Furdear Europa Pro wet food feeder**. Useful when the official Tuya integration lists the device but exposes no feeding controls. The integration registers 25 entities per feeder and supports multiple feeders. Tested in an isolated HA Core 2026.10.4 instance with simulated feeders and TinyTuya 1.21.1.

## What runs locally?

- **LAN control** uses Tuya protocol 3.5 for mode, cooling, tray selection, the electronic lid, manual heating and camera settings. The coordinator serializes writes and polls every two seconds. After a failed query it can learn a new IP from LAN broadcasts and validate the device before saving that address.
- **Startup** uses the local key stored with each verified feeder. Official HA Tuya is optional. Version 0.3.0 does not access its sessions, settings or device cache.
- **Live video and snapshots** require Tuya cloud access and temporary stream URLs. HA uses Stream and FFmpeg. The camera supports pan steps, volume, night vision, privacy, flip, watermark, motion detection and SD recording settings. No SD playback or archive downloads are included.

## Installation

Search for **Furdear Europa Pro** in the **Marketplace** or **HACS**. The integration is in the default catalog, so you can skip adding a custom repository.

| Home Assistant version | Installation steps |
| --- | --- |
| 2026.11 or later | As an administrator, open **Settings → [Marketplace](https://www.home-assistant.io/integrations/marketplace/)**. Search for **Furdear Europa Pro**, open the result, select **Install** and confirm the version. Restart Home Assistant if prompted. |
| 2026.10.x starting with 2026.10.4 | Open **HACS** and search for **Furdear Europa Pro**, or use the HACS button above. Download the integration and restart Home Assistant. |

**Manual installation (optional)** — Copy [`custom_components/furdear_europa`](../custom_components/furdear_europa) into the `custom_components/` folder in your Home Assistant configuration directory. Check that `<config>/custom_components/furdear_europa/manifest.json` exists, then restart Home Assistant.

### First-time setup

1. Pair the feeder in Tuya Smart or Smart Life. Make sure Home Assistant can reach it over the LAN. The integration can usually find the IP address automatically.
2. If setup opens after installation, continue there. Otherwise, [add Furdear Europa Pro](https://my.home-assistant.io/redirect/config_flow_start/?domain=furdear_europa) or search for **Furdear Europa Pro** under **Settings → Devices & services → Add integration**.
3. For live video and snapshots, sign in by QR code with the account that owns the feeders, then confirm each discovered feeder. For local control only, you can enter the device ID and local key manually. See [Discovery and multiple feeders](#discovery-and-multiple-feeders).
4. Compare the mode, current tray and electronic lid state with the app before using any controls. The interface supports English and Simplified Chinese. Use the raw values of select entities in automations.

Keep a single LAN controller connected to a feeder. The old test domain and the new integration have different identifiers. Back up HA and check automation references before migrating.

## Discovery and multiple feeders

- For a single available feeder, confirm the suggested address. For multiple feeders, confirm each discovery card or select one from the list. The last six characters of the device ID and an extra number when needed help distinguish duplicate names.
- **QR sign-in (video and local control)**. Open the [setup flow](https://my.home-assistant.io/redirect/config_flow_start/?domain=furdear_europa) and choose Sign in with Tuya. Enter the User Code from Me → Settings → Account and Security in Tuya Smart or Smart Life. Scan the QR code in that app, approve the login, then submit in HA. Renew an expired QR code using the checkbox. The independent account entry lists devices and filters by model. Confirm each discovered feeder separately. Reload this account after adding new devices.
- **Manual pairing**. Supply your device ID and 16-byte local key. A LAN address is optional. Video requires QR authorization. Local camera settings remain available.
- **Upgrading from 0.1 or 0.2**. Back up HA and keep existing feeder entries. For video, first link an account here, then reauthenticate each original entry using that account. Alternatively enter your local key. Reopen the prompt if it predates sign-in. The old Auto Discovery listener is optional. Identifiers and cached schedules survive reauthentication.
- **Credentials**. Reauthenticate an expired account by scanning with the same account. After a device reset, reload the account and reconfigure the feeder key. HA stores local keys per feeder and login tokens per account. Protect configuration and backups. Removing an account attempts to revoke its session and leaves paired LAN keys in place. Remove the feeder entry to delete its key.
- A matching account device with a local key can be shown even if UDP is blocked. Allow about eight seconds for lookup. On the address form, submit a blank field to retry or enter a private IPv4 address. Check VLAN and Docker network isolation if needed.

- A read-only local status check verifies the address after confirmation. Shared devices are deduplicated by Tuya device ID. Each feeder has its own connection, cache, options and entity IDs. Check the actual IDs in HA before copying automation examples.

## Operating the feeder

Cooling can be toggled in both modes. Select manual mode before operating the tray, lid or manual heater. Close the lid and wait for the current tray to match the requested tray before selecting a tray, opening the lid or starting manual heat. Close the lid before switching back to smart mode. The electronic rotating lid is separate from the mechanical outer cover.

Test movement with an empty tray and keep pets away from the mechanism. This integration does not enforce a heating timeout or monitor food temperature. A switch reports a device setting, not measured cooling or heating performance.

## Optional cloud schedule access

Off by default. Only the Tuya China data center is supported. This option uses a separate developer project. QR sign-in and developer access are independent.

1. Create a Smart Home project in the [Tuya developer portal](https://platform.tuya.com/cloud/). Check the availability, terms, expiry and quota of IoT Core, Authorization Token Management and Smart Home Basic Service.
2. Link your app account by scanning the QR code. Choose custom linking, select only the feeders that need schedule queries and grant read access.
3. In HA, open **Settings → Devices & services → Furdear Europa Pro → target feeder → Configure**. Enable schedule queries and enter the project Access ID and Access Secret. Saving validates access and reloads the integration. To rotate credentials, enter both values again.
4. Check the plan count, source and report time. After editing a plan in the app, press **Refresh meal plan**. Cloud refresh is unavailable when disabled.

After setup the integration checks once on load and on each manual request. It queries the latest `meal_plan` shadow. A missing property triggers a lookup of up to 20 reports from the last 24 hours via v2.1. A request cannot force a device report. Older cloud data, empty packets and errors leave the last valid plan in place. Verify deletions in the app.

Turning the option off removes the credentials from current entry options. HA configuration and backups may contain the secret in plain text. Keep both private. Revoke project access in Tuya if needed. The schedule cache survives disabling cloud access and is removed when you remove the integration.

## Reading schedules

The `sensor.furdear_europa_pro_meal_plan` entity retains the last recognized report. Its state is the record count or unknown. For LAN-only setups without a report, open an existing plan in the app, verify it and save it unchanged while the integration is connected. Check `last_synced` and `plans`. Normal polling may never return a schedule.

Records include local start time, tray, feeding window, repeat mask, enable flag and preheat settings. Only the daily mask has been verified. Disabled records are included. Unknown reports and outages can leave an older cached plan in place. A scheduled meal does not confirm that the feeding occurred. Schedule editing stays in the app.

For troubleshooting, include HA, firmware and integration versions and a minimal reproduction. Remove device IDs, LAN addresses, local keys, photos and stream URLs. Never post raw diagnostics or HA storage files.

### Automation reference

| Entity suffix | Meaning |
| --- | --- |
| `refresh_plan` | Read-only cloud refresh button |
| `plan_source` | `none`, `lan`, `shadow`, `history` or `cached` |
| `plan_time` | Cloud report timestamp or local reception time |
| `meal_plan` | Count with `plans`, `last_synced`, `source`, `sync_status`, `last_cloud_check` and `cloud_enabled` attributes |

The last cloud check updates on failed attempts too. Use the report time to judge freshness. For `older_report` the existing schedule was newer. For `cloud_auth` or `cloud_query` check project access and device association.

The select values for mode are `manual` and `smart`. Tray values run from `tray_1` to `tray_5`. Use the stable entity IDs from the [entity table](entities.md).

[MIT license](../LICENSE) · Independent community project.
