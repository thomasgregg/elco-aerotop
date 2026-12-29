"""Galevo beta protocol, authentication, and capability regressions."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from test_api import FakeResponse, FakeSession, login_responses

from custom_components.elco_aerotop import api as api_module
from custom_components.elco_aerotop.api import (
    ElcoApiClient,
    ElcoAuthenticationError,
    ElcoGalevoPlantDataError,
    ElcoResponseError,
)
from custom_components.elco_aerotop.control_mapping import (
    dhw_operation,
    zone_hvac_mode,
    zone_hvac_modes,
    zone_mode_for_hvac,
)
from custom_components.elco_aerotop.galevo import next_time_program_transition, time_program_level
from custom_components.elco_aerotop.models import PlantState, ZoneState, plant_menu_select


def _client(*responses, family=3):
    session = FakeSession(list(responses))
    client = ElcoApiClient(session, "user", "pass", "SYNTHETIC_GW", "https://example.test")
    client._authenticated = True
    client._mobile_token = "stale-token"
    client.last_features_response = {"data": {"plant": {"systemType": family}}}
    return client, session


@pytest.mark.parametrize("family", ["bad", 3.5, None, False, {}, 99])
async def test_invalid_family_cannot_submit_bsb_temperatures(family):
    client, session = _client(family=family)
    zone = ZoneState.parse(1, {"chComfortTemp": 21, "chReducedTemp": 17, "isCoolingActive": False})
    with pytest.raises(ValueError, match="family"):
        await client.async_set_zone_temperatures(zone, comfort=22, reduced=17)
    assert not session.calls


@pytest.mark.parametrize("flag", ["invalid", "error", "available", "isAvailable"])
@pytest.mark.parametrize("source", ["comf", "econ", "ZoneComfortTemp", "ZoneEconomyTemp"])
async def test_invalid_galevo_pair_cannot_submit_even_with_a_second_value(flag, source):
    client, session = _client()
    raw = {"comf": {"value": 21}, "econ": {"value": 17}}
    items = {
        "PlantMode:0": {"value": 1},
        "ZoneComfortTemp:1": {"value": 21},
        "ZoneEconomyTemp:1": {"value": 17},
    }
    entry = raw[source] if source in raw else items[f"{source}:1"]
    entry[flag] = flag in ("invalid", "error")
    zone = ZoneState.from_galevo(1, raw, items)
    with pytest.raises(ValueError, match="both zone temperatures"):
        await client.async_set_zone_temperatures(zone, comfort=22, reduced=17)
    assert not session.calls


async def test_repeated_items_and_invalid_zones_cannot_replace_valid_readings():
    rows = [
        {"id": "OutsideTemp", "value": 4},
        {"id": "DhwTemp", "value": 50, "readOnly": True},
        {"id": "DhwTemp", "value": 52, "readOnly": False},
        {"id": "ZoneMode", "zone": 1.5, "value": 2},
        {"id": "ZoneMode", "zone": True, "value": 3},
        {"id": "ZoneMode", "zone": "2", "value": 1},
    ]
    for ordered in (rows, rows[::-1]):
        client, _ = _client(FakeResponse(json_data={"data": {"items": ordered}}))
        items = await client.async_get_system_items({}, [1, 2])
        assert items["OutsideTemp:0"]["value"] == 4
        assert items["ZoneMode:2"]["value"] == 1
        assert "ZoneMode:1" not in items
        assert PlantState.from_galevo(items).dhw_always_temperature.value is None
        zones = [{"num": n} for n in (1.5, True, 0, -2, "2", "3.1")]
        assert await client.async_get_zone_numbers({"zones": zones}) == [2]
        with pytest.raises(ElcoResponseError, match="zone number"):
            await client.async_get_zone_numbers({"zones": [{"num": 1.5}]})
        assert await client.async_get_zone_numbers({}) == [1]


def test_binary_readings_reject_unexpected_numbers():
    for raw in (-1, 0.5, 2, 255, float("nan"), float("inf")):
        items = {"IsFlameOn:0": {"value": raw}, "IsHeatingPumpOn:0": {"value": raw}}
        plant = PlantState.from_galevo(items)
        assert plant.flame_on is None and plant.heat_pump_on is None
        assert ZoneState.from_galevo(1, {"heat": raw}, {}).heating_active is None
        assert PlantState.parse({"flameSensor": raw}).flame_on is None


def test_schedule_agreement_and_in_place_changes():
    now = datetime(2026, 12, 7, 9, tzinfo=ZoneInfo("Europe/Berlin"))
    slices = [{"from": 0, "temp": 0}, {"from": 0, "temp": 0}]
    schedule = {"Dhw": {"defaultTemp": 0, "plans": [{"days": [1], "slices": slices}]}}
    assert time_program_level(schedule, "Dhw", now) == 0
    slices[1]["temp"] = 1
    assert time_program_level(schedule, "Dhw", now) is None
    assert next_time_program_transition(schedule, "Dhw", now) is None
    slices[0]["temp"] = 1
    assert time_program_level(schedule, "Dhw", now) == 1


async def test_web_metering_renews_only_the_cookie_session():
    report = {"oldestMonth": "January 2025", "asKwhRaw": {"histogramData": []}}
    client, session = _client(
        FakeResponse(status=401),
        *login_responses(),
        FakeResponse(json_data={"ok": True, "data": report}),
    )
    features = {"hasMetering": True}
    assert await client.async_get_metering(features, has_cooling=False, retry_auth=True) == report
    assert client._mobile_token == "stale-token"
    requests = [call for call in session.calls if "/PlantMetering/GetData/" in call[1]]
    assert len(requests) == 2
    for method, _, kwargs in requests:
        assert method == "POST"
        assert kwargs["json"] == {"features": features, "hasCooling": False}
        assert kwargs["headers"]["X-Requested-With"] == "XMLHttpRequest"
        assert "ar.authToken" not in kwargs["headers"]


async def test_galevo_renews_cookie_and_mobile_token_independently():
    client, session = _client(
        FakeResponse(status=401),
        *login_responses(),
        FakeResponse(json_data={"data": {"items": [{"id": "OutsideTemp", "value": 4}]}}),
        FakeResponse(status=401),
        FakeResponse(json_data={"token": "renewed-token"}),
        FakeResponse(json_data={"data": {"mod": {"value": 3}}}),
    )
    data, items = await client.async_get_galevo_data({}, [1])
    assert data.zones[1].mode.value == 1
    assert items["OutsideTemp:0"]["value"] == 4
    assert session.calls[-1][2]["headers"]["ar.authToken"] == "renewed-token"
    assert sum("/accounts/login" in url for _, url, _ in session.calls) == 1


@pytest.mark.parametrize(
    "payload",
    [{"success": False}, {"data": {}}, {"data": {"items": []}}, {"data": None}],
)
async def test_malformed_core_item_response_is_not_a_snapshot(payload):
    client, _ = _client(FakeResponse(json_data=payload))
    with pytest.raises(ElcoResponseError):
        await client.async_get_galevo_data({}, [1])


async def test_malformed_zone_cannot_publish_a_partial_snapshot():
    client, _ = _client(
        FakeResponse(json_data={"data": {"items": [{"id": "OutsideTemp", "value": 4}]}}),
        FakeResponse(json_data={"data": {"room": 20}}),
        FakeResponse(json_data={"data": {"message": "offline"}}),
    )
    with pytest.raises(ElcoResponseError, match="unexpected payload"):
        await client.async_get_galevo_data({}, [1, 2])
    assert client.last_system_items == {}


@pytest.mark.parametrize(
    "zone_response",
    [
        FakeResponse(json_data={"data": {"message": "offline"}}),
        FakeResponse(status=404),
        TimeoutError(),
    ],
    ids=["bad-payload", "not-found", "timeout"],
)
async def test_poll_isolates_failed_zone_and_continues_with_later_zones(zone_response):
    plant_response = FakeResponse(
        json_data={
            "data": {
                "items": [
                    {"id": "DhwStorageTemperature", "value": 47},
                    {"id": "ZoneMeasuredTemp", "zone": 1, "value": 19},
                ]
            }
        }
    )
    client, session = _client(
        plant_response,
        zone_response,
        FakeResponse(json_data={"data": {"room": 21}}),
    )

    data, items = await client.async_get_galevo_data({}, [1, 2], allow_partial_zones=True)

    assert data.plant.dhw_current_temperature == 47
    assert data.unavailable_zones == (1,)
    assert data.zones[1].room_temperature is None
    assert data.zones[2].room_temperature == 21
    assert data.zones[2].raw == {"room": 21}
    assert not hasattr(data, "get_data_responses")
    assert "ZoneMeasuredTemp:1" not in items
    assert [url.rsplit("/", 1)[-1] for method, url, _ in session.calls if method == "GET"] == [
        "1",
        "2",
    ]


@pytest.mark.parametrize("recovered", [True, False])
async def test_poll_retries_only_the_transiently_failing_zone(monkeypatch, recovered):
    monkeypatch.setattr(api_module, "_SAFE_READ_RETRY_DELAY_SECONDS", 0)
    retry = (
        FakeResponse(json_data={"data": {"room": 20}}) if recovered else FakeResponse(status=503)
    )
    client, session = _client(
        FakeResponse(json_data={"data": {"items": [{"id": "OutsideTemp", "value": 4}]}}),
        FakeResponse(status=503),
        retry,
        FakeResponse(json_data={"data": {"room": 21}}),
    )

    data, _ = await client.async_get_galevo_data({}, [1, 2], allow_partial_zones=True)

    assert len(session.calls) == 4
    assert [url.rsplit("/", 1)[-1] for method, url, _ in session.calls if method == "GET"] == [
        "1",
        "1",
        "2",
    ]
    assert data.unavailable_zones == (() if recovered else (1,))
    assert data.zones[1].room_temperature == (20 if recovered else None)
    assert data.zones[2].room_temperature == 21


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"id": "ZoneMeasuredTemp", "zone": 1, "value": 21}],
        [{"id": "OutsideTemp", "value": None}],
        [{"id": "OutsideTemp", "value": 4, "available": False}],
    ],
    ids=["empty", "zones-only", "null-value", "unavailable"],
)
async def test_poll_requires_usable_plant_data_before_reading_zones(items):
    client, session = _client(FakeResponse(json_data={"data": {"items": items}}))

    with pytest.raises(ElcoGalevoPlantDataError):
        await client.async_get_galevo_data({}, [1, 2], allow_partial_zones=True)

    assert len(session.calls) == 1


async def test_poll_classifies_non_json_plant_body_as_unusable():
    client, session = _client(FakeResponse(json_data=ValueError("invalid JSON")))

    with pytest.raises(ElcoGalevoPlantDataError, match="did not return JSON"):
        await client.async_get_galevo_data({}, [1], allow_partial_zones=True)

    assert len(session.calls) == 1


async def test_poll_recovers_a_transient_plant_failure_before_fetching_zones(monkeypatch):
    monkeypatch.setattr(api_module, "_SAFE_READ_RETRY_DELAY_SECONDS", 0)
    client, session = _client(
        FakeResponse(status=503),
        FakeResponse(json_data={"data": {"items": [{"id": "OutsideTemp", "value": 4}]}}),
        FakeResponse(json_data={"data": {"room": 20}}),
    )

    data, _ = await client.async_get_galevo_data({}, [1], allow_partial_zones=True)

    assert [method for method, _, _ in session.calls] == ["POST", "POST", "GET"]
    assert data.plant.outside_temperature == 4
    assert data.zones[1].room_temperature == 20
    assert not data.unavailable_zones


@pytest.mark.parametrize(("status", "headers"), [(429, {}), (503, {"Retry-After": "120"})])
async def test_poll_stops_after_zone_rate_limit_or_retry_after(status, headers):
    client, session = _client(
        FakeResponse(json_data={"data": {"items": [{"id": "OutsideTemp", "value": 4}]}}),
        FakeResponse(json_data={"data": {"room": 20}}),
        FakeResponse(status=status, headers=headers),
    )

    with pytest.raises(ElcoResponseError) as exc:
        await client.async_get_galevo_data({}, [1, 2, 3], allow_partial_zones=True)

    assert exc.value.status == status
    assert exc.value.retry_after == (120 if headers else None)
    assert len(session.calls) == 3
    assert client.last_system_items == {}


@pytest.mark.parametrize(
    "error",
    [ElcoAuthenticationError("Session rejected"), asyncio.CancelledError()],
    ids=["reauth", "shutdown"],
)
async def test_poll_does_not_hide_zone_authentication_failure_or_cancellation(monkeypatch, error):
    client, _ = _client(
        FakeResponse(json_data={"data": {"items": [{"id": "OutsideTemp", "value": 4}]}})
    )
    read_zone = AsyncMock(side_effect=error)
    monkeypatch.setattr(client, "async_get_galevo_zone", read_zone)

    with pytest.raises(type(error)):
        await client.async_get_galevo_data({}, [1, 2], allow_partial_zones=True)

    read_zone.assert_awaited_once_with(1)


async def test_bsb_keeps_optional_probe_language_and_does_not_retry_auth():
    client, session = _client(FakeResponse(status=401), family=5)

    with pytest.raises(ElcoAuthenticationError):
        await client.async_get_system_items({}, [1], culture="de")
    assert len(session.calls) == 1
    body = session.calls[0][2]["json"]
    assert body["culture"] == "en"
    assert {"id": "ZoneComfortCoolingTemp", "zn": 1} not in body["items"]


async def test_debug_log_does_not_include_gateway_or_response_details(caplog):
    client, _ = _client(
        FakeResponse(json_data={"data": {"plantName": "PRIVATE_SAMPLE_NAME"}}),
        FakeResponse(json_data={"data": {}}),
    )
    with caplog.at_level(logging.DEBUG, logger=api_module.__name__):
        await client._request_payload("GET", "/sample/SYNTHETIC_GW")
        await client._request_mobile_payload("/mobile/SYNTHETIC_GW")
    assert not caplog.records
    client, _ = _client(FakeResponse(status=500, text_data="PRIVATE_SAMPLE_NAME"))
    with (
        caplog.at_level(logging.DEBUG, logger=api_module.__name__),
        pytest.raises(ElcoResponseError),
    ):
        await client._request_payload("GET", "/sample/SYNTHETIC_GW")
    assert "<gateway>" in caplog.text
    assert "SYNTHETIC_GW" not in caplog.text
    assert "PRIVATE_SAMPLE_NAME" not in caplog.text


async def test_read_only_modes_never_reach_transport_but_temperature_can_change():
    client, session = _client(FakeResponse(json_data={"success": True}))
    items = {
        "DhwMode:0": {"value": 2, "options": [0, 1, 2], "readOnly": True},
        "DhwTemp:0": {"value": 55},
        "ZoneMode:1": {"value": 3, "ro": True},
    }
    plant = PlantState.from_galevo(items)
    zone = ZoneState.from_galevo(1, {"mod": {"value": 3, "allowedOptions": [2, 3]}}, items)
    assert zone.mode.options
    with pytest.raises(ValueError, match="read-only"):
        await client.async_set_zone_mode(plant, zone, mode=3)
    with pytest.raises(ValueError, match="read-only"):
        await client.async_set_galevo_dhw_settings(plant, comfort=None, reduced=None, mode=0)
    assert not session.calls
    await client.async_set_galevo_dhw_settings(
        plant, comfort=54, reduced=None, mode=plant.dhw_mode.value
    )
    assert len(session.calls) == 1
    assert session.calls[0][1].endswith("/dhwTemp")


@pytest.mark.parametrize("family, reason", [(5, "read-only"), (99, "Unsupported controller")])
async def test_restricted_bsb_point_never_reaches_transport(family, reason):
    client, session = _client(family=family)
    point = {"address": "2950646", "valueAsNumber": 1.2, "readOnly": True}
    with pytest.raises(ValueError, match=reason):
        await client.async_write_bsb_point(point, 1.3)
    assert not session.calls


async def test_zone_off_and_current_mode_have_distinct_wire_meanings(monkeypatch):
    monkeypatch.setattr(api_module, "GALEVO_WRITES_ENABLED", True)
    client, session = _client(FakeResponse(json_data={"success": True}))
    items = {"ZoneMode:1": {"value": 0, "options": [0, 2, 3]}}
    zone = ZoneState.from_galevo(1, {}, items)
    assert zone_hvac_mode(zone.mode) == "off"
    assert zone_hvac_modes(zone.mode) == ("off", "auto", "heat")
    await client.async_set_zone_mode(
        PlantState.from_galevo({}), zone, mode=zone_mode_for_hvac(zone.mode, "heat")
    )
    assert session.calls[-1][2]["json"] == {"new": 2, "old": 0}


async def test_always_active_target_is_separate_from_scheduled_and_measured(monkeypatch):
    monkeypatch.setattr(api_module, "GALEVO_WRITES_ENABLED", True)
    client, session = _client(FakeResponse(json_data={"success": True}))
    plant = PlantState.from_galevo(
        {
            "DhwMode:0": {"value": 2, "options": [0, 1, 2], "optTexts": ["Aus", "Zeit", "Immer"]},
            "DhwTemp:0": {"value": 55},
            "DhwTimeProgComfortTemp:0": {"value": 48},
        }
    )
    assert plant.dhw_current_temperature is None
    assert plant.dhw_target_temperature.value == 55
    assert dhw_operation(plant.dhw_mode) == "performance"
    await client.async_set_galevo_dhw_settings(plant, comfort=54, reduced=None, mode=None)
    assert session.calls[-1][1].endswith("/dhwTemp")
    assert session.calls[-1][2]["json"] == {"new": 54, "old": 55}


async def test_dhw_mode_can_change_without_temperature_and_combined_changes_are_rejected(
    monkeypatch,
):
    monkeypatch.setattr(api_module, "GALEVO_WRITES_ENABLED", True)
    client, session = _client(FakeResponse(json_data={"success": True}))
    plant = PlantState.from_galevo({"DhwMode:0": {"value": 2, "options": [0, 2]}})
    with pytest.raises(ValueError, match="separately"):
        await client.async_set_galevo_dhw_settings(plant, comfort=50, reduced=None, mode=0)
    assert session.calls == []
    await client.async_set_galevo_dhw_settings(plant, comfort=None, reduced=None, mode=0)
    assert session.calls[-1][2]["json"] == {"new": 0, "old": 2}


@pytest.mark.parametrize(
    ("value", "flags"),
    [
        (6, {}),
        (3.1, {}),
        (4.5, {}),
        (5.1, {}),
        (True, {}),
        (3, {"available": False}),
        (4, {"error": True}),
        (5, {"invalid": True}),
    ],
)
def test_observed_dhw_mode_requires_an_exact_healthy_reading(value, flags):
    plant = PlantState.from_galevo(
        {"DhwMode:0": {"value": value, "options": list(range(6)), **flags}}
    )
    assert plant.dhw_mode.value is None
    assert plant.dhw_enabled is None
    assert [option.value for option in plant.dhw_mode.options] == [0, 1, 3]


@pytest.mark.parametrize(("raw", "state"), [(3, "hc_hp"), (4, "hc_hp_40"), (5, "eco")])
async def test_galevo_observed_mode_never_sent_as_a_command(raw, state):
    client, session = _client()
    items = {
        "DhwMode:0": {"value": float(raw), "options": list(range(6)), "readOnly": False},
        "DhwTimeProgComfortTemp:0": {"value": 53},
        "DhwTimeProgEconomyTemp:0": {"value": 40},
        "DhwTemp:0": {"value": 55},
    }
    plant = PlantState.from_galevo(items)
    assert dhw_operation(plant.dhw_mode, galevo=True) == state
    observed_mode = plant.dhw_mode.value
    if raw in (3, 4):
        assert dhw_operation(plant.dhw_mode) is None
    assert plant.dhw_enabled is True
    assert plant.dhw_mode.read_only
    for comfort, reduced, mode in [(52, None, None), (None, 39, None), (None, None, 1)]:
        with pytest.raises(ValueError, match="read-only"):
            await client.async_set_galevo_dhw_settings(
                plant, comfort=comfort, reduced=reduced, mode=mode
            )
    items["DhwMode:0"]["value"] = 1
    plant = PlantState.from_galevo(items)
    assert [option.value for option in plant.dhw_mode.options] == [0, 1, 3]
    with pytest.raises(ValueError, match="Unsupported DHW mode"):
        await client.async_set_galevo_dhw_settings(
            plant, comfort=None, reduced=None, mode=observed_mode
        )
    assert session.calls == []


async def test_dhw_comfort_write_requires_current_mode(monkeypatch):
    monkeypatch.setattr(api_module, "GALEVO_WRITES_ENABLED", True)
    client, session = _client(FakeResponse(json_data={"success": True}))
    plant = PlantState.from_galevo(
        {
            "DhwMode:0": {"options": [0, 1, 2]},
            "DhwTimeProgComfortTemp:0": {"value": 53},
            "DhwTimeProgEconomyTemp:0": {"value": 40},
            "DhwTemp:0": {"value": 55},
        }
    )
    with pytest.raises(ValueError, match="current DHW mode"):
        await client.async_set_galevo_dhw_settings(plant, comfort=52, reduced=None, mode=None)
    assert session.calls == []


@pytest.mark.parametrize(
    ("key", "flag", "mode", "comfort", "reduced"),
    [
        ("DhwTimeProgComfortTemp:0", "readOnly", 1, 52, None),
        ("DhwTimeProgEconomyTemp:0", "ro", 1, None, 41),
        ("DhwTemp:0", "readOnly", 2, 54, None),
    ],
)
async def test_dedicated_dhw_write_respects_read_only_items(key, flag, mode, comfort, reduced):
    client, session = _client(FakeResponse(json_data={"success": True}))
    items = {
        "DhwMode:0": {"value": mode, "options": [0, 1, 2]},
        "DhwTimeProgComfortTemp:0": {"value": 53},
        "DhwTimeProgEconomyTemp:0": {"value": 40},
        "DhwTemp:0": {"value": 55},
    }
    items[key][flag] = True
    with pytest.raises(ValueError, match="read-only"):
        await client.async_set_galevo_dhw_settings(
            PlantState.from_galevo(items), comfort=comfort, reduced=reduced, mode=None
        )
    assert session.calls == []


async def test_dedicated_dhw_write_can_preserve_a_read_only_companion():
    client, session = _client(FakeResponse(json_data={"success": True}))
    plant = PlantState.from_galevo(
        {
            "DhwMode:0": {"value": 1},
            "DhwTimeProgComfortTemp:0": {"value": 53},
            "DhwTimeProgEconomyTemp:0": {"value": 40, "readOnly": True},
        }
    )
    await client.async_set_galevo_dhw_settings(plant, comfort=52, reduced=None, mode=None)
    assert session.calls[-1][2]["json"] == {
        "new": {"comf": 52, "econ": 40},
        "old": {"comf": 53, "econ": 40},
    }


async def test_individual_comfort_gate_still_allows_only_unchanged_economy(monkeypatch):
    monkeypatch.setattr(api_module, "GALEVO_WRITES_ENABLED", False)
    client, session = _client(FakeResponse(json_data={"success": True}))
    with pytest.raises(ValueError, match="disabled"):
        await client.async_set_galevo_dhw_timeprog_temperatures(
            comfort=52, economy=41, old_comfort=53, old_economy=40
        )
    assert session.calls == []
    await client.async_set_galevo_dhw_timeprog_temperatures(
        comfort=52, economy=40, old_comfort=53, old_economy=40
    )
    _, url, options = session.calls[-1]
    assert url.endswith("/dhwTimeProgTemperatures")
    assert options["json"] == {
        "new": {"comf": 52, "econ": 40},
        "old": {"comf": 53, "econ": 40},
    }


async def test_writable_boolean_data_item_keeps_the_gateway_wire_type():
    client, session = _client(FakeResponse(json_data={"success": True}))
    item = {"id": "IsQuite", "zone": 0, "value": False}
    await client.async_set_galevo_data_item(item, 1.0)
    _, _, options = session.calls[-1]
    sent = options["json"]["items"][0]
    assert sent["value"] is True
    assert sent["prevValue"] is False


@pytest.mark.parametrize(
    "item_id,old,new,options",
    [
        ("IsDhwBoost", 0.0, 1.0, [0, 1]),
        ("IsDhwBoost", 1.0, 0.0, [0, 1]),
        ("IsQuite", False, 1.0, [0, 1]),
        ("AutomaticThermoregulation", 0, 1, [0, 1]),
        ("HybridMode", 0, 2, [0, 2, 3]),
    ],
)
async def test_enum_zero_bounds_do_not_override_options(item_id, old, new, options):
    client, session = _client(FakeResponse(json_data={"success": True}))
    item = {
        "id": item_id,
        "value": old,
        "kind": 3,
        "min": 0.0,
        "max": 0.0,
        "step": 0.0,
        "options": options,
        "readOnly": False,
        "expiresOn": 42,
    }
    await client.async_set_galevo_data_item(item, new)
    assert len(session.calls) == 1
    sent = session.calls[0][2]["json"]["items"][0]
    assert sent["value"] == new and isinstance(sent["value"], bool) == isinstance(old, bool)
    assert sent["prevValue"] == old and sent["prevExpiresOn"] == 42
    assert item["value"] == old


@pytest.mark.parametrize(
    "changes",
    [
        {"readOnly": True},
        {"ro": True},
        {"invalid": True},
        {"available": False},
        {"options": [0, 2]},
        {"options": []},
        {"options": None},
        {"options": [0, 1, None]},
        {"options": [0, 1, float("inf")]},
        {"options": "0,1"},
        {"kind": 1},
        {"step": 0.5},
        {"min": -1},
    ],
)
async def test_enum_rejects_unsafe_overrides(changes):
    client, session = _client()
    item = dict(kind=3, value=0, min=0, max=0, step=0, options=[0, 1])
    with pytest.raises(ValueError):
        await client.async_set_galevo_data_item({**item, **changes}, 1)
    assert session.calls == []


async def test_dhw_read_skips_zones_and_preserves_cooling_cache():
    client, session = _client(
        FakeResponse(json_data={"data": {"items": [{"id": "IsDhwBoost", "value": 0}]}})
    )
    cached = {"ZoneComfortCoolingTemp:1": {"value": 25}}
    client.last_system_items = cached.copy()
    data, items = await client.async_get_galevo_data({}, [1, 2, 3], dhw_only=True)
    assert not data.zones and items == {"IsDhwBoost:0": {"id": "IsDhwBoost", "value": 0}}
    assert client.last_system_items == cached
    assert len(session.calls) == 1
    body = session.calls[0][2]["json"]
    assert body["useCache"] is False
    assert {item["zn"] for item in body["items"]} == {0}
    assert {item["id"] for item in body["items"]} == {
        "DhwMode",
        "DhwTemp",
        "DhwTimeProgComfortTemp",
        "DhwTimeProgEconomyTemp",
        "DhwStorageTemperature",
        "IsDhwBoost",
    }


async def test_galevo_cooling_setpoint_writes_only_the_changed_item():
    client, session = _client(FakeResponse(json_data={"success": True}))
    items = {
        "PlantMode:0": {"value": 3},
        "ZoneComfortCoolingTemp:1": {
            "id": "ZoneComfortCoolingTemp",
            "zone": 1,
            "value": 22,
            "min": 17,
            "max": 27,
        },
        "ZoneEconomyCoolingTemp:1": {
            "id": "ZoneEconomyCoolingTemp",
            "zone": 1,
            "value": 27,
            "min": 22,
            "max": 30,
        },
    }
    client.last_system_items = items
    zone = ZoneState.from_galevo(1, {}, items)
    assert zone.uses_cooling_setpoints and zone.cooling_active is None
    await client.async_set_zone_temperatures(zone, comfort=23, reduced=27, cooling=True)
    _, url, options = session.calls[-1]
    assert url.endswith("/dataItems/SYNTHETIC_GW/set")
    assert len(options["json"]["items"]) == 1
    assert options["json"]["items"][0] == {
        **items["ZoneComfortCoolingTemp:1"],
        "value": 23,
        "prevValue": 22,
    }


@pytest.mark.parametrize(("plant_mode", "cooling"), [(1, True), (3, False)])
async def test_galevo_inactive_setpoint_never_reaches_transport(plant_mode, cooling):
    client, session = _client()
    items = {
        "PlantMode:0": {"value": plant_mode},
        "ZoneComfortTemp:1": {"value": 20},
        "ZoneComfortCoolingTemp:1": {"value": 20},
        "ZoneEconomyTemp:1": {"value": 17},
        "ZoneEconomyCoolingTemp:1": {"value": 17},
    }
    client.last_system_items = items
    zone = ZoneState.from_galevo(1, {}, items)
    with pytest.raises(ValueError, match="temperatures can only be changed"):
        await client.async_set_zone_temperatures(zone, comfort=16.5, reduced=17, cooling=cooling)
    assert session.calls == []


async def test_galevo_heating_preserves_the_companion_and_permissions():
    client, session = _client(FakeResponse(json_data={"success": True}))
    items = {
        "PlantMode:0": {"value": 1},
        "ZoneComfortTemp:1": {"value": 21, "ro": True},
        "ZoneEconomyTemp:1": {"value": 17},
    }
    raw = {"comf": {"value": 21}, "econ": {"value": 17}}
    zone = ZoneState.from_galevo(1, raw, items)
    with pytest.raises(ValueError, match="read-only"):
        await client.async_set_zone_temperatures(zone, comfort=22, reduced=17)
    assert session.calls == []

    # The writable reduced target can change while the old comfort value is preserved.
    await client.async_set_zone_temperatures(zone, comfort=21, reduced=16)
    _, url, options = session.calls[-1]
    assert url.endswith("/zones/SYNTHETIC_GW/1/temperatures")
    assert options["json"] == {"old": {"comf": 21, "econ": 17}, "new": {"comf": 21, "econ": 16}}


@pytest.mark.parametrize(
    ("overrides", "value"),
    [
        ({"readOnly": True}, 21),
        ({"invalid": True}, 21),
        ({}, 21.25),
        ({}, 45),
        ({}, float("nan")),
        ({"kind": 3, "options": [20, 45]}, 45),
        ({"kind": 3, "options": [20, 21.25]}, 21.25),
    ],
)
async def test_data_item_validation_prevents_requests(monkeypatch, overrides, value):
    monkeypatch.setattr(api_module, "GALEVO_WRITES_ENABLED", True)
    client, session = _client()
    item = {
        "id": "HeatingFlowTemp",
        "value": 20,
        "readOnly": False,
        "min": 10,
        "max": 35,
        "step": 0.5,
        **overrides,
    }
    with pytest.raises(ValueError):
        await client.async_set_galevo_data_item(item, value)
    assert session.calls == []


# Anonymized program-7 (DHW) response captured from a live Galevo gateway,
# retaining the actual API envelope: program-name key, plans with Sunday=0
# day numbering, minute-of-day slice starts, level table metadata. Weekday
# comfort 05:45-19:00, weekend comfort 07:00-19:00, reduced otherwise.
_PROGRAM_7_WIRE_RESPONSE = {
    "Dhw": {
        "plans": [
            {
                "days": [1, 2, 3, 4, 5],
                "slices": [
                    {"from": 0, "temp": 0},
                    {"from": 345, "temp": 1},
                    {"from": 1140, "temp": 0},
                ],
            },
            {
                "days": [6, 0],
                "slices": [
                    {"from": 0, "temp": 0},
                    {"from": 420, "temp": 1},
                    {"from": 1140, "temp": 0},
                ],
            },
        ],
        "allowedTemp": [0, 1],
        "defaultTemp": 0,
        "baseTemp": 0.0,
        "tick": 0.0,
        "maxSwitches": 12,
        "ext": True,
    }
}


@pytest.mark.parametrize(
    ("envelope", "expected"),
    [
        ("zone_only", None),
        ("invalid_dhw", None),
        ("zone_before_dhw", 1),
        ("flat", 1),
    ],
)
def test_dhw_uses_only_the_requested_program(envelope, expected):
    dhw = _PROGRAM_7_WIRE_RESPONSE["Dhw"].copy()
    del dhw["allowedTemp"]  # Optional when the gateway omits the field.
    zone = {"defaultTemp": 0, "plans": [{"days": [1], "slices": []}]}
    payloads = {
        "zone_only": {"Zone1": zone},
        "invalid_dhw": {"Dhw": {}, "Zone1": zone},
        "zone_before_dhw": {"Zone1": zone, "Dhw": dhw},
        "flat": dhw,
    }
    now = datetime(2026, 12, 7, 12, tzinfo=ZoneInfo("Europe/Berlin"))
    schedules = {"Dhw": payloads[envelope]}
    assert time_program_level(schedules, "Dhw", now) == expected
    boundary = now.replace(hour=19) if expected is not None else None
    assert next_time_program_transition(schedules, "Dhw", now) == boundary


async def test_program_7_wire_response_decodes_into_correct_levels():
    client, session = _client(FakeResponse(json_data=_PROGRAM_7_WIRE_RESPONSE))
    decoded = await client.async_get_galevo_time_prog("Dhw")

    # The decoder hands the envelope through and the evaluator reads it.
    assert isinstance(decoded, dict)
    schedules = {"Dhw": decoded}
    berlin = ZoneInfo("Europe/Berlin")

    # Monday 2026-12-07: reduced at 05:44, comfort at 05:45, reduced at 19:00.
    assert time_program_level(schedules, "Dhw", datetime(2026, 12, 7, 5, 44, tzinfo=berlin)) == 0
    assert time_program_level(schedules, "Dhw", datetime(2026, 12, 7, 5, 45, tzinfo=berlin)) == 1
    assert time_program_level(schedules, "Dhw", datetime(2026, 12, 7, 19, 0, tzinfo=berlin)) == 0

    # Sunday 2026-12-13: comfort starts at the weekend's later 07:00.
    assert time_program_level(schedules, "Dhw", datetime(2026, 12, 13, 6, 59, tzinfo=berlin)) == 0
    assert time_program_level(schedules, "Dhw", datetime(2026, 12, 13, 7, 0, tzinfo=berlin)) == 1

    method, url, _ = session.calls[-1]
    assert method == "GET"
    assert "/remote/timeProgs/SYNTHETIC_GW/7" in url


async def test_plant_menu_requests_only_known_leaves_without_writing():
    item = {"id": "U6_9_3", "value": 0}
    other = {"id": "U6_9_2", "value": 2}
    client, session = _client(FakeResponse(json_data={"data": [other, item]}))
    assert await client.async_get_galevo_plant_menu(()) == {}
    with pytest.raises(ValueError, match="Unsupported"):
        await client.async_get_galevo_plant_menu(("U6_9_3", "U6_9_2"))
    result = await client.async_get_galevo_plant_menu(("U6_9_3", "U6_9_3"))
    assert result == {"U6_9_3": item}
    [(method, url, kwargs)] = session.calls
    assert method == "GET"
    assert url.endswith("/R2/PlantMenu/Refresh?id=SYNTHETIC_GW&paramIds=U6_9_3")
    assert kwargs["json"] is None
    assert not client.last_system_items


async def test_hybrid_menu_rejects_missing_ambiguous_or_malformed_responses():
    item = {"id": "U6_9_3", "value": 0}
    client, session = _client(
        FakeResponse(json_data={"data": [None, {"id": "U6_9_30", "value": 2}]}),
        FakeResponse(json_data={"data": [item, item]}),
        FakeResponse(json_data={"data": {}}),
        FakeResponse(status=403),
    )
    assert await client.async_get_galevo_plant_menu(("U6_9_3",)) == {}
    with pytest.raises(ElcoResponseError, match="Ambiguous"):
        await client.async_get_galevo_plant_menu(("U6_9_3",))
    with pytest.raises(ElcoResponseError, match="Unexpected"):
        await client.async_get_galevo_plant_menu(("U6_9_3",))
    with pytest.raises(ElcoAuthenticationError):
        await client.async_get_galevo_plant_menu(("U6_9_3",))
    assert client._authenticated
    assert len(session.calls) == 4
    bsb, session = _client(family=5)
    assert await bsb.async_get_galevo_plant_menu(("U6_9_3",)) == {}
    assert not session.calls


def _menu_mode(previous, **fields):
    item = {"value": previous, "readOnly": False, "options": [0, 1, 2], **fields}
    mode = plant_menu_select(item, {0: "standard", 1: "heat_pump_only", 2: "fast"})
    assert mode is not None
    return mode


@pytest.mark.parametrize(
    ("previous", "target", "wire_previous"),
    [("0", 2, "0"), (2, 0, 2), (0, 1, 0), (0.0, 2, 0), (2.0, 1, 2), (1.0, 0, 1)],
)
async def test_plant_menu_submit_preserves_wire_types(previous, target, wire_previous):
    client, session = _client(FakeResponse(json_data={"success": True}))
    await client.async_set_galevo_plant_menu("U6_9_3", _menu_mode(previous), target)
    [(method, url, kwargs)] = session.calls
    assert method == "POST"
    assert url.endswith("/R2/PlantMenu/Submit/SYNTHETIC_GW?userActivity=SaveOtherSettings")
    assert kwargs["json"] == [{"id": "U6_9_3", "value": str(target), "prevValue": wire_previous}]
    assert type(kwargs["json"][0]["prevValue"]) is type(wire_previous)


async def test_plant_menu_rejects_unreviewed_or_disallowed_changes(monkeypatch):
    client, session = _client()
    for current, value in (
        (_menu_mode("0", readOnly=True), 2),
        (_menu_mode(0.0, readOnly=True), 2),
        (_menu_mode(0.0, readOnly=None), 2),
        (_menu_mode(0, ro=True), 2),
        (_menu_mode(0, isReadOnly=True), 2),
        (_menu_mode(0, writable=False), 2),
        (_menu_mode(0, editable=False), 2),
        (_menu_mode(0, readOnly=None), 2),
        (_menu_mode(0, readOnly=0), 2),
        (_menu_mode("0.0"), 2),
        (_menu_mode(0, options=[0, 1]), 2),
        (_menu_mode(0), True),
        (_menu_mode(0), 1.0),
        (_menu_mode(0), 3),
    ):
        with pytest.raises(ValueError):
            await client.async_set_galevo_plant_menu("U6_9_3", current, value)
    with pytest.raises(ValueError):
        await client.async_set_galevo_plant_menu("U6_9_0", _menu_mode(0), 2)
    bsb, bsb_session = _client(family=5)
    with pytest.raises(ValueError):
        await bsb.async_set_galevo_plant_menu("U6_9_3", _menu_mode(0), 2)
    monkeypatch.setattr(api_module, "GALEVO_WRITES_ENABLED", False)
    with pytest.raises(ValueError):
        await client.async_set_galevo_plant_menu("U6_9_3", _menu_mode(0), 2)
    assert not session.calls and not bsb_session.calls


async def test_plant_menu_submit_does_not_replay_rejected_write():
    client, session = _client(FakeResponse(status=403))
    with pytest.raises(ElcoAuthenticationError):
        await client.async_set_galevo_plant_menu("U6_9_3", _menu_mode(0), 2)
    assert len(session.calls) == 1
    assert not client._authenticated
