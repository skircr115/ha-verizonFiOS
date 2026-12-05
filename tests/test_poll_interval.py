"""Issue #38: configurable poll interval in the options flow."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant import config_entries, data_entry_flow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.coordinator import VerizonRouterCoordinator

from .fake_router import BASIC_JS

# A topology with one real node, so the sensor platform sets up for real
BASIC_WITH_NODE = BASIC_JS.replace(
    '{"nodes": []}',
    '{"nodes": [{"uptime": "7200", "cpuU": "10", "cpuS": "2", '
    '"cpuI": "88", "essid_2g": "HomeNet"}]}',
)


def make_entry(router_url: str, *, options: dict | None = None) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": router_url, "username": "admin", "password": "pw"},
        options=options or {},
        unique_id=router_url,
    )


def test_default_interval_is_four_hours_when_not_configured(
    hass: HomeAssistant,
) -> None:
    """Existing installs have no option stored and must not change behaviour."""
    entry = make_entry("http://router.invalid")
    entry.add_to_hass(hass)
    coordinator = VerizonRouterCoordinator(hass, entry)
    assert coordinator.update_interval == timedelta(hours=4)


def test_configured_interval_is_used(hass: HomeAssistant) -> None:
    entry = make_entry("http://router.invalid", options={"update_interval": 15})
    entry.add_to_hass(hass)
    coordinator = VerizonRouterCoordinator(hass, entry)
    assert coordinator.update_interval == timedelta(minutes=15)


@pytest.mark.parametrize("bad", [0, 1, 4, -10])
def test_interval_below_minimum_is_clamped(hass: HomeAssistant, bad: int) -> None:
    """A hand-edited option can't push the poll rate below the minimum."""
    entry = make_entry("http://router.invalid", options={"update_interval": bad})
    entry.add_to_hass(hass)
    coordinator = VerizonRouterCoordinator(hass, entry)
    assert coordinator.update_interval == timedelta(minutes=5)


def test_garbage_interval_falls_back_to_default(hass: HomeAssistant) -> None:
    entry = make_entry("http://router.invalid", options={"update_interval": "soon"})
    entry.add_to_hass(hass)
    coordinator = VerizonRouterCoordinator(hass, entry)
    assert coordinator.update_interval == timedelta(hours=4)


async def _open_options(hass: HomeAssistant, entry: MockConfigEntry):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == data_entry_flow.FlowResultType.FORM
    return result


def _default_of(result, key: str):
    """Pre-filled value the options form shows for `key`."""
    for marker in result["data_schema"].schema:
        if marker == key:
            return marker.default()
    raise AssertionError(f"{key} not in options form")


async def test_options_form_defaults(hass: HomeAssistant, fake_router) -> None:
    entry = make_entry(fake_router.url)
    entry.add_to_hass(hass)
    result = await _open_options(hass, entry)
    assert _default_of(result, "update_interval") == 240

    entry2 = make_entry(fake_router.url + "/x", options={"update_interval": 30})
    entry2.add_to_hass(hass)
    result2 = await _open_options(hass, entry2)
    assert _default_of(result2, "update_interval") == 30


async def test_options_flow_saves_interval(hass: HomeAssistant, fake_router) -> None:
    entry = make_entry(fake_router.url)
    entry.add_to_hass(hass)
    result = await _open_options(hass, entry)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "router_url": fake_router.url,
            "username": "admin",
            "password": "pw",
            "update_interval": 30,
        },
    )
    assert result["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert entry.options["update_interval"] == 30
    assert isinstance(entry.options["update_interval"], int)


@pytest.mark.parametrize("bad", [1, 4, 1441, 100000])
async def test_options_flow_rejects_out_of_range(
    hass: HomeAssistant, fake_router, bad: int
) -> None:
    entry = make_entry(fake_router.url)
    entry.add_to_hass(hass)
    result = await _open_options(hass, entry)

    with pytest.raises(data_entry_flow.InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "router_url": fake_router.url,
                "username": "admin",
                "password": "pw",
                "update_interval": bad,
            },
        )
    assert "update_interval" not in entry.options


async def test_saving_options_reloads_with_new_interval(
    hass: HomeAssistant, fake_router, caplog
) -> None:
    """End to end: set up, change the interval in Configure, new interval applies."""
    fake_router.basic_js = BASIC_WITH_NODE
    entry = make_entry(fake_router.url)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert hass.data[DOMAIN][entry.entry_id].update_interval == timedelta(hours=4)

    # the sensor platform really loaded (not just the coordinator)
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"verizon_fios_{entry.entry_id}_router_name"
    )
    assert entity_id is not None
    assert hass.states.get(entity_id).state == "TestRouter"

    result = await _open_options(hass, entry)
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "router_url": fake_router.url,
            "username": "admin",
            "password": "pw",
            "update_interval": 10,
        },
    )
    await hass.async_block_till_done()

    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert hass.data[DOMAIN][entry.entry_id].update_interval == timedelta(minutes=10)
    assert hass.states.get(entity_id).state == "TestRouter"
    assert "Error while setting up" not in caplog.text

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
