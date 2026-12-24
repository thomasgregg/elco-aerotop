"""Exercise upgrades, permissions and discovery boundaries in the HA registry."""

from copy import deepcopy
from datetime import timedelta

import pytest
from homeassistant.components.climate.const import ClimateEntityFeature
from homeassistant.components.water_heater import WaterHeaterEntityFeature
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry
from test_bsb_metering import POINTS
from test_capability_discovery import LEVEL, NOTICE, points_for, refresh, setup
from test_galevo_beta import _DHW_TIME_PROGRAM, _scheduled_dhw_items
from test_lifecycle import DOMAIN, FIXTURE, GATEWAY_ID, fake_gateway, make_entry

from custom_components import elco_aerotop
from custom_components.elco_aerotop import diagnostics
from custom_components.elco_aerotop.api import ElcoConnectionError
from custom_components.elco_aerotop.const import CONF_SCHEDULE_AWARE_DHW, CONF_TANK_CHARGING
from custom_components.elco_aerotop.models import ElcoData, PlantState, ZoneState


def _row(hass, domain, key, gateway=GATEWAY_ID):
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(domain, DOMAIN, f"{gateway}_{key}")
    return registry.async_get(entity_id) if entity_id else None


def _gateway(monkeypatch, gateway, *, em20=True):
    api, _ = fake_gateway(monkeypatch)
    api.gateway_id = gateway
    api.last_features_response = {"data": {"plant": {"systemType": 3}}}
    api.async_get_features.return_value = {"zones": [{"num": 1}], "hasEm20": em20}
    api.async_get_galevo_time_prog.side_effect = lambda name: (
        _DHW_TIME_PROGRAM if name == "Dhw" else {}
    )
    api.async_get_galevo_bus_devices.return_value = []
    api.async_get_galevo_consumption_sequences.return_value = []
    api.async_get_menu_items.return_value = {"348": {"value": 28}}
    items = {
        **_scheduled_dhw_items(),
        "PlantMode:0": {"value": 1, "options": [0, 1]},
        "ZoneMode:1": {"value": 3, "options": [0, 1, 2, 3]},
        "DhwStorageTemperature:0": {"value": 32},
        "IsDhwBoost:0": {"value": 0, "options": [0, 1]},
        "Holiday:0": {"value": 0, "options": [0, 1]},
        "ChFlowSetpointTemp:0": {"value": 28},
    }
    raw = {"mod": {"value": 3, "allowedOptions": [0, 1, 2, 3]}, "comf": 21, "econ": 17}

    def snapshot(*args, **kwargs):
        fresh = deepcopy(items)
        zone = ZoneState.from_galevo(1, deepcopy(raw), fresh)
        return ElcoData(gateway, PlantState.from_galevo(fresh), {1: zone}), fresh

    api.async_get_galevo_data.side_effect = snapshot
    return api, items, raw


async def _start_pair(hass, first, second):
    # HA starts all registered entries concurrently during component setup.
    # Requesting individual setups as well can race that initial load.
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert first.state is second.state is ConfigEntryState.LOADED
    assert first.runtime_data.api is not second.runtime_data.api


@pytest.mark.parametrize("flag", ["ro", "readOnly"])
@pytest.mark.parametrize("control", ["dhw", "combined", "zone", "zone_raw", "start", "cancel"])
async def test_permission_lost_after_display(hass, monkeypatch, flag, control):
    api, items, raw = _gateway(monkeypatch, GATEWAY_ID)
    if control == "cancel":
        items["Holiday:0"]["value"] = 1
    coordinator = await setup(hass, make_entry(hass))
    today = coordinator._local_now().date()
    coordinator.set_pending_holiday(start=today, end=today + timedelta(days=1))
    if control in ("dhw", "combined"):
        items["DhwMode:0"][flag] = True
        items["DhwTemp:0"] = {"value": 50}
        command = coordinator.async_set_dhw(mode=3, comfort=51 if control == "combined" else None)
        write = api.async_set_galevo_dhw_settings
    elif control in ("zone", "zone_raw"):
        source = raw["mod"] if control == "zone_raw" else items["ZoneMode:1"]
        source[flag] = True
        command = coordinator.async_set_zone_mode(1, 3)
        write = api.async_set_zone_mode
    else:
        items["Holiday:0"][flag] = True
        if control == "start":
            command = coordinator.async_set_galevo_holiday()
            write = api.async_set_galevo_holiday
        else:
            command = coordinator.async_reset_galevo_holiday()
            write = api.async_reset_galevo_holiday
    with pytest.raises(HomeAssistantError):
        await command
    write.assert_not_awaited()
    assert not coordinator._command_lock.locked() and not coordinator._gateway_lock.locked()


