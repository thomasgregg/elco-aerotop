"""Regression coverage for stable discovery, command isolation and diagnostics."""

import asyncio
import json
from unittest.mock import call

import pytest
from test_capability_discovery import refresh, row, setup
from test_galevo_beta import galevo_fixture as galevo_fixture
from test_lifecycle import fake_gateway, make_entry

from custom_components.elco_aerotop.api import ElcoAuthenticationError, ElcoResponseError
from custom_components.elco_aerotop.const import MENU_ITEM_HP_STATUS_IDS
from custom_components.elco_aerotop.diagnostics import async_get_config_entry_diagnostics


async def test_bsb_reads_only_consumed_points_and_keeps_health(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    api.async_get_features.return_value = {
        **api.async_get_features.return_value,
        "hasMetering": True,
    }
    entry = make_entry(hass)
    coordinator = await setup(hass, entry)
    await refresh(hass, coordinator)
    api.async_get_schedule.assert_not_awaited()
    api.async_get_bsb_plant_data.assert_not_awaited()
    api.async_get_maintenance.assert_not_awaited()
    api.async_get_metering.assert_not_awaited()
    api.async_get_menu_items.assert_not_awaited()
    assert api.async_get_automated_monitoring.await_count == 2
    reads = {key for args in api.async_get_bsb_points.await_args_list for key in args.args[0]}
    assert {"2950338", "327691", "327836", "2950542", "333481", "331955"} <= reads
    assert reads.isdisjoint(
        {"328993", "2950565", "5838456", "5838457", "329138", "460210", "329139"}
    )
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert "hybrid_tank_check" not in report
    api.async_get_galevo_plant_menu.assert_not_awaited()
    assert "ChZn1" in report["schedule_checks"]
    assert "Dhw" in report["schedule_checks"]
    assert not coordinator.data.discovery.schedules
    assert "maintenance" not in report["data"]["discovery"]["probe_status"]
    assert report["data"]["discovery"]["system_type"] == 5


@pytest.mark.parametrize("hidden", [False, True])
async def test_galevo_retains_live_batch_and_only_polls_dhw(hass, galevo_fixture, hidden):
    api, entry, _ = galevo_fixture
    api.async_get_features.return_value = {
        **api.async_get_features.return_value,
        "hasEm20": True,
        "hasVmc": True,
        "hasSlp": True,
        "hybridSys": True,
        "cascadeSys": True,
        "dhwHidden": hidden,
    }

    async def menu(ids):
        if ids == MENU_ITEM_HP_STATUS_IDS:
            return {"348": {"value": 33}}
        return {"119": {"value": 0}, "130": {"value": -1}, "348": {"value": 77}, "250": {}}

    api.async_get_galevo_plant_menu.return_value = {}
    api.async_get_menu_items.side_effect = menu
    coordinator = await setup(hass, entry)
    await refresh(hass, coordinator)
    assert api.async_get_menu_items.await_args_list.count(call((119, 130))) == 2
    assert api.async_get_menu_items.await_args_list.count(call(MENU_ITEM_HP_STATUS_IDS)) == 2
    assert api.async_get_menu_items.await_count == 4
    assert coordinator.data.discovery.menu_items == {
        "119": {"value": 0},
        "130": {"value": -1},
        "348": {"value": 33},
    }
    assert api.async_get_galevo_time_prog.await_args_list == ([] if hidden else [call("Dhw")] * 2)
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert "ChZn1" in report["schedule_checks"]
    assert not row(hass, "tank_charge_mode")
    expected = [] if hidden else [call(("U6_9_3",))] * 2
    assert api.async_get_galevo_plant_menu.await_args_list == expected
    assert "Dhw" not in report["schedule_checks"]
    api.async_get_schedule.assert_not_awaited()


@pytest.mark.parametrize("failure", [{}, ElcoResponseError("batch", status=500)])
async def test_galevo_limits_menu_fallback_and_rejects_unrequested_items(
    hass, galevo_fixture, failure
):
    api, entry, _ = galevo_fixture
    api.async_get_menu_items.side_effect = [
        failure,
        {"119": {"value": 0}, "130": {"value": 99}},
        {},
    ]
    coordinator = await setup(hass, entry)
    assert api.async_get_menu_items.await_args_list == [
        call((119, 130)),
        call((119,)),
        call((130,)),
    ]
    assert coordinator.data.discovery.menu_items == {"119": {"value": 0}}
    assert coordinator.data.discovery.probe_status["menu_items"] == "partially_available"


@pytest.mark.parametrize(
    "failure",
    [
        ElcoAuthenticationError("rejected", reason="http_403"),
        ElcoResponseError("busy", status=429, retry_after=60),
        ElcoResponseError("error", status=503),
        TimeoutError(),
    ],
)
async def test_failed_menu_does_not_fan_out(hass, galevo_fixture, failure):
    api, entry, _ = galevo_fixture
    api.async_get_menu_items.side_effect = failure
    coordinator = await setup(hass, entry)
    api.async_get_menu_items.assert_awaited_once_with((119, 130))
    assert coordinator.last_update_success


async def test_diagnostics_drop_sensitive_data_without_mutating_the_live_snapshot(
    hass, galevo_fixture
):
    api, entry, items = galevo_fixture
    items["ZoneName:1"] = {"id": "ZoneName", "value": 1, "optTexts": ["PRIVATE_ROOM"]}
    items["DhwMode:0"] = {"value": 2, "readOnly": True, "unknown": "PRIVATE_VALUE"}
    api.async_get_features.return_value = {
        **api.async_get_features.return_value,
        "accessToken": "PRIVATE_TOKEN",
    }
    api.async_get_galevo_time_prog.return_value = {"unknown": "PRIVATE_TIMETABLE"}
    api.async_get_galevo_bus_devices.return_value = [
        {"sn": "PRIVATE_SERIAL", "name": "PRIVATE_NAME"}
    ]
    api.async_get_plant_metadata.return_value = {"plantName": "PRIVATE_PLANT"}
    coordinator = await setup(hass, entry)
    snapshot = coordinator.data
    report = await async_get_config_entry_diagnostics(hass, entry)
    encoded = json.dumps(report)
    for value in ("PRIVATE_", "example.invalid", "TESTGATEWAY", "synthetic"):
        assert value not in encoded
    for field in ("response_schema", "get_data_responses", "features_response", "raw", "config"):
        assert f'"{field}":' not in encoded
    assert report["data"]["discovery"]["system_items"]["DhwMode:0"]["readOnly"] is True
    assert report["data"]["discovery"]["features"]["hpSys"] is True
    assert coordinator.data is snapshot
    assert snapshot.discovery.system_items["ZoneName:1"]["optTexts"] == ["PRIVATE_ROOM"]
    assert snapshot.discovery.schedules["Dhw"] == {"unknown": "PRIVATE_TIMETABLE"}


async def test_diagnostic_schedule_checks_yield_to_commands_and_rate_limits(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    entry = make_entry(hass)
    coordinator = await setup(hass, entry)
    async with coordinator._command_lock:
        await async_get_config_entry_diagnostics(hass, entry)
    api.async_get_schedule.assert_not_awaited()
    api.async_get_schedule.side_effect = ElcoResponseError("limit", status=429, retry_after=90)
    await asyncio.gather(*(async_get_config_entry_diagnostics(hass, entry) for _ in range(2)))
    assert api.async_get_schedule.await_count == 1
    assert coordinator._gateway_backoff() > 0
    assert coordinator.last_update_success


async def test_diagnostic_schedule_timeout_and_cancel_release_the_gateway(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    entry = make_entry(hass)
    coordinator = await setup(hass, entry)
    api.async_get_schedule.side_effect = TimeoutError()
    assert await coordinator.async_schedule_checks() == {"ChZn1": "timeout"}
    assert not coordinator._gateway_lock.locked()
    api.async_get_schedule.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await coordinator.async_schedule_checks()
    assert not coordinator._gateway_lock.locked()
    coordinator.inventory_status = "controller_changed"
    assert await coordinator.async_schedule_checks() == {}
    assert await coordinator.async_pressure_inputs() is None
    assert api.async_get_schedule.await_count == 2


def _hybrid_menu(api, value):
    api.async_get_features.return_value = {
        **api.async_get_features.return_value,
        "hybridSys": True,
        "hasEm20": False,
    }
    api.async_get_galevo_plant_menu.return_value = {
        "U6_9_3": {
            "id": "U6_9_3",
            "value": value,
            "readOnly": value == 1,
            "dropDownOptions": [{"value": i, "text": "PRIVATE_LABEL"} for i in (2, 0, 1)],
            "owner": "PRIVATE_OWNER",
        }
    }


async def test_hybrid_sensor_follows_portal_and_diagnostics_use_cache(hass, galevo_fixture):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, 0)
    coordinator = await setup(hass, entry)
    entity = row(hass, "tank_charge_mode")
    assert entity and not row(hass, "tank_charge_mode", "select")
    await coordinator.async_refresh()
    api.async_get_galevo_plant_menu.assert_awaited_once_with(("U6_9_3",))
    for index, (value, label) in enumerate(
        [(0, "standard"), (2, "fast"), (1, "heat_pump_only"), (0, "standard")]
    ):
        if index:
            _hybrid_menu(api, value)
            await refresh(hass, coordinator)
        state = hass.states.get(entity.entity_id)
        assert state.state == label
        assert state.attributes["options"] == ["standard", "heat_pump_only", "fast"]
        report = await async_get_config_entry_diagnostics(hass, entry)
        assert report["data"]["discovery"]["plant_menu"] == {
            "tank_charge_mode": {"value": value, "read_only": True, "options": [2, 0, 1]}
        }
        assert "PRIVATE" not in json.dumps(report)
        assert "U6_9_3" not in coordinator.data.discovery.system_items
    assert api.async_get_galevo_plant_menu.await_count == 4
    api.async_get_galevo_home_items.assert_not_awaited()


async def test_hybrid_menu_outage_and_recovery_preserve_entity(hass, galevo_fixture):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, 9)
    coordinator = await setup(hass, entry)
    assert not row(hass, "tank_charge_mode")
    _hybrid_menu(api, 1)
    await refresh(hass, coordinator)
    entity = row(hass, "tank_charge_mode")
    api.async_get_galevo_plant_menu.side_effect = [
        TimeoutError(),
        {},
        api.async_get_galevo_plant_menu.return_value,
        ElcoResponseError("private", status=429, retry_after=90),
    ]
    for expected in ("unavailable", "unavailable", "heat_pump_only", "unavailable"):
        await refresh(hass, coordinator)
        assert coordinator.last_update_success
        assert hass.states.get(entity.entity_id).state == expected
        assert row(hass, "tank_charge_mode").id == entity.id
    await coordinator.async_refresh_deferred_discovery()
    assert api.async_get_galevo_plant_menu.await_count == 6
    assert coordinator._gateway_backoff()


async def test_hybrid_menu_cancellation_and_changed_controller(hass, galevo_fixture):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, 2)
    coordinator = await setup(hass, entry)
    api.async_get_galevo_plant_menu.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await coordinator.async_refresh_deferred_discovery()
    assert not coordinator._gateway_lock.locked()

    async def replaced(ids):
        coordinator.inventory_status = "controller_changed"
        return {}

    api.async_get_galevo_plant_menu.side_effect = replaced
    before = coordinator.data
    await coordinator.async_refresh_deferred_discovery()
    assert coordinator.data is before
    await coordinator.async_refresh_deferred_discovery()
    assert api.async_get_galevo_plant_menu.await_count == 3


async def test_shared_select_tracks_permissions_and_ambiguous_labels(hass, galevo_fixture):
    api, entry, items = galevo_fixture
    mode = {"value": 1, "options": [0, 1], "optTexts": ["Summer", "Winter"]}
    items["PlantMode:0"] = mode
    coordinator = await setup(hass, entry)
    api.async_get_galevo_plant_menu.assert_not_awaited()
    entity = row(hass, "plant_mode", "select")
    assert entity.entity_category is None
    assert hass.states.get(entity.entity_id).state == "Winter"
    mode["readOnly"] = True
    await coordinator.async_refresh()
    assert hass.states.get(entity.entity_id).state == "unavailable"
    mode.update(readOnly=False, optTexts=["Same", "Same"])
    await coordinator.async_refresh()
    with pytest.raises(ValueError, match="Unsupported option"):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity.entity_id, "option": "Same"},
            blocking=True,
        )
    api.async_set_galevo_plant_mode.assert_not_awaited()
    mode.update(optTexts=["Summer", "Winter"], value=0)
    await coordinator.async_refresh()
    assert row(hass, "plant_mode", "select").id == entity.id
    assert hass.states.get(entity.entity_id).state == "Summer"
