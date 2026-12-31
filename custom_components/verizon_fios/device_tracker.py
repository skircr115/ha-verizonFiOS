"""Device tracker platform for Verizon FiOS Router."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import ScannerEntity
from homeassistant.const import (
    STATE_NOT_HOME,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_TRACKED_DEVICES
from .coordinator import VerizonConfigEntry
from .network_devices import NetworkDevice
from .tracking import VerizonTrackerCoordinator

# Trackers read the coordinator's data and never poll on their own.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VerizonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up a tracker for each device chosen in the options."""
    _async_remove_untracked(hass, entry)
    tracker = entry.runtime_data.tracker
    if tracker is not None:
        async_add_entities(VerizonDeviceTracker(tracker, mac) for mac in tracker.tracked)


@callback
def _async_remove_untracked(hass: HomeAssistant, entry: VerizonConfigEntry) -> None:
    """Remove the trackers of devices that are no longer chosen."""
    tracked = entry.options.get(CONF_TRACKED_DEVICES, [])
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if entity.domain != Platform.DEVICE_TRACKER or entity.unique_id in tracked:
            continue
        ent_reg.async_remove(entity.entity_id)
        if entity.device_id:
            # Home Assistant linked the tracker to a device it already knew
            dev_reg.async_update_device(
                entity.device_id, remove_config_entry_id=entry.entry_id
            )


class VerizonDeviceTracker(
    CoordinatorEntity[VerizonTrackerCoordinator], ScannerEntity, RestoreEntity
):
    """Whether one network device is connected to the router."""

    def __init__(self, coordinator: VerizonTrackerCoordinator, mac: str) -> None:
        """Initialize the tracker."""
        super().__init__(coordinator)
        # Also the unique ID, so IP and hostname changes don't matter
        self._attr_mac_address = mac
        self._mac = mac
        self._last_device = NetworkDevice(mac=mac, connected=False)
        self._read_device()

    def _read_device(self) -> None:
        # A device the router has dropped keeps its last known details
        self._last_device = self.coordinator.data.get(self._mac, self._last_device)
        self._attr_name = self._last_device.label
        self._attr_ip_address = self._last_device.ip_address
        self._attr_hostname = self._last_device.hostname

    async def async_added_to_hass(self) -> None:
        """Continue from the state before a restart or reload.

        Otherwise a sleeping phone would go away and come home again each time.
        """
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state not in (
            STATE_NOT_HOME,
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            self.coordinator.async_assume_home(self._mac)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Use the new device list."""
        self._read_device()
        super()._handle_coordinator_update()

    @property
    def entity_registry_enabled_default(self) -> bool:
        """Return True: the user chose to track this device."""
        return True

    @property
    def is_connected(self) -> bool:
        """Return True while the device is home."""
        return self.coordinator.is_home(self._mac)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the details the base class has no attribute for."""
        return {
            "manufacturer": self._last_device.manufacturer,
            "device_type": self._last_device.device_type,
            "model": self._last_device.model,
            "operating_system": self._last_device.operating_system,
            "last_active": self._last_device.last_active,
        }
