"""Kindle Dashboard — supports multiple dashboard instances."""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DASHBOARD_NAME,
    CONF_FONT,
    CONF_HIDE_ENTITY_NAMES,
    CONF_HIDE_TOKEN,
    CONF_INLINE_UNITS,
    CONF_LOCATION_NAME,
    CONF_SECTIONS,
    CONFIG_VERSION,
    DEFAULT_FONT,
    DEFAULT_HARD_REFRESH,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_HIDE_ENTITY_NAMES,
    DEFAULT_HIDE_TOKEN,
    DEFAULT_INLINE_UNITS,
    DEFAULT_LABEL_BOLD,
    DEFAULT_LABEL_FONT_SIZE,
    DEFAULT_LABEL_ITALIC,
    DEFAULT_LABEL_UNDERLINE,
    DEFAULT_LOCATION_NAME,
    DEFAULT_PAGE_HEIGHT,
    DEFAULT_PAGE_SCALE,
    DEFAULT_PAGE_WIDTH,
    DEFAULT_SECTIONS,
    DEFAULT_SHOW_BATTERY,
    DEFAULT_BATTERY_HISTORY,
    DEFAULT_SHOW_CLOCK,
    DEFAULT_SUB_BOLD,
    DEFAULT_SUB_FONT_SIZE,
    DEFAULT_SUB_ITALIC,
    DEFAULT_SUB_UNDERLINE,
    DEFAULT_THEME,
    DEFAULT_VALUE_BOLD,
    DEFAULT_VALUE_FONT_SIZE,
    DEFAULT_VALUE_ITALIC,
    DEFAULT_VALUE_UNDERLINE,
    DOMAIN,
)
from . import websocket_api

_LOGGER = logging.getLogger(__name__)

PANEL_ICON  = "mdi:tablet"
PANEL_TITLE = "Kindle Dashboard"
STATIC_URL  = f"/{DOMAIN}_files"
PLATFORMS   = [Platform.SENSOR]
# Set up from the UI only; no YAML options
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "frontend", "kindle.html")


def _read_template() -> str:
    with open(TEMPLATE_PATH, "r", encoding="utf-8") as f:
        return f.read()


