"""Regression tests for JavaScript returned by the router."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.verizon_fios.verizon_api import VerizonRouterAPI

from .fake_router import BASIC_JS, FakeRouter

FIXTURES = Path(__file__).with_name("fixtures")
NON_UTF8_DEVICE = (
    b'addROD("known_device_list", {"known_devices": [{"name": "caf\xe9 tablet"}]});\n'
)


async def test_parse_router_fixtures(fake_router: FakeRouter) -> None:
    """Keep quoted names and nested values from both router responses."""
    fake_router.basic_js = (FIXTURES / "cgi_basic.js").read_bytes()
    fake_router.owl_js = (FIXTURES / "cgi_owl.js").read_bytes()
    api = VerizonRouterAPI(fake_router.url, "admin", "pw")

    assert await api.fetch_router_data() == {
        "router_name": 'Test\'s "Lab"',
        "hardware_model": "CR1000A",
        "topology": {"nodes": [{"sta_num": "2"}]},
        "known_devices": {
            "known_devices": [
                {"name": 'Tester\'s "Office" Tablet', "activity": 1},
                {"name": 'Desk\'s "Speaker" [Lab]', "activity": 0},
            ]
        },
        "station_info": {"stations": [{"connect_type": "5G"}]},
    }


@pytest.mark.parametrize(
    ("basic_js", "owl_js"),
    [
        (BASIC_JS.encode("utf-8") + NON_UTF8_DEVICE, ""),
        (BASIC_JS, NON_UTF8_DEVICE),
    ],
    ids=["cgi_basic", "cgi_owl"],
)
async def test_non_utf8_device_name_preserves_payload(
    fake_router: FakeRouter, basic_js: str | bytes, owl_js: str | bytes
) -> None:
    """Replace a bad byte in a name and keep the rest of the response."""
    fake_router.basic_js = basic_js
    fake_router.owl_js = owl_js
    api = VerizonRouterAPI(fake_router.url, "admin", "pw")

    data = await api.fetch_router_data()

    assert data["router_name"] == "TestRouter"
    assert data["known_devices"] == {"known_devices": [{"name": "caf\ufffd tablet"}]}


@pytest.mark.parametrize(
    ("owl_js", "expected"),
    [
        ('addROD("dump_toplogy_station_info", {"stations": []});\n', None),
        (
            'addROD("known_device_list", {"known_devices": []});\n',
            {"known_devices": []},
        ),
    ],
    ids=["missing", "empty"],
)
async def test_distinguish_missing_and_empty_device_list(
    fake_router: FakeRouter, owl_js: str, expected: dict[str, list[object]] | None
) -> None:
    """Keep an empty device list, and don't invent one the router left out."""
    fake_router.owl_js = owl_js
    api = VerizonRouterAPI(fake_router.url, "admin", "pw")

    data = await api.fetch_router_data()

    assert data["router_name"] == "TestRouter"
    assert data.get("known_devices") == expected
