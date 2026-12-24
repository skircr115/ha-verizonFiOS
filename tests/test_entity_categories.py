"""Entity categories, and sensors that start disabled on new installs."""

from __future__ import annotations

import json

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN

METRICS = {
    "sta_num": "3",
    "cpuU": "10",
    "cpuS": "5",
    "cpuI": "85",
    "cpuT": "52",
    "memT": "1000",
    "memU": "600",
    "memF": "400",
    "uptime": "90000",
    "sw_ver": "1.2.3",
}
ROUTER = {"device_mac": "AA:AA:AA:AA:AA:01", **METRICS}
EXTENDER = {"device_mac": "AA:AA:AA:AA:AA:0A", **METRICS}
STATION = {
    "parent_mac": ROUTER["device_mac"],
    "connect_type": "5G",
    "signal_strength": "-50",
    "rtc": "1",
    "es": "2",
}
NODE_KEYS = ("router", "extender_aaaaaaaaaa0a")
DIAGNOSTIC = {
    f"{node}_{metric}"
    for node in NODE_KEYS
    for metric in (
        "firmware",
        "uptime_hours",
        "uptime_days",
        "cpu_usage",
        "cpu_user",
        "cpu_system",
        "cpu_idle",
        "memory_usage_pct",
        "memory_used_mb",
        "memory_free_mb",
        "memory_total_mb",
    )
}
DISABLED = {
    f"{node}_{metric}"
    for node in NODE_KEYS
    for metric in ("cpu_user", "cpu_system", "cpu_idle")
} | {
    "router_5g_min_signal",
    "router_5g_max_signal",
    "router_5g_total_retries",
    "router_5g_total_errors",
}


def _entry(hass: HomeAssistant, fake_router) -> MockConfigEntry:
    fake_router.basic_js = (
        f'addROD("dump_toplogy_map_info", {json.dumps({"nodes": [ROUTER, EXTENDER]})});\n'
        f'addROD("dump_toplogy_station_info", {json.dumps({"stations": [STATION]})});\n'
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": fake_router.url, "username": "admin", "password": "pw"},
        unique_id="aaaaaaaaaa01",
        minor_version=2,
    )
    entry.add_to_hass(hass)
    return entry


async def test_new_install(hass: HomeAssistant, fake_router) -> None:
    entry = _entry(hass, fake_router)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    prefix = f"verizon_fios_{entry.entry_id}_"
    entities = {
        e.unique_id.removeprefix(prefix): e
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }
    assert {
        key
        for key, e in entities.items()
        if e.entity_category is EntityCategory.DIAGNOSTIC
    } == DIAGNOSTIC
    assert {
        key
        for key, e in entities.items()
        if e.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    } == DISABLED


async def test_existing_sensors_stay_enabled(hass: HomeAssistant, fake_router) -> None:
    """An upgrade changes the category but never disables a sensor in use."""
    entry = _entry(hass, fake_router)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"verizon_fios_{entry.entry_id}_router_cpu_user",
        config_entry=entry,
        suggested_object_id="cpu_user",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    updated = registry.async_get(old.entity_id)
    assert updated.disabled_by is None
    assert updated.entity_category is EntityCategory.DIAGNOSTIC
    assert hass.states.get(old.entity_id).state == "10"
