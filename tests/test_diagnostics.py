"""Issue #36: diagnostics must be useful and must never leak router secrets."""

from __future__ import annotations

import json

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from custom_components.verizon_fios import diagnostics as diag
from custom_components.verizon_fios.const import DOMAIN

PASSWORD = "SENTINEL_PASSWORD"
USERNAME = "SENTINEL_USER"
SECRETS = [
    PASSWORD,
    USERNAME,
    "SENTINEL_ROUTER_NAME",
    "SENTINEL_SSID_24",
    "SENTINEL_SSID_5",
    "SENTINEL_MOCA_PW",
    "SENTINEL_TOKEN",
    "SENTINEL_DEVICE_1",
    "SENTINEL_DEVICE_2",
    "SENTINEL_VENDOR",
    "DE:AD:BE:EF:00:01",
    "DE:AD:BE:EF:00:02",
    "DE:AD:BE:EF:00:10",
    "10.99.88.77",
    "10.99.88.78",
    "203.0.113.77",
]

NODES = [
    {
        "uptime": "7200",
        "cpuU": "10",
        "cpuS": "2",
        "cpuI": "88",
        "device_mac": "DE:AD:BE:EF:00:01",
        "essid_2g": "SENTINEL_SSID_24",
        "essid_5g": "SENTINEL_SSID_5",
        "wan_ip": "203.0.113.77",
        "token": "SENTINEL_TOKEN",
        "net_connections": {"moca": {"password": "SENTINEL_MOCA_PW"}},
    },
    {"device_mac": "DE:AD:BE:EF:00:02", "essid_2g": "SENTINEL_SSID_24"},
]
DEVICES = [
    {
        "name": "SENTINEL_DEVICE_1",
        "mac": "DE:AD:BE:EF:00:10",
        "ip": "10.99.88.77",
        "mac_vendor": "SENTINEL_VENDOR",
        "activity": 1,
        "dev_class": "Phone",
        "device_os": "iOS",
    },
    {
        "name": "SENTINEL_DEVICE_2",
        "mac": "DE:AD:BE:EF:00:11",
        "ip": "10.99.88.78",
        "mac_vendor": "SENTINEL_VENDOR",
        "activity": 0,
    },
]
# The router wraps both lists in an object; sensor.py reads them this way.
STATIONS = [
    {
        "mac": "DE:AD:BE:EF:00:10",
        "parent_mac": "DE:AD:BE:EF:00:01",
        "connect_type": "5G",
        "signal_strength": "-50",
        "ssid": "SENTINEL_SSID_5",
    },
]
BASIC_SECRET_JS = (
    "addROD(\"router_name\", 'SENTINEL_ROUTER_NAME');\n"
    "addROD(\"hardware_model\", 'CR1000A');\n"
    f'addROD("dump_toplogy_map_info", {{"nodes": {json.dumps(NODES)}}});\n'
    f'addROD("known_device_list", {json.dumps({"known_devices": DEVICES})});\n'
    f'addROD("dump_toplogy_station_info", {json.dumps({"stations": STATIONS})});\n'
)


def make_entry(url: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": url, "username": USERNAME, "password": PASSWORD},
        unique_id=url,
    )


async def setup_entry(hass: HomeAssistant, fake_router) -> MockConfigEntry:
    fake_router.basic_js = BASIC_SECRET_JS
    entry = make_entry(fake_router.url)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    return entry


async def test_download_is_useful_and_leaks_nothing(
    hass: HomeAssistant, hass_client, fake_router, caplog
) -> None:
    """The real download path (HTTP) with realistic data full of secrets."""
    entry = await setup_entry(hass, fake_router)

    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    text = json.dumps(result)
    for secret in SECRETS:
        assert secret not in text, f"leaked {secret!r}"
    assert fake_router.url not in text
    assert "127.0.0.1" not in text
    assert "Error while setting up" not in caplog.text

    # redacted by async_redact_data, not dropped
    assert result["config_entry"]["data"] == {
        "router_url": "**REDACTED**",
        "username": "**REDACTED**",
        "password": "**REDACTED**",
    }
    # still useful
    assert result["integration_version"]
    assert result["router"] == {"hardware_model": "CR1000A", "extender_count": 1}
    assert result["coordinator"]["last_update_success"] is True
    assert result["coordinator"]["update_interval_seconds"] == 4 * 3600
    assert result["parse_status"]["known_devices"] == {"present": True, "count": 2}
    assert result["parse_status"]["topology"] == {"present": True, "nodes": 2}
    assert result["parse_status"]["station_info"] == {"present": True, "count": 1}
    assert "cpuU" in result["field_names"]["node"]
    assert "mac_vendor" in result["field_names"]["known_device"]
    assert "parent_mac" in result["field_names"]["station"]


