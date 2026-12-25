"""Verify language-independent defaults and compatibility with existing ELCO IDs."""

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from test_galevo_beta import galevo_fixture as galevo_fixture
from test_galevo_beta import galevo_metering as galevo_metering
from test_lifecycle import DOMAIN, GATEWAY_ID, fake_gateway, make_entry

from custom_components.elco_aerotop.const import MENU_ITEM_HP_STATUS_IDS

DEVICE_SLUG = f"elco_heat_pump_{GATEWAY_ID.lower()}"
LEGACY_SLUG = f"elco_aerotop_{GATEWAY_ID.lower()}"


@pytest.mark.freeze_time("2026-07-01T12:00:00Z", real_asyncio=True)
@pytest.mark.parametrize("family", ["bsb", "galevo"])
@pytest.mark.parametrize("language", ["en", "de", "fr", "it"])
async def test_default_ids_match_across_languages(hass, monkeypatch, request, family, language):
    if family == "bsb":
        api, _ = fake_gateway(monkeypatch)
        api.async_get_bsb_points.side_effect = lambda addresses: (
            {"333491": {"valueAsNumber": 3.2}} if "333491" in addresses else {}
        )
        entry = make_entry(hass)
    else:
        api, entry, _ = request.getfixturevalue("galevo_metering")
        api.async_get_features.return_value = {
            **api.async_get_features.return_value,
            "hasEm20": True,
        }

        async def get_menu_items(ids=()):
            if ids == MENU_ITEM_HP_STATUS_IDS:
                return {"340": {"value": 3}}
            return {"119": {"value": 4}}

        api.async_get_menu_items.side_effect = get_menu_items

    await hass.config.async_update(language=language, country="DE")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    registry = er.async_get(hass)

    def check_id(domain, key, suffix=None):
        entity_id = registry.async_get_entity_id(domain, DOMAIN, f"{GATEWAY_ID}_{key}")
        assert entity_id == f"{domain}.{DEVICE_SLUG}_{suffix or key}"
        return registry.async_get(entity_id)

    check_id("button", "refresh")
    check_id("climate", "zone_1_thermostat")
    check_id("sensor", "last_successful_update")
    if family == "bsb":
        outside = check_id("sensor", "outside_temperature")
        assert outside.original_name == {
            "de": "Außentemperatur",
            "fr": "Température extérieure",
        }.get(language, "Outside temperature")
        check_id("sensor", "dhw_current_temperature", "domestic_hot_water_temperature")
        check_id("sensor", "annual_performance_factor_1")
    else:
        spf = check_id("sensor", "galevo_estimated_jaz", "estimated_spf_previous_calendar_year")
        assert spf.original_name == {
            "de": "Geschätzte Jahresarbeitszahl – Vorjahr",
            "fr": "Facteur de performance saisonnier estimé – Année civile précédente",
        }.get(language, "Estimated SPF – previous calendar year")
        check_id("sensor", "energy_heating_last_12_complete_months")
        mode = check_id("sensor", "heat_pump_mode")
        assert mode.original_name == {
            "de": "Wärmepumpenmodus",
            "fr": "Mode de la pompe à chaleur",
        }.get(language, "Heat pump mode")
        assert hass.states.get(mode.entity_id).state == "heating"


@pytest.mark.parametrize("family", ["bsb", "galevo"])
async def test_upgrade_keeps_legacy_and_custom_entity_ids(hass, monkeypatch, request, family):
    if family == "bsb":
        fake_gateway(monkeypatch)
        entry = make_entry(hass)
    else:
        _, entry, _ = request.getfixturevalue("galevo_fixture")

    title = f"ELCO Aerotop {GATEWAY_ID}"
    hass.config_entries.async_update_entry(entry, title=title)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, GATEWAY_ID)}, name=title
    )
    registry = er.async_get(hass)
    legacy = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{GATEWAY_ID}_last_successful_update",
        suggested_object_id=f"{LEGACY_SLUG}_letzte_erfolgreiche_aktualisierung",
        config_entry=entry,
        device_id=device.id,
    )
    refresh = registry.async_get_or_create(
        "button",
        DOMAIN,
        f"{GATEWAY_ID}_refresh",
        suggested_object_id=f"{LEGACY_SLUG}_aktualisieren",
        config_entry=entry,
        device_id=device.id,
    )
    custom = registry.async_update_entity(
        refresh.entity_id, new_entity_id="button.my_heat_pump_refresh", name="My heat pump refresh"
    )
    disabled = registry.async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{GATEWAY_ID}_gateway_online",
        suggested_object_id=f"{LEGACY_SLUG}_gateway_alt",
        config_entry=entry,
        device_id=device.id,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    await hass.config.async_update(language="de", country="DE")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    def check_preserved_ids():
        assert entry.title == title
        assert devices.async_get(device.id).name == title
        assert len(dr.async_entries_for_config_entry(devices, entry.entry_id)) == 1
        # Newly discovered entities on an existing gateway keep the old prefix too.
        thermostat = registry.async_get_entity_id(
            "climate", DOMAIN, f"{GATEWAY_ID}_zone_1_thermostat"
        )
        assert thermostat == f"climate.{LEGACY_SLUG}_zone_1_thermostat"
        assert registry.async_get(thermostat).device_id == device.id
        for original in (legacy, custom, disabled):
            entity_id = registry.async_get_entity_id(original.domain, DOMAIN, original.unique_id)
            assert entity_id == original.entity_id
            assert registry.async_get(entity_id).id == original.id
        assert registry.async_get(custom.entity_id).name == "My heat pump refresh"
        assert registry.async_get(disabled.entity_id).disabled_by is er.RegistryEntryDisabler.USER
        assert hass.states.get(legacy.entity_id) is not None
        assert hass.states.get(custom.entity_id) is not None

    check_preserved_ids()
    devices.async_update_device(device.id, name_by_user="Custom device")
    await hass.config.async_update(language="en")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    check_preserved_ids()
    assert devices.async_get(device.id).name_by_user == "Custom device"


@pytest.mark.parametrize(
    ("family", "header", "metadata", "expected"),
    [
        ("bsb", {}, {}, "Heat Pump / BSB"),
        ("galevo", {"applianceModel": "  "}, {}, "Heat Pump / Galevo"),
        ("bsb", {"applianceModel": "AQUATOP S"}, {"wheModel": "Other"}, "AQUATOP S"),
        ("bsb", {"ApplianceModel": "AEROTOP SPK"}, {}, "AEROTOP SPK"),
        ("galevo", {"applianceModel": " "}, {"wheModel": "Hybrid Flex"}, "Hybrid Flex"),
    ],
)
async def test_gateway_model_and_new_device_name(
    hass, monkeypatch, request, family, header, metadata, expected
):
    if family == "bsb":
        api, _ = fake_gateway(monkeypatch)
        entry = make_entry(hass)
    else:
        api, entry, _ = request.getfixturevalue("galevo_fixture")
    api.async_get_plant_header.return_value = header
    api.async_get_plant_metadata.return_value = metadata
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, GATEWAY_ID), entry.entry_id)
    assert device.name == f"ELCO Heat Pump {GATEWAY_ID}"
    assert device.model == expected