def _js(value: Any) -> str:
    """JSON-encode a value for safe use inside an inline <script> block."""
    return (
        json.dumps(value)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up what all dashboards share. HA runs this once, before any entry.

    The panel, static files, HTTP views and websocket commands used to be
    registered from the first entry's setup. With two or more dashboards,
    entries set up at the same time at startup could both get past the
    "already registered?" check while the first was still awaiting, and the
    second then failed with "Overwriting panel kindle_dashboard".
    """
    data = hass.data.setdefault(DOMAIN, {})
    data.setdefault("_reload_counters", {})
    data.setdefault("_heartbeats", {})

    # Read the Kindle page template once, off the event loop
    data["_template"] = await hass.async_add_executor_job(_read_template)

    frontend_path = os.path.join(os.path.dirname(__file__), "frontend")
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, frontend_path, cache_headers=False)]
    )
    hass.http.register_view(KindleView(hass))
    hass.http.register_view(KindleReloadView(hass))
    hass.http.register_view(KindleBatteryView(hass))
    websocket_api.async_setup(hass)

    try:
        from homeassistant.components import panel_custom
        await panel_custom.async_register_panel(
            hass,
            webcomponent_name="kindle-dashboard-panel",
            frontend_url_path=DOMAIN,
            sidebar_title=PANEL_TITLE,
            sidebar_icon=PANEL_ICON,
            module_url=f"{STATIC_URL}/panel.js",
            embed_iframe=False,
            require_admin=False,
        )
    except Exception:
        _LOGGER.exception("Failed to register Kindle Dashboard panel")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = entry
    hass.data[DOMAIN].setdefault("_reload_counters", {})
    hass.data[DOMAIN]["_reload_counters"].setdefault(entry.entry_id, 0)
    hass.data[DOMAIN].setdefault("_heartbeats", {})
    hass.data[DOMAIN]["_heartbeats"].setdefault(entry.entry_id, {})

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    hass.data[DOMAIN].pop(entry.entry_id, None)
    hass.data[DOMAIN].get("_reload_counters", {}).pop(entry.entry_id, None)
    hass.data[DOMAIN].get("_heartbeats", {}).pop(entry.entry_id, None)
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device_entry: Any
) -> bool:
    """Allow deleting a display's device (and its battery sensor) from the UI."""
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old config entries — preserves all user data."""
    _LOGGER.debug("Migrating Kindle Dashboard from v%s to v%s",
                  entry.version, CONFIG_VERSION)
    data    = {**entry.data}
    options = {**entry.options}

    if entry.version < 2:
        for store in (data, options):
            store.setdefault(CONF_FONT,             DEFAULT_FONT)
            store.setdefault(CONF_INLINE_UNITS,     DEFAULT_INLINE_UNITS)
            store.setdefault(CONF_HIDE_ENTITY_NAMES,DEFAULT_HIDE_ENTITY_NAMES)
            if CONF_SECTIONS not in store:
                store[CONF_SECTIONS] = DEFAULT_SECTIONS

    if entry.version < 3:
        # Add dashboard_name from entry title (or default)
        for store in (data, options):
            store.setdefault(CONF_DASHBOARD_NAME, entry.title or "Kindle Dashboard")

    hass.config_entries.async_update_entry(
        entry, data=data, options=options, version=CONFIG_VERSION
    )
    return True


def _merged_config(entry: ConfigEntry) -> dict:
    """Merge entry data + options over defaults. New keys always have a value."""
    base = {
        CONF_LOCATION_NAME:     DEFAULT_LOCATION_NAME,
        CONF_SECTIONS:          DEFAULT_SECTIONS,
        CONF_FONT:              DEFAULT_FONT,
        CONF_INLINE_UNITS:      DEFAULT_INLINE_UNITS,
        CONF_HIDE_ENTITY_NAMES: DEFAULT_HIDE_ENTITY_NAMES,
        CONF_HIDE_TOKEN:        DEFAULT_HIDE_TOKEN,
        CONF_DASHBOARD_NAME:    entry.title or "Kindle Dashboard",
        "page_width":           DEFAULT_PAGE_WIDTH,
        "page_height":          DEFAULT_PAGE_HEIGHT,
        "page_scale":           DEFAULT_PAGE_SCALE,
        "hard_refresh":         DEFAULT_HARD_REFRESH,
        "refresh_interval":     DEFAULT_REFRESH_INTERVAL,
        "show_clock":           DEFAULT_SHOW_CLOCK,
        "show_battery":         DEFAULT_SHOW_BATTERY,
        "battery_history":      DEFAULT_BATTERY_HISTORY,
        "theme":                DEFAULT_THEME,
        "label_font_size":      DEFAULT_LABEL_FONT_SIZE,
        "label_bold":           DEFAULT_LABEL_BOLD,
        "label_italic":         DEFAULT_LABEL_ITALIC,
        "label_underline":      DEFAULT_LABEL_UNDERLINE,
        "sub_font_size":        DEFAULT_SUB_FONT_SIZE,
        "sub_bold":             DEFAULT_SUB_BOLD,
        "sub_italic":           DEFAULT_SUB_ITALIC,
        "sub_underline":        DEFAULT_SUB_UNDERLINE,
        "value_font_size":      DEFAULT_VALUE_FONT_SIZE,
        "value_bold":           DEFAULT_VALUE_BOLD,
        "value_italic":         DEFAULT_VALUE_ITALIC,
        "value_underline":      DEFAULT_VALUE_UNDERLINE,
        # User-set fields — not in DEFAULT_* constants; fall back to empty
        "kindle_token":         "",
        "devices":              [],
        "dashboard_name":       entry.title or "Kindle Dashboard",
    }
    base.update(entry.data)
    base.update(entry.options)
    # Always expose entry_id so the panel can use it
    base["entry_id"] = entry.entry_id
    return base


def is_valid_token(hass: HomeAssistant, token: str) -> bool:
    """True if token is a valid, active Home Assistant access token."""
    if not token:
        return False
    refresh_token = hass.auth.async_validate_access_token(token)
    return (
        refresh_token is not None
        and refresh_token.user is not None
        and refresh_token.user.is_active
    )


def bump_reload_counter(hass: HomeAssistant, entry_id: str) -> int:
    counters = hass.data.get(DOMAIN, {}).get("_reload_counters", {})
    counters[entry_id] = counters.get(entry_id, 0) + 1
    return counters[entry_id]


class KindleView(HomeAssistantView):
    """Serve a dashboard at /api/kindle_dashboard/kindle/{entry_id}?token=..."""

    url  = "/api/kindle_dashboard/kindle/{entry_id}"
    name = "api:kindle_dashboard:kindle"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: Any, entry_id: str) -> Any:
        from aiohttp.web import Response

        token = request.rel_url.query.get("token", "").strip()
        if not token:
            return Response(text=_NO_TOKEN_PAGE, content_type="text/html", charset="utf-8")
        if not is_valid_token(self.hass, token):
            return Response(
                text=_BAD_TOKEN_PAGE, status=401,
                content_type="text/html", charset="utf-8",
            )

        # Find the entry
        entry = None
        for e in self.hass.config_entries.async_entries(DOMAIN):
            if e.entry_id == entry_id:
                entry = e
                break

        if entry is None:
            return Response(text="Dashboard not found.", status=404)

        cfg              = _merged_config(entry)
        location         = cfg.get(CONF_LOCATION_NAME,    DEFAULT_LOCATION_NAME)
        sections         = cfg.get(CONF_SECTIONS,         DEFAULT_SECTIONS)
        font             = cfg.get(CONF_FONT,             DEFAULT_FONT)
        inline_units     = cfg.get(CONF_INLINE_UNITS,     DEFAULT_INLINE_UNITS)
        page_width       = int(cfg.get("page_width",      DEFAULT_PAGE_WIDTH))
        page_height      = int(cfg.get("page_height",     DEFAULT_PAGE_HEIGHT))
        page_scale       = float(cfg.get("page_scale",    DEFAULT_PAGE_SCALE))
        hard_refresh     = cfg.get("hard_refresh",        DEFAULT_HARD_REFRESH)
        refresh_interval = int(cfg.get("refresh_interval", DEFAULT_REFRESH_INTERVAL))
        show_clock       = cfg.get("show_clock",          DEFAULT_SHOW_CLOCK)
        show_battery     = cfg.get("show_battery",        DEFAULT_SHOW_BATTERY)
        battery_history  = cfg.get("battery_history",     DEFAULT_BATTERY_HISTORY)
        theme            = cfg.get("theme",               DEFAULT_THEME)
        label_font_size  = cfg.get("label_font_size",     DEFAULT_LABEL_FONT_SIZE)
        label_bold       = cfg.get("label_bold",          DEFAULT_LABEL_BOLD)
        label_italic     = cfg.get("label_italic",        DEFAULT_LABEL_ITALIC)
        label_underline  = cfg.get("label_underline",     DEFAULT_LABEL_UNDERLINE)
        sub_font_size    = cfg.get("sub_font_size",       DEFAULT_SUB_FONT_SIZE)
        sub_bold         = cfg.get("sub_bold",            DEFAULT_SUB_BOLD)
        sub_italic       = cfg.get("sub_italic",          DEFAULT_SUB_ITALIC)
        sub_underline    = cfg.get("sub_underline",       DEFAULT_SUB_UNDERLINE)
        value_font_size  = cfg.get("value_font_size",     DEFAULT_VALUE_FONT_SIZE)
        value_bold       = cfg.get("value_bold",          DEFAULT_VALUE_BOLD)
        value_italic     = cfg.get("value_italic",        DEFAULT_VALUE_ITALIC)
        value_underline  = cfg.get("value_underline",     DEFAULT_VALUE_UNDERLINE)

        html = self.hass.data.get(DOMAIN, {}).get("_template")
        if html is None:
            html = await self.hass.async_add_executor_job(_read_template)
            self.hass.data.setdefault(DOMAIN, {})["_template"] = html

        # HA time zone's current UTC offset, for Kindle browsers without Intl
        utc_off = dt_util.now().utcoffset()
        tz_offset_min = int(utc_off.total_seconds() // 60) if utc_off is not None else None

        # These stay `const NAME = <json>;` lines: the T5 firmware reads them
        # by that exact pattern. Legacy WebKit (JavaScriptCore) has always
        # accepted top-level `const`, so this is still fine on old Kindles.
        injected = (
            f"const TZ_OFFSET_MIN    = {_js(tz_offset_min)};\n"
            f"const PAGE_WIDTH       = {_js(page_width)};\n"
            f"const PAGE_HEIGHT      = {_js(page_height)};\n"
            f"const PAGE_SCALE       = {_js(page_scale)};\n"
            "const HA_URL           = window.location.protocol + '//' + window.location.host;\n"
            f"const HA_TOKEN         = {_js(token)};\n"
            f"const ENTRY_ID         = {_js(entry_id)};\n"
            f"const LOCATION         = {_js(location)};\n"
            f"const SECTIONS         = {_js(sections)};\n"
            f"const BODY_FONT        = {_js(font)};\n"
            f"const INLINE_UNITS     = {_js(inline_units)};\n"
            f"const HARD_REFRESH       = {_js(hard_refresh)};\n"
            f"const REFRESH_INTERVAL  = {_js(refresh_interval)};\n"
            f"const SHOW_CLOCK       = {_js(show_clock)};\n"
            f"const SHOW_BATTERY     = {_js(show_battery)};\n"
            f"const BATTERY_HISTORY  = {_js(battery_history)};\n"
            f"const THEME            = {_js(theme)};\n"
            f"const LABEL_FONT_SIZE  = {_js(label_font_size)};\n"
            f"const LABEL_BOLD       = {_js(label_bold)};\n"
            f"const LABEL_ITALIC     = {_js(label_italic)};\n"
            f"const LABEL_UNDERLINE  = {_js(label_underline)};\n"
            f"const SUB_FONT_SIZE    = {_js(sub_font_size)};\n"
            f"const SUB_BOLD         = {_js(sub_bold)};\n"
            f"const SUB_ITALIC       = {_js(sub_italic)};\n"
            f"const SUB_UNDERLINE    = {_js(sub_underline)};\n"
            f"const VALUE_FONT_SIZE  = {_js(value_font_size)};\n"
            f"const VALUE_BOLD       = {_js(value_bold)};\n"
            f"const VALUE_ITALIC     = {_js(value_italic)};\n"
            f"const VALUE_UNDERLINE  = {_js(value_underline)};\n"
        )
        html = html.replace("/* __INJECTED_CONFIG__ */", injected)
        html = html.replace(
            "/* __VIEWPORT_WIDTH__ */",
            f"width={page_width}, initial-scale=1.0, maximum-scale=1.0"
        )
        return Response(text=html, content_type="text/html", charset="utf-8")


class KindleReloadView(HomeAssistantView):
    """Serve the reload counter at /api/kindle_dashboard/reload/{entry_id}?token=..."""

    url  = "/api/kindle_dashboard/reload/{entry_id}"
    name = "api:kindle_dashboard:reload"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: Any, entry_id: str) -> Any:
        from aiohttp.web import Response
        import time
        token = request.rel_url.query.get("token", "").strip()
        if not token:
            return Response(text="token required", status=401)
        if not is_valid_token(self.hass, token):
            return Response(text="invalid token", status=401)
        # Record heartbeat. Every Kindle on a dashboard shares one token, so
        # key on the ?device= name, falling back to the client's address.
        client_key = (
            request.rel_url.query.get("device", "").strip()
            or request.remote
            or "unknown"
        )
        beats = self.hass.data.get(DOMAIN, {}).get("_heartbeats", {})
        beats.setdefault(entry_id, {})[client_key] = time.time()
        # Prune clients not seen in 30 seconds
        now = time.time()
        beats[entry_id] = {
            k: v for k, v in beats.get(entry_id, {}).items()
            if now - v < 30
        }
        counter = self.hass.data.get(DOMAIN, {}).get(
            "_reload_counters", {}
        ).get(entry_id, 0)
        return Response(
            text=str(counter),
            content_type="text/plain",
            headers={"Access-Control-Allow-Origin": "*"},
        )


class KindleBatteryView(HomeAssistantView):
    """Battery level from a display: POST /api/kindle_dashboard/battery/{entry_id}

    Body: {"device": "<device name, may be empty>", "level": 0-100}.
    Uses the normal HA bearer token (the same one the Kindle page already sends).
    """

    url  = "/api/kindle_dashboard/battery/{entry_id}"
    name = "api:kindle_dashboard:battery"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def post(self, request: Any, entry_id: str) -> Any:
        from aiohttp.web import Response
        from .sensor import BATTERY_MANAGERS

        try:
            data = await request.json()
            level = int(float(data.get("level")))
            device = str(data.get("device") or "")[:64]
        except (ValueError, TypeError, AttributeError):
            return Response(text="expected {\"device\": ..., \"level\": 0-100}", status=400)
        if not 0 <= level <= 100:
            return Response(text="level must be 0-100", status=400)
        manager = self.hass.data.get(DOMAIN, {}).get(BATTERY_MANAGERS, {}).get(entry_id)
        if manager is None:
            return Response(text="Dashboard not found.", status=404)
        manager.update(device, level, raw_name=device or None)
        return Response(status=204)


_NO_TOKEN_PAGE = """<!DOCTYPE html>
<html><head><meta charset="UTF-8">
<meta name="viewport" content="width=536,initial-scale=1">
<title>Kindle Dashboard — Setup</title>
<style>
  body{font-family:'Courier New',monospace;background:#fff;color:#000;
       padding:24px;line-height:1.6}
  h1{font-size:18px;border-bottom:3px solid #000;padding-bottom:8px;margin-bottom:16px}
  ol{padding-left:20px} li{margin-bottom:10px}
  code{background:#eee;padding:2px 6px;font-size:13px;word-break:break-all}
  .box{border:2px solid #000;padding:12px;margin-top:16px;font-size:13px}
</style></head><body>
<h1>Kindle Dashboard — token required</h1>
<p>A long-lived access token must be included in the URL.</p>
<ol>
  <li>In Home Assistant, click your profile (bottom-left avatar).</li>
  <li>Scroll to <strong>Long-Lived Access Tokens</strong> and create one named <em>Kindle</em>.</li>
  <li>The Kindle Dashboard panel in HA shows the correct pre-filled URL for each dashboard.</li>
</ol>
<div class="box">Each dashboard has its own URL containing its unique ID.</div>
</body></html>"""

_BAD_TOKEN_PAGE = """<!DOCTYPE html>
<html><head><meta charset="UTF-8">
<meta name="viewport" content="width=536,initial-scale=1">
<title>Kindle Dashboard — Invalid token</title>
<style>
  body{font-family:'Courier New',monospace;background:#fff;color:#000;
       padding:24px;line-height:1.6}
  h1{font-size:18px;border-bottom:3px solid #000;padding-bottom:8px;margin-bottom:16px}
</style></head><body>
<h1>Kindle Dashboard — invalid token</h1>
<p>The access token in this URL is not valid. It may have been deleted or mistyped.</p>
<p>Create a new Long-Lived Access Token in your Home Assistant profile, paste it into
the Kindle Dashboard panel, and copy the updated URL to this Kindle.</p>
</body></html>"""
