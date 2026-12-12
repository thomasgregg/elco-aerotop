"""Verify optional BSB counters and generator data quality in Home Assistant."""

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import entity_registry as er
from test_galevo_beta import galevo_fixture as galevo_fixture
from test_lifecycle import DOMAIN, GATEWAY_ID, fake_gateway, make_entry

from custom_components.elco_aerotop.const import BSB_LIVE_POINTS, BSB_METERING_GROUPS

POINTS = {key: address for group in BSB_METERING_GROUPS.values() for key, address in group.items()}
METERING_READS = tuple(tuple(group.values()) for group in BSB_METERING_GROUPS.values())


def _entity_id(hass, key, domain="sensor"):
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{GATEWAY_ID}_{key}")


async def _start(hass, entry, *, reload=False):
    setup = hass.config_entries.async_reload if reload else hass.config_entries.async_setup
    assert await setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry.runtime_data


def _enable(hass, entity_id):
    registry = er.async_get(hass)
    assert registry.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(entity_id) is None
    registry.async_update_entity(entity_id, disabled_by=None)


async def test_metering_is_opt_in_and_recovers_individual_readings(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    samples = {
        POINTS["compressor_1_runtime"]: {"valueAsString": "12,5 h"},
        POINTS["compressor_1_starts"]: {"valueAsNumber": 7_200},
        POINTS["compressor_2_runtime"]: {"valueAsString": "--", "valueAsNumber": 0},
        POINTS["backup_heater_runtime"]: {"valueAsNumber": 1_620_000},
        POINTS["backup_heater_starts"]: {"valueAsNumber": 1.5},
        POINTS["cumulative_heat_delivered"]: {"valueAsString": "120,5 kWh"},
        POINTS["cumulative_energy_input"]: {"valueAsNumber": 40},
        POINTS["accumulated_performance_factor"]: {"valueAsNumber": 3.01},
    }
    timed_out = set()

    async def read(addresses):
        if addresses in timed_out:
            raise TimeoutError
        return {address: samples[address] for address in addresses if address in samples}

    api.async_get_bsb_points.side_effect = read
    entry = make_entry(hass)
    await _start(hass, entry)
    ids = {key: _entity_id(hass, key) for key in POINTS}
    for key in ("compressor_2_runtime", "compressor_2_starts", "backup_heater_starts"):
        assert ids.pop(key) is None
    for entity_id in ids.values():
        _enable(hass, entity_id)
    coordinator = await _start(hass, entry, reload=True)

    for key, value, unit, device_class, state_class in (
        ("compressor_1_runtime", 12.5, "h", "duration", "total_increasing"),
        ("compressor_1_starts", 7_200, None, None, "total_increasing"),
        ("backup_heater_runtime", 450, "h", "duration", "total_increasing"),
        ("cumulative_heat_delivered", 120.5, "kWh", "energy", "total_increasing"),
        ("cumulative_energy_input", 40, "kWh", "energy", "total_increasing"),
        ("accumulated_performance_factor", 3.01, None, None, "measurement"),
    ):
        state = hass.states.get(ids[key])
        assert float(state.state) == value
        assert state.attributes.get("unit_of_measurement") == unit
        assert state.attributes.get("device_class") == device_class
        assert state.attributes["state_class"] == state_class

    timed_out.add(METERING_READS[0])
    samples[POINTS["cumulative_energy_input"]] = {"valueAsNumber": 0, "osv": True}
    samples[POINTS["accumulated_performance_factor"]] = {"valueAsString": "23"}
    samples[POINTS["backup_heater_runtime"]] = {"valueAsNumber": -2}
    samples[POINTS["compressor_2_starts"]] = {"valueAsNumber": 7}
    await coordinator.async_refresh_deferred_discovery()
    await hass.async_block_till_done(wait_background_tasks=True)
    for key in (
        "compressor_1_runtime",
        "compressor_1_starts",
        "backup_heater_runtime",
        "cumulative_energy_input",
        "accumulated_performance_factor",
    ):
        assert hass.states.get(ids[key]).state == STATE_UNAVAILABLE
    assert float(hass.states.get(ids["cumulative_heat_delivered"]).state) == 120.5
    assert _entity_id(hass, "compressor_2_starts") is not None
    assert coordinator.last_update_success
    discovery = coordinator.data.discovery
    assert discovery.probe_status["bsb_points:compressor_1_counters"] == "unavailable:TimeoutError"
    assert discovery.bsb_points[POINTS["accumulated_performance_factor"]]["valueAsString"] == "23"

    timed_out.clear()
    # A reset is a new controller reading, even after a gap.
    samples[POINTS["compressor_1_runtime"]] = {"valueAsNumber": 46_800}
    samples[POINTS["cumulative_energy_input"]] = {"valueAsNumber": 1}
    samples[POINTS["accumulated_performance_factor"]] = {"valueAsString": "3,0"}
    await coordinator.async_refresh_deferred_discovery()
    assert float(hass.states.get(ids["compressor_1_runtime"]).state) == 13
    assert coordinator.data.discovery.bsb_points[POINTS["compressor_1_runtime"]] == {
        "valueAsNumber": 46_800,
    }
    assert float(hass.states.get(ids["cumulative_energy_input"]).state) == 1
    assert float(hass.states.get(ids["accumulated_performance_factor"]).state) == 3.0
    assert _entity_id(hass, "cumulative_energy_input") == ids["cumulative_energy_input"]


@pytest.mark.parametrize("family", ["bsb_without_heat_pump", "galevo"])
async def test_metering_reads_are_scoped_to_bsb_heat_pumps(hass, monkeypatch, request, family):
    if family == "galevo":
        api, entry, _ = request.getfixturevalue("galevo_fixture")
        # A heat-pump flag is not sufficient on a different controller family.
        api.async_get_features.return_value = {**api.async_get_features.return_value, "hpSys": True}
    else:
        api, _ = fake_gateway(monkeypatch)
        api.async_get_features.return_value = {
            **api.async_get_features.return_value,
            "hpSys": False,
        }
        entry = make_entry(hass)
    await _start(hass, entry)
    assert all(
        call.args[0] not in METERING_READS for call in api.async_get_bsb_points.await_args_list
    )
    assert all(_entity_id(hass, key) is None for key in POINTS)


async def test_generator_reading_problem_preserves_the_raw_samples(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    power = BSB_LIVE_POINTS["heat_pump_electrical_input_power"]
    cop = BSB_LIVE_POINTS["heat_pump_instantaneous_cop"]
    samples = {power: {"valueAsNumber": -0.04}, cop: {"valueAsNumber": 10}}

    async def read(addresses):
        if addresses == tuple(BSB_LIVE_POINTS.values()):
            return dict(samples)
        return {}

    api.async_get_bsb_points.side_effect = read
    entry = make_entry(hass)
    await _start(hass, entry)
    problem_id = _entity_id(hass, "generator_reading_problem", "binary_sensor")
    _enable(hass, problem_id)
    coordinator = await _start(hass, entry, reload=True)
    assert hass.states.get(problem_id).state == "on"
    assert hass.states.get(problem_id).attributes["issues"] == ["negative_electrical_input_power"]
    power_id = _entity_id(hass, "heat_pump_electrical_input_power")
    cop_id = _entity_id(hass, "heat_pump_instantaneous_cop")
    assert float(hass.states.get(power_id).state) == -0.04
    assert float(hass.states.get(cop_id).state) == 10

    for input_kw, efficiency, expected_state, expected_issues in (
        (None, 21, "on", ["instantaneous_cop_out_of_range"]),
        (None, 20, STATE_UNAVAILABLE, None),
        (0, 20, "off", []),
        (2, -1, "on", ["instantaneous_cop_out_of_range"]),
        (-0.04, 25, "on", ["negative_electrical_input_power", "instantaneous_cop_out_of_range"]),
        (None, None, STATE_UNAVAILABLE, None),
        (2, 4, "off", []),
    ):
        samples.clear()
        if input_kw is not None:
            samples[power] = {"valueAsNumber": input_kw}
        if efficiency is not None:
            samples[cop] = {"valueAsNumber": efficiency}
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        state = hass.states.get(problem_id)
        assert state.state == expected_state
        assert state.attributes.get("issues") == expected_issues
