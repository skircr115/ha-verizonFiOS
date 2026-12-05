"""Issue #28: a rejected password is an auth error, with a reauth flow."""

from __future__ import annotations

import socket

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.verizon_api import (
    VerizonAuthError,
    VerizonConnectionError,
    VerizonRouterAPI,
)


def _api(url: str, password: str = "pw") -> VerizonRouterAPI:
    return VerizonRouterAPI(url, "admin", password)


def _closed_port_url() -> str:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return f"http://127.0.0.1:{port}"


def _entry(url: str, **options) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": url, "username": "admin", "password": "old"},
        options=options,
        unique_id=url,
    )


# -- API errors ---------------------------------------------------------------


async def test_rejected_login_is_an_auth_error(fake_router) -> None:
    fake_router.accept_login = False
    with pytest.raises(VerizonAuthError):
        await _api(fake_router.url).validate_credentials()
    with pytest.raises(VerizonAuthError):
        await _api(fake_router.url).fetch_router_data()


async def test_unreachable_router_is_a_connection_error() -> None:
    with pytest.raises(VerizonConnectionError):
        await _api(_closed_port_url()).validate_credentials()


async def test_token_endpoint_error_is_a_connection_error(fake_router) -> None:
    fake_router.token_status = 503
    with pytest.raises(VerizonConnectionError, match="HTTP 503"):
        await _api(fake_router.url).validate_credentials()


async def test_good_login_validates(fake_router) -> None:
    await _api(fake_router.url).validate_credentials()
    assert await _api(fake_router.url).test_connection() is True


# -- config and options flow errors ---------------------------------------------


async def _user_flow(hass: HomeAssistant, url: str):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"router_url": url, "username": "admin", "password": "pw"},
    )


async def test_user_step_reports_invalid_auth(hass: HomeAssistant, fake_router) -> None:
    fake_router.accept_login = False
    result = await _user_flow(hass, fake_router.url)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_user_step_reports_cannot_connect(hass: HomeAssistant) -> None:
    result = await _user_flow(hass, _closed_port_url())
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_options_step_reports_invalid_auth(
    hass: HomeAssistant, fake_router
) -> None:
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    fake_router.accept_login = False
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "router_url": fake_router.url,
            "username": "admin",
            "password": "wrong",
            "update_interval": 240,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


# -- reauth ---------------------------------------------------------------------


def _reauth_flows(hass: HomeAssistant, entry: MockConfigEntry) -> list:
    return [
        flow
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        if flow["context"].get("source") == config_entries.SOURCE_REAUTH
        and flow["context"].get("entry_id") == entry.entry_id
    ]


async def test_rejected_password_at_setup_starts_reauth(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.accept_login = False
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    assert len(_reauth_flows(hass, entry)) == 1


async def test_rejected_password_while_running_starts_reauth(
    hass: HomeAssistant, fake_router
) -> None:
    entry = _entry(fake_router.url)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert not _reauth_flows(hass, entry)

    fake_router.accept_login = False
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()

    assert len(_reauth_flows(hass, entry)) == 1


@pytest.mark.parametrize("password_in_options", [False, True])
async def test_reauth_updates_credentials_and_reloads(
    hass: HomeAssistant, fake_router, password_in_options: bool
) -> None:
    options = (
        {"router_url": fake_router.url, "username": "admin", "password": "old"}
        if password_in_options
        else {}
    )
    entry = _entry(fake_router.url, **options)
    entry.add_to_hass(hass)
    fake_router.accept_login = False
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    (flow,) = _reauth_flows(hass, entry)

    # wrong password again: the form stays open with invalid_auth
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"username": "admin", "password": "still-wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    fake_router.accept_login = True
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"username": "admin", "password": "new"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == "new"
    if password_in_options:
        assert entry.options["password"] == "new"
    else:
        assert "password" not in entry.options
    assert entry.state is config_entries.ConfigEntryState.LOADED
