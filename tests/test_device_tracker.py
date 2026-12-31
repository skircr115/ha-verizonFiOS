"""Issue #34: opt-in presence tracking of network devices."""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path

from aiohttp import web
from freezegun.api import FrozenDateTimeFactory
import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache,
)

from custom_components.verizon_fios import diagnostics as diag
from custom_components.verizon_fios import tracking
from custom_components.verizon_fios.const import DOMAIN
from custom_components.verizon_fios.network_devices import parse_network_devices
from custom_components.verizon_fios.verizon_api import (
    VerizonConnectionError,
    VerizonRouterAPI,
)

from .test_logout import SessionRouter

FIXTURES = Path(__file__).with_name("fixtures")
PHONE = "aa:bb:cc:dd:ee:01"
TV = "aa:bb:cc:dd:ee:02"
ENTITY = "device_tracker.my_phone"


def known(mac: str = PHONE, activity: int = 1, **fields) -> dict:
    return {
        "mac": mac.upper(),
        "name": "My Phone",
        "hostname": "phone-host",
        "ip": "192.168.1.50",
        "activity": activity,
        "mac_vendor": "Acme",
        "dev_class": "Phone",
        "device_model": "(null)",
        "device_os": "iOS",
        "time_last_active": "2026-12-27 10:00:00",
        **fields,
    }


def owl(*devices: dict, stations: tuple = ()) -> str:
    return (
        f'addROD("known_device_list", {json.dumps({"known_devices": devices})});\n'
        'addROD("dump_toplogy_station_info", '
        f"{json.dumps({'stations': stations})});\n"
    )


@pytest.fixture
async def router():
    router = SessionRouter()
    router.owl_js = owl(known())
    await router.start()
    yield router
    await router.stop()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch):
    """Control the clock that the away timeout uses."""
    now = [1000.0]
    monkeypatch.setattr(tracking, "monotonic", lambda: now[0])
    return now


async def setup(hass: HomeAssistant, router, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"router_url": router.url, "username": "admin", "password": "pw"},
        options={"tracked_devices": [PHONE], **options},
        unique_id=router.url,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.tracker.async_refresh()
    await hass.async_block_till_done()


async def test_nothing_is_tracked_by_default(hass: HomeAssistant, router) -> None:
    entry = await setup(hass, router, tracked_devices=[])
    assert entry.runtime_data.tracker is None
    assert hass.states.async_entity_ids("device_tracker") == []
    assert router.logins == 1


async def test_tracker_state_and_attributes(hass: HomeAssistant, router) -> None:
    await setup(hass, router)
    state = hass.states.get(ENTITY)
    assert state.state == "home"
    assert state.name == "My Phone"
    attributes = state.attributes
    assert attributes["source_type"] == "router"
    assert attributes["ip"] == "192.168.1.50"
    assert attributes["mac"] == PHONE
    assert attributes["host_name"] == "phone-host"
    assert attributes["manufacturer"] == "Acme"
    assert attributes["device_type"] == "Phone"
    assert attributes["model"] is None
    assert attributes["operating_system"] == "iOS"
    assert attributes["last_active"] == "2026-12-27 10:00:00"


async def test_identity_survives_new_ip_and_names(hass: HomeAssistant, router) -> None:
    entry = await setup(hass, router)
    router.owl_js = owl(known(ip="192.168.1.99", hostname="other", name="Renamed"))
    await poll(hass, entry)
    state = hass.states.get(ENTITY)
    assert (state.name, state.attributes["ip"]) == ("Renamed", "192.168.1.99")
    assert er.async_get(hass).async_get(ENTITY).unique_id == PHONE


async def test_away_only_after_the_timeout(hass: HomeAssistant, router, clock) -> None:
    entry = await setup(hass, router, away_timeout=180)
    router.owl_js = owl(known(activity=0))
    await poll(hass, entry)
    clock[0] += 179
    await poll(hass, entry)
    assert hass.states.get(ENTITY).state == "home"

    # A phone that wakes up in between starts over
    router.owl_js = owl(known())
    await poll(hass, entry)
    router.owl_js = owl(known(activity=0))
    clock[0] += 5
    await poll(hass, entry)
    clock[0] += 179
    await poll(hass, entry)
    assert hass.states.get(ENTITY).state == "home"
    clock[0] += 1
    await poll(hass, entry)
    assert hass.states.get(ENTITY).state == "not_home"

    router.owl_js = owl(known())
    await poll(hass, entry)
    assert hass.states.get(ENTITY).state == "home"