@pytest.mark.freeze_time("2026-12-07T21:00:00Z", real_asyncio=True)
@pytest.mark.parametrize("second_em20", [False, True])
async def test_two_galevo_entries_isolate_options_and_permissions(hass, monkeypatch, second_em20):
    other = "TESTSECOND"
    await hass.config.async_set_time_zone("Europe/Berlin")
    first_api, _, _ = _gateway(monkeypatch, GATEWAY_ID)
    first_api.async_get_features.return_value["hybridSys"] = True
    first_api.async_get_galevo_plant_menu.return_value = {
        "U6_9_3": {"id": "U6_9_3", "value": 0, "options": [0, 1, 2]}
    }
    second_api, items, raw = _gateway(monkeypatch, other, em20=second_em20)
    apis = {GATEWAY_ID: first_api, other: second_api}
    monkeypatch.setattr(elco_aerotop, "ElcoApiClient", lambda *args: apis[args[3]])
    first = make_entry(hass)
    hass.config_entries.async_update_entry(
        first, options={CONF_SCHEDULE_AWARE_DHW: True, CONF_TANK_CHARGING: True}
    )
    second = MockConfigEntry(
        domain=DOMAIN, data={**first.data, "gateway_id": other}, unique_id=other
    )
    second.add_to_hass(hass)
    for item in items.values():
        item["readOnly"] = True
    raw.update(comf={"value": 21, "ro": True}, econ={"value": 17, "ro": True})
    for gateway in apis:
        if gateway == GATEWAY_ID or second_em20:
            er.async_get(hass).async_get_or_create(
                "binary_sensor", DOMAIN, f"{gateway}_dhw_charging"
            )
    await _start_pair(hass, first, second)

    def state(domain, key, gateway=other):
        return hass.states.get(_row(hass, domain, key, gateway).entity_id)

    assert state("sensor", "tank_charge_mode", GATEWAY_ID).state == "standard"
    assert not _row(hass, "sensor", "tank_charge_mode", other)
    second_api.async_get_galevo_plant_menu.assert_not_awaited()
    assert first.runtime_data.use_tank_charging and not second.runtime_data.use_tank_charging
    assert (
        first.runtime_data.use_schedule_aware_dhw and not second.runtime_data.use_schedule_aware_dhw
    )
    assert state("water_heater", "domestic_hot_water", GATEWAY_ID).attributes["temperature"] == 40
    assert state("binary_sensor", "dhw_charging", GATEWAY_ID).state == "on"
    if second_em20:
        assert state("binary_sensor", "dhw_charging").state == "off"
    else:
        assert not _row(hass, "binary_sensor", "dhw_charging", other)
        assert not _row(hass, "sensor", "heat_pump_flow_temperature", other)
    assert state("sensor", "dhw_target_temperature").state == "53.0"
    assert state("sensor", "dhw_current_temperature").state == "32.0"
    assert state("binary_sensor", "holiday_active").state == "off"
    assert not _row(hass, "switch", "domestic_hot_water_boost", other)
    assert not _row(hass, "switch", "holiday", other)
    assert not _row(hass, "date", "holiday_start", other)
    assert not _row(hass, "select", "plant_mode", other)
    assert state("water_heater", "domestic_hot_water").state == "unavailable"
    zone = state("climate", "zone_1_thermostat")
    assert not zone.attributes["supported_features"] & (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
    )
    assert zone.attributes["hvac_modes"] == ["auto"]

    # A permission transition must not require a reload or affect the other gateway.
    initial_calls = first_api.async_get_galevo_data.await_count
    for locked in (False, True, False):
        for item in items.values():
            item["readOnly"] = locked
        await refresh(hass, second.runtime_data)
        for domain, key in (
            ("switch", "holiday"),
            ("switch", "domestic_hot_water_boost"),
            ("date", "holiday_start"),
            ("select", "plant_mode"),
        ):
            assert (state(domain, key).state == "unavailable") is locked
        heater = state("water_heater", "domestic_hot_water")
        assert (heater.state == "unavailable") is locked
        if not locked:
            assert heater.attributes["supported_features"] & WaterHeaterEntityFeature.OPERATION_MODE
            assert heater.attributes["temperature"] == 53
        assert state("switch", "holiday", GATEWAY_ID).state == "off"
        assert state("binary_sensor", "holiday_active").state == "off"
        assert first_api.async_get_galevo_data.await_count == initial_calls

    second_api.async_get_galevo_data.side_effect = ElcoConnectionError("offline")
    await refresh(hass, second.runtime_data)
    assert state("sensor", "dhw_current_temperature").state == "unavailable"
    assert state("binary_sensor", "dhw_charging", GATEWAY_ID).state == "on"
    assert await hass.config_entries.async_unload(second.entry_id)
    assert state("switch", "holiday", GATEWAY_ID).state == "off"


