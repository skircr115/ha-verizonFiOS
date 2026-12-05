"""Config flow for Verizon FiOS Router integration."""

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    CONF_ROUTER_URL,
    CONF_UPDATE_INTERVAL,
    DEFAULT_ROUTER_URL,
    DEFAULT_UPDATE_INTERVAL_MINUTES,
    DOMAIN,
    MAX_UPDATE_INTERVAL_MINUTES,
    MIN_UPDATE_INTERVAL_MINUTES,
)
from .verizon_api import (
    VerizonAuthError,
    VerizonRouterAPI,
    VerizonRouterError,
    router_id_from_data,
)

_LOGGER = logging.getLogger(__name__)


async def _async_validate(router_url: str, username: str, password: str) -> str | None:
    """Try to log in. Return None on success, or an error key for the form."""
    api = VerizonRouterAPI(router_url, username, password)
    try:
        await api.validate_credentials()
    except VerizonAuthError as err:
        _LOGGER.warning("Router rejected the credentials: %s", err)
        return "invalid_auth"
    except VerizonRouterError as err:
        _LOGGER.warning("Could not connect to the router: %s", err)
        return "cannot_connect"
    except Exception:  # pylint: disable=broad-except
        _LOGGER.exception("Unexpected error while testing the router connection")
        return "unknown"
    return None


async def _async_router_id(router_url: str, username: str, password: str) -> str:
    """Return the router's MAC as a stable ID, or the URL if it can't be read."""
    api = VerizonRouterAPI(router_url, username, password)
    try:
        router_id = router_id_from_data(await api.fetch_router_data())
    except Exception as err:  # pylint: disable=broad-except
        _LOGGER.debug("Could not read the router's MAC, using the URL: %s", err)
        router_id = None
    return router_id or router_url


class VerizonFiOSConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Verizon FiOS Router."""

    VERSION = 1

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the options flow handler."""
        return VerizonFiOSOptionsFlow(config_entry)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors = {}

        if user_input is not None:
            _LOGGER.debug("Testing connection to %s", user_input[CONF_ROUTER_URL])
            error = await _async_validate(
                user_input[CONF_ROUTER_URL],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if error is None:
                # The router's MAC, so the same router at a new IP address
                # is recognised as already configured.
                await self.async_set_unique_id(
                    await _async_router_id(
                        user_input[CONF_ROUTER_URL],
                        user_input[CONF_USERNAME],
                        user_input[CONF_PASSWORD],
                    )
                )
                self._abort_if_unique_id_configured()
                _LOGGER.info("Successfully connected to router")
                return self.async_create_entry(
                    title="Verizon FiOS Router",
                    data=user_input,
                )
            errors["base"] = error

        # Show the form
        data_schema = vol.Schema(
            {
                vol.Required(CONF_ROUTER_URL, default=DEFAULT_ROUTER_URL): str,
                vol.Required(CONF_USERNAME, default="admin"): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult:
        """Start re-authentication after the router rejected the credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for new credentials and check them against the router."""
        entry = self._get_reauth_entry()
        # Options (from Configure) override the original data, as in the
        # coordinator, so check against what the integration actually uses.
        current = {**entry.data, **entry.options}
        errors: dict[str, str] = {}

        if user_input is not None:
            error = await _async_validate(
                current[CONF_ROUTER_URL],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if error is None:
                new_credentials = {
                    CONF_USERNAME: user_input[CONF_USERNAME],
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                options = dict(entry.options)
                # Credentials saved via Configure take precedence, so update
                # them there too or the old password would still win.
                for key, value in new_credentials.items():
                    if key in options:
                        options[key] = value
                return self.async_update_reload_and_abort(
                    entry, data_updates=new_credentials, options=options
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME, default=current.get(CONF_USERNAME, "admin")
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
            description_placeholders={
                "router_url": current.get(CONF_ROUTER_URL, DEFAULT_ROUTER_URL)
            },
        )


class VerizonFiOSOptionsFlow(config_entries.OptionsFlow):
    """Handle options for Verizon FiOS Router (post-install credential/URL changes)."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        errors = {}

        # Current effective values: options override data
        current = {**self._config_entry.data, **self._config_entry.options}

        if user_input is not None:
            _LOGGER.debug(
                "Options flow: testing connection to %s",
                user_input[CONF_ROUTER_URL],
            )
            error = await _async_validate(
                user_input[CONF_ROUTER_URL],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if error is None:
                _LOGGER.info("Options flow: connection verified, saving options")
                return self.async_create_entry(title="", data=user_input)
            errors["base"] = error

        data_schema = vol.Schema(
            {
                vol.Required(
                    CONF_ROUTER_URL,
                    default=current.get(CONF_ROUTER_URL, DEFAULT_ROUTER_URL),
                ): str,
                vol.Required(
                    CONF_USERNAME,
                    default=current.get(CONF_USERNAME, "admin"),
                ): str,
                vol.Required(
                    CONF_PASSWORD,
                    default=current.get(CONF_PASSWORD, ""),
                ): str,
                vol.Required(
                    CONF_UPDATE_INTERVAL,
                    default=current.get(
                        CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL_MINUTES
                    ),
                ): vol.All(
                    selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=MIN_UPDATE_INTERVAL_MINUTES,
                            max=MAX_UPDATE_INTERVAL_MINUTES,
                            step=1,
                            unit_of_measurement="min",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Coerce(int),
                ),
            }
        )

        return self.async_show_form(
            step_id="init",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={
                "router_url": current.get(CONF_ROUTER_URL, DEFAULT_ROUTER_URL),
            },
        )