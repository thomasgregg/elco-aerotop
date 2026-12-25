"""Regression coverage for stable discovery, command isolation and diagnostics."""

import asyncio
import json
from unittest.mock import call

import pytest
from homeassistant.exceptions import HomeAssistantError
from test_capability_discovery import refresh, row, setup
from test_galevo_beta import galevo_fixture as galevo_fixture
from test_lifecycle import fake_gateway, make_entry

from custom_components.elco_aerotop import coordinator as coordinator_module
from custom_components.elco_aerotop.api import (
    ElcoAuthenticationError,
    ElcoConnectionError,
    ElcoResponseError,
)
from custom_components.elco_aerotop.const import BSB_DISCOVERY_GROUPS, MENU_ITEM_HP_STATUS_IDS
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
    control = row(hass, "tank_charge_mode", "select")
    assert entity and control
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
        assert hass.states.get(control.entity_id).state == ("unavailable" if value == 1 else label)
        assert state.attributes["options"] == ["standard", "heat_pump_only", "fast"]
        report = await async_get_config_entry_diagnostics(hass, entry)
        assert report["data"]["discovery"]["plant_menu"] == {
            "tank_charge_mode": {
                "value": value,
                "read_only": value == 1,
                "options": [2, 0, 1],
                "value_type": "integer",
                "permission_flags": {"readOnly": value == 1},
                "write_blockers": ["readOnly_must_be_false"] if value == 1 else [],
            }
        }
        assert "PRIVATE" not in json.dumps(report)
        assert "U6_9_3" not in coordinator.data.discovery.system_items
    assert api.async_get_galevo_plant_menu.await_count == 4
    api.async_get_galevo_home_items.assert_not_awaited()


async def test_hybrid_diagnostics_explain_hidden_select_without_raw_data(hass, galevo_fixture):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, "0.0")
    item = api.async_get_galevo_plant_menu.return_value["U6_9_3"]
    item.update(enabled=None, editable=False, error={"message": "PRIVATE"}, writable="PRIVATE")
    coordinator = await setup(hass, entry)
    assert not row(hass, "tank_charge_mode", "select")
    assert hass.states.get(row(hass, "tank_charge_mode").entity_id).state == "standard"
    # Diagnostics describe the last snapshot even if a later request will return new data.
    _hybrid_menu(api, "0")
    report = await async_get_config_entry_diagnostics(hass, entry)
    mode = report["data"]["discovery"]["plant_menu"]["tank_charge_mode"]
    assert mode["value_type"] == "string"
    assert mode["permission_flags"] == {
        "readOnly": False,
        "error": "object",
        "enabled": None,
        "editable": False,
        "writable": "string",
    }
    assert set(mode["write_blockers"]) == {
        "error_must_be_false",
        "enabled_must_be_true",
        "editable_must_be_true",
        "writable_must_be_true",
        "noncanonical_value",
    }
    assert "PRIVATE" not in json.dumps(report)
    assert "0.0" not in json.dumps(mode)
    api.async_get_galevo_plant_menu.assert_awaited_once_with(("U6_9_3",))
    await coordinator.async_manual_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert row(hass, "tank_charge_mode", "select")
    report = await async_get_config_entry_diagnostics(hass, entry)
    mode = report["data"]["discovery"]["plant_menu"]["tank_charge_mode"]
    assert not mode["read_only"] and mode["write_blockers"] == []
    assert mode["permission_flags"] == {"readOnly": False}
    assert api.async_get_galevo_plant_menu.await_count == 2
    api.async_set_galevo_plant_menu.assert_not_awaited()


