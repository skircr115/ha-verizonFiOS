"""Issue #25: debug/error logs must not contain credentials or response bodies."""

from __future__ import annotations

import logging
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant

from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.verizon_api import VerizonRouterAPI

from .fake_router import TOKEN

USERNAME = "SECRETUSER"
PASSWORD = "SECRETPASS"


async def test_login_path_does_not_log_username_password_or_token(
    fake_router, caplog
) -> None:
    """A successful connection test logs outcomes only."""
    caplog.set_level(logging.DEBUG)
    api = VerizonRouterAPI(fake_router.url, USERNAME, PASSWORD)

    assert await api.test_connection() is True  # harness sanity check

    assert USERNAME not in caplog.text
    assert PASSWORD not in caplog.text
    assert TOKEN not in caplog.text


async def test_fetch_path_does_not_log_secrets(fake_router, caplog) -> None:
    """The polling path (fetch_router_data) is clean too."""
    caplog.set_level(logging.DEBUG)
    api = VerizonRouterAPI(fake_router.url, USERNAME, PASSWORD)

    data = await api.fetch_router_data()

    assert data["router_name"] == "TestRouter"  # harness sanity check
    assert USERNAME not in caplog.text
    assert PASSWORD not in caplog.text
    assert TOKEN not in caplog.text


async def test_missing_token_logs_keys_not_values(fake_router, caplog) -> None:
    """When the router sends no loginToken, log the keys, not the response."""
    caplog.set_level(logging.DEBUG)
    fake_router.token_body = '{"somefield": "LEAKME", "other": 1}'
    api = VerizonRouterAPI(fake_router.url, USERNAME, PASSWORD)

    assert await api.test_connection() is False

    assert "No loginToken" in caplog.text  # still diagnosable
    assert "somefield" in caplog.text
    assert "LEAKME" not in caplog.text


async def test_config_flow_does_not_log_username(
    hass: HomeAssistant, fake_router, caplog
) -> None:
    """The config flow's connection test must not log the username."""
    caplog.set_level(logging.DEBUG)

    with patch("custom_components.verizon_fios.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "router_url": fake_router.url,
                "username": USERNAME,
                "password": PASSWORD,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] == "create_entry"  # harness sanity check
    assert USERNAME not in caplog.text
    assert PASSWORD not in caplog.text
