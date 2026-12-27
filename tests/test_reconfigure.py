"""Router URL and credentials change through Reconfigure, not the options form."""

from __future__ import annotations

import json
import socket
from unittest.mock import patch

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN

ROUTER_ID = "aabbcc001122"


def _basic_js(mac: str) -> str:
    node = {"device_mac": mac, "sta_num": "1"}
    return (
        "addROD(\"router_name\", 'TestRouter');\n"
        f'addROD("dump_toplogy_map_info", {json.dumps({"nodes": [node]})});\n'
    )


def _closed_port_url() -> str:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return f"http://127.0.0.1:{port}"


def _entry(url: str, *, unique_id: str = ROUTER_ID, **kwargs) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": url, "username": "admin", "password": "saved"},
        unique_id=unique_id,
        minor_version=2,
        **kwargs,
    )


async def _loaded_entry(hass: HomeAssistant, fake_router) -> MockConfigEntry:
    fake_router.basic_js = _basic_js("AA:BB:CC:00:11:22")
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry, user_input):
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


# -- options form ---------------------------------------------------------------


async def test_options_form_does_not_send_the_password(
    hass: HomeAssistant, fake_router
) -> None:
    entry = await _loaded_entry(hass, fake_router)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    fields = [str(key) for key in result["data_schema"].schema]
    assert not {"router_url", "username", "password"} & set(fields)
    assert "saved" not in repr(result)


# -- reconfigure ----------------------------------------------------------------


async def test_reconfigure_form_does_not_send_the_password(
    hass: HomeAssistant, fake_router
) -> None:
    entry = await _loaded_entry(hass, fake_router)
    result = await entry.start_reconfigure_flow(hass)
    for key in result["data_schema"].schema:
        if str(key) == "password":
            assert key.default is vol.UNDEFINED
    assert "saved" not in repr(result)


async def test_blank_password_keeps_the_saved_one(
    hass: HomeAssistant, fake_router
) -> None:
    entry = await _loaded_entry(hass, fake_router)
    new_url = fake_router.url.replace("127.0.0.1", "localhost")

    result = await _reconfigure(
        hass, entry, {"router_url": new_url, "username": "admin"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {
        "router_url": new_url,
        "username": "admin",
        "password": "saved",
    }
    assert entry.state is config_entries.ConfigEntryState.LOADED


async def test_new_password_is_saved(hass: HomeAssistant, fake_router) -> None:
    entry = await _loaded_entry(hass, fake_router)
    result = await _reconfigure(
        hass,
        entry,
        {"router_url": fake_router.url, "username": "admin", "password": "new"},
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    assert entry.data["password"] == "new"
    assert "password" not in entry.options


async def test_reconfigure_reports_invalid_auth(
    hass: HomeAssistant, fake_router
) -> None:
    entry = await _loaded_entry(hass, fake_router)
    fake_router.accept_login = False
    result = await _reconfigure(
        hass,
        entry,
        {"router_url": fake_router.url, "username": "admin", "password": "wrong"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data["password"] == "saved"


async def test_reconfigure_reports_cannot_connect(
    hass: HomeAssistant, fake_router
) -> None:
    entry = await _loaded_entry(hass, fake_router)
    result = await _reconfigure(
        hass, entry, {"router_url": _closed_port_url(), "username": "admin"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert entry.data["router_url"] == fake_router.url


async def test_reconfigure_to_a_different_router_aborts(
    hass: HomeAssistant, fake_router
) -> None:
    entry = await _loaded_entry(hass, fake_router)
    fake_router.basic_js = _basic_js("11:22:33:44:55:66")

    result = await _reconfigure(
        hass, entry, {"router_url": fake_router.url, "username": "admin"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_router"
    assert entry.unique_id == ROUTER_ID


async def test_setup_logs_in_once(hass: HomeAssistant, fake_router) -> None:
    fake_router.basic_js = _basic_js("AA:BB:CC:00:11:22")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    # count only the flow's logins, not the entry setup that follows
    with patch("custom_components.verizon_fios.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"router_url": fake_router.url, "username": "admin", "password": "pw"},
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == ROUTER_ID
    assert fake_router.logins == 1


# -- migration ------------------------------------------------------------------


async def test_credentials_in_options_move_to_data(
    hass: HomeAssistant, fake_router
) -> None:
    """Entries from before v1.5.0 kept Configure's URL and password in options."""
    fake_router.basic_js = _basic_js("AA:BB:CC:00:11:22")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "router_url": "https://192.0.2.1",
            "username": "admin",
            "password": "old",
        },
        options={
            "router_url": fake_router.url,
            "username": "admin",
            "password": "current",
            "update_interval": 30,
        },
        unique_id=ROUTER_ID,
        minor_version=1,
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.minor_version == 2
    assert entry.data == {
        "router_url": fake_router.url,
        "username": "admin",
        "password": "current",
    }
    assert entry.options == {"update_interval": 30}


async def test_entry_without_options_migrates_unchanged(
    hass: HomeAssistant, fake_router
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": fake_router.url, "username": "admin", "password": "pw"},
        unique_id=ROUTER_ID,
        minor_version=1,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.minor_version == 2
    assert entry.data["password"] == "pw"
    assert entry.options == {}
