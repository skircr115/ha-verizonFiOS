"""The network devices (phones, TVs, ...) in the router's device lists.

``known_device_list`` is the router's own list of every device it knows, with
names, vendors and an ``activity`` flag. ``dump_toplogy_station_info`` lists
what is connected to each node right now. A device that is only in the second
list still counts, which happens when the router isn't the DHCP server.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .extenders import normalize_mac

_EMPTY = {"", "(null)", "null"}


@dataclass(frozen=True, slots=True)
class NetworkDevice:
    """One device on the network."""

    mac: str  # aa:bb:cc:dd:ee:ff
    connected: bool
    name: str | None = None
    hostname: str | None = None
    ip_address: str | None = None
    manufacturer: str | None = None
    device_type: str | None = None
    model: str | None = None
    operating_system: str | None = None
    last_active: str | None = None

    @property
    def label(self) -> str:
        """Return the best name for the device."""
        return self.name or self.hostname or self.mac


def _text(value: Any) -> str | None:
    """Return a trimmed string, or None for the router's empty values."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return None if value.lower() in _EMPTY else value


def _hostname(value: Any, mac: str) -> str | None:
    """Return a hostname, or None for the router's "unknown_<MAC>" filler."""
    hostname = _text(value)
    if hostname and normalize_mac(hostname[-17:]) == mac:
        return None
    return hostname


def _records(value: Any, key: str) -> list[dict[str, Any]]:
    records = value.get(key) if isinstance(value, dict) else None
    return [r for r in records if isinstance(r, dict)] if records else []


def parse_network_devices(data: dict[str, Any] | None) -> dict[str, NetworkDevice]:
    """Return every device in parsed router data, keyed by MAC address."""
    data = data or {}
    # The router and its extenders have devices of their own already
    own_macs = {
        normalize_mac(node.get(key))
        for node in _records(data.get("topology"), "nodes")
        for key in ("device_mac", "eth_mac")
    }
    devices: dict[str, NetworkDevice] = {}

    for record in _records(data.get("known_devices"), "known_devices"):
        mac = normalize_mac(record.get("mac"))
        if not mac or mac in own_macs:
            continue
        address = format_mac(mac)
        devices[address] = NetworkDevice(
            mac=address,
            connected=str(record.get("activity")) == "1",
            name=_text(record.get("name")),
            hostname=_hostname(record.get("hostname"), mac),
            ip_address=_text(record.get("ip")),
            manufacturer=_text(record.get("mac_vendor")),
            device_type=_text(record.get("dev_class")),
            model=_text(record.get("device_model")),
            operating_system=_text(record.get("device_os")),
            last_active=_text(record.get("time_last_active")),
        )

    for record in _records(data.get("station_info"), "stations"):
        mac = normalize_mac(record.get("station_mac"))
        if not mac or mac in own_macs or format_mac(mac) in devices:
            continue
        address = format_mac(mac)
        devices[address] = NetworkDevice(
            mac=address,
            connected=str(record.get("online")) == "1",
            hostname=_hostname(record.get("station_name"), mac),
            ip_address=_text(record.get("station_ip")),
        )
    return devices


def format_mac(mac: str) -> str:
    """Return 12 hex digits as aa:bb:cc:dd:ee:ff."""
    return ":".join(mac[i : i + 2] for i in range(0, 12, 2))