@pytest.mark.parametrize("float_codes", [False, True])
async def test_hybrid_select_uses_fresh_value_and_only_reads_one_setting(
    hass, galevo_fixture, float_codes
):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, 0.0 if float_codes else 0)
    coordinator = await setup(hass, entry)
    sensor = row(hass, "tank_charge_mode").entity_id
    control = row(hass, "tank_charge_mode", "select").entity_id
    deadlines = (coordinator._hourly_due, coordinator._daily_due)
    item = api.async_get_galevo_plant_menu.return_value["U6_9_3"]
    if float_codes:
        report = await async_get_config_entry_diagnostics(hass, entry)
        mode = report["data"]["discovery"]["plant_menu"]["tank_charge_mode"]
        assert mode["value_type"] == "float" and mode["permission_flags"] == {"readOnly": False}
        assert not mode["read_only"] and not mode["write_blockers"]
        assert hass.states.get(control).state == "standard"
    else:
        item["value"] = "1"  # Changed in the portal since discovery.

    async def submit(parameter, current, value):
        assert parameter == "U6_9_3" and current.raw_value == item["value"]
        if float_codes:
            assert type(current.raw_value) is int
        item["value"] = float(value) if float_codes else value

    api.async_set_galevo_plant_menu.side_effect = submit
    for target in ("fast", "heat_pump_only", "standard"):
        api.reset_mock()
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": control, "option": target},
            blocking=True,
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        assert [name for name, _, _ in api.method_calls] == [
            "async_get_galevo_plant_menu",
            "async_set_galevo_plant_menu",
            "async_get_galevo_plant_menu",
        ]
        assert api.async_get_galevo_plant_menu.await_args_list == [call(("U6_9_3",))] * 2
        assert hass.states.get(sensor).state == hass.states.get(control).state == target
        assert (coordinator._hourly_due, coordinator._daily_due) == deadlines

    api.reset_mock()
    await coordinator.async_set_galevo_plant_menu("U6_9_3", 0)
    api.async_get_galevo_plant_menu.assert_awaited_once_with(("U6_9_3",))
    api.async_set_galevo_plant_menu.assert_not_awaited()
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(control).state == "standard"
    assert api.async_get_galevo_plant_menu.await_count == 1


async def test_hybrid_overlapping_commands_use_the_last_confirmed_value(hass, galevo_fixture):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, "0")
    coordinator = await setup(hass, entry)
    item = api.async_get_galevo_plant_menu.return_value["U6_9_3"]
    submitted = []

    async def submit(parameter, current, value):
        submitted.append((current.raw_value, value))
        await asyncio.sleep(0)
        item["value"] = value

    api.async_set_galevo_plant_menu.side_effect = submit
    await asyncio.gather(
        coordinator.async_set_galevo_plant_menu("U6_9_3", 2),
        coordinator.async_set_galevo_plant_menu("U6_9_3", 0),
    )
    assert submitted == [("0", 2), (2, 0)]
    assert hass.states.get(row(hass, "tank_charge_mode").entity_id).state == "standard"


async def test_hybrid_permissions_and_options_change_before_submit(hass, galevo_fixture):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, 0)
    item = api.async_get_galevo_plant_menu.return_value["U6_9_3"]
    del item["readOnly"]
    coordinator = await setup(hass, entry)
    report = await async_get_config_entry_diagnostics(hass, entry)
    mode = report["data"]["discovery"]["plant_menu"]["tank_charge_mode"]
    assert mode["permission_flags"] == {} and mode["write_blockers"] == ["readOnly_missing"]
    assert not row(hass, "tank_charge_mode", "select")
    item["readOnly"] = False
    await coordinator.async_manual_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    control = row(hass, "tank_charge_mode", "select").entity_id
    item.update(readOnly=True, value=1)
    with pytest.raises(HomeAssistantError, match="read-only"):
        await coordinator.async_set_galevo_plant_menu("U6_9_3", 2)
    assert hass.states.get(control).state == "unavailable"
    assert hass.states.get(row(hass, "tank_charge_mode").entity_id).state == "heat_pump_only"
    item.update(readOnly=False, dropDownOptions=[0, 1])
    with pytest.raises(HomeAssistantError, match="Unsupported"):
        await coordinator.async_set_galevo_plant_menu("U6_9_3", 2)
    assert hass.states.get(control).attributes["options"] == ["standard", "heat_pump_only"]
    with pytest.raises(HomeAssistantError, match="Unsupported"):
        await coordinator.async_set_galevo_plant_menu("U6_9_0", 1)
    api.async_set_galevo_plant_menu.assert_not_awaited()


