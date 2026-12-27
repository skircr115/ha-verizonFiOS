"""Extenders and bands that appear after setup get entities without a reload."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN

ROUTER = {"device_mac": "AA:AA:AA:AA:AA:01", "sta_num": "10"}
EXTENDER = {
    "device_mac": "AA:AA:AA:AA:AA:0A",
    "device_name": "Upstairs",
    "sta_num": "3",
}
KEY = "extender_aaaaaaaaaa0a"


def _basic_js(nodes: list[dict], stations: list[dict] | None = None) -> str:
    return (
        "addROD(\"router_name\", 'TestRouter');\n"
        f'addROD("dump_toplogy_map_info", {json.dumps({"nodes": nodes})});\n'
        'addROD("dump_toplogy_station_info", '
        f"{json.dumps({'stations': stations or []})});\n"
    )


async def _setup(hass: HomeAssistant, url: str) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": url, "username": "admin", "password": "pw"},
        unique_id="aaaaaaaaaa01",
        minor_version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, entry: MockConfigEntry, sensor_id: str):
    return er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"verizon_fios_{entry.entry_id}_{sensor_id}"
    )


async def test_extender_added_after_setup(
    hass: HomeAssistant, fake_router, caplog
) -> None:
    fake_router.basic_js = _basic_js([ROUTER])
    entry = await _setup(hass, fake_router.url)
    sensor_id = f"{KEY}_connected_devices"
    assert _entity_id(hass, entry, sensor_id) is None

    fake_router.basic_js = _basic_js([ROUTER, EXTENDER])
    await _poll(hass, entry)

    entity_id = _entity_id(hass, entry, sensor_id)
    assert entity_id is not None
    assert hass.states.get(entity_id).state == "3"
    device = dr.async_get(hass).async_get(
        er.async_get(hass).async_get(entity_id).device_id
    )
    assert device.name == "Upstairs"
    assert (DOMAIN, f"{entry.entry_id}_{KEY}") in device.identifiers

    # Repeat polls, the extender dropping off and returning, and a reload
    # must not add it twice.
    count = len(hass.states.async_all("sensor"))
    await _poll(hass, entry)
    fake_router.basic_js = _basic_js([ROUTER])
    await _poll(hass, entry)
    assert hass.states.get(entity_id).state == "unavailable"
    fake_router.basic_js = _basic_js([ROUTER, EXTENDER])
    await _poll(hass, entry)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await _poll(hass, entry)

    assert hass.states.get(entity_id).state == "3"
    assert len(hass.states.async_all("sensor")) == count
    assert "does not generate unique IDs" not in caplog.text


async def test_band_that_becomes_active_after_setup(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.basic_js = _basic_js([ROUTER])
    entry = await _setup(hass, fake_router.url)
    assert _entity_id(hass, entry, "router_6g_avg_signal") is None

    station = {
        "parent_mac": ROUTER["device_mac"],
        "connect_type": "6G",
        "signal_strength": "-50",
    }
    fake_router.basic_js = _basic_js([ROUTER], [station])
    await _poll(hass, entry)

    entity_id = _entity_id(hass, entry, "router_6g_avg_signal")
    assert float(hass.states.get(entity_id).state) == -50