async def test_device_dropped_by_the_router_goes_away(
    hass: HomeAssistant, router
) -> None:
    entry = await setup(hass, router, away_timeout=0)
    router.owl_js = owl(known(TV))
    await poll(hass, entry)
    state = hass.states.get(ENTITY)
    assert (state.state, state.name) == ("not_home", "My Phone")


@pytest.mark.parametrize("failure", ["http", "drop", "empty", "no_list"])
async def test_router_failure_is_unavailable_not_away(
    hass: HomeAssistant, router, clock, failure: str
) -> None:
    entry = await setup(hass, router)
    router.owl_js = owl(known(activity=0))
    await poll(hass, entry)

    if failure == "http":
        router.owl_status = 500
    elif failure == "drop":
        router.owl_status = "drop"
    else:
        router.owl_js = owl() if failure == "empty" else "<html>login</html>"
    await poll(hass, entry)
    assert hass.states.get(ENTITY).state == "unavailable"

    # The outage itself doesn't count towards the away timeout
    clock[0] += 3600
    router.owl_status = 200
    router.owl_js = owl(known(activity=0))
    await poll(hass, entry)
    assert hass.states.get(ENTITY).state == "home"


@pytest.mark.parametrize(
    ("before", "after"), [("home", "home"), ("not_home", "not_home")]
)
async def test_restart_keeps_a_sleeping_phone(
    hass: HomeAssistant, router, before: str, after: str
) -> None:
    mock_restore_cache(hass, [State(ENTITY, before)])
    router.owl_js = owl(known(activity=0))
    await setup(hass, router)
    assert hass.states.get(ENTITY).state == after


async def test_polls_on_its_own_interval_and_stays_logged_in(
    hass: HomeAssistant, router, freezer: FrozenDateTimeFactory
) -> None:
    entry = await setup(hass, router, tracker_interval=20)
    assert entry.runtime_data.tracker.update_interval == timedelta(seconds=20)
    router.requests.clear()
    logins = router.logins
    for _ in range(3):
        freezer.tick(timedelta(seconds=21))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert router.requests == [
        ("GET", "/loginStatus.cgi"),
        ("GET", "/cgi/cgi_owl.js"),
    ] * 3
    assert router.logins == logins

    # The router ended the session: log in again
    router.session_alive = False
    await poll(hass, entry)
    assert router.logins == logins + 1
    assert hass.states.get(ENTITY).state == "home"

    # Unloading logs out
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert router.session_alive is False
    assert router.requests[-1] == ("POST", "/logout.cgi")


async def test_logs_out_when_home_assistant_stops(hass: HomeAssistant, router) -> None:
    await setup(hass, router)
    assert router.session_alive is True
    await hass.async_stop(force=True)
    assert router.session_alive is False


async def test_rejected_password_is_tried_once(
    hass: HomeAssistant, router, freezer: FrozenDateTimeFactory
) -> None:
    """The router locks the login after repeated failures."""
    entry = await setup(hass, router)
    router.accept_login = False
    router.session_alive = False
    router.requests.clear()
    for _ in range(4):
        freezer.tick(timedelta(seconds=40))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert router.requests.count(("POST", "/login.cgi")) == 1
    assert hass.states.get(ENTITY).state == "unavailable"
    assert [f["context"]["source"] for f in hass.config_entries.flow.async_progress()]
    assert entry.state is config_entries.ConfigEntryState.LOADED


async def test_session_limit_is_not_a_wrong_password() -> None:
    class Full(SessionRouter):
        async def _login(self, request):
            return web.json_response({"flag": 2, "maxsession": 5}, status=403)

    router = Full()
    await router.start()
    try:
        with pytest.raises(VerizonConnectionError, match="too many people"):
            await VerizonRouterAPI(router.url, "admin", "pw").validate_credentials()
    finally:
        await router.stop()


