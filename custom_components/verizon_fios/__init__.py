"""Verizon FiOS Router Integration."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import VerizonRouterCoordinator
from .extenders import async_migrate_extender_ids

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Verizon FiOS Router from a config entry."""
    coordinator = VerizonRouterCoordinator(hass, entry)

    await coordinator.async_config_entry_first_refresh()

    # Before the platforms create entities: move extender entities from
    # position-based IDs (pre-1.4.0) to MAC-based IDs, keeping their history.
    topology = (coordinator.data or {}).get("topology") or {}
    async_migrate_extender_ids(hass, entry, topology.get("nodes") or [])

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Reload the entry whenever the user saves new options so the coordinator
    # picks up the updated URL / credentials immediately.
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_options_update))

    return True


async def _async_reload_on_options_update(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok