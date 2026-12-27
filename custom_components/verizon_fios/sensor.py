"""Sensor platform for Verizon FiOS Router."""

import logging

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import VerizonConfigEntry, VerizonRouterCoordinator
from .entity import VerizonEntity
from .processing import enabled_by_default, entity_category

_LOGGER = logging.getLogger(__name__)

# Sensors read the coordinator's data and never poll on their own.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VerizonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Verizon FiOS Router sensors."""
    coordinator = entry.runtime_data

    known_ids: set[str] = set()

    @callback
    def _add_new_sensors() -> None:
        """Add a sensor for every ID that hasn't been seen since setup."""
        new_ids = coordinator.processed_data.keys() - known_ids
        if not new_ids:
            return
        known_ids.update(new_ids)
        async_add_entities(
            VerizonRouterSensor(
                coordinator,
                entry,
                sensor_id,
                sensor_data.get("name"),
                sensor_data.get("unit"),
                sensor_data.get("device_class"),
                sensor_data.get("icon"),
                sensor_data.get("device_key"),
                sensor_data.get("state_class"),
            )
            for sensor_id, sensor_data in coordinator.processed_data.items()
            if sensor_id in new_ids
        )

    _add_new_sensors()
    # An extender or band can appear after setup
    entry.async_on_unload(coordinator.async_add_listener(_add_new_sensors))


class VerizonRouterSensor(VerizonEntity, SensorEntity):
    """Representation of a Verizon Router sensor."""

    def __init__(
        self,
        coordinator: VerizonRouterCoordinator,
        entry: VerizonConfigEntry,
        sensor_id: str,
        name: str,
        unit: str | None,
        device_class: str | None,
        icon: str | None,
        device_key: str,
        state_class: SensorStateClass | None = None,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, entry, device_key)
        self._sensor_id = sensor_id
        self._attr_name = name
        self._attr_unique_id = f"verizon_fios_{entry.entry_id}_{sensor_id}"
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_icon = icon
        self._attr_state_class = state_class
        self._attr_entity_category = entity_category(sensor_id)
        # Only applies when the entity is first registered
        self._attr_entity_registry_enabled_default = enabled_by_default(sensor_id)

    @property
    def available(self) -> bool:
        """Unavailable when the latest update no longer has this sensor's value.

        For example an extender that went offline, or a band with no data.
        """
        return super().available and self._sensor_id in self.coordinator.processed_data

    @property
    def native_value(self):
        """Return the state of the sensor."""
        sensor_data = self.coordinator.processed_data.get(self._sensor_id, {})
        return sensor_data.get("value")

    @property
    def extra_state_attributes(self):
        """Return extra state attributes."""
        sensor_data = self.coordinator.processed_data.get(self._sensor_id, {})
        return sensor_data.get("attributes")