async def test_adversarial_data_cannot_leak(hass: HomeAssistant, fake_router) -> None:
    """Secrets in unexpected places, odd types and MAC-like keys."""
    entry = await setup_entry(hass, fake_router)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.data = {
        "router_name": "SENTINEL_ROUTER_NAME",
        "hardware_model": "CR1000A; SENTINEL_TOKEN",  # not a clean model string
        "topology": {
            "nodes": NODES,
            "net_connections": {"moca_password": "SENTINEL_MOCA_PW"},
        },
        "known_devices": {
            "known_devices": DEVICES
            + ["SENTINEL_DEVICE_1", None, {"DE:AD:BE:EF:00:99": "SENTINEL_TOKEN"}],
            "SENTINEL_TOKEN": "SENTINEL_DEVICE_2",
        },
        "station_info": {
            "stations": [
                {
                    "mac": "DE:AD:BE:EF:00:10",
                    "ssid": "SENTINEL_SSID_24",
                    "aabbccddeeff": 1,
                }
            ]
        },
        "extra": {"wan": {"password": "SENTINEL_MOCA_PW", "ip": "203.0.113.77"}},
    }

    result = await diag.async_get_config_entry_diagnostics(hass, entry)

    text = json.dumps(result)
    for secret in SECRETS:
        assert secret not in text, f"leaked {secret!r}"
    assert result["router"]["hardware_model"] == "unrecognised"
    assert "DE:AD:BE:EF:00:99" not in result["field_names"]["known_device"]
    assert "aabbccddeeff" not in result["field_names"]["station"]
    assert "ssid" in result["field_names"]["station"]


async def test_failed_update_is_reported_without_the_router_address(
    hass: HomeAssistant, fake_router
) -> None:
    entry = await setup_entry(hass, fake_router)
    coordinator = hass.data[DOMAIN][entry.entry_id]

    fake_router.basic_status = 500
    await coordinator.async_refresh()
    result = await diag.async_get_config_entry_diagnostics(hass, entry)

    assert result["coordinator"]["last_update_success"] is False
    assert result["coordinator"]["last_exception"]["type"] == "UpdateFailed"
    assert "cgi_basic.js" in result["coordinator"]["last_exception"]["message"]
    assert "127.0.0.1" not in json.dumps(result)


async def test_entry_that_is_not_loaded(hass: HomeAssistant, fake_router) -> None:
    """Diagnostics still work (config only) when the entry isn't running."""
    entry = make_entry(fake_router.url)
    entry.add_to_hass(hass)

    result = await diag.async_get_config_entry_diagnostics(hass, entry)

    assert result["coordinator"] is None
    assert result["config_entry"]["data"]["password"] == "**REDACTED**"
    assert PASSWORD not in json.dumps(result)


def test_scrub_removes_router_address_macs_and_ips() -> None:
    message = (
        "Cannot connect to host 192.168.1.1:443 (https://192.168.1.1) "
        "for AA:BB:CC:DD:EE:FF at fe80::1ff:fe23:4567:890a"
    )
    scrubbed = diag._scrub(message, "https://192.168.1.1")
    assert "192.168.1.1" not in scrubbed
    assert "AA:BB:CC:DD:EE:FF" not in scrubbed
    assert "fe80" not in scrubbed
    assert "Cannot connect to host" in scrubbed


@pytest.mark.parametrize(
    "address",
    ["::1", "2001:db8::1", "fe80::1ff:fe23:4567:890a", "2001:db8:0:0:0:0:0:2"],
)
def test_scrub_handles_ipv6_forms(address: str) -> None:
    assert address not in diag._scrub(f"unreachable {address}.", None)


@pytest.mark.parametrize("text", ["at 10:15:30 today", "HTTP 500", "ratio 1:2:3"])
def test_scrub_leaves_ordinary_text_alone(text: str) -> None:
    assert diag._scrub(text, None) == text


@pytest.mark.parametrize("value", [None, "x", 5, {}])
def test_garbage_in_topology_is_tolerated(value) -> None:
    assert diag._as_list(value) == []
    assert diag._field_names([value]) == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"known_devices": [{"a": 1}, {"b": 2}]}, 2),  # router shape
        ([{"a": 1}], 1),  # bare list
        ({"known_devices": "x"}, 0),
        ({"other": [1, 2]}, 0),
        (None, 0),
    ],
)
def test_records_unwraps_router_lists(value, expected: int) -> None:
    assert len(diag._records(value, "known_devices")) == expected


async def test_options_with_credentials_are_redacted(
    hass: HomeAssistant, fake_router
) -> None:
    entry = make_entry(fake_router.url)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry,
        options={
            "router_url": "https://10.0.0.1",
            "username": "other",
            "password": "OTHERPASS",
            "update_interval": 15,
        },
    )
    result = await diag.async_get_config_entry_diagnostics(hass, entry)
    options = result["config_entry"]["options"]
    assert options["password"] == "**REDACTED**"
    assert options["router_url"] == "**REDACTED**"
    assert options["username"] == "**REDACTED**"
    assert options["update_interval"] == 15  # harmless setting kept
    assert "OTHERPASS" not in json.dumps(result)
