"""Config flow for Verizon FiOS Router integration."""

import asyncio
from collections.abc import Mapping
import logging
import re
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    CHR30A_INTEGRATION_URL,
    CONF_AWAY_TIMEOUT,
    CONF_ROUTER_URL,
    CONF_TRACKED_DEVICES,
    CONF_TRACKER_INTERVAL,
    CONF_UPDATE_INTERVAL,
    DEFAULT_AWAY_TIMEOUT_SECONDS,
    DEFAULT_ROUTER_URL,
    DEFAULT_TRACKER_INTERVAL_SECONDS,
    DEFAULT_UPDATE_INTERVAL_MINUTES,
    DOMAIN,
    MAX_AWAY_TIMEOUT_SECONDS,
    MAX_TRACKER_INTERVAL_SECONDS,
    MAX_UPDATE_INTERVAL_MINUTES,
    MIN_TRACKER_INTERVAL_SECONDS,
    MIN_UPDATE_INTERVAL_MINUTES,
)
from .network_devices import parse_network_devices
from .verizon_api import (
    VerizonAuthError,
    VerizonConnectionError,
    VerizonNoTokenError,
    VerizonRouterAPI,
    VerizonRouterError,
    router_id_from_data,
)

_LOGGER = logging.getLogger(__name__)

_MAC_ID = re.compile(r"^[0-9a-f]{12}$")

# Used by the "chr30a" error, which any step that probes the router can show
_PLACEHOLDERS = {"chr30a_url": CHR30A_INTEGRATION_URL}


async def _async_probe(
    router_url: str, username: str, password: str
) -> tuple[str | None, str | None]:
    """Log in once and read the router's MAC.

    Returns (error, router_id): error is None on success or an error key for
    the form, and router_id is the router's MAC, or None if it can't be read.
    """
    api = VerizonRouterAPI(router_url, username, password)
    try:
        data = await api.fetch_router_data()
    except VerizonAuthError as err:
        _LOGGER.warning("Router rejected the credentials: %s", err)
        return "invalid_auth", None
    except VerizonNoTokenError as err:
        # Not a CR1000A login page, and no login was attempted.
        if await api.is_chr30a():
            _LOGGER.warning("The router is a CHR30A, which is not supported")
            return "chr30a", None
        _LOGGER.warning("Could not connect to the router: %s", err)
        return "cannot_connect", None
    except (
        VerizonConnectionError,
        aiohttp.ClientError,
        asyncio.TimeoutError,
        OSError,
    ) as err:
        _LOGGER.warning("Could not connect to the router: %s", err)
        return "cannot_connect", None
    except VerizonRouterError as err:
        # Logged in, but the data couldn't be read: the credentials are good.
        _LOGGER.debug("Could not read the router's MAC: %s", err)
        return None, None
    except Exception:  # pylint: disable=broad-except
        _LOGGER.exception("Unexpected error while testing the router connection")
        return "unknown", None
    return None, router_id_from_data(data)


def _number(minimum: int, maximum: int, unit: str) -> vol.All:
    """Return a whole number field."""
    return vol.All(
        selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=minimum,
                max=maximum,
                step=1,
                unit_of_measurement=unit,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Coerce(int),
    )


def _is_router_id(unique_id: str | None) -> bool:
    """Return True if the entry is keyed on a router MAC (not a URL)."""
    return bool(unique_id) and _MAC_ID.match(unique_id) is not None


class VerizonFiOSConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Verizon FiOS Router."""

    VERSION = 1
    # 1.2: URL and credentials live only in entry data; options hold only the
    # poll interval (see async_migrate_entry).
    MINOR_VERSION = 2

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the options flow handler."""
        return VerizonFiOSOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors = {}

        if user_input is not None:
            _LOGGER.debug("Testing connection to %s", user_input[CONF_ROUTER_URL])
            error, router_id = await _async_probe(
                user_input[CONF_ROUTER_URL],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if error is None:
                # The router's MAC, so the same router at a new IP address
                # is recognised as already configured.
                await self.async_set_unique_id(router_id or user_input[CONF_ROUTER_URL])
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
            description_placeholders=_PLACEHOLDERS,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult:
        """Start re-authentication after the router rejected the credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for new credentials and check them against the router."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            error, _router_id = await _async_probe(
                entry.data[CONF_ROUTER_URL],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME, default=entry.data.get(CONF_USERNAME, "admin")
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
            description_placeholders={
                **_PLACEHOLDERS,
                "router_url": entry.data.get(CONF_ROUTER_URL, DEFAULT_ROUTER_URL)
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Change the router URL or credentials of an existing entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            # A blank password keeps the saved one, so it never has to be
            # sent to the browser as the field's default.
            password = user_input.get(CONF_PASSWORD) or entry.data[CONF_PASSWORD]
            error, router_id = await _async_probe(
                user_input[CONF_ROUTER_URL], user_input[CONF_USERNAME], password
            )
            if error is None:
                if (
                    router_id
                    and _is_router_id(entry.unique_id)
                    and router_id != entry.unique_id
                ):
                    return self.async_abort(reason="wrong_router")
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_ROUTER_URL: user_input[CONF_ROUTER_URL],
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: password,
                    },
                )
            errors["base"] = error

        current = user_input or entry.data
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ROUTER_URL,
                        default=current.get(CONF_ROUTER_URL, DEFAULT_ROUTER_URL),
                    ): str,
                    vol.Required(
                        CONF_USERNAME, default=current.get(CONF_USERNAME, "admin")
                    ): str,
                    vol.Optional(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
            description_placeholders=_PLACEHOLDERS,
        )


class VerizonFiOSOptionsFlow(config_entries.OptionsFlow):
    """Options for Verizon FiOS Router: poll intervals and tracked devices.

    The router URL and credentials are changed with Reconfigure instead.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_UPDATE_INTERVAL,
                        default=options.get(
                            CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL_MINUTES
                        ),
                    ): _number(
                        MIN_UPDATE_INTERVAL_MINUTES, MAX_UPDATE_INTERVAL_MINUTES, "min"
                    ),
                    # A suggested value, not a default: a default would come
                    # back when the user clears the field.
                    vol.Optional(
                        CONF_TRACKED_DEVICES,
                        description={
                            "suggested_value": options.get(CONF_TRACKED_DEVICES, [])
                        },
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=self._device_choices(),
                            multiple=True,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(
                        CONF_TRACKER_INTERVAL,
                        default=options.get(
                            CONF_TRACKER_INTERVAL, DEFAULT_TRACKER_INTERVAL_SECONDS
                        ),
                    ): _number(
                        MIN_TRACKER_INTERVAL_SECONDS, MAX_TRACKER_INTERVAL_SECONDS, "s"
                    ),
                    vol.Required(
                        CONF_AWAY_TIMEOUT,
                        default=options.get(
                            CONF_AWAY_TIMEOUT, DEFAULT_AWAY_TIMEOUT_SECONDS
                        ),
                    ): _number(0, MAX_AWAY_TIMEOUT_SECONDS, "s"),
                }
            ),
        )

    def _device_choices(self) -> list[selector.SelectOptionDict]:
        """Return the router's devices, plus any already tracked."""
        # Not set while the entry is not loaded
        coordinator = getattr(self.config_entry, "runtime_data", None)
        devices = {}
        if coordinator is not None:
            devices = parse_network_devices(coordinator.data)
            if coordinator.tracker is not None:
                # Polled more often, so it knows newer devices
                devices |= coordinator.tracker.data
        labels = {
            mac: f"{device.label} ({mac})" if device.label != mac else mac
            for mac, device in devices.items()
        }
        for mac in self.config_entry.options.get(CONF_TRACKED_DEVICES, []):
            labels.setdefault(mac, mac)
        return [
            selector.SelectOptionDict(value=mac, label=label)
            for mac, label in sorted(labels.items(), key=lambda i: i[1].casefold())
        ]