@pytest.mark.parametrize("outcome", ["lost_reply", "stale", "rejected", "missing", "delay"])
async def test_hybrid_confirmation_never_repeats_a_post(hass, galevo_fixture, monkeypatch, outcome):
    api, entry, _ = galevo_fixture
    monkeypatch.setattr(coordinator_module, "_DHW_CONFIRMATION_DELAYS", (0, 0))
    _hybrid_menu(api, 0)
    coordinator = await setup(hass, entry)
    before = api.async_get_galevo_plant_menu.return_value
    _hybrid_menu(api, "2")
    after = api.async_get_galevo_plant_menu.return_value
    api.reset_mock()
    api.async_get_galevo_plant_menu.side_effect = [before, before, after]
    if outcome == "lost_reply":
        api.async_set_galevo_plant_menu.side_effect = ElcoConnectionError("timeout")
    if outcome == "stale":
        api.async_get_galevo_plant_menu.side_effect = [before] * 4
    if outcome == "rejected":
        api.async_set_galevo_plant_menu.side_effect = ElcoResponseError("denied", status=429)
    if outcome == "missing":
        api.async_get_galevo_plant_menu.side_effect = [before, ElcoConnectionError("offline")]

    if outcome in {"lost_reply", "delay"}:
        await coordinator.async_set_galevo_plant_menu("U6_9_3", 2)
        expected = "fast"
        assert api.async_get_galevo_plant_menu.await_count == 3
    else:
        with pytest.raises(HomeAssistantError):
            await coordinator.async_set_galevo_plant_menu("U6_9_3", 2)
        expected = "unavailable" if outcome == "missing" else "standard"
        if outcome == "rejected":
            assert coordinator._gateway_backoff()
            assert api.async_get_galevo_plant_menu.await_count == 1
    api.async_set_galevo_plant_menu.assert_awaited_once()
    for domain in ("sensor", "select"):
        assert hass.states.get(row(hass, "tank_charge_mode", domain).entity_id).state == expected
    assert coordinator.last_update_success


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


async def _poll(hass, coordinator):
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)


async def _press_refresh(hass):
    button = row(hass, "refresh", "button")
    await hass.services.async_call(
        "button", "press", {"entity_id": button.entity_id}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("seconds", [60, 300, 777, 3600])
async def test_hybrid_elapsed_time_and_device_refresh(hass, galevo_fixture, seconds):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, 0)
    hass.config_entries.async_update_entry(entry, options={"scan_interval": seconds})
    before = int(asyncio.get_running_loop().time())
    coordinator = await setup(hass, entry)
    hourly, daily = coordinator._hourly_due, coordinator._daily_due
    assert before <= hourly - 3600 == daily - 86400 <= asyncio.get_running_loop().time()
    entity = row(hass, "tank_charge_mode").entity_id
    _hybrid_menu(api, 2)
    for _ in range(3):
        await _poll(hass, coordinator)
    assert (coordinator._hourly_due, coordinator._daily_due) == (hourly, daily)
    assert api.async_get_galevo_data.await_count == 4
    api.async_get_galevo_time_prog.assert_awaited_once()
    coordinator._hourly_due = 0
    await _poll(hass, coordinator)
    assert api.async_get_galevo_time_prog.await_count == 2
    assert hass.states.get(entity).state == "standard"
    assert coordinator.data.discovery.probe_status["plant_menu"] == "available"
    api.async_get_galevo_plant_menu.assert_awaited_once()
    hourly = coordinator._hourly_due
    await _press_refresh(hass)
    assert hass.states.get(entity).state == "fast"
    assert api.async_get_galevo_plant_menu.await_count == 2
    assert (coordinator._hourly_due, coordinator._daily_due) == (hourly, daily)
    api.async_get_galevo_bus_devices.assert_awaited_once()
    api.async_get_plant_metadata.assert_awaited_once()
    assert api.async_get_galevo_consumption_sequences.await_count == 2
    _hybrid_menu(api, 1)
    coordinator._daily_due = 0
    await _poll(hass, coordinator)
    assert hass.states.get(entity).state == "heat_pump_only"
    assert api.async_get_galevo_plant_menu.await_count == 3
    assert api.async_get_galevo_bus_devices.await_count == 2
    assert api.async_get_plant_metadata.await_count == 2
    assert api.async_get_galevo_consumption_sequences.await_count == 2
    assert coordinator._hourly_due == hourly


