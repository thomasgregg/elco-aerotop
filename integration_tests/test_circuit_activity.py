"""Check the thermostat activity used by the dashboard on both controller families."""

import pytest
from homeassistant.helpers import entity_registry as er
from test_lifecycle import DOMAIN, GATEWAY_ID, fake_gateway, make_entry

from custom_components.elco_aerotop.models import ElcoData, PlantState, ZoneState


@pytest.mark.parametrize("family", ["bsb", "galevo"])
async def test_circuit_activity_requires_heating_evidence(hass, monkeypatch, family):
    """Cooling off alone must not make an unknown heating state look idle."""
    api, _ = fake_gateway(monkeypatch)
    entry = make_entry(hass)
    raw = {"isCoolingActive": False}
    if family == "bsb":
        key = "isHeatingActive"
        raw.update(
            chComfortTemp=21,
            coolComfortTemp=24,
            heatOrCoolRequest=False,
            mode={"value": 1, "allowedOptions": [0, 1, 2, 3]},
        )
        api.async_get_data.side_effect = lambda *args, **kwargs: ElcoData(
            GATEWAY_ID, PlantState.parse({}), {1: ZoneState.parse(1, raw)}
        )
    else:
        key = "heat"
        raw.update(comf={"value": 21}, mod={"value": 1, "allowedOptions": [0, 1]})
        api.last_features_response = {"data": {"plant": {"systemType": 3}}}
        api.async_get_galevo_time_prog.return_value = {}
        api.async_get_galevo_bus_devices.return_value = []
        api.async_get_galevo_consumption_sequences.return_value = []
        api.async_get_menu_items.return_value = {}
        items = {"PlantMode:0": {"value": 1}, "ZoneHeatRequest:1": {"value": 0}}

        def read(*args, **kwargs):
            zone = ZoneState.from_galevo(1, raw, items)
            return ElcoData(GATEWAY_ID, PlantState.from_galevo(items), {1: zone}), items

        api.async_get_galevo_data.side_effect = read

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    registry = er.async_get(hass)
    thermostat = registry.async_get_entity_id("climate", DOMAIN, f"{GATEWAY_ID}_zone_1_thermostat")
    request = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{GATEWAY_ID}_zone_1_heat_request"
    )

    def check(expected):
        assert hass.states.get(request).state == "off"
        climate = hass.states.get(thermostat)
        assert climate.state != "unavailable"
        assert climate.attributes.get("hvac_action") == expected

    check(None)
    for heating, cooling, expected in [
        (False, False, "idle"),
        (255, False, None),
        (True, False, "heating"),
        (None, False, None),
        (None, True, "cooling"),
        (False, None, "idle"),
    ]:
        raw.update({key: heating, "isCoolingActive": cooling})
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        check(expected)
