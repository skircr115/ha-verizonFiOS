"""A CHR30A is recognised during setup and pointed to its own integration."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.verizon_fios.const import CHR30A_INTEGRATION_URL, DOMAIN
from custom_components.verizon_fios.verizon_api import VerizonRouterAPI

CHR30A_PATH = "/CRSP/open/getLoginToken"
CREDENTIALS = {"username": "admin", "password": "pw"}


async def _submit_user_step(hass: HomeAssistant, url: str):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"router_url": url, **CREDENTIALS}
    )


def _paths(fake_router) -> list[str]:
    return [path for _method, path in fake_router.requests]


@pytest.mark.parametrize(
    ("status", "body"),
    [(404, "not found"), (200, "<html>app</html>"), (200, "{}")],
)
async def test_chr30a_is_pointed_to_its_integration(
    hass: HomeAssistant, fake_router, status, body
) -> None:
    fake_router.chr30a = True
    fake_router.token_status = status
    fake_router.token_body = body

    result = await _submit_user_step(hass, fake_router.url)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "chr30a"}
    assert result["description_placeholders"]["chr30a_url"] == CHR30A_INTEGRATION_URL
    assert "/login.cgi" not in _paths(fake_router), "must not use a login attempt"


async def test_url_with_a_trailing_slash(hass: HomeAssistant, fake_router) -> None:
    fake_router.chr30a = True
    fake_router.token_status = 404
    result = await _submit_user_step(hass, f"{fake_router.url}/")
    assert result["errors"] == {"base": "chr30a"}


async def test_reconfigure_to_a_chr30a(hass: HomeAssistant, fake_router) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": "http://router.invalid", **CREDENTIALS},
        unique_id="aabbcc001122",
        minor_version=2,
    )
    entry.add_to_hass(hass)
    fake_router.chr30a = True
    fake_router.token_status = 404

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"router_url": fake_router.url, "username": "admin"}
    )

    assert result["errors"] == {"base": "chr30a"}
    assert result["description_placeholders"]["chr30a_url"] == CHR30A_INTEGRATION_URL
    assert entry.data["router_url"] == "http://router.invalid"


async def test_other_router_without_a_token_cannot_connect(
    hass: HomeAssistant, fake_router
) -> None:
    fake_router.token_status = 404
    result = await _submit_user_step(hass, fake_router.url)
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.parametrize("accept_login", [True, False])
async def test_cr1000a_is_never_checked(
    hass: HomeAssistant, fake_router, accept_login
) -> None:
    """A CR1000A gets exactly one login and no CHR30A request."""
    fake_router.accept_login = accept_login
    await _submit_user_step(hass, fake_router.url)
    assert CHR30A_PATH not in _paths(fake_router)
    if not accept_login:
        assert _paths(fake_router).count("/login.cgi") == 1


async def test_unreachable_router_is_not_a_chr30a(fake_router) -> None:
    url = fake_router.url
    await fake_router.stop()
    assert await VerizonRouterAPI(url, "admin", "pw").is_chr30a() is False
