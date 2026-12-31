"""Presence of the network devices the user chose to track.

Polls only the router's device list, on its own shorter interval, and only
while at least one device is tracked.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import logging
from time import monotonic
from typing import TYPE_CHECKING, override

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_AWAY_TIMEOUT,
    CONF_TRACKED_DEVICES,
    CONF_TRACKER_INTERVAL,
    DEFAULT_AWAY_TIMEOUT_SECONDS,
    DEFAULT_TRACKER_INTERVAL_SECONDS,
    DOMAIN,
    MIN_TRACKER_INTERVAL_SECONDS,
)
from .network_devices import NetworkDevice, parse_network_devices
from .verizon_api import VerizonAuthError, VerizonRouterAPI

if TYPE_CHECKING:
    from .coordinator import VerizonConfigEntry

_LOGGER = logging.getLogger(__name__)

# "Last active" keeps moving while a device is connected. Passing on every
# step would add a row per device to the history on every poll.
_LAST_ACTIVE_STEP = timedelta(minutes=15)


class VerizonTrackerCoordinator(DataUpdateCoordinator[dict[str, NetworkDevice]]):
    """Polls the router's device list and applies the away timeout."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: VerizonConfigEntry,
        api: VerizonRouterAPI,
        devices: dict[str, NetworkDevice],
    ) -> None:
        """Initialize; ``devices`` supplies names until the first poll."""
        self.api = api
        self.tracked: list[str] = list(entry.options.get(CONF_TRACKED_DEVICES, []))
        self._away_timeout = entry.options.get(
            CONF_AWAY_TIMEOUT, DEFAULT_AWAY_TIMEOUT_SECONDS
        )
        self._home: set[str] = set()
        # When a device that is home was first seen inactive
        self._inactive_since: dict[str, float] = {}
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} device list",
            update_interval=timedelta(
                seconds=max(
                    entry.options.get(
                        CONF_TRACKER_INTERVAL, DEFAULT_TRACKER_INTERVAL_SECONDS
                    ),
                    MIN_TRACKER_INTERVAL_SECONDS,
                )
            ),
        )
        self.data = devices
        entry.async_on_unload(
            hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._async_on_stop)
        )

    async def _async_on_stop(self, _event: Event) -> None:
        """Log out of the router when Home Assistant stops."""
        await self.async_shutdown()

    @override
    async def async_shutdown(self) -> None:
        """Stop polling and log out of the router."""
        await super().async_shutdown()
        # Waits for a poll that is still running
        async with self._debounced_refresh.async_lock():
            await self.api.close_device_session()

    @override
    async def _async_update_data(self) -> dict[str, NetworkDevice]:
        """Fetch the device list."""
        try:
            devices = parse_network_devices(await self.api.fetch_device_data())
            if not devices:
                raise UpdateFailed("The router returned an empty device list")
        except VerizonAuthError as err:
            # Also stops the polling, so a wrong password isn't tried again
            # and again until the router locks the login.
            self._inactive_since.clear()
            raise ConfigEntryAuthFailed(str(err)) from err
        except UpdateFailed:
            self._inactive_since.clear()
            raise
        except Exception as err:
            # Time without an answer from the router is not time away
            self._inactive_since.clear()
            raise UpdateFailed(f"Error reading the device list: {err}") from err

        now = monotonic()
        for mac in self.tracked:
            device = devices.get(mac)
            if device and device.connected:
                self._home.add(mac)
                self._inactive_since.pop(mac, None)
            elif mac in self._home:
                since = self._inactive_since.setdefault(mac, now)
                if now - since >= self._away_timeout:
                    self._home.discard(mac)
                    self._inactive_since.pop(mac)
        return {
            mac: self._steady_last_active(device) for mac, device in devices.items()
        }

    def _steady_last_active(self, device: NetworkDevice) -> NetworkDevice:
        """Keep the previous "last active" of a connected device for a while."""
        previous = (self.data or {}).get(device.mac)
        if not device.connected or not previous or not previous.connected:
            return device
        try:
            moved = datetime.fromisoformat(
                device.last_active or ""
            ) - datetime.fromisoformat(previous.last_active or "")
        except (ValueError, TypeError):
            return device
        if timedelta(0) <= moved < _LAST_ACTIVE_STEP:
            return replace(device, last_active=previous.last_active)
        return device

    @callback
    def async_assume_home(self, mac: str) -> None:
        """Start a device as home, because it was before a restart."""
        if mac not in self._home:
            self._home.add(mac)
            self._inactive_since[mac] = monotonic()

    def is_home(self, mac: str) -> bool:
        """Return True while the device is connected or within the timeout."""
        return mac in self._home
