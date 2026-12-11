"""Issue #32: the config entry is keyed on the router's MAC, not its URL."""

from __future__ import annotations

import json
import logging

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.verizon_api import router_id_from_data

ROUTER_MAC = "AA:BB:CC:00:11:22"
ROUTER_ID = "aabbcc001122"


def _basic_js(mac: str | None) -> str:
    node = {"sta_num": "2", "cpuU": "1", "cpuS": "1"}
    if mac is not None:
        node["device_mac"] = mac
    return (
        "addROD(\"router_name\", 'TestRouter');\n"
        f'addROD("dump_toplogy_map_info", {json.dumps({"nodes": [node]})});\n'
    )


def _entry(url: str, unique_id: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": url, "username": "admin", "password": "pw"},
        unique_id=unique_id,
    )


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"topology": {"nodes": [{"device_mac": ROUTER_MAC}]}}, ROUTER_ID),
        ({"topology": {"nodes": [{"device_mac": "aa-bb-cc-00-11-22"}]}}, ROUTER_ID),
        ({"topology": {"nodes": [{"device_mac": ""}]}}, None),
        ({"topology": {"nodes": [{}]}}, None),
        ({"topology": {"nodes": []}}, None),
        ({}, None),
        (None, None),
    ],
)
def test_router_id_from_data(data, expected) -> None:
    assert router_id_from_data(data) == expected


async def test_existing_url_keyed_entry_moves_to_mac(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.basic_js = _basic_js(ROUTER_MAC)
    entry = _entry(fake_router.url, unique_id=fake_router.url)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.unique_id == ROUTER_ID
    assert entry.state is config_entries.ConfigEntryState.LOADED
    # entity unique IDs come from the entry ID, so nothing was renamed
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert entities
    assert all(
        e.unique_id.startswith(f"verizon_fios_{entry.entry_id}_") for e in entities
    )


async def test_entry_keeps_url_when_router_has_no_mac(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.basic_js = _basic_js(None)
    entry = _entry(fake_router.url, unique_id=fake_router.url)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.unique_id == fake_router.url


async def test_duplicate_entry_is_not_given_the_same_id(
    hass: HomeAssistant, fake_router, caplog
) -> None:
    fake_router.basic_js = _basic_js(ROUTER_MAC)
    first = _entry("https://192.0.2.1", unique_id=ROUTER_ID)
    first.add_to_hass(hass)
    second = _entry(fake_router.url, unique_id=fake_router.url)
    second.add_to_hass(hass)

    with caplog.at_level(logging.WARNING):
        assert await hass.config_entries.async_setup(second.entry_id)
        await hass.async_block_till_done()

    assert second.unique_id == fake_router.url
    assert "already uses this router" in caplog.text


async def _add(hass: HomeAssistant, url: str):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"router_url": url, "username": "admin", "password": "pw"}
    )


async def test_same_router_at_a_new_address_is_already_configured(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.basic_js = _basic_js(ROUTER_MAC)
    result = await _add(hass, fake_router.url)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == ROUTER_ID
    await hass.async_block_till_done()

    # same router, reached by a different address
    other_url = fake_router.url.replace("127.0.0.1", "localhost")
    result = await _add(hass, other_url)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_new_entry_falls_back_to_url_without_mac(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.basic_js = _basic_js(None)
    result = await _add(hass, fake_router.url)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == fake_router.url
