"""The coordinator lives on the config entry, not in hass.data."""

from __future__ import annotations

import threading

import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios import coordinator as coordinator_module
from custom_components.verizon_fios import processing, sensor
from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.coordinator import VerizonRouterCoordinator


def _entry(url: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": url, "username": "admin", "password": "pw"},
        unique_id=url,
        minor_version=2,
    )


async def test_coordinator_is_the_entry_runtime_data(
    hass: HomeAssistant, fake_router
) -> None:
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert isinstance(entry.runtime_data, VerizonRouterCoordinator)
    assert entry.runtime_data.config_entry is entry
    assert DOMAIN not in hass.data

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.NOT_LOADED


def test_sensors_do_not_limit_parallel_updates() -> None:
    assert sensor.PARALLEL_UPDATES == 0


async def test_sensor_data_is_built_once_per_update(
    hass: HomeAssistant, fake_router, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The update builds sensor data once, off the event loop.

    Before, the first sensor to read its state after an update rebuilt all
    sensor data inside a property, on the event loop.
    """
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data

    calls: list[bool] = []

    def _recording(data):
        calls.append(threading.current_thread() is threading.main_thread())
        return processing.process_router_data(data)

    monkeypatch.setattr(coordinator_module, "process_router_data", _recording)
    fake_router.basic_js = fake_router.basic_js.replace("TestRouter", "Renamed")
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert calls == [False]  # once, in the executor
    assert coordinator.processed_data["router_name"]["value"] == "Renamed"
    states = [s.state for s in hass.states.async_all("sensor")]
    assert "Renamed" in states
