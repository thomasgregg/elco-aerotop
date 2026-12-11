"""Exercise BSB entity state across faulty readings, source changes and outages."""

import asyncio
from copy import deepcopy

import pytest
from homeassistant.helpers import entity_registry as er
from test_lifecycle import DOMAIN, FIXTURE, GATEWAY_ID, fake_gateway, make_entry

from custom_components.elco_aerotop.api import ElcoConnectionError
from custom_components.elco_aerotop.bsb_controls import HOLIDAY_OPERATING_LEVEL_ADDRESS
from custom_components.elco_aerotop.models import ElcoData, PlantState, ZoneState
from custom_components.elco_aerotop.operating_status import DHW_ADDRESS, STATUS_ADDRESS


def entity_state(hass, key, domain="sensor"):
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{GATEWAY_ID}_{key}")
    return hass.states.get(entity_id)


async def test_probe_flags_and_data_item_validity_follow_each_snapshot(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    entry = make_entry(hass)
    raw = deepcopy(FIXTURE["get_data"])
    plant, zone = raw["plantData"], raw["zoneData"]
    plant.update(
        hasOutsideTempProbe=True,
        outsideTemp=0,
        outsideTempError=False,
        hasDhwStorageProbe=True,
        dhwStorageTemp=48,
        dhwStorageTempError=False,
    )
    zone.update(hasRoomSensor=True, roomTemp=21, roomTempError=False)
    api.async_get_data.side_effect = lambda *a, **k: ElcoData(
        GATEWAY_ID, PlantState.parse(plant), {1: ZoneState.parse(1, zone)}
    )
    items = {"HeatingFlowTemp:1": {"value": 36}}
    api.async_get_system_items.return_value = items
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    def readings():
        return [
            entity_state(hass, key).state
            for key in (
                "outside_temperature",
                "dhw_current_temperature",
                "zone_1_room_temperature",
                "zone_1_heating_flow_temperature",
            )
        ]

    async def poll():
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert list(map(float, readings())) == [0, 48, 21, 36]
    plant.update(outsideTempError=True, dhwStorageTemp=0, dhwStorageTempError=True)
    zone.update(roomTemp=0, roomTempError=True)
    items["HeatingFlowTemp:1"] = {"value": 0, "invalid": True}
    await poll()
    assert set(readings()) <= {"unknown", "unavailable"}
    plant.update(
        outsideTempError=False,
        dhwStorageTempError=False,
        hasOutsideTempProbe=False,
        hasDhwStorageProbe=False,
    )
    zone.update(roomTempError=False, hasRoomSensor=False)
    items["HeatingFlowTemp:1"] = {"value": 0, "available": False}
    await poll()
    assert set(readings()) <= {"unknown", "unavailable"}
    plant.update(hasOutsideTempProbe=True, hasDhwStorageProbe=True, dhwStorageTemp=47)
    zone.update(hasRoomSensor=True, roomTemp=20)
    items["HeatingFlowTemp:1"] = {"value": 35}
    await poll()
    assert list(map(float, readings())) == [0, 47, 20, 35]


async def test_pressure_switches_sources_without_reload(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    entry = make_entry(hass)
    items = {}
    api.async_get_system_items.return_value = items
    api.async_get_bsb_points.return_value = {"340067": {"valueAsNumber": 1.3}}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    initial = entity_state(hass, "heating_circuit_pressure")
    assert float(initial.state) == 1.3
    for primary, expected in [
        ({"value": 0}, 0),
        ({"value": 9, "error": True}, 1.3),
        ({"value": 1.7}, 1.7),
    ]:
        items["HeatingCircuitPressure:0"] = primary
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert float(hass.states.get(initial.entity_id).state) == expected
    items.clear()
    for fallback, expected_state in [
        ({"osv": True, "valueAsNumber": 1.3}, "unavailable"),
        ({"valueAsNumber": 1.2}, "1.2"),
    ]:
        api.async_get_bsb_points.return_value = {"340067": fallback}
        entry.runtime_data._polls_until_slow_discovery = 0
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(initial.entity_id).state == expected_state


async def test_bsb_status_waits_for_fresh_signals_after_outage(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    entry = make_entry(hass)
    values = {STATUS_ADDRESS: 46, DHW_ADDRESS: 1}
    release = asyncio.Event()
    release.set()

    async def read(addresses):
        if STATUS_ADDRESS in addresses:
            await release.wait()
        return {key: {"valueAsNumber": values[key]} for key in addresses if key in values}

    api.async_get_bsb_points.side_effect = read
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    def states():
        return (
            entity_state(hass, "heat_pump_controller_status").state,
            entity_state(hass, "dhw_output_active", "binary_sensor").state,
        )

    assert states() == ("46", "on")
    core = api.async_get_data.side_effect
    api.async_get_data.side_effect = ElcoConnectionError("offline")
    await entry.runtime_data.async_refresh()
    assert states() == ("unavailable", "unavailable")
    api.async_get_data.side_effect = core
    release.clear()
    values.update({STATUS_ADDRESS: 25, DHW_ADDRESS: 0})
    try:
        await entry.runtime_data.async_refresh()
        assert states() == ("unavailable", "unavailable")
    finally:
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert states() == ("25", "off")


@pytest.mark.parametrize(
    ("label", "option"), [("Reduziert", "Reduced"), ("Hors gel", "Frost protection")]
)
async def test_holiday_select_displays_localized_gateway_level(hass, monkeypatch, label, option):
    api, _ = fake_gateway(monkeypatch)
    entry = make_entry(hass)
    api.async_get_bsb_points.return_value = {
        HOLIDAY_OPERATING_LEVEL_ADDRESS: {
            "valueAsNumber": 7,
            "enumOptions": [{"value": 7, "text": label}],
        }
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entity_state(hass, "zone_1_holiday_operating_level", "select").state == option