async def test_late_discovery_cannot_restore_revoked_permissions(hass, monkeypatch):
    api, items, _ = _gateway(monkeypatch, GATEWAY_ID)
    entry = make_entry(hass)
    coordinator = await setup(hass, entry)
    previous = coordinator.data.discovery
    holiday = _row(hass, "switch", "holiday")
    assert hass.states.get(holiday.entity_id).state == "off"
    items["Holiday:0"].update(readOnly=True, value=1)
    items["DhwStorageTemperature:0"]["value"] = 41
    await refresh(hass, coordinator)
    calls = api.async_get_galevo_data.await_count
    for _ in range(2):
        coordinator._publish_deferred_discovery(previous)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert _row(hass, "switch", "holiday").id == holiday.id
        assert hass.states.get(holiday.entity_id).state == "unavailable"
        assert coordinator.data.plant.dhw_current_temperature == 41
        assert coordinator.data.discovery.system_item("Holiday")["readOnly"]
        assert api.async_get_galevo_data.await_count == calls
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    unloaded = hass.states.get(holiday.entity_id)
    assert unloaded is None or unloaded.state == "unavailable"
    coordinator._publish_deferred_discovery(previous)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(holiday.entity_id) is unloaded
    assert api.async_get_galevo_data.await_count == calls


async def test_upgrade_while_offline_preserves_registry_and_references(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch, fail_first=True)
    entry = make_entry(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor", DOMAIN, f"{GATEWAY_ID}_{NOTICE}", config_entry=entry
    )
    old = registry.async_update_entity(
        old.entity_id, new_entity_id="sensor.custom_notices", name="Notices"
    )
    disabled = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{GATEWAY_ID}_{LEVEL}",
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    events = []
    hass.bus.async_listen("notice_received", events.append)
    automation = {
        "alias": "Check notices",
        "triggers": [{"trigger": "state", "entity_id": old.entity_id, "to": "1"}],
        "actions": [{"event": "notice_received"}],
    }
    assert await async_setup_component(hass, "automation", {"automation": [automation]})
    await hass.async_block_till_done()
    coordinator = await setup(hass, entry)
    assert not coordinator.last_update_success
    assert _row(hass, "sensor", NOTICE).id == old.id
    api.async_get_automated_monitoring.assert_not_awaited()
    await refresh(hass, coordinator)
    assert coordinator.last_update_success
    report = (await diagnostics.async_get_config_entry_diagnostics(hass, entry))[
        "capability_review"
    ]
    notices = [r for r in report["unconfirmed_registry_entries"] if r["key"] == NOTICE]
    assert len(notices) == 1 and notices[0]["automation_references"] == 1
    assert old.entity_id not in str(report)
    api.async_get_automated_monitoring.return_value = {
        "automatedMonitoring": {"hydraulicPressure": 0},
        "predictiveMaintenances": [],
    }
    await refresh(hass, coordinator)
    await refresh(hass, coordinator)
    assert hass.states.get(old.entity_id).state == "0"
    api.async_get_automated_monitoring.return_value = {}
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # A successful reply without the list is unknown. A failed read is unavailable.
    assert hass.states.get(old.entity_id).state == "unknown"
    for original in (old, disabled):
        row = registry.async_get(original.entity_id)
        assert row.id == original.id and row.name == original.name
        assert row.disabled_by == original.disabled_by
        assert row.capabilities["elco_confirmed_family"] == "5"
        assert sum(r.unique_id == row.unique_id for r in registry.entities.values()) == 1
    assert hass.states.get(disabled.entity_id) is None
    assert not events
    api.async_get_automated_monitoring.return_value = {"predictiveMaintenances": [{}]}
    await refresh(hass, entry.runtime_data)
    assert hass.states.get(old.entity_id).state == "1"
    assert len(events) == 1


