# Verizon FiOS Router Integration for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/skircr115/ha-verizonFiOS?include_prereleases)](https://github.com/skircr115/ha-verizonFiOS/releases)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/skircr115/ha-verizonFiOS/blob/main/LICENSE)
[![Maintenance](https://img.shields.io/badge/Maintained-Yes-green.svg)](https://github.com/skircr115/ha-verizonFiOS/graphs/commit-activity)

A comprehensive Home Assistant integration for Verizon FiOS CR1000A and CE1000A routers.

## Installation

### HACS (Recommended)
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=skircr115&repository=ha-verizonFiOS)

1. Open HACS in Home Assistant
2. Search for "Verizon FiOS Router"
3. Click **Download**
4. Restart Home Assistant

### Manual Installation

1. Copy the `custom_components/verizon_fios` directory to your `config/custom_components` directory
2. Restart Home Assistant

## Configuration

### Via UI (Recommended)

1. Go to **Settings** → **Devices & Services**
2. Click **+ Add Integration**
3. Search for "Verizon FiOS Router"
4. Enter your router details (see the table below)
5. Click **Submit**. The integration logs in once to check the details before saving

| Field | Default | Description |
|---|---|---|
| **Router URL** | `https://192.168.1.1` | Address of the router's web interface, including `https://`. Use the router's IP if you changed it from the default. |
| **Username** | `admin` | The router's admin username. |
| **Password** | none | The router's admin password. Unless you changed it, it is printed on the label on the router. |

### Options

After setup, **Configure** on the integration has these settings:

| Option | Default | Range | Description |
|---|---|---|---|
| **Update interval (minutes)** | 240 (4 hours) | 5 to 1440 | How often the integration polls the router. See [Update Frequency](#update-frequency). |
| **Devices to track** | none | any device the router lists | Each device you pick gets a `device_tracker`. See [Presence Tracking](#presence-tracking). |
| **Tracking interval (seconds)** | 30 | 10 to 600 | How often to check whether the tracked devices are connected. |
| **Away timeout (seconds)** | 300 | 0 to 3600 | How long a device must be disconnected before it shows as away. |

To change the router URL, username or password, use **Reconfigure** (below).

### Updating Credentials or Router IP After Installation

If your router's IP address changes (e.g. after a network reconfiguration) or you update your admin password, you can change them without removing and re-adding the integration:

1. Go to **Settings** → **Devices & Services**
2. Find **Verizon FiOS Router**, open its **⋮** menu and click **Reconfigure**
3. Update the Router URL and/or username. Type a new password only if it changed; leave the field blank to keep the saved one
4. Click **Submit**. The integration checks the new connection before saving

If the connection test passes, the integration reloads automatically with the new settings. No Home Assistant restart is required. If the test fails, the form stays open with an error so you can correct it before retrying: **The router rejected the username or password** means the credentials are wrong, and **Failed to connect to the router** means the URL is wrong or the router can't be reached.

The integration is tied to your router by its MAC address, not its URL, so changing the URL here keeps the same entry, devices and entities. If the new URL reaches a different router, Reconfigure stops with an error; use **Add Integration** to add a second router. Adding the same router a second time under a different address is detected as already configured.

#### Changed your router password?

If the router starts rejecting the saved password, Home Assistant shows a **Reauthenticate** prompt for Verizon FiOS Router under **Settings** → **Devices & Services** (it also appears in notifications). Click it, enter the current username and password, and the integration reloads with them. You can also use **Reconfigure** as above.

> **Note on extenders:** Extender discovery is automatic — the integration finds CE1000A units from the router's topology data. Updating the router URL is all that's needed; there is no separate extender setup. An extender you add later gets its device and sensors at the next update, without a reload.

### Supported Routers

- ✅ Verizon CR1000A (tested)
- ✅ Verizon CE1000A (mesh extender, tested)
- 🔶 Other Verizon FiOS routers: untested
- ❌ Verizon CHR30A: not supported. It uses a different web API from the CR1000A. Use [ha-verizon-fios-router](https://github.com/Kombuchelada/ha-verizon-fios-router) instead, a separate integration built for it. If you enter a CHR30A's address during setup here, the form tells you so and links to it, without trying your password

## Features

### 🎯 **100+ Sensors!**

This integration provides extensive monitoring of your Verizon FiOS network:

**Sensor Count:**
- **Router only:** ~71 sensors
- **Router + 1 extender:** ~117 sensors ✅
- **Router + 2 extenders:** ~163 sensors

**Coverage:**

- **Router Performance**: CPU, memory, temperature, uptime
- **Network Quality**: Signal strength, SNR, retry rates, error rates per band
- **Device Tracking**: Total, active, inactive, by type, by vendor, by OS
- **WiFi Analytics**: Per-band device counts (main/IoT/guest), WiFi standards (4/5/6/6E)
- **Mesh Network**: Full extender monitoring with all the same metrics
- **All SSIDs**: Main, Guest, IoT, IPTV, Backhaul networks

## Presence Tracking

The integration can create a `device_tracker` for devices on your network, to use in presence automations or to link to a person. Nothing is tracked until you choose it: click **Configure** and pick from **Devices to track**.

- **Home and away:** a device is home while the router reports it as active. It goes away only after it has been inactive for the whole **Away timeout**, so a sleeping phone doesn't go away at once. If your phone still does, raise the timeout.
- **Router unreachable:** trackers show **unavailable**, not away.
- **Identity:** trackers are tied to the MAC address, so a new IP address or hostname changes nothing. A phone that rotates its private Wi-Fi address looks like a new device each time, so turn rotation off for your home network.
- **Name:** the name set in the router, or the hostname if there is none.
- **Attributes:** IP and MAC address, hostname, manufacturer, device type, model, operating system and the time the router last saw the device active. The router fills in type, model and operating system only for devices it recognises. While a device is connected, that time moves in steps of at least 15 minutes to keep your history small. For a device behind another access point, the router can leave that time unchanged for half an hour or more while it is still connected, so use the tracker's state in automations, not this time.
- **Load on the router:** tracking reads only the page with the device list, on its own interval, and stays logged in between checks. The sensors keep their own **Update interval**.
- **Stop tracking:** clear the device in **Configure** and its tracker is removed.

### Moving from Quantum Gateway

Home Assistant removes the older kind of device tracker, which its Quantum Gateway integration uses, in [2027.5](https://developers.home-assistant.io/blog/2026/04/20/legacy-device-tracker-deprecation). To switch, pick your devices as above, then remove the `quantum_gateway` entry from `configuration.yaml` and restart. Update automations and people that use the old entities, or rename the new ones to match.

## Removing the Integration

1. Go to **Settings** → **Devices & Services**
2. Find **Verizon FiOS Router**, open its **⋮** menu and click **Delete**. This removes the router and extender devices and all their entities
3. To uninstall the code as well: in HACS, open **Verizon FiOS Router**, click **⋮** → **Remove**, then restart Home Assistant. For a manual install, delete `config/custom_components/verizon_fios` and restart

Nothing is changed on the router, so there is nothing to undo there.

## Update Frequency

The integration updates every **4 hours** by default to avoid overloading the router and ensure stable operation.

You can change this without editing any files: go to **Settings** → **Devices & Services**, find **Verizon FiOS Router**, click **Configure** and set **Update interval (minutes)**. The allowed range is 5 to 1440 minutes (24 hours), and the integration reloads automatically when you save. Shorter intervals put more load on the router, so only go lower than the default if you need fresher data.

## Technical Details

### Authentication

This integration uses reverse-engineered Verizon router authentication:
- Custom "ArcMD5" hashing (MD5 → SHA512)
- Dynamic token-based password hashing
- Session cookie obtained at login and used for that update's requests

### Connection Management

- ✅ The router admin session is logged out after each update and connection test, so sessions don't pile up on the router
- ✅ HTTP connections are closed after each update
- ✅ No unclosed connection warnings
- ✅ Efficient resource management
- ✅ Automatic error recovery

### Data Sources

The integration fetches data from:
- `/cgi/cgi_basic.js` - Router topology and basic info
- `/cgi/cgi_owl.js` - Extended device and station information

### Privacy & Security

- ✅ All communication is local (no cloud required)
- ✅ Read-only operations (doesn't change router settings)
- ⚠️ **Your router admin password is stored in Home Assistant's config entry** (`.storage/core.config_entries`), in plain text like other integration credentials. Anyone with access to your Home Assistant configuration folder or backups can read it, so protect them accordingly.
- ⚠️ **TLS certificate verification is disabled.** Requests use HTTPS, but the router's certificate is self-signed, so the integration does not verify it. This is a common tradeoff for local routers, but it means the connection is encrypted without proof that you are talking to your router. Use it only on a network you trust.
- ⚠️ Debug logs can contain details about your setup. Review them before posting them publicly.

## Troubleshooting

### Can't Connect

- **"The router rejected the username or password"**: check the username (default: `admin`) and the router admin password
- **"Failed to connect to the router"**: verify the router URL (default: `https://192.168.1.1`) and that Home Assistant can reach the router

### Router IP Changed

If your router's IP address changed and the integration is showing unavailable sensors, use **Reconfigure** (see [Updating Credentials or Router IP After Installation](#updating-credentials-or-router-ip-after-installation)) to update it rather than removing and re-adding the integration. The entry is tied to the router's MAC address, so the URL change keeps all your devices and entities.

### Missing Sensors

- Some sensors only appear when devices are connected
- Device analytics sensors show type/vendor/OS breakdowns as **attributes** (not individual sensors)
- Extender sensors only appear if extenders are configured
- Some detail sensors are **disabled** when they are first added: CPU user, system and idle, and the minimum/maximum signal, retries and errors for each band. To turn one on, open it from the device page, click the settings icon and switch on **Enabled**
- Firmware, uptime, CPU and memory sensors are listed under **Diagnostic** on the device page
- Network quality sensors (per band) only appear when devices are active on that band
- A sensor is only created for a value your router or extender actually reports. For example, an extender that doesn't report temperature or (when wired) signal strength gets no sensor for it, rather than one that reads 0. If you upgraded from v1.2.x, a sensor like that may remain as unavailable and can be deleted.

### All Sensors Unavailable

Sensors show **unavailable** when the last update failed: the router couldn't be reached, the login was rejected, or the router answered without any data the integration recognises. If the login was rejected, Home Assistant also shows a **Reauthenticate** prompt (see [Changed your router password?](#changed-your-router-password)). Check the log for the reason, and use **Download diagnostics** (below) when reporting it.

If only some sensors are **unavailable**, the last update worked but had no value for them, for example because an extender is offline. They recover when the router reports the value again.

### Download Diagnostics

When reporting a problem, attach the diagnostics file: **Settings** → **Devices & Services** → **Verizon FiOS Router** → the three-dot menu → **Download diagnostics**.

The file contains the integration version, router model, number of extenders and devices, whether each data source parsed, whether the last update succeeded, and the *names* of the fields the router returned. It deliberately contains **no** values from your router: no SSIDs, device names, MAC or IP addresses, tokens, or MoCA settings. Your router URL, username and password are redacted.

### Enable Debug Logging

Add to `configuration.yaml`:
```yaml
logger:
  default: info
  logs:
    custom_components.verizon_fios: debug
```

## Changelog

### v1.6.0-beta - Beta
- ✨ **Device tracking:** pick devices under **Configure** → **Devices to track** and each gets a `device_tracker` that shows home or away. Nothing is tracked by default. See [Presence Tracking](#presence-tracking), which also covers moving from Quantum Gateway before Home Assistant 2027.5 (#34, #74)
- ✨ While something is tracked, the integration checks the router's device list every 30 seconds (adjustable). The sensors keep their own update interval (#74)
- ✨ A device shows away after 5 minutes without activity (adjustable), and **unavailable** when the router can't be reached (#74)
- ✅ A login the router refuses because too many people are logged in no longer asks you to re-enter your password (#74)
- 🧪 **This is a beta.** The tracking rules are based on logs from two CR1000A routers, but the trackers haven't run in Home Assistant against a real router yet. Please report how they work for you in [the issue tracker](https://github.com/skircr115/ha-verizonFiOS/issues)
- ℹ️ No manual steps are needed.

### v1.5.1 - Current Release
- ✨ An extender or Wi-Fi band that appears after setup now gets its sensors at the next update, without a reload (#31, #67)
- ✨ Setting up a CHR30A now says that it isn't supported here and links to [ha-verizon-fios-router](https://github.com/Kombuchelada/ha-verizon-fios-router), the separate integration made for it. The check never sends your password (#66)
- ⚠️ Firmware, uptime, CPU and memory sensors are now in the **Diagnostic** category. Entity IDs and history are unchanged, but Home Assistant leaves diagnostic sensors out of auto-generated dashboards and out of actions that target a whole device or area (#68)
- 🧹 On new installs, some detail sensors start disabled: CPU user, system and idle, and each band's minimum/maximum signal, retries and errors. Sensors you already have stay enabled (#68)
- ✅ Devices using 802.11n on 5 GHz are now counted as WiFi 4 instead of WiFi 5, so those two counts may change slightly (#72)
- ✅ A device or extender name containing `);` or an escaped apostrophe no longer makes that update lose the device or extender list (#70)
- 🧪 Tests now run against masked data captured from a real CR1000A and CE1000A, and the test plugin is pinned (#37, #69, #71)
- ℹ️ No manual steps are needed.

### v1.5.0 (2026-12-24)
- 🔒 The **Configure** form no longer sends the saved router password back to the browser. The router URL, username and password moved to a new **Reconfigure** option in the integration's ⋮ menu, where a blank password keeps the saved one and a URL that reaches a different router is refused. **Configure** now holds only the update interval. Existing settings are migrated automatically on first start (#58)
- ⚠️ Friendly names now start with the device name, e.g. "CPU Usage" becomes "Home Router CPU Usage" on a router named "Home Router". Entity IDs on existing installs stay the same, so automations and dashboards that use them keep working. New installs get entity IDs that include the device name, e.g. `sensor.home_router_cpu_usage` (#26, #61)
- ✅ A sensor whose value is missing from an update (an extender that went offline, or a metric the router stopped reporting) now shows **unavailable** until the value comes back, instead of **unknown**. If an automation checks for `unknown`, check for `unavailable` too (#62)
- ✅ When the router's `cgi_owl.js` page keeps failing, the log shows one warning when it starts and one message when it recovers, instead of a warning on every update (#62)
- ✅ Sensor data is built once per update in the background instead of on Home Assistant's main loop (#60)
- 🧹 The integration now uses Home Assistant's current `runtime_data` storage and a shared base entity (#26, #59)
- 🧪 More tests for setup errors and Wi-Fi station data, and CI now requires at least 95% coverage (#63)
- 📝 README: tables for the setup fields and options, steps for removing the integration, and install steps for the default HACS list (#64)
- ℹ️ No manual steps are needed.

### v1.4.0 (2026-12-11)
- ✅ Extenders are now identified by their MAC address instead of their position in the router's list, so sensors and devices stay with the right extender when the router lists them in a different order. Existing extender entities and devices are migrated automatically on first start, and their entity IDs are kept (#50)
- ✅ A wrong password now shows **The router rejected the username or password** instead of a connection error, and a password rejected during normal updates starts Home Assistant's **Reauthenticate** flow instead of leaving sensors unavailable (#28, #51)
- ✅ The config entry is now identified by the router's MAC address instead of its URL, so changing the router URL keeps the same entry and adding the same router twice is detected. Existing entries are updated on first start (#32, #52)
- 🧪 Parser regression tests with synthetic router fixtures: quoted names, trailing commas, non-UTF-8 device names, and an empty vs. missing device list. Thanks to [@maoji-y](https://github.com/maoji-y) (#53, #54)
- ℹ️ No manual steps and no breaking changes: entity IDs, sensor names and existing configuration are unchanged.

### v1.3.0 (2026-12-05)
- 🔒 Corrected the README's Privacy & Security section: the router password is stored in Home Assistant's config entry, and TLS certificate verification is disabled because the router uses a self-signed certificate (#30)
- 🔒 DEBUG logs no longer include the username or the login token response (#25)
- ✅ The router session is now logged out after every poll and connection test, so admin sessions no longer pile up on the router (#27)
- ✅ A failed `cgi_owl.js` fetch now marks the update as failed when the device list or Wi-Fi station data it supplies is missing (#29)
- ✅ An update where the router returns no recognisable data (e.g. a login page) now fails, so sensors show unavailable instead of unknown
- ✅ Sensors for fields the router doesn't report (CPU, temperature, memory, uptime, extender signal or link rate) are no longer created with a fake value of 0, and a non-numeric value no longer breaks every sensor
- ✨ Configurable poll interval: **Configure** → Update interval, 5–1440 minutes (default stays 240) (#38)
- ✨ Redacted diagnostics download: Settings → Devices & Services → Verizon FiOS Router → ⋮ → Download diagnostics. It contains counts and field names only, never SSIDs, device names, addresses or passwords (#36)
- 🧪 Test suite added and run on every pull request
- ⚠️ If your router or an extender never reported one of the fields above, its old sensor (for example a wired extender's 0 dBm signal) now shows as unavailable. You can delete it from the entity list.
- ℹ️ No other breaking changes. Entity IDs, sensor names and existing configuration entries are unchanged.

### v1.2.3 (2026-10-07)
- ✅ Fixed device-list and Wi-Fi sensors (`*_active_devices`, `*_total_known_devices`, per-band device counts, 2g/5g signal, SNR, retries, errors, link rate) going unavailable when `cgi_basic.js` was missing or failed to decode
- ✅ A failure to fetch `cgi_owl.js` is now logged at WARNING (a missing endpoint, HTTP non-200, stays at debug since not all routers expose it) — previously it was debug-only while the coordinator still reported success
- ℹ️ May also explain intermittent missing Wi-Fi data like #17, though that report was never confirmed to be the same cause
- ℹ️ No breaking changes — all entity IDs, sensor names, and existing configuration entries remain the same

### v1.2.2 (2026-09-08)
- ✅ Fixed deprecated `via_device` usage in extender `DeviceInfo` — extenders now link to the router via the resolved `via_device_id` instead of an identifiers tuple, per Home Assistant's deprecation guidance
- ✅ Fixed deprecated `device_registry.async_get_device(identifiers=...)` lookup used to resolve the router's `via_device_id` — replaced with the purpose-built `async_get_device_id_by_identifier()` helper
- 🧹 Removed unused, dead `_get_device_info()` helper in `sensor.py` (never called; used the same deprecated pattern)
- ⚠️ **Minimum Home Assistant version raised to 2026.9.0** — required for the `async_get_device_id_by_identifier()` helper used above
- ℹ️ No other breaking changes — all entity IDs, sensor names, and existing configuration entries remain the same

### v1.2.1 (2026-06-28)
- ✅ Fixed asyncio blocking call when creating SSL context
- 🚀 Performance optimization: Convert JS parsing to use regex
- ⚡ Optimize `_sanitize_name` using translation mapping and pre-compiled regex
- 🧹 Refactor: Remove unused `_sanitize_name` function in `sensor.py`
- ℹ️ No breaking changes

### v1.2.0 (2026-06-07)
- ✨ Added Options Flow — router URL, username, and password can now be updated post-install via **Configure** without removing and re-adding the integration
- ✅ Integration reloads automatically when options are saved; no Home Assistant restart required
- ✅ Connection is validated before new options are committed — bad credentials or an unreachable URL are caught at save time, not at the next update cycle
- ✅ Updated `strings.json` and `translations/en.json` with options flow labels and error messages
- ℹ️ No breaking changes — all entity IDs, sensor names, and existing configuration entries remain the same

### v1.1.0 (2026-05-28)
- 🚀 Eliminated redundant sensor data reprocessing — coordinator caches processed data, cutting ~200+ passes per update cycle down to one
- ✅ Fixed JavaScript parser string-tracking bug — mismatched quotes (e.g. apostrophes in device names) no longer break bracket matching
- ✅ Replaced quote-conversion regex with a proper character-by-character converter — handles apostrophes, escaped quotes, and embedded double quotes correctly
- ✅ Fixed bare `except:` clauses that could swallow `KeyboardInterrupt`/`SystemExit`
- ✅ Added `SensorStateClass.MEASUREMENT` to all 35 measurement sensors — enables long-term history graphing and statistics
- ✅ Replaced private `ssl._create_unverified_context()` with public API; consolidated to a single reusable SSL context
- ✅ Added `translations/en.json` — config flow labels and error messages now render correctly
- 🧹 Removed unused imports and redundant per-request SSL parameters
- ℹ️ No breaking changes - all entity IDs and sensor names remain the same

### v1.0.8 (2025-01-07)
- ✅ Fixed connection management to prevent unclosed connections
- ✅ Proper cleanup of aiohttp connectors after each update
- ✅ Enhanced error handling in API requests
- 📝 Updated documentation with connection management details
- ℹ️ No breaking changes - all sensors remain the same

### v1.0.7 (2025-11-29)
- 🎨 Improved sensor naming consistency
- ✅ Time sensors now show units: "Uptime (hours)", "Uptime (days)"
- ✅ Quality metrics now show clearer format: "2G Signal (Avg)" instead of "2G Avg Signal"
- ✅ Device counts simplified: "2.4G Main Devices" instead of "2.4G Main SSID Devices"
- ✅ Aggregate sensors consistent: "WiFi All Devices" instead of "Total WiFi Devices"
- ✅ WiFi standards properly formatted: "WiFi 4 Devices" instead of "Devices: Wifi 4"
- ℹ️ No breaking changes - entity IDs unchanged, only friendly names updated

### v1.0.6 (2025-11-29)
- ✨ Added missing main SSID device sensors (2.4G, 5G, 6G)
- ✨ Added WiFi total rollup sensor (all WiFi devices, excludes ethernet)
- 🔧 Fixed aggregate sensor calculations (5G and 6G now include backhaul)

### v1.0.5 (2025-11-28)
- 🔧 Fixed unit of measurement from Mbps → Mbit/s for data_rate sensors
- ✅ Resolved Home Assistant unit validation warnings

---

**⭐ If you find this integration useful, please star the repository!**