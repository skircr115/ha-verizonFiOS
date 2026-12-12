"""Error and recovery paths of the config flow, migration and router API."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.verizon_api import (
    VerizonConnectionError,
    VerizonRouterAPI,
    router_id_from_data,
)

USER_INPUT = {"username": "admin", "password": "pw"}


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_user_step_recovers_after_an_error(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.accept_login = False
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"router_url": fake_router.url, **USER_INPUT}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    fake_router.accept_login = True
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"router_url": fake_router.url, **USER_INPUT}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_unexpected_error_is_reported_as_unknown(
    hass: HomeAssistant, fake_router
) -> None:
    result = await _start(hass)
    with patch.object(
        VerizonRouterAPI, "fetch_router_data", side_effect=RuntimeError("boom")
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"router_url": fake_router.url, **USER_INPUT}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}


async def test_login_ok_but_no_data_still_creates_the_entry(
    hass: HomeAssistant, fake_router
) -> None:
    """The credentials are good even if the data can't be read yet."""
    fake_router.basic_js = "nothing useful"
    fake_router.owl_status = 404
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"router_url": fake_router.url, **USER_INPUT}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == fake_router.url


async def test_reauth_reports_cannot_connect(hass: HomeAssistant, fake_router) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": fake_router.url, "username": "admin", "password": "pw"},
        unique_id=fake_router.url,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    fake_router.token_status = 503
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_entry_from_a_newer_version_is_not_loaded(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": "http://router.invalid", "username": "a", "password": "b"},
        version=2,
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.MIGRATION_ERROR


# -- router API -------------------------------------------------------------------


def test_non_string_mac_is_not_a_router_id() -> None:
    assert router_id_from_data({"topology": {"nodes": [{"device_mac": 1234}]}}) is None


def test_escape_sequences_in_single_quoted_strings_pass_through() -> None:
    api = VerizonRouterAPI("http://router.invalid", "admin", "pw")
    js = "addROD(\"router_name\", 'Line\\nTwo \\'quoted\\'');"
    assert api._parse_js_value(js, "router_name") == "Line\nTwo 'quoted'"


async def test_token_response_that_is_not_json(fake_router) -> None:
    fake_router.token_body = "<html>login</html>"
    api = VerizonRouterAPI(fake_router.url, "admin", "pw")
    with pytest.raises(VerizonConnectionError, match="not JSON"):
        await api.fetch_router_data()


async def test_login_server_error_is_a_connection_error(fake_router) -> None:
    fake_router.login_status = 503
    api = VerizonRouterAPI(fake_router.url, "admin", "pw")
    with pytest.raises(VerizonConnectionError, match="HTTP 503"):
        await api.validate_credentials()
