"""Issue #29: a failed cgi_owl.js fetch must not look like a successful update."""

from __future__ import annotations

import logging

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.coordinator import VerizonRouterCoordinator
from custom_components.verizon_fios.verizon_api import (
    VerizonRouterAPI,
    VerizonRouterError,
)

from .fake_router import BASIC_JS

STATION_JS = (
    'addROD("dump_toplogy_station_info", '
    '{"stations": [{"mac": "AA:BB:CC:DD:EE:FF", "connect_type": "5G"}]});\n'
)
DEVICES_JS = (
    'addROD("known_device_list", {"known_devices": [{"mac": "AA:BB:CC:DD:EE:FF"}]});\n'
)
# cgi_basic.js that already carries everything cgi_owl.js would add
BASIC_COMPLETE = BASIC_JS + DEVICES_JS + STATION_JS


def make_api(router) -> VerizonRouterAPI:
    return VerizonRouterAPI(router.url, "admin", "pw")


async def test_owl_ok_returns_data(fake_router) -> None:
    """Control: a healthy router still works."""
    data = await make_api(fake_router).fetch_router_data()
    assert data["router_name"] == "TestRouter"
    assert "known_devices" in data


async def test_owl_server_error_fails_update_when_data_needed(fake_router) -> None:
    """HTTP 500 + data only available from cgi_owl.js -> update fails."""
    fake_router.owl_status = 500
    with pytest.raises(VerizonRouterError, match="HTTP 500"):
        await make_api(fake_router).fetch_router_data()


async def test_owl_dropped_connection_fails_update_when_data_needed(
    fake_router,
) -> None:
    """A connection error is treated the same way."""
    fake_router.owl_status = "drop"
    with pytest.raises(VerizonRouterError, match="cgi_owl.js fetch failed"):
        await make_api(fake_router).fetch_router_data()


async def test_owl_404_is_tolerated(fake_router) -> None:
    """A router that does not expose cgi_owl.js keeps working (as before)."""
    fake_router.owl_status = 404
    data = await make_api(fake_router).fetch_router_data()
    assert data["router_name"] == "TestRouter"
    assert "known_devices" not in data


async def test_owl_error_tolerated_when_basic_has_everything(
    fake_router, caplog
) -> None:
    """If cgi_basic.js has the data, a cgi_owl.js error loses nothing."""
    caplog.set_level(logging.WARNING)
    fake_router.basic_js = BASIC_COMPLETE
    fake_router.owl_status = 500

    data = await make_api(fake_router).fetch_router_data()

    assert "known_devices" in data
    assert "station_info" in data
    assert "Could not fetch cgi_owl.js (HTTP 500)" in caplog.text


async def test_coordinator_marks_update_failed(
    hass: HomeAssistant, fake_router
) -> None:
    """Through the real coordinator: failure -> last_update_success is False."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "router_url": fake_router.url,
            "username": "admin",
            "password": "pw",
        },
    )
    entry.add_to_hass(hass)
    coordinator = VerizonRouterCoordinator(hass, entry)

    await coordinator.async_refresh()
    assert coordinator.last_update_success is True  # healthy first

    fake_router.owl_status = 500
    await coordinator.async_refresh()
    assert coordinator.last_update_success is False  # was "success" before the fix


async def test_parse_failure_warns_once_per_variable(fake_router, caplog) -> None:
    """A persistent parse error is a WARNING the first time, DEBUG after."""
    caplog.set_level(logging.DEBUG)
    fake_router.basic_js = BASIC_JS + 'addROD("known_device_list", [1, 2, );\n'
    api = make_api(fake_router)

    await api.fetch_router_data()
    await api.fetch_router_data()

    warnings = [
        r
        for r in caplog.records
        if r.levelno == logging.WARNING and "known_device_list" in r.getMessage()
    ]
    debugs = [
        r
        for r in caplog.records
        if r.levelno == logging.DEBUG
        and "Error parsing known_device_list" in r.getMessage()
    ]
    assert len(warnings) == 1
    assert len(debugs) >= 1
