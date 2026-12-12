"""Silver log-when-unavailable and entity-unavailable rules."""

from __future__ import annotations

import json
import logging

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.verizon_api import VerizonRouterAPI

from .fake_router import BASIC_JS

ROUTER = {"device_mac": "AA:BB:CC:00:11:22", "sta_num": "1"}
WITH_TEMP = {**ROUTER, "cpuT": "52"}
DEVICES_JS = 'addROD("known_device_list", {"known_devices": [{"mac": "x"}]});\n'
STATION_JS = 'addROD("dump_toplogy_station_info", {"stations": []});\n'


def _basic_js(*nodes: dict) -> str:
    return (
        "addROD(\"router_name\", 'TestRouter');\n"
        f'addROD("dump_toplogy_map_info", {json.dumps({"nodes": list(nodes)})});\n'
    )


async def test_sensor_whose_value_disappears_is_unavailable(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.basic_js = _basic_js(WITH_TEMP)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": fake_router.url, "username": "admin", "password": "pw"},
        unique_id="aabbcc001122",
        minor_version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor",
        DOMAIN,
        f"verizon_fios_{entry.entry_id}_router_temperature",
    )
    assert hass.states.get(entity_id).state == "52"
    router_name = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"verizon_fios_{entry.entry_id}_router_name"
    )

    # the router stops reporting its temperature but still answers
    fake_router.basic_js = _basic_js(ROUTER)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
    assert hass.states.get(router_name).state == "TestRouter"

    # and it comes back
    fake_router.basic_js = _basic_js(WITH_TEMP)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "52"


async def test_owl_fallback_warning_is_logged_once(fake_router, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    fake_router.basic_js = BASIC_JS + DEVICES_JS + STATION_JS
    fake_router.owl_status = 500
    api = VerizonRouterAPI(fake_router.url, "admin", "pw")

    for _ in range(3):
        await api.fetch_router_data()

    warnings = [
        r
        for r in caplog.records
        if r.levelno == logging.WARNING and "cgi_owl.js" in r.getMessage()
    ]
    assert len(warnings) == 1

    caplog.clear()
    fake_router.owl_status = 200
    await api.fetch_router_data()
    assert "cgi_owl.js is available again" in caplog.text

    caplog.clear()
    fake_router.owl_status = 500
    await api.fetch_router_data()
    assert "Could not fetch cgi_owl.js" in caplog.text
