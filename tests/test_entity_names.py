"""Entity names are relative to their device (has_entity_name)."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN

BASIC_JS = (
    "addROD(\"router_name\", 'Home Router');\n"
    "addROD(\"hardware_model\", 'CR1000A');\n"
    f'addROD("dump_toplogy_map_info", '
    f"{json.dumps({'nodes': [{'cpuU': '10', 'cpuS': '5', 'sta_num': '3'}]})});\n"
)


def _entry(url: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": url, "username": "admin", "password": "pw"},
        unique_id=url,
        minor_version=2,
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_new_install_names_come_from_the_device(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.basic_js = BASIC_JS
    entry = _entry(fake_router.url)
    await _setup(hass, entry)

    registry = er.async_get(hass)
    cpu = registry.async_get_entity_id(
        "sensor", DOMAIN, f"verizon_fios_{entry.entry_id}_router_cpu_usage"
    )
    name = registry.async_get_entity_id(
        "sensor", DOMAIN, f"verizon_fios_{entry.entry_id}_router_name"
    )
    assert cpu == "sensor.home_router_cpu_usage"
    assert name == "sensor.home_router_name"
    assert hass.states.get(cpu).attributes["friendly_name"] == "Home Router CPU Usage"
    assert hass.states.get(name).attributes["friendly_name"] == "Home Router Name"


async def test_existing_entity_ids_are_kept(hass: HomeAssistant, fake_router) -> None:
    """Entities registered before has_entity_name keep their entity IDs."""
    fake_router.basic_js = BASIC_JS
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"verizon_fios_{entry.entry_id}_router_cpu_usage",
        config_entry=entry,
        suggested_object_id="cpu_usage",
    )
    assert old.entity_id == "sensor.cpu_usage"

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"verizon_fios_{entry.entry_id}_router_cpu_usage"
        )
        == "sensor.cpu_usage"
    )
    assert hass.states.get("sensor.cpu_usage").state == "15"
