"""Diagnostics support for the Verizon FiOS Router integration.

Router data is never copied into the report. Values such as SSIDs, device
names, MAC and IP addresses, tokens and the MoCA settings under
``net_connections`` (which include MoCA passwords) must not leave Home
Assistant, and a redaction list can only protect the keys it knows about.
Instead the report contains only counts, the model, versions and the *names*
of the fields the router returned, which is enough to debug parsing problems.
The config entry itself is redacted with ``async_redact_data``.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlparse

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.loader import async_get_integration

from .const import CONF_ROUTER_URL, CONF_TRACKED_DEVICES, DOMAIN

# The tracked devices are MAC addresses
TO_REDACT = {CONF_PASSWORD, CONF_USERNAME, CONF_ROUTER_URL, CONF_TRACKED_DEVICES}

_MAX_RECORDS = 500
# Plain identifier-style field names only. This keeps out anything that is
# really data used as a key, such as a MAC address.
_FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
_HEX_12 = re.compile(r"^[0-9A-Fa-f]{12}$")
_MODEL = re.compile(r"^[A-Za-z0-9._ -]{1,40}$")

_MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b")
# Anything that might be an IPv6 address; validated before it is replaced.
_IPV6_CANDIDATE = re.compile(r"(?<![0-9A-Fa-f:])[0-9A-Fa-f:]{3,}(?![0-9A-Fa-f:])")
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _records(value: Any, key: str) -> list[Any]:
    """Return the record list from a parsed router value.

    The router wraps its lists, e.g. ``{"known_devices": [...]}`` and
    ``{"stations": [...]}``, which is the shape ``sensor.py`` reads. A bare
    list is accepted too.
    """
    if isinstance(value, dict):
        return _as_list(value.get(key))
    return _as_list(value)


def _field_names(records: list[Any]) -> list[str]:
    """Return the sorted union of safe field names used by the records."""
    names: set[str] = set()
    for record in records[:_MAX_RECORDS]:
        if not isinstance(record, dict):
            continue
        for key in record:
            if (
                isinstance(key, str)
                and _FIELD_NAME.match(key)
                and not _HEX_12.match(key)
            ):
                names.add(key)
    return sorted(names)


def _scrub_ipv6(match: re.Match[str]) -> str:
    try:
        ipaddress.IPv6Address(match.group(0))
    except ValueError:
        return match.group(0)
    return "<ip>"


def _scrub(text: str, router_url: str | None) -> str:
    """Remove the router address and any MAC or IP address from a message."""
    if router_url:
        parsed = urlparse(router_url)
        for token in (router_url, parsed.netloc, parsed.hostname):
            if token:
                text = text.replace(token, "<router>")
    text = _MAC.sub("<mac>", text)
    text = _IPV6_CANDIDATE.sub(_scrub_ipv6, text)
    return _IPV4.sub("<ip>", text)


def _hardware_model(data: dict[str, Any]) -> str | None:
    model = data.get("hardware_model")
    if isinstance(model, str) and _MODEL.match(model):
        return model
    return None if model is None else "unrecognised"


def _coordinator_status(
    coordinator: DataUpdateCoordinator[Any], router_url: str | None
) -> dict[str, Any]:
    interval = coordinator.update_interval
    last_exception = getattr(coordinator, "last_exception", None)
    return {
        "last_update_success": coordinator.last_update_success,
        "update_interval_seconds": interval.total_seconds() if interval else None,
        "last_exception": (
            {
                "type": type(last_exception).__name__,
                "message": _scrub(str(last_exception), router_url),
            }
            if last_exception
            else None
        ),
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    integration = await async_get_integration(hass, DOMAIN)
    # Not set while the entry is not loaded
    coordinator = getattr(entry, "runtime_data", None)

    result: dict[str, Any] = {
        "integration_version": str(integration.version),
        "entry_state": entry.state.value,
        "config_entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "note": (
            "Values from the router (SSIDs, device names, MAC/IP addresses, "
            "tokens, MoCA settings) are intentionally not included."
        ),
    }

    if coordinator is None:
        result["coordinator"] = None
        return result

    router_url = entry.data.get(CONF_ROUTER_URL)
    data = coordinator.data if isinstance(coordinator.data, dict) else {}

    topology = data.get("topology")
    nodes = _as_list(topology.get("nodes")) if isinstance(topology, dict) else []
    devices = _records(data.get("known_devices"), "known_devices")
    stations = _records(data.get("station_info"), "stations")

    result["coordinator"] = _coordinator_status(coordinator, router_url)
    tracker = coordinator.tracker
    result["tracker"] = (
        _coordinator_status(tracker, router_url)
        | {
            "tracked_devices": len(tracker.tracked),
            "found_in_device_list": sum(mac in tracker.data for mac in tracker.tracked),
        }
        if tracker
        else None
    )
    result["router"] = {
        "hardware_model": _hardware_model(data),
        "extender_count": max(len(nodes) - 1, 0),
    }
    result["parse_status"] = {
        "topology": {"present": bool(nodes), "nodes": len(nodes)},
        "known_devices": {"present": bool(devices), "count": len(devices)},
        "station_info": {"present": bool(stations), "count": len(stations)},
    }
    result["field_names"] = {
        "node": _field_names(nodes),
        "known_device": _field_names(devices),
        "station": _field_names(stations),
    }
    return result
