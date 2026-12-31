"""Verizon FiOS Router Integration."""

import logging

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant

from .const import CONF_ROUTER_URL, CONF_TRACKED_DEVICES, DOMAIN
from .coordinator import VerizonConfigEntry, VerizonRouterCoordinator
from .extenders import async_migrate_extender_ids
from .network_devices import parse_network_devices
from .tracking import VerizonTrackerCoordinator
from .verizon_api import router_id_from_data

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.DEVICE_TRACKER, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: VerizonConfigEntry) -> bool:
    """Set up Verizon FiOS Router from a config entry."""
    coordinator = VerizonRouterCoordinator(hass, entry)

    await coordinator.async_config_entry_first_refresh()

    # Before the platforms create entities: move extender entities from
    # position-based IDs (pre-1.4.0) to MAC-based IDs, keeping their history.
    topology = (coordinator.data or {}).get("topology") or {}
    async_migrate_extender_ids(hass, entry, topology.get("nodes") or [])

    entry.runtime_data = coordinator

    _async_use_router_id(hass, entry, coordinator.data)

    if entry.options.get(CONF_TRACKED_DEVICES):
        coordinator.tracker = VerizonTrackerCoordinator(
            hass, entry, coordinator.api, parse_network_devices(coordinator.data)
        )
        # Doesn't raise: if this fails, only the trackers are unavailable
        await coordinator.tracker.async_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Reload the entry whenever the user saves new options so the coordinator
    # picks up the new poll interval immediately.
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_options_update))

    return True


def _async_use_router_id(
    hass: HomeAssistant, entry: VerizonConfigEntry, data: dict | None
) -> None:
    """Key the config entry on the router's MAC instead of its URL.

    Entries created before v1.4.0 use the router URL as their unique ID, so
    the same router at a new IP address could be added twice. Entity unique
    IDs are built from the entry ID, so changing this renames nothing.
    """
    router_id = router_id_from_data(data)
    if not router_id or entry.unique_id == router_id:
        return
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id != entry.entry_id and other.unique_id == router_id:
            _LOGGER.warning(
                "Another Verizon FiOS entry already uses this router; "
                "remove the duplicate entry"
            )
            return
    hass.config_entries.async_update_entry(entry, unique_id=router_id)


async def _async_reload_on_options_update(
    hass: HomeAssistant, entry: VerizonConfigEntry
) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: VerizonConfigEntry) -> bool:
    """Migrate an old config entry.

    1.1 -> 1.2: before v1.5.0, Configure saved the router URL and credentials
    in the entry's options, where they overrode the entry data. Move them
    into the data, so options hold only the poll interval.
    """
    if entry.version > 1:
        # Downgraded from a future version
        return False

    if entry.version == 1 and entry.minor_version < 2:
        connection_keys = (CONF_ROUTER_URL, CONF_USERNAME, CONF_PASSWORD)
        data = {**entry.data}
        options = {**entry.options}
        for key in connection_keys:
            if key in options:
                data[key] = options.pop(key)
        hass.config_entries.async_update_entry(
            entry, data=data, options=options, minor_version=2
        )
        _LOGGER.debug("Migrated config entry to version 1.2")

    return True


async def async_unload_entry(hass: HomeAssistant, entry: VerizonConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
