"""Extenders are identified by MAC, not by their position in the topology."""

from __future__ import annotations

import json

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.extenders import extender_key, normalize_mac
from custom_components.verizon_fios.sensor import _process_router_data

ROUTER = {"device_mac": "AA:AA:AA:AA:AA:01", "sta_num": "10", "cpuU": "1", "cpuS": "1"}
EXT_A = {
    "device_mac": "AA:AA:AA:AA:AA:0A",
    "device_name": "Upstairs",
    "sta_num": "3",
    "connect_rssi": "-40dBm",
}
EXT_B = {
    "device_mac": "AA:AA:AA:AA:AA:0B",
    "device_name": "Garage",
    "sta_num": "7",
    "connect_rssi": "-70dBm",
}
KEY_A = "extender_aaaaaaaaaa0a"
KEY_B = "extender_aaaaaaaaaa0b"


def _basic_js(*nodes: dict) -> str:
    return (
        "addROD(\"router_name\", 'TestRouter');\n"
        "addROD(\"hardware_model\", 'CR1000A');\n"
        f'addROD("dump_toplogy_map_info", {json.dumps({"nodes": list(nodes)})});\n'
    )


# -- keys -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("AA:BB:CC:DD:EE:FF", "aabbccddeeff"),
        ("aa-bb-cc-dd-ee-ff", "aabbccddeeff"),
        ("aabb.ccdd.eeff", "aabbccddeeff"),
        ("AABBCCDDEEFF", "aabbccddeeff"),
        ("", None),
        ("not a mac", None),
        ("AA:BB:CC:DD:EE", None),
        (None, None),
        (12345, None),
    ],
)
def test_normalize_mac(raw, expected) -> None:
    assert normalize_mac(raw) == expected


def test_extender_without_mac_falls_back_to_position() -> None:
    assert extender_key({"device_mac": ""}, 2) == "extender_2"
    assert extender_key({}, 1) == "extender_1"
    assert extender_key(EXT_A, 1) == KEY_A


def test_sensor_ids_follow_the_extender_not_its_position() -> None:
    """Reordering the router's node list must not swap extender values."""
    first = _process_router_data({"topology": {"nodes": [ROUTER, EXT_A, EXT_B]}})
    swapped = _process_router_data({"topology": {"nodes": [ROUTER, EXT_B, EXT_A]}})
    for data in (first, swapped):
        assert data[f"{KEY_A}_connected_devices"]["value"] == 3
        assert data[f"{KEY_B}_connected_devices"]["value"] == 7
        assert data[f"{KEY_A}_signal"]["value"] == -40
        assert data[f"{KEY_B}_signal"]["value"] == -70
        assert data[f"{KEY_A}_name"]["value"] == "Upstairs"
    assert set(first) == set(swapped)


def test_station_band_sensors_use_the_mac_key() -> None:
    stations = {
        "stations": [
            {"parent_mac": EXT_B["device_mac"], "connect_type": "5G"},
            {"parent_mac": EXT_B["device_mac"], "connect_type": "5G"},
            {"parent_mac": EXT_A["device_mac"], "connect_type": "2.4G"},
        ]
    }
    data = _process_router_data(
        {"topology": {"nodes": [ROUTER, EXT_A, EXT_B]}, "station_info": stations}
    )
    assert data[f"{KEY_B}_devices_5g"]["value"] == 2
    assert data[f"{KEY_A}_devices_2g"]["value"] == 1


# -- migration from position-based IDs ---------------------------------------


def _entry(url: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": url, "username": "admin", "password": "pw"},
        unique_id=url,
    )


async def test_legacy_ids_are_migrated_keeping_entity_ids(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.basic_js = _basic_js(ROUTER, EXT_A, EXT_B)
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    eid = entry.entry_id

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    # Registry as v1.3.0 left it: extenders keyed by position
    old_device = dev_reg.async_get_or_create(
        config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_extender_2")}
    )
    old = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"verizon_fios_{eid}_extender_2_connected_devices",
        config_entry=entry,
        device_id=old_device.id,
        suggested_object_id="garage_connected_devices",
    )
    unrelated = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"verizon_fios_{eid}_router_cpu_usage",
        config_entry=entry,
        suggested_object_id="router_cpu_usage",
    )

    assert await hass.config_entries.async_setup(eid)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED

    migrated = ent_reg.async_get(old.entity_id)
    assert migrated is not None, "entity_id (and its history) must be kept"
    assert migrated.unique_id == f"verizon_fios_{eid}_{KEY_B}_connected_devices"
    assert ent_reg.async_get(unrelated.entity_id).unique_id == unrelated.unique_id
    # no second entity for the same sensor
    same = [
        e
        for e in er.async_entries_for_config_entry(ent_reg, eid)
        if e.unique_id.endswith(f"{KEY_B}_connected_devices")
    ]
    assert len(same) == 1
    # the device moved to the MAC identifier
    device = dev_reg.async_get(old_device.id)
    assert (DOMAIN, f"{eid}_{KEY_B}") in device.identifiers
    assert (DOMAIN, f"{eid}_extender_2") not in device.identifiers


async def test_migration_is_idempotent_and_skips_extenders_without_mac(
    hass: HomeAssistant, fake_router
) -> None:
    no_mac = {"device_mac": "", "sta_num": "1"}
    fake_router.basic_js = _basic_js(ROUTER, no_mac, EXT_B)
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    eid = entry.entry_id
    ent_reg = er.async_get(hass)
    keep = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"verizon_fios_{eid}_extender_1_connected_devices",
        config_entry=entry,
    )

    for _ in range(2):  # setup, unload, setup again
        assert await hass.config_entries.async_setup(eid)
        await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(eid)
        await hass.async_block_till_done()

    assert ent_reg.async_get(keep.entity_id).unique_id == keep.unique_id


async def test_device_migration_avoids_deprecated_registry_lookup(
    hass: HomeAssistant, fake_router, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HA deprecated DeviceRegistry.async_get_device (breaks in 2027.8.0)."""

    def _deprecated(*args, **kwargs):
        raise AssertionError("use async_get_device_by_identifier instead")

    monkeypatch.setattr(dr.DeviceRegistry, "async_get_device", _deprecated)

    fake_router.basic_js = _basic_js(ROUTER, EXT_A, EXT_B)
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    eid = entry.entry_id
    dev_reg = dr.async_get(hass)
    # extender_1 can move; extender_2's MAC identifier is already taken
    moving = dev_reg.async_get_or_create(
        config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_extender_1")}
    )
    stuck = dev_reg.async_get_or_create(
        config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_extender_2")}
    )
    dev_reg.async_get_or_create(
        config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_{KEY_B}")}
    )

    assert await hass.config_entries.async_setup(eid)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED

    assert dev_reg.async_get(moving.id).identifiers == {(DOMAIN, f"{eid}_{KEY_A}")}
    assert dev_reg.async_get(stuck.id).identifiers == {
        (DOMAIN, f"{eid}_extender_2")
    }
