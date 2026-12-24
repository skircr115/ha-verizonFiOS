"""Base entity for Verizon FiOS Router."""

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import VerizonConfigEntry, VerizonRouterCoordinator
from .extenders import find_extender


class VerizonEntity(CoordinatorEntity[VerizonRouterCoordinator]):
    """An entity on the router or one of its extenders."""

    # Entity names are relative to their device ("CPU Usage" on the router
    # device shows as "<router name> CPU Usage").
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: VerizonRouterCoordinator,
        entry: VerizonConfigEntry,
        device_key: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._entry = entry
        self._device_key = device_key

    def _get_router_device_id(self) -> str | None:
        """Resolve the router's device registry ID for linking extenders.

        HA has deprecated the ``via_device`` DeviceInfo key (an identifiers
        tuple) in favor of ``via_device_id`` (the resolved registry ID), and
        separately deprecated looking that id up via
        ``device_registry.async_get_device(identifiers=...)`` — identifiers
        are no longer guaranteed unique across config entries. The
        replacement, ``async_get_device_id_by_identifier``, is scoped to a
        single config entry and raises ``ValueError`` if the device doesn't
        exist yet, so we catch that and return None. Callers should omit the
        link in that case rather than fail — HA will re-link on the next
        refresh once the router device exists.
        """
        try:
            return dr.async_get_device_id_by_identifier(
                self.hass,
                (DOMAIN, self._entry.entry_id),
                config_entry_id=self._entry.entry_id,
            )
        except ValueError:
            return None

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info for this sensor."""
        # Get device info from coordinator data
        topology = self.coordinator.data.get("topology", {})
        router_model = self.coordinator.data.get("hardware_model", "CR1000A")
        router_name = self.coordinator.data.get("router_name", "Verizon Router")

        if self._device_key == "router":
            return DeviceInfo(
                identifiers={(DOMAIN, self._entry.entry_id)},
                name=router_name,
                manufacturer="Verizon",
                model=router_model,
                sw_version=(
                    topology.get("nodes", [{}])[0].get("sw_ver")
                    if topology and "nodes" in topology
                    else None
                ),
            )

        # Extender device: found by its key (MAC-based, or position as a
        # fallback), not by assuming the router lists nodes in a fixed order.
        identifiers = {(DOMAIN, f"{self._entry.entry_id}_{self._device_key}")}
        found = (
            find_extender(topology["nodes"], self._device_key)
            if topology and "nodes" in topology
            else None
        )
        if found is not None:
            index, node = found
            return DeviceInfo(
                identifiers=identifiers,
                name=node.get("device_name", f"Extender {index}"),
                manufacturer="Verizon",
                model=node.get("model_name", "CE1000A"),
                sw_version=node.get("sw_ver"),
                via_device_id=self._get_router_device_id(),
            )

        # Fallback: the extender isn't in the current topology
        return DeviceInfo(
            identifiers=identifiers,
            name="Verizon Extender",
            manufacturer="Verizon",
            model="CE1000A",
            via_device_id=self._get_router_device_id(),
        )