@pytest.mark.parametrize("flag", ["ro", "readOnly"])
async def test_two_bsb_gateways_keep_metering_and_permissions_separate(hass, monkeypatch, flag):
    other = "TESTSECOND"
    first_api, _ = fake_gateway(monkeypatch)
    second_api, _ = fake_gateway(monkeypatch)
    second_api.gateway_id = other
    apis = {GATEWAY_ID: first_api, other: second_api}
    monkeypatch.setattr(elco_aerotop, "ElcoApiClient", lambda *args: apis[args[3]])
    first = make_entry(hass)
    second = MockConfigEntry(
        domain=DOMAIN, data={**first.data, "gateway_id": other}, unique_id=other
    )
    second.add_to_hass(hass)
    key = "cumulative_energy_input"
    points_for(first_api, {POINTS[key]: {"valueAsNumber": 42}})
    raw = deepcopy(FIXTURE["get_data"])
    plant = raw["plantData"]
    zone = raw["zoneData"]
    zone["mode"]["value"] = 3
    second_api.async_get_data.side_effect = lambda *args, **kwargs: ElcoData(
        other, PlantState.parse(plant), {1: ZoneState.parse(1, zone)}
    )
    await _start_pair(hass, first, second)
    meter = _row(hass, "sensor", key)
    assert meter and meter.config_entry_id == first.entry_id
    assert not _row(hass, "sensor", key, other)
    coordinator = second.runtime_data
    heater = _row(hass, "water_heater", "domestic_hot_water", other)
    thermostat = _row(hass, "climate", "zone_1_thermostat", other)
    for field in (
        plant["dhwMode"],
        plant["dhwComfortTemp"],
        plant["dhwReducedTemp"],
        zone["mode"],
        zone["chComfortTemp"],
    ):
        field[flag] = True
    with pytest.raises(HomeAssistantError, match="read-only"):
        await coordinator.async_set_zone_mode(1, 2)
    now = coordinator._local_now()
    with pytest.raises(HomeAssistantError, match="read-only"):
        await coordinator.async_set_zone_holiday(1, now.date(), starts_at=now)
    second_api.async_set_zone_holiday.assert_not_awaited()
    with pytest.raises(HomeAssistantError, match="read-only"):
        await coordinator.async_set_zone_temperature(1, "comfort", 24)
    with pytest.raises(HomeAssistantError, match="read-only"):
        await coordinator.async_set_dhw(mode=0)
    with pytest.raises(HomeAssistantError, match="read-only"):
        await coordinator.async_set_dhw(comfort=49)
    with pytest.raises(HomeAssistantError, match="read-only"):
        await coordinator.async_set_dhw(reduced=43)
    second_api.async_set_dhw.assert_not_awaited()
    second_api.async_set_zone_mode.assert_not_awaited()
    second_api.async_set_zone_temperatures.assert_not_awaited()
    await refresh(hass, coordinator)
    assert hass.states.get(heater.entity_id).state == "unavailable"
    assert hass.states.get(thermostat.entity_id).attributes["supported_features"] == 0
    assert not _row(hass, "sensor", key, other)
    plant["dhwComfortTemp"][flag] = False
    zone["chComfortTemp"][flag] = False
    await refresh(hass, coordinator)
    assert hass.states.get(heater.entity_id).attributes["supported_features"] == (
        WaterHeaterEntityFeature.TARGET_TEMPERATURE
    )
    assert hass.states.get(thermostat.entity_id).attributes["supported_features"] == (
        ClimateEntityFeature.TARGET_TEMPERATURE
    )

    def apply_target(_plant, *, comfort, reduced, mode):
        assert reduced == 44 and mode == 1
        plant["dhwComfortTemp"]["value"] = comfort

    second_api.async_set_dhw.side_effect = apply_target
    await coordinator.async_set_dhw(comfort=49)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(heater.entity_id).attributes["temperature"] == 49
    second_api.async_set_dhw.assert_awaited_once()
    first_api.async_set_dhw.assert_not_awaited()
    assert _row(hass, "sensor", key).id == meter.id


