"""Battery sensors for the displays that show a Kindle Dashboard.

Each display (a Kindle, a LilyGo T5, ...) gets one registered battery sensor
with a unique ID, inside its own HA device, so it can be renamed, given an
area, and so on from the UI.

Displays report their level in one of two ways:

* POST /api/kindle_dashboard/battery/{entry_id}  (the Kindle page, 1.7.0+)
* POST /api/states/sensor.<location>_battery[_<device>]  (older pages and
  firmware). The sensor picks these up and takes the value over, so nothing
  has to be reflashed.

Entity IDs stay ``sensor.<location>_battery[_<device>]``, the same as before,
so existing history, long-term statistics, dashboards and automations keep
working.
"""
from __future__ import annotations

import logging
import re
from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_STATE_CHANGED, PERCENTAGE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_LOCATION_NAME, DEFAULT_BATTERY_HISTORY, DEFAULT_LOCATION_NAME, DOMAIN

_LOGGER = logging.getLogger(__name__)

BATTERY_MANAGERS = "_battery_managers"


def slug(value: str) -> str:
    """Same rule as the Kindle page and the T5 firmware use for entity IDs."""
    return re.sub(r"[^a-z0-9]+", "_", (value or "").lower()).strip("_")


def unique_id_for(entry_id: str, device_slug: str) -> str:
    return f"{entry_id}_battery_{device_slug}" if device_slug else f"{entry_id}_battery"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager = BatteryManager(hass, entry, async_add_entities)
    hass.data[DOMAIN].setdefault(BATTERY_MANAGERS, {})[entry.entry_id] = manager
    manager.restore()
    entry.async_on_unload(
        hass.bus.async_listen(EVENT_STATE_CHANGED, manager.handle_state_changed)
    )

    @callback
    def _forget() -> None:
        hass.data.get(DOMAIN, {}).get(BATTERY_MANAGERS, {}).pop(entry.entry_id, None)

    entry.async_on_unload(_forget)


class BatteryManager:
    """Creates and updates the battery sensors of one dashboard."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback
    ) -> None:
        self.hass = hass
        self.entry = entry
        self._add_entities = add_entities
        self.sensors: dict[str, KindleBatterySensor] = {}
        cfg = {**entry.data, **entry.options}
        self.location = cfg.get(CONF_LOCATION_NAME, DEFAULT_LOCATION_NAME)
        self.loc_slug = slug(self.location) or "kindle"
        self.history = bool(cfg.get("battery_history", DEFAULT_BATTERY_HISTORY))
        # Display names as typed in the panel, by slug
        self.device_names: dict[str, str] = {}
        for dev in cfg.get("devices") or []:
            name = dev if isinstance(dev, str) else (dev or {}).get("name", "")
            if name:
                self.device_names[slug(name)] = name

    # ── Creating sensors ────────────────────────────────────────────────────

    def _display_name(self, device_slug: str, raw: str | None = None) -> str:
        if device_slug in self.device_names:
            return self.device_names[device_slug]
        if raw:
            return raw
        return device_slug or f"{self.location} display"

    def _make(self, device_slug: str, name: str) -> KindleBatterySensor:
        sensor = KindleBatterySensor(self.entry, device_slug, name, self.history)
        self.sensors[device_slug] = sensor
        return sensor

    @callback
    def restore(self) -> None:
        """Re-create the sensors this dashboard already has in the registry."""
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        prefix = unique_id_for(self.entry.entry_id, "")
        sensors = []
        for reg in er.async_entries_for_config_entry(ent_reg, self.entry.entry_id):
            if reg.domain != "sensor" or not reg.unique_id.startswith(prefix):
                continue
            device_slug = reg.unique_id[len(prefix):].lstrip("_")
            name = None
            if reg.device_id and (device := dev_reg.async_get(reg.device_id)):
                name = device.name
            sensors.append(self._make(device_slug, self._display_name(device_slug, name)))
        if sensors:
            self._add_entities(sensors)

    @callback
    def update(self, device_raw_or_slug: str, level: int, *, raw_name: str | None = None) -> None:
        """Set a display's level, creating its sensor the first time."""
        device_slug = slug(device_raw_or_slug)
        sensor = self.sensors.get(device_slug)
        if sensor is None:
            sensor = self._make(device_slug, self._display_name(device_slug, raw_name))
            sensor.set_level(level)
            # Keep the entity ID the display has always used. An old state set
            # through /api/states would otherwise make HA pick "..._2".
            wanted = (
                f"sensor.{self.loc_slug}_battery_{device_slug}"
                if device_slug else f"sensor.{self.loc_slug}_battery"
            )
            ent_reg = er.async_get(self.hass)
            if ent_reg.async_get(wanted) is None:
                if self.hass.states.get(wanted) is not None:
                    self.hass.states.async_remove(wanted)
                sensor.entity_id = wanted
            self._add_entities([sensor])
            return
        sensor.set_level(level)

    # ── Values posted straight to /api/states by older pages and firmware ──

    def _slug_from_entity_id(self, entity_id: str) -> str | None:
        base = f"sensor.{self.loc_slug}_battery"
        if entity_id == base:
            return ""
        if entity_id.startswith(base + "_"):
            return entity_id[len(base) + 1:]
        return None

    def _location_shared(self) -> bool:
        for other in self.hass.config_entries.async_entries(DOMAIN):
            if other.entry_id == self.entry.entry_id:
                continue
            cfg = {**other.data, **other.options}
            if (slug(cfg.get(CONF_LOCATION_NAME, DEFAULT_LOCATION_NAME)) or "kindle") == self.loc_slug:
                return True
        return False

    @callback
    def handle_state_changed(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        # Our own writes carry no user. States posted by a display through the
        # REST API carry the user of its access token.
        if new_state.context.user_id is None:
            return
        device_slug = self._slug_from_entity_id(new_state.entity_id)
        if device_slug is None:
            return
        # Two dashboards with the same location name: only take displays that
        # are listed on this one, so they don't both claim it.
        if device_slug not in self.device_names and self._location_shared():
            return
        try:
            level = int(float(new_state.state))
        except (TypeError, ValueError):
            return
        if not 0 <= level <= 100:
            return
        self.update(device_slug, level)


class KindleBatterySensor(RestoreSensor):
    """Battery level of one display."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, device_slug: str, name: str, history: bool) -> None:
        self._attr_unique_id = unique_id_for(entry.entry_id, device_slug)
        if history:
            # Long-term statistics (the "Record battery history" option)
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_native_value: int | None = None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{device_slug or 'display'}")},
            name=name,
            manufacturer="Kindle Dashboard",
            model="Dashboard display",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._attr_native_value is None:
            last = await self.async_get_last_sensor_data()
            if last is not None and last.native_value is not None:
                try:
                    self._attr_native_value = int(float(last.native_value))
                except (TypeError, ValueError):
                    pass
        # Write now, so a value posted through /api/states before we were
        # added is replaced by this entity's own state.
        self.async_write_ha_state()

    @callback
    def set_level(self, level: int) -> None:
        self._attr_native_value = level
        if self.hass is not None and self.entity_id and self.platform is not None:
            self.async_write_ha_state()
