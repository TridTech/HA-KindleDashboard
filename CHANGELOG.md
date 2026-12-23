# Changelog

All notable changes to Kindle Dashboard are documented here.

## [1.7.1]

### Fixes
- Fixed "Failed to register Kindle Dashboard panel … Overwriting panel kindle_dashboard" in the log when Home Assistant starts with two or more dashboards. The panel, static files, HTTP views and websocket commands are now registered once when the integration loads, instead of from the first dashboard's setup, where dashboards starting at the same time could both try.

---

## [1.7.0]

### Features
- **Battery sensors are now real Home Assistant entities** with unique IDs, one device per display. You can give them an area, rename them, or delete them from the UI ("This entity does not have a unique ID" is gone). The last value is restored after a restart.
- Entity IDs are unchanged (`sensor.<location>_battery_<device>`), so existing history, long-term statistics, dashboards and automations carry over.
- New endpoint `POST /api/kindle_dashboard/battery/<entry_id>`, used by the Kindle page. Displays that still post to `/api/states/...` (older pages, the LilyGo T5 firmware) keep working without changes.

---

## [1.6.1]

Fixes to styles and a few other minor loading issues on weird devices (poking at LilyGo T5 S3).

---

## [1.6.0]

### Features
- **Mixed sections** — sensors, toggles and scenes side by side in one grid, with 1–4 columns
- **Per-section scale** — zoom any section from 0.5× to 2.0× on the Kindle page
- **Hide section title** — collapse a section's title to a thin dividing line
- **Hide switch (invert when on)** — for toggles and mixed sections: no switch, the whole toggle turns black when on
- **Record battery history** — optional `state_class: measurement` on battery sensors so HA keeps long-term statistics
- Battery level is re-sent every 15 minutes, so the sensor comes back quickly after an HA restart
- **Older Kindle support** — the Kindle page's JavaScript is now plain ES5 (XHR instead of `fetch`, no `async`/arrow functions/template strings/`classList`), so it runs on legacy WebKit browsers. Includes fallbacks for browsers without CSS grid (inline-block columns), modern flexbox (`-webkit-box`), CSS variables (plain text-style rules), `Intl` (clock uses the HA time zone's offset injected by the server) and `location.origin`. Thanks to Jan Tamm for the idea in PR #2.

### Panel
- Top bar now stays visible while scrolling
- Remembers the last dashboard you viewed (per browser) when you have more than one

---

## [1.5.0]

### Security
- Kindle page and reload endpoint now reject tokens that aren't valid, active Home Assistant access tokens (previously any non-empty `?token=` was accepted)
- New **Hide token from non-admin users** option (on by default): non-admins can't see or change the dashboard's access token or Kindle URLs
- Config exports no longer include the access token; importing keeps the current token
- Values injected into the Kindle page are escaped so a `</script>` in a label can't break the page

### Fixes
- Options flow (Settings → Devices & Services → Configure) no longer erases panel settings when submitted
- Options flow updated for Home Assistant 2025.12+, which no longer allows integrations to set `self.config_entry`
- Active device count now counts each Kindle separately (it was always 1, because all Kindles share one token)
- Lock and cover entities in toggle sections now call lock/unlock and open/close, and show the right on/off state; climate and media player states are also recognised
- A Kindle without a device name now shows its battery in the panel top bar
- Kindle page template is read once at startup instead of on every request (avoids HA's blocking-I/O warning)
- Heartbeat data is cleared when a dashboard is removed

### Housekeeping
- Brand images moved to `custom_components/kindle_dashboard/brand/` so HA 2026.3+ shows the integration's icon
- Removed invalid `icon` key from `manifest.json`; keys sorted for hassfest
- Minimum Home Assistant version raised to 2024.11.0

---

## [1.4.0] — Initial Public Release

### Features

**Multiple dashboards**
- Add as many dashboards as you like from Settings → Devices & Services → Add Integration
- Each dashboard has its own name, URL, sections, and settings
- Dashboard picker in the panel top bar to switch between dashboards without leaving the page
- Existing single-dashboard configs migrate automatically to v3 format

**Kindle URL & device management**
- Add multiple devices per dashboard, each with its own name and generated URL
- Per-device copy buttons: ⎘ URL copies the bookmark URL; ⎘ Config copies a ready-to-paste `shortcut_browser.sh` snippet
- Per-device Prevent sleep toggle — includes or omits screensaver prevention commands in the config snippet
- Device name shown in the Kindle page footer
- Config snippet includes full battery server setup and sleep prevention commands for firmware 5.16.x+

**Battery tracking**
- Kindle battery level pushed to HA as a sensor entity (`sensor.<location>_battery_<device>`)
- Entity created automatically on first push — no YAML required
- `device_class: battery` for native HA integration
- Panel top bar shows live battery level; multiple devices shown as lowest/highest (e.g. `🔋 72% / 85%`)
- Battery level only pushed on change to minimise network traffic

**Active device tracking**
- Panel top bar shows how many Kindles are currently viewing each dashboard
- Tracked via the existing reload-poll heartbeat — no extra Kindle-side code needed
- Devices pruned after 30 seconds of inactivity

**Panel top bar**
- Dashboard picker
- 📱 active device count
- 🔋 battery level
- ↺ Force Refresh — triggers immediate page reload on the Kindle within 5 seconds
- Preview ↗ — opens the Kindle page in a new tab

**Configuration backup**
- Export dashboard config to a timestamped JSON file
- Import a previously exported config — loads into the editor for review before saving

**Layout & styling**
- Four themes: Sharp (default), Soft, Ink, Minimal
- Per-tier text styling: independent font size, bold, italic, underline for Label, ID/Unit, and Value
- Page Dimensions and Text Styling combined into a single 2-column card
- Floating Save button (bottom-right) — no more layout-shifting save banner
- Auto-refresh interval configurable (10–3600 seconds, default 60)
- Hard Refresh mode for the on-screen ↺ button
- Show/hide clock and battery in the Kindle top bar independently
- Dashboard name and Location name as separate fields

**Kindle page**
- Clock and battery bar visibility driven by injected config (fixes script ordering regression)
- Battery bar interval correctly started after injected constants are defined
- Device name in page footer when `?device=` URL parameter is set

### Licensing
- Added `MDI-LICENSE` file in `frontend/` attributing the Apache 2.0 licensed
  Material Design Icons font used for the subsetted `mdi-kindle.woff`

### Compatibility
- Requires Home Assistant 2024.1.0 or later
- Config version 3 — automatic migration from v1 and v2
- Tested on Kindle Paperwhite 10th Generation, firmware 5.16.1.1

---

## Notes for HACS installation

1. HACS → ⋮ → Custom Repositories → paste `https://github.com/TridTech/HA-KindleDashboard` → category: Integration
2. Install and restart Home Assistant
3. Add the integration from Settings → Devices & Services → Add Integration → Kindle Dashboard
