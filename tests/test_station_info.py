"""Per-band, per-extender and Wi-Fi standard sensors from station data."""

from __future__ import annotations

from custom_components.verizon_fios.processing import process_router_data

ROUTER_MAC = "AA:BB:CC:00:11:22"
EXT_MAC = "AA:BB:CC:00:11:33"
EXT_KEY = "extender_aabbcc001133"


def _station(parent: str, connect_type: str, **fields) -> dict:
    return {"parent_mac": parent, "connect_type": connect_type, **fields}


def _process(stations: list[dict]) -> dict:
    return process_router_data(
        {
            "topology": {
                "nodes": [
                    {"device_mac": ROUTER_MAC, "sta_num": "4"},
                    {"device_mac": EXT_MAC, "sta_num": "2"},
                ]
            },
            "station_info": {"stations": stations},
        }
    )


def test_stations_are_counted_per_band_and_parent() -> None:
    sensors = _process(
        [
            _station(ROUTER_MAC, "2.4G"),
            _station(ROUTER_MAC, "2.4G_iot"),
            _station(ROUTER_MAC, "2.4G_guest"),
            _station(ROUTER_MAC, "5G"),
            _station(ROUTER_MAC, "5G_iptv"),
            _station(ROUTER_MAC, "5G_backhaul"),
            _station(ROUTER_MAC, "6G"),
            _station(ROUTER_MAC, "6G_backhaul"),
            _station(ROUTER_MAC, "Ether"),
            _station(EXT_MAC, "5G"),
            _station(EXT_MAC, "Ether"),
            _station("FF:FF:FF:FF:FF:FF", "5G"),  # unknown parent: ignored
        ]
    )

    for band in (
        "2g",
        "2g_iot",
        "2g_guest",
        "5g",
        "5g_iptv",
        "5g_backhaul",
        "6g",
        "6g_backhaul",
        "ethernet",
    ):
        assert sensors[f"router_devices_{band}"]["value"] == 1, band
    assert sensors[f"{EXT_KEY}_devices_5g"]["value"] == 1
    assert sensors[f"{EXT_KEY}_devices_ethernet"]["value"] == 1
    assert sensors[f"{EXT_KEY}_devices_2g"]["value"] == 0
    assert sensors[f"{EXT_KEY}_devices_2g"]["device_key"] == EXT_KEY


def test_band_quality_metrics() -> None:
    sensors = _process(
        [
            _station(
                ROUTER_MAC,
                "5G",
                signal_strength="-40",
                snr="30",
                rtc="2",
                es="1",
                link_rate="866Mbps",
            ),
            _station(
                ROUTER_MAC,
                "5G",
                signal_strength="-60",
                snr="20",
                rtc="4",
                es="0",
                link_rate="400Mbps",
            ),
            _station(ROUTER_MAC, "2.4G", signal_strength="-70", link_rate="n/a"),
        ]
    )

    assert sensors["router_5g_avg_signal"]["value"] == -50.0
    assert sensors["router_5g_min_signal"]["value"] == -60
    assert sensors["router_5g_max_signal"]["value"] == -40
    assert sensors["router_5g_avg_snr"]["value"] == 25.0
    assert sensors["router_5g_total_retries"]["value"] == 6
    assert sensors["router_5g_total_errors"]["value"] == 1
    assert sensors["router_5g_avg_link_rate"]["value"] == 633.0
    # a link rate that isn't a number is skipped, the rest still counts
    assert sensors["router_2g_avg_signal"]["value"] == -70.0
    assert "router_2g_avg_link_rate" not in sensors
    assert "router_6g_avg_signal" not in sensors


def test_bad_station_values_skip_only_that_station() -> None:
    sensors = _process(
        [
            _station(ROUTER_MAC, "5G", signal_strength="weak"),
            _station(ROUTER_MAC, "5G", signal_strength="-50"),
        ]
    )
    assert sensors["router_devices_5g"]["value"] == 2
    assert sensors["router_5g_avg_signal"]["value"] == -50.0


def test_wifi_standards() -> None:
    sensors = _process(
        [
            _station(ROUTER_MAC, "2.4G", mode="2"),
            _station(ROUTER_MAC, "2.4G", mode="5"),
            _station(ROUTER_MAC, "5G", mode="7"),
            _station(ROUTER_MAC, "5G", mode="8"),
            _station(ROUTER_MAC, "5G", mode="11"),
            _station(ROUTER_MAC, "6G", mode="11"),
            _station(ROUTER_MAC, "5G", mode="99"),
        ]
    )
    assert sensors["router_devices_wifi_4"]["value"] == 3
    assert sensors["router_devices_wifi_5"]["value"] == 1
    assert sensors["router_devices_wifi_6"]["value"] == 1
    assert sensors["router_devices_wifi_6e"]["value"] == 1
    assert sensors["router_devices_wifi_6e"]["name"] == "WiFi 6E Devices"
