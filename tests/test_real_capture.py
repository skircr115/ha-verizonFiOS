"""The integration against masked pages captured from a real CR1000A."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN

FIXTURES = Path(__file__).with_name("fixtures")
EXTENDER = "extender_02000000000b"


async def test_real_cr1000a_with_extender(
    hass: HomeAssistant, fake_router, caplog: pytest.LogCaptureFixture
) -> None:
    fake_router.basic_js = (FIXTURES / "cr1000a_basic.js").read_bytes()
    fake_router.owl_js = (FIXTURES / "cr1000a_owl.js").read_bytes()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": fake_router.url, "username": "admin", "password": "pw"},
        unique_id=fake_router.url,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.unique_id == "020000000001"
    # cgi_basic.js has no device or station list on this router; both come
    # from cgi_owl.js.
    data = entry.runtime_data.data
    assert len(data["known_devices"]["known_devices"]) == 18
    assert len(data["station_info"]["stations"]) == 20

    values = {
        sensor_id: sensor["value"]
        for sensor_id, sensor in entry.runtime_data.processed_data.items()
    }
    expected = {
        "router_model": "CR1000A",
        "router_firmware": "3.6.0.3_BD",
        "router_cpu_usage": 18,
        "router_temperature": 60,
        "router_memory_usage_pct": 24.4,
        "router_mesh_extenders": 1,
        "router_total_connected_devices": 31,
        "router_active_devices": 8,
        "router_devices_5g": 2,
        "router_devices_6g": 2,
        "router_5g_total_retries": 350066,
        "router_6g_avg_signal": -71.0,
        f"{EXTENDER}_model": "CE1000A",
        f"{EXTENDER}_temperature": 42,
        f"{EXTENDER}_signal": -54,
        f"{EXTENDER}_connection_type": "6G",
        f"{EXTENDER}_link_rate": 2161,
        f"{EXTENDER}_devices_2g": 2,
        f"{EXTENDER}_devices_2g_iot": 10,
        f"{EXTENDER}_devices_5g": 3,
    }
    assert {key: values.get(key) for key in expected} == expected

    # every value makes a valid Home Assistant sensor
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert len(entities) == len(values)
    enabled = [e.entity_id for e in entities if e.disabled_by is None]
    assert all(
        hass.states.get(entity_id).state not in ("unknown", "unavailable")
        for entity_id in enabled
    )
    models = {
        device.model
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
    }
    assert models == {"CR1000A", "CE1000A"}
    # Home Assistant itself warns once about every custom integration
    assert not [
        r
        for r in caplog.records
        if r.levelno >= logging.WARNING
        and "verizon_fios" in r.getMessage()
        and "not been tested" not in r.getMessage()
    ]
