"""Missing router fields must not become sensors that read a fake 0."""

from __future__ import annotations

import pytest

from custom_components.verizon_fios.processing import _to_int, process_router_data

EXT = "extender_aaaaaaaaaa02"  # extenders are keyed by MAC

FULL_ROUTER = {
    "uptime": "90000",
    "cpuU": "10",
    "cpuS": "5",
    "cpuI": "85",
    "cpuT": "61",
    "memT": "1048576",
    "memU": "524288",
    "memF": "524288",
    "sta_num": "12",
    "sw_ver": "3.6.0.5",
    "device_mac": "AA:AA:AA:AA:AA:01",
}
FULL_EXTENDER = {
    "uptime": "3600",
    "sta_num": "3",
    "device_mac": "AA:AA:AA:AA:AA:02",
    "connect_rssi": "-45dBm",
    "linkrate": "866 Mbps",
    "connect_type": "5G",
}


def _sensors(*nodes: dict) -> dict[str, dict]:
    return process_router_data({"topology": {"nodes": list(nodes)}})


def test_full_node_values_are_unchanged() -> None:
    """A router that reports everything gets the same values as before."""
    s = _sensors(FULL_ROUTER, FULL_EXTENDER)
    expected = {
        "router_uptime_hours": 25,
        "router_uptime_days": 1.0,
        "router_cpu_usage": 15,
        "router_cpu_user": 10,
        "router_cpu_system": 5,
        "router_cpu_idle": 85,
        "router_temperature": 61,
        "router_memory_usage_pct": 50.0,
        "router_memory_used_mb": 512.0,
        "router_memory_free_mb": 512.0,
        "router_memory_total_mb": 1024.0,
        "router_connected_devices": 12,
        "router_total_connected_devices": 15,
        f"{EXT}_signal": -45,
        f"{EXT}_link_rate": 866,
        f"{EXT}_connected_devices": 3,
    }
    for key, value in expected.items():
        assert s[key]["value"] == value, key


def test_missing_fields_create_no_sensor() -> None:
    """An extender without CPU, memory or temperature gets no such sensors."""
    s = _sensors(FULL_ROUTER, {"device_mac": "AA:AA:AA:AA:AA:02", "sta_num": "2"})
    for suffix in (
        "uptime_hours",
        "cpu_usage",
        "cpu_user",
        "cpu_idle",
        "temperature",
        "memory_usage_pct",
        "memory_used_mb",
        "memory_total_mb",
        "signal",
        "link_rate",
    ):
        assert f"{EXT}_{suffix}" not in s, suffix
    assert s[f"{EXT}_connected_devices"]["value"] == 2
    assert s["router_total_connected_devices"]["value"] == 14


@pytest.mark.parametrize("bad", ["", "N/A", "--", None, [], {}])
def test_non_numeric_values_are_skipped_not_fatal(bad) -> None:
    """One odd value must not break processing of every other sensor."""
    node = {**FULL_ROUTER, "cpuT": bad, "memT": bad}
    s = _sensors(node, {**FULL_EXTENDER, "connect_rssi": bad, "linkrate": bad})
    assert "router_temperature" not in s
    assert "router_memory_total_mb" not in s
    assert "router_memory_usage_pct" not in s
    assert f"{EXT}_signal" not in s
    assert f"{EXT}_link_rate" not in s
    assert s["router_cpu_usage"]["value"] == 15


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("42", 42),
        (42, 42),
        (41.7, 41),
        ("-45dBm", -45),
        ("-45 dBm", -45),
        ("866 Mbps", 866),
        ("12.5", 12),
        ("0", 0),
        ("", None),
        ("abc", None),
        (None, None),
        (True, None),
    ],
)
def test_to_int(raw, expected) -> None:
    assert _to_int(raw) == expected