@pytest.mark.parametrize("flag", ["ro", "readOnly"])
async def test_bsb_sensor_does_not_authorize_its_control(hass, monkeypatch, flag):
    api, _ = fake_gateway(monkeypatch)
    key = "heating_curve_slope_720"
    address = "2950646"
    point = {"address": address, "valueAsNumber": 1.2, flag: True}
    api.async_get_bsb_points.side_effect = lambda addresses, **kwargs: (
        {address: dict(point)} if address in addresses else {}
    )
    coordinator = await setup(hass, make_entry(hass))
    sensor = _row(hass, "sensor", key)
    assert sensor and not _row(hass, "number", key)
    point[flag] = False
    await refresh(hass, coordinator)
    control = _row(hass, "number", key)
    assert control and control.disabled_by == er.RegistryEntryDisabler.INTEGRATION
    point[flag] = True
    with pytest.raises(HomeAssistantError, match="read-only"):
        await coordinator.async_set_bsb_number(key, 1.3)
    api.async_write_bsb_point.assert_not_awaited()
    await refresh(hass, coordinator)
    assert _row(hass, "sensor", key).id == sensor.id
    assert _row(hass, "number", key).id == control.id


@pytest.mark.parametrize("item", [{"value": 2}, {"value": 0, "available": False}, {}])
async def test_holiday_needs_a_known_writable_state(hass, monkeypatch, item):
    api, items, _ = _gateway(monkeypatch, GATEWAY_ID)
    items["Holiday:0"] = item
    coordinator = await setup(hass, make_entry(hass))
    assert not _row(hass, "switch", "holiday")
    assert not _row(hass, "date", "holiday_start")
    with pytest.raises(HomeAssistantError):
        await coordinator.async_reset_galevo_holiday()
    api.async_reset_galevo_holiday.assert_not_awaited()


@pytest.mark.parametrize("family", [3, 99])
async def test_controller_replacement_requires_new_evidence(hass, monkeypatch, family):
    api, _ = fake_gateway(monkeypatch)
    api.async_get_automated_monitoring.return_value = {"predictiveMaintenances": []}
    entry = make_entry(hass)
    coordinator = await setup(hass, entry)
    original = _row(hass, "sensor", NOTICE)
    assert original.capabilities["elco_confirmed_family"] == "5"
    payload = {"data": {"plant": {"systemType": family}}}
    api.async_read_features.side_effect = lambda: (payload, {"zones": [{"num": 1}]})
    coordinator._inventory_due = 1
    await refresh(hass, coordinator)
    assert coordinator.inventory_status == "controller_changed"
    with pytest.raises(HomeAssistantError):
        await coordinator.async_set_zone_mode(1, 3)
    api.async_set_zone_mode.assert_not_awaited()

    replacement, _, _ = _gateway(monkeypatch, GATEWAY_ID)
    replacement.last_features_response = payload
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    replacement.async_get_data.assert_not_awaited()
    replacement.async_get_bsb_points.assert_not_awaited()
    assert _row(hass, "sensor", NOTICE).id == original.id
    state = hass.states.get(original.entity_id)
    assert state is None or state.state == "unavailable"
    if family == 3:
        assert entry.runtime_data.last_update_success
        assert _row(hass, "sensor", "heat_pump_flow_temperature")
    else:
        replacement.async_get_galevo_data.assert_not_awaited()
        assert not entry.runtime_data.last_update_success
        with pytest.raises(HomeAssistantError):
            await entry.runtime_data.async_set_zone_mode(1, 3)
        replacement.async_get_data.assert_not_awaited()
        replacement.async_set_zone_mode.assert_not_awaited()
