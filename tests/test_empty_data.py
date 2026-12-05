"""A 200 response with no router data must fail the update."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.verizon_api import (
    VerizonRouterAPI,
    VerizonRouterError,
)

ROUTER_JS = (
    "addROD(\"router_name\", 'TestRouter');\n"
    'addROD("dump_toplogy_map_info", {"nodes": [{"device_mac": "AA:AA:AA:AA:AA:01", '
    '"sta_num": "3", "cpuU": "5", "cpuS": "1"}]});\n'
)
LOGIN_PAGE = "<html><head><title>Login</title></head><body>Sign in</body></html>"


def make_api(router) -> VerizonRouterAPI:
    return VerizonRouterAPI(router.url, "admin", "pw")


@pytest.mark.parametrize("body", [LOGIN_PAGE, "", "var x = 1;\n"])
async def test_no_recognisable_data_fails_the_fetch(fake_router, body) -> None:
    fake_router.basic_js = body
    fake_router.owl_js = body
    with pytest.raises(VerizonRouterError, match="no recognisable data"):
        await make_api(fake_router).fetch_router_data()


async def test_topology_without_nodes_is_not_data(fake_router) -> None:
    """An empty node list would crash the sensor platform, so it is dropped."""
    fake_router.basic_js = 'addROD("dump_toplogy_map_info", {"nodes": []});\n'
    fake_router.owl_status = 404
    with pytest.raises(VerizonRouterError, match="no recognisable data"):
        await make_api(fake_router).fetch_router_data()


async def test_partial_data_is_still_accepted(fake_router) -> None:
    """Control: one recognised field is enough for a successful update."""
    fake_router.basic_js = "addROD(\"router_name\", 'OnlyName');\n"
    fake_router.owl_status = 404
    data = await make_api(fake_router).fetch_router_data()
    assert data == {"router_name": "OnlyName"}


async def test_empty_poll_marks_entities_unavailable(
    hass: HomeAssistant, fake_router
) -> None:
    """End to end: the coordinator reports failure and sensors go unavailable."""
    fake_router.basic_js = ROUTER_JS
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": fake_router.url, "username": "admin", "password": "pw"},
        unique_id=fake_router.url,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED

    coordinator = hass.data[DOMAIN][entry.entry_id]
    states_before = [
        s for s in hass.states.async_all("sensor") if s.state != "unavailable"
    ]
    assert states_before

    fake_router.basic_js = LOGIN_PAGE
    fake_router.owl_js = LOGIN_PAGE
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.last_update_success is False
    assert all(
        hass.states.get(s.entity_id).state == "unavailable" for s in states_before
    )
