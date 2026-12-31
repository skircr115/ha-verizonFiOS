"""DataUpdateCoordinator for Verizon Router."""

from collections.abc import Mapping
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_ROUTER_URL,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL_MINUTES,
    DOMAIN,
    MIN_UPDATE_INTERVAL_MINUTES,
)
from .processing import process_router_data
from .tracking import VerizonTrackerCoordinator
from .verizon_api import VerizonAuthError, VerizonRouterAPI

_LOGGER = logging.getLogger(__name__)


def _interval_minutes(options: Mapping[str, Any]) -> int:
    """Return the configured poll interval in minutes (never below the minimum)."""
    try:
        minutes = int(
            options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL_MINUTES)
        )
    except (TypeError, ValueError):
        minutes = DEFAULT_UPDATE_INTERVAL_MINUTES
    return max(minutes, MIN_UPDATE_INTERVAL_MINUTES)


type VerizonConfigEntry = ConfigEntry["VerizonRouterCoordinator"]


class VerizonRouterCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Class to manage fetching Verizon Router data."""

    config_entry: VerizonConfigEntry

    def __init__(self, hass: HomeAssistant, entry: VerizonConfigEntry) -> None:
        """Initialize the coordinator."""
        self.api = VerizonRouterAPI(
            entry.data[CONF_ROUTER_URL],
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
        )

        # Sensor definitions built from the latest successful update; the
        # sensors read their values from here.
        self.processed_data: dict[str, dict] = {}

        # Polls the device list for presence; None while no device is tracked.
        self.tracker: VerizonTrackerCoordinator | None = None

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=_interval_minutes(entry.options)),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from API."""
        try:
            data = await self.api.fetch_router_data()
        except VerizonAuthError as err:
            # Starts Home Assistant's re-authentication flow
            raise ConfigEntryAuthFailed(str(err)) from err
        except Exception as err:
            raise UpdateFailed(f"Error communicating with router: {err}") from err
        self.processed_data = await self.hass.async_add_executor_job(
            process_router_data, data
        )
        return data
