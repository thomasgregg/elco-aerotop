"""Diagnostics for ELCO Aerotop."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, fields
from typing import Any

from homeassistant.components.automation import automations_with_entity
from homeassistant.components.script import scripts_with_entity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    BSB_DISCOVERY_GROUPS,
    BSB_LIVE_POINTS,
    CONF_GATEWAY_ID,
    DOMAIN,
    GALEVO_GLOBAL_DATA_ITEM_IDS,
    GALEVO_ZONE_DATA_ITEM_IDS,
    MENU_ITEM_BASE_IDS,
    MENU_ITEM_HP_STATUS_IDS,
)
from .diagnostic_utils import sanitize_diagnostics
from .models import (
    ElcoData,
    NumericVariable,
    PlantMenuMode,
    PlantState,
    SelectVariable,
    ZoneState,
    parse_number,
)

_FEATURES = {
    "hpSys",
    "hasEm20",
    "hasEm30",
    "hasMetering",
    "hasVmc",
    "hasSlp",
    "hybridSys",
    "dhwProgSupported",
    "dhwHidden",
    "dhwModeChangeable",
    "hasTwoCoolingTemp",
    "hasBoiler",
    "cascadeSys",
    "hpCascadeSys",
    "hasDhwTimeProgTemperatures",
    "hasZoneNames",
}
_POINT_KEYS = {key for group in BSB_DISCOVERY_GROUPS.values() for key in group}
_MENU_KEYS = {str(item) for item in (*MENU_ITEM_BASE_IDS, *MENU_ITEM_HP_STATUS_IDS)}
_SYSTEM_IDS = set(GALEVO_GLOBAL_DATA_ITEM_IDS + GALEVO_ZONE_DATA_ITEM_IDS) - {"ZoneName"}
_VALUE_FIELDS = {
    "value",
    "valueAsNumber",
    "min",
    "max",
    "step",
    "ro",
    "readOnly",
    "available",
    "isAvailable",
    "error",
    "invalid",
    "osv",
    "anyError",
    "deviceFailure",
    "bsbErrorCode",
    "commErrorCode",
    "kind",
    "code",
}


def _numbers(record: dict, keys: set[str]) -> dict:
    """Keep only recognized scalar fields, including valid zeroes and false flags."""
    return {
        key: value
        if value is None or isinstance(value, bool | int | float)
        else parse_number(value)
        for key, value in record.items()
        if key in keys
    }


def _readings(records: dict, keys: set[str]) -> dict:
    result = {}
    for key, item in records.items():
        if key not in keys or not isinstance(item, dict):
            continue
        row = _numbers(item, _VALUE_FIELDS)
        if isinstance(options := item.get("options"), list):
            row["options"] = [parse_number(option) for option in options[:100]]
        if isinstance(parts := item.get("fields"), list):
            row["fields"] = [_numbers(p, _VALUE_FIELDS) for p in parts[:100] if isinstance(p, dict)]
        result[key] = row
    return result


def _select(value: SelectVariable) -> dict:
    result: dict[str, Any] = {
        "value": value.value,
        "read_only": value.read_only,
        "options": [option.value for option in value.options],
    }
    if isinstance(value, PlantMenuMode):
        result.update(
            value_type=value.value_type,
            permission_flags=dict(value.permission_flags),
            write_blockers=list(value.write_blockers),
        )
    return result


def _state(state: PlantState | ZoneState) -> dict:
    """Use normalized HA values and permissions without copying raw data or holiday dates."""
    result: dict[str, object] = {}
    for field in fields(state):
        value = getattr(state, field.name)
        if isinstance(value, SelectVariable):
            result[field.name] = _select(value)
        elif isinstance(value, NumericVariable):
            result[field.name] = asdict(value)
        elif value is None or isinstance(value, bool | int | float):
            result[field.name] = value
    return result


def _snapshot(data: ElcoData) -> dict:
    """Project useful telemetry before redaction so new vendor fields stay private."""
    discovery = data.discovery
    item_keys = {
        key
        for key in discovery.system_items
        if key.partition(":")[0] in _SYSTEM_IDS and key.partition(":")[2].isdecimal()
    }
    features = _numbers(discovery.features, _FEATURES)
    if isinstance(zones := discovery.features.get("zones"), list):
        features["zones"] = [
            _numbers(zone, {"num", "roomSens", "isHidden"})
            for zone in zones[:100]
            if isinstance(zone, dict)
        ]
    return {
        "captured_at": data.captured_at,
        "unavailable_zones": data.unavailable_zones,
        "plant": _state(data.plant),
        "zones": {num: _state(zone) for num, zone in data.zones.items()},
        "discovery": {
            "system_type": discovery.system_type,
            "features": features,
            "probe_status": discovery.probe_status,
            "system_items": _readings(discovery.system_items, item_keys),
            "plant_menu": {key: _select(mode) for key, mode in discovery.plant_menu.items()},
            "menu_items": _readings(discovery.menu_items, _MENU_KEYS),
            "bsb_points": _readings(discovery.bsb_points, _POINT_KEYS),
            "bsb_live_points": _readings(discovery.bsb_live_points, set(BSB_LIVE_POINTS.values())),
            "bus_device_count": len(discovery.bus_devices),
            "bus_errors": (
                [
                    _numbers(err, {"code", "errorCode"})
                    for err in discovery.bus_errors[:100]
                    if isinstance(err, dict)
                ]
                if discovery.bus_errors is not None
                else None
            ),
            "galevo_annual_metering": (
                asdict(discovery.galevo_annual_metering)
                if discovery.galevo_annual_metering
                else None
            ),
        },
    }


def _capability_review(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """List only existing unconfirmed entries, using integration keys, never user IDs."""
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    review = []
    for (domain, key), reason in sorted(coordinator.unconfirmed.items()):
        unique_id = f"{coordinator.api.gateway_id}_{key}"
        entity_id = registry.async_get_entity_id(domain, DOMAIN, unique_id)
        row = registry.async_get(entity_id) if entity_id else None
        if row is None or row.config_entry_id != entry.entry_id:
            continue
        review.append(
            {
                "domain": domain,
                "key": key,
                "reason": reason,
                "disabled": row.disabled_by is not None,
                "custom_name": row.name is not None,
                "automation_references": len(automations_with_entity(hass, row.entity_id)),
                "script_references": len(scripts_with_entity(hass, row.entity_id)),
            }
        )
    return {
        "inventory": coordinator.inventory_status,
        "waiting_by_reason": dict(Counter(coordinator.unconfirmed.values())),
        "unconfirmed_registry_entries": review,
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict:
    """Return redacted diagnostics."""
    coordinator = entry.runtime_data
    pressure = await coordinator.async_pressure_inputs()
    schedule_checks = await coordinator.async_schedule_checks()
    snapshot = _snapshot(coordinator.data) if coordinator.data is not None else None
    secrets = {
        str(entry.data.get(CONF_USERNAME, "")),
        str(entry.data.get(CONF_PASSWORD, "")),
        str(entry.data.get(CONF_GATEWAY_ID, "")),
    }
    return {
        **({"pressure_inputs": pressure} if pressure else {}),
        "schedule_checks": schedule_checks,
        "capability_review": _capability_review(hass, entry),
        "status": "waiting_for_first_snapshot" if snapshot is None else "snapshot_available",
        "data": sanitize_diagnostics(snapshot, secrets),
    }