async def test_reads_the_list_from_cgi_basic(router) -> None:
    """Some routers have no cgi_owl.js."""
    router.owl_status = 404
    router.basic_js = owl(known())
    api = VerizonRouterAPI(router.url, "admin", "pw")
    assert PHONE in parse_network_devices(await api.fetch_device_data())
    await api.close_device_session()
    assert router.session_alive is False


async def test_options_pick_and_remove_devices(hass: HomeAssistant, router) -> None:
    # Another integration knows the phone, so Home Assistant links the tracker
    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=other.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, PHONE)},
    )
    router.owl_js = owl(known(), known(TV, name="", hostname="tv"))
    entry = await setup(hass, router, tracked_devices=["aa:bb:cc:dd:ee:77"])

    async def choose(devices: list[str] | None) -> list[dict]:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        choices = result["data_schema"].schema["tracked_devices"].config["options"]
        user_input = {"update_interval": 240}
        if devices is not None:
            user_input["tracked_devices"] = devices
        await hass.config_entries.options.async_configure(
            result["flow_id"], user_input
        )
        await hass.async_block_till_done()
        return choices

    assert await choose([PHONE, TV]) == [
        {"value": "aa:bb:cc:dd:ee:77", "label": "aa:bb:cc:dd:ee:77"},
        {"value": PHONE, "label": f"My Phone ({PHONE})"},
        {"value": TV, "label": f"tv ({TV})"},
    ]
    assert sorted(hass.states.async_entity_ids("device_tracker")) == [
        ENTITY,
        "device_tracker.tv",
    ]
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 2  # the router and the phone

    # An empty field is left out of the submitted form
    await choose(None)
    assert hass.states.async_entity_ids("device_tracker") == []
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    assert dr.async_entries_for_config_entry(dr.async_get(hass), other.entry_id)


async def test_last_active_moves_in_steps_while_connected(
    hass: HomeAssistant, router
) -> None:
    """So a connected device doesn't write to the history on every poll."""
    entry = await setup(hass, router)

    async def last_active(time: str, activity: int = 1) -> str:
        router.owl_js = owl(
            known(activity=activity, time_last_active=f"2026-12-27 {time}")
        )
        await poll(hass, entry)
        return hass.states.get(ENTITY).attributes["last_active"][-8:]

    assert await last_active("10:05:00") == "10:00:00"
    assert await last_active("10:16:00") == "10:16:00"
    assert await last_active("10:17:00", activity=0) == "10:17:00"
    assert await last_active("garbage") == " garbage"


async def test_diagnostics_do_not_name_tracked_devices(
    hass: HomeAssistant, router
) -> None:
    entry = await setup(hass, router)
    result = await diag.async_get_config_entry_diagnostics(hass, entry)
    assert PHONE not in json.dumps(result).lower()
    assert result["tracker"]["tracked_devices"] == 1
    assert result["tracker"]["found_in_device_list"] == 1
    assert result["tracker"]["last_update_success"] is True


def test_parse_names_and_sources() -> None:
    data = {
        "topology": {"nodes": [{"device_mac": "02:00:00:00:00:01"}]},
        "known_devices": {
            "known_devices": [
                known("02:00:00:00:00:01"),  # the router itself
                known(TV, name="(null)", hostname=f"unknown_{TV}"),
                known("nonsense"),
                "junk",
            ]
        },
        "station_info": {
            "stations": [
                # The device list wins over the station list
                {"station_mac": TV, "station_name": "ignored", "online": "1"},
                {"station_mac": PHONE, "station_name": "phone", "online": "1"},
            ]
        },
    }
    devices = parse_network_devices(data)
    assert devices.keys() == {TV, PHONE}
    assert devices[TV].label == TV
    assert (devices[PHONE].label, devices[PHONE].connected) == ("phone", True)
    assert parse_network_devices(None) == {}


async def test_real_capture_lists_every_client(router) -> None:
    router.owl_js = (FIXTURES / "cr1000a_owl.js").read_bytes()
    api = VerizonRouterAPI(router.url, "admin", "pw")
    devices = parse_network_devices(await api.fetch_device_data())
    await api.close_device_session()
    # 18 in the device list and 13 more only in the station list
    assert len(devices) == 31
    assert "02:00:00:00:00:01" not in devices
    assert "02:00:00:00:00:0b" not in devices
