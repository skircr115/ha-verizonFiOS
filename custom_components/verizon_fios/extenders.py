"""Stable identity for mesh extenders.

Extenders are keyed by their MAC address (``extender_<12 hex digits>``), so an
extender keeps its entities, history and device when the router lists its
nodes in a different order or an extender drops off. An extender without a
usable MAC falls back to its position in the topology (``extender_<n>``),
which is what every extender used before v1.4.0.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

_MAC_HEX = re.compile(r"^[0-9a-f]{12}$")
_LEGACY_SUFFIX = re.compile(r"^extender_(\d{1,3})_(.+)$")
_LEGACY_DEVICE = re.compile(r"^extender_(\d{1,3})$")


def normalize_mac(value: Any) -> str | None:
    """Return a MAC as 12 lowercase hex digits, or None if it isn't one."""
    if not isinstance(value, str):
        return None
    mac = value.strip().lower().replace(":", "").replace("-", "").replace(".", "")
    return mac if _MAC_HEX.match(mac) else None


def extender_key(node: dict[str, Any], index: int) -> str:
    """Return the device key for the extender at ``nodes[index]``."""
    mac = normalize_mac(node.get("device_mac"))
    return f"extender_{mac}" if mac else f"extender_{index}"


def iter_extenders(nodes: list[dict[str, Any]]):
    """Yield ``(index, key, node)`` for every extender node."""
    for index, node in enumerate(nodes[1:], 1):
        if isinstance(node, dict):
            yield index, extender_key(node, index), node


def find_extender(
    nodes: list[dict[str, Any]], device_key: str
) -> tuple[int, dict[str, Any]] | None:
    """Return ``(index, node)`` for the extender with this device key."""
    for index, key, node in iter_extenders(nodes):
        if key == device_key:
            return index, node
    return None


@callback
def async_migrate_extender_ids(
    hass: HomeAssistant, entry: ConfigEntry, nodes: list[dict[str, Any]]
) -> int:
    """Move position-keyed extender entities and devices to MAC keys.

    Runs on every setup and is idempotent: it only touches registry entries
    that still use the old ``extender_<n>`` form, and maps each position to
    the extender currently at that position. Returns the number of entities
    moved.
    """
    new_keys = {
        index: key
        for index, key, _node in iter_extenders(nodes)
        if key != f"extender_{index}"
    }
    if not new_keys:
        return 0

    prefix = f"verizon_fios_{entry.entry_id}_"
    ent_reg = er.async_get(hass)
    moved = 0
    for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if not entity.unique_id.startswith(prefix):
            continue
        match = _LEGACY_SUFFIX.match(entity.unique_id[len(prefix) :])
        if not match or int(match.group(1)) not in new_keys:
            continue
        new_unique_id = f"{prefix}{new_keys[int(match.group(1))]}_{match.group(2)}"
        if ent_reg.async_get_entity_id(entity.domain, entity.platform, new_unique_id):
            continue
        ent_reg.async_update_entity(entity.entity_id, new_unique_id=new_unique_id)
        moved += 1

    dev_reg = dr.async_get(hass)
    device_prefix = f"{entry.entry_id}_"
    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        new_identifiers = set()
        changed = False
        for domain, identifier in device.identifiers:
            match = (
                _LEGACY_DEVICE.match(identifier[len(device_prefix) :])
                if domain == DOMAIN and identifier.startswith(device_prefix)
                else None
            )
            if match and int(match.group(1)) in new_keys:
                new_id = (DOMAIN, f"{device_prefix}{new_keys[int(match.group(1))]}")
                if (
                    dev_reg.async_get_device_by_identifier(new_id, entry.entry_id)
                    is None
                ):
                    new_identifiers.add(new_id)
                    changed = True
                    continue
            new_identifiers.add((domain, identifier))
        if changed:
            dev_reg.async_update_device(device.id, new_identifiers=new_identifiers)

    if moved:
        _LOGGER.info("Moved %d extender entities to MAC-based IDs", moved)
    return moved