async def test_bsb_live_settings_and_annual_history_have_separate_cadences(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    points = {
        "5834029": {"valueAsString": "31,0 °C"},
        "5834039": {"valueAsNumber": 28},
        "2950646": {"valueAsNumber": 1.2},
        "333491": {"valueAsNumber": 3},
        "340067": {"valueAsNumber": 1.5},
    }
    api.async_get_system_items.return_value = {}
    api.async_get_bsb_points.side_effect = lambda ids: {
        key: points[key] for key in ids if key in points
    }
    coordinator = await setup(hass, make_entry(hass))

    def reads(name):
        return api.async_get_bsb_points.await_args_list.count(call(BSB_DISCOVERY_GROUPS[name]))

    points.pop("5834039")
    points["5834029"] = {"valueAsNumber": 35}
    points["2950646"] = {"valueAsNumber": 1.4}
    await _poll(hass, coordinator)
    assert reads("heat_pump") == reads("plant_pressure") == 2
    assert reads("heating_circuit") == reads("maintenance_message") == 1
    assert reads("energy_history_1") == reads("energy_history_10") == 1
    snapshot = coordinator.data.discovery.bsb_points
    assert snapshot["5834029"]["valueAsNumber"] == 35 and "5834039" not in snapshot
    assert snapshot["2950646"]["valueAsNumber"] == 1.2
    api.async_get_system_items.return_value = {"HeatingCircuitPressure:0": {"value": 0}}
    await _poll(hass, coordinator)
    assert reads("plant_pressure") == 2
    coordinator._hourly_due = 0
    await _poll(hass, coordinator)
    assert reads("heat_pump") == 4
    assert reads("maintenance_message") == reads("compressor_1_counters") == 2
    assert reads("holiday_level") == reads("energy_history_1") == 1
    assert coordinator.data.discovery.bsb_points["333491"]["valueAsNumber"] == 3
    await _press_refresh(hass)
    assert reads("heating_circuit") == reads("holiday_level") == 2
    assert coordinator.data.discovery.bsb_points["2950646"]["valueAsNumber"] == 1.4
    assert reads("energy_history_10") == 1
    coordinator._daily_due = 0
    await _poll(hass, coordinator)
    assert reads("energy_history_1") == reads("energy_history_10") == 2
    assert reads("heating_circuit") == 3
    assert reads("maintenance_message") == 2
    assert api.async_get_plant_user_data.await_count == 2
    assert api.async_get_bsb_boiler_data.await_count == 2


async def test_manual_refresh_during_hourly_discovery_is_not_lost(
    hass, galevo_fixture, monkeypatch
):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, 0)
    coordinator = await setup(hass, entry)
    _hybrid_menu(api, 2)
    started, resume = asyncio.Event(), asyncio.Event()
    original = coordinator._async_menu_readings

    async def blocked(status):
        started.set()
        await resume.wait()
        return await original(status)

    monkeypatch.setattr(coordinator, "_async_menu_readings", blocked)
    coordinator._hourly_due = 0
    await coordinator.async_refresh()
    try:
        async with asyncio.timeout(3):
            await started.wait()
            await coordinator.async_manual_refresh()
    finally:
        resume.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert api.async_get_galevo_plant_menu.await_count == 2
    assert hass.states.get(row(hass, "tank_charge_mode").entity_id).state == "fast"
    api.async_get_galevo_bus_devices.assert_awaited_once()
    assert api.async_get_galevo_time_prog.await_count == 2


async def test_daily_and_hourly_due_together_fetch_each_source_once(hass, galevo_fixture):
    api, entry, _ = galevo_fixture
    _hybrid_menu(api, 0)
    api.async_get_features.return_value["hasMetering"] = True
    api.async_get_metering.return_value = {}
    coordinator = await setup(hass, entry)
    coordinator._hourly_due = 0
    await _poll(hass, coordinator)
    api.async_get_metering.assert_awaited_once()
    coordinator._hourly_due = coordinator._daily_due = coordinator._inventory_due = 0
    await _press_refresh(hass)
    assert api.async_get_metering.await_count == 2
    assert api.async_get_galevo_plant_menu.await_count == 2
    assert api.async_get_galevo_bus_devices.await_count == 2
    assert api.async_get_galevo_time_prog.await_count == 3
    assert api.async_get_galevo_consumption_sequences.await_count == 3
    api.async_read_features.assert_awaited_once()


async def test_live_group_requires_usable_reading_and_recovers(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    addresses = BSB_DISCOVERY_GROUPS["heat_pump"]
    sample = {"valueAsNumber": 75, "unit": "°F"}
    api.async_get_bsb_points.side_effect = lambda ids: (
        {"5834029": dict(sample)} if ids == addresses else {}
    )
    coordinator = await setup(hass, make_entry(hass))
    await _poll(hass, coordinator)
    assert api.async_get_bsb_points.await_args_list.count(call(addresses)) == 1
    sample.update(valueAsNumber=0, unit="°C")
    coordinator._hourly_due = 0
    await _poll(hass, coordinator)
    entity = row(hass, "heat_pump_flow_temperature").entity_id
    assert float(hass.states.get(entity).state) == 0
    sample["osv"] = True
    await _poll(hass, coordinator)
    assert hass.states.get(entity).state == "unavailable"
    sample.update(valueAsNumber=24, osv=False)
    await _poll(hass, coordinator)
    assert float(hass.states.get(entity).state) == 24
    assert api.async_get_bsb_points.await_args_list.count(call(addresses)) == 4
