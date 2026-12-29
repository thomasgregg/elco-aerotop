"""Check shared polling for every platform and the complete healthy gateway request mix."""

import ast
import inspect
from collections import Counter
from importlib import import_module
from pathlib import Path

import pytest
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from test_capability_discovery import setup
from test_galevo_beta import galevo_fixture as galevo_fixture
from test_lifecycle import fake_gateway, make_entry

from custom_components import elco_aerotop
from custom_components.elco_aerotop.api import ElcoRequestRejectedError
from custom_components.elco_aerotop.const import (
    BSB_DISCOVERY_GROUPS,
    BSB_ENERGY_HISTORY_ADDRESSES,
    BSB_GLOBAL_DATA_ITEM_IDS,
    BSB_LIVE_POINTS,
    BSB_METERING_GROUPS,
    BSB_ZONE_DATA_ITEM_IDS,
    GALEVO_GLOBAL_DATA_ITEM_IDS,
    GALEVO_HYBRID_DHW_MENU,
    GALEVO_ZONE_DATA_ITEM_IDS,
    MENU_ITEM_BASE_IDS,
    MENU_ITEM_HP_STATUS_IDS,
    PLATFORMS,
)
from custom_components.elco_aerotop.diagnostics import async_get_config_entry_diagnostics
from custom_components.elco_aerotop.entity import ElcoAerotopEntity
from custom_components.elco_aerotop.operating_status import DHW_ADDRESS, STATUS_ADDRESS


@pytest.mark.parametrize("platform", PLATFORMS)
def test_entities_use_shared_coordinator(platform):
    module = import_module(f"{elco_aerotop.__name__}.{platform}")
    entities = [
        cls
        for _, cls in inspect.getmembers(module, inspect.isclass)
        if cls.__module__ == module.__name__ and issubclass(cls, Entity)
    ]
    assert entities
    for cls in entities:
        assert issubclass(cls, ElcoAerotopEntity), cls
        assert cls.should_poll is CoordinatorEntity.should_poll, cls
        assert cls.async_update is CoordinatorEntity.async_update, cls


def test_no_independent_pollers_or_direct_client_access():
    """Catch timers and direct client calls even on disabled or optional entity paths."""
    root = Path(elco_aerotop.__file__).parent
    recurring = {
        "async_track_time_interval",
        "track_time_interval",
        "async_track_time_change",
        "async_track_utc_time_change",
    }
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # Identity belongs on the device. All reads and commands go via the coordinator.
        identity = {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == "gateway_id"
        }
        for node in ast.walk(tree):
            if isinstance(node, (ast.Attribute, ast.alias)):
                name = node.attr if isinstance(node, ast.Attribute) else node.name
                assert name not in recurring, (path, node.lineno, name)
            if path.name in {"__init__.py", "api.py", "config_flow.py", "coordinator.py"}:
                continue
            if isinstance(node, ast.Attribute) and node.attr == "api":
                assert node in identity, (path, node.lineno)
            if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
                name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
                assert name not in {"ElcoApiClient", "async_call_later", "call_later", "sleep"}, (
                    path,
                    node.lineno,
                    name,
                )


def test_unique_ids_within_each_request_scope():
    bsb_points = [
        *BSB_LIVE_POINTS.values(),
        STATUS_ADDRESS,
        DHW_ADDRESS,
        *(key for group in BSB_DISCOVERY_GROUPS.values() for key in group),
    ]
    for ids in (
        bsb_points,
        (*MENU_ITEM_BASE_IDS, *MENU_ITEM_HP_STATUS_IDS),
        BSB_GLOBAL_DATA_ITEM_IDS,
        BSB_ZONE_DATA_ITEM_IDS,
        GALEVO_GLOBAL_DATA_ITEM_IDS,
        GALEVO_ZONE_DATA_ITEM_IDS,
    ):
        duplicates = [key for key, count in Counter(ids).items() if count > 1]
        assert not duplicates, duplicates


def _requests(api):
    """Count API calls independently of task order, distinguishing batches by payload."""
    batches = {
        "async_get_bsb_points",
        "async_get_menu_items",
        "async_get_galevo_plant_menu",
        "async_get_galevo_time_prog",
    }
    return Counter(
        (name, args[0]) if name in batches else name for name, args, _ in api.method_calls
    )


async def _check_schedule(hass, api, entry, *, live, hourly, settings, daily, manual=()):
    live = ["async_get_plant_header", "async_get_bus_errors", *live]
    daily = ["async_get_plant_metadata", *settings, *daily]
    coordinator = await setup(hass, entry)
    assert _requests(api) == Counter(
        ["async_get_features", "async_get_zone_numbers", *live, *hourly, *daily]
    )

    async def check(*extra, refresh=coordinator.async_refresh):
        api.reset_mock()
        await refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert _requests(api) == Counter([*live, *extra])

    await check()
    await check(*settings, *manual, refresh=coordinator.async_manual_refresh)
    coordinator._hourly_due = 0
    await check(*hourly)
    coordinator._hourly_due = coordinator._daily_due = coordinator._inventory_due = 0
    await check(*hourly, *daily, "async_read_features")
    await check()

    # Both families must recover through HA without duplicating requests or discovery.
    core = next(name for name in live if name in ("async_get_data", "async_get_galevo_data"))
    read = getattr(api, core)
    original = read.side_effect
    api.reset_mock()
    read.side_effect = ElcoRequestRejectedError("private response")
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    assert coordinator.last_exception.retry_after == 60
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["poll_recovery"] == {"retry_count": 1, "last_error": "ElcoRequestRejectedError"}
    assert _requests(api) == Counter([core])
    read.side_effect = original
    await check()
    assert coordinator.last_update_success
    assert coordinator.poll_recovery == {"retry_count": 0, "last_error": "ElcoRequestRejectedError"}


async def test_bsb_polling_contract(hass, monkeypatch):
    api, _ = fake_gateway(monkeypatch)
    api.async_get_features.return_value = {
        **api.async_get_features.return_value,
        "hpSys": True,
        "hasTwoCoolingTemp": True,
    }
    api.async_get_system_items.return_value = {}  # Exercise fallback pressure.
    api.async_get_bsb_points.side_effect = lambda ids: {key: {"valueAsNumber": 1} for key in ids}

    def groups(*names):
        return [("async_get_bsb_points", BSB_DISCOVERY_GROUPS[name]) for name in names]

    await _check_schedule(
        hass,
        api,
        make_entry(hass),
        live=[
            "async_get_data",
            "async_get_system_items",
            ("async_get_bsb_points", tuple(BSB_LIVE_POINTS.values())),
            ("async_get_bsb_points", (STATUS_ADDRESS,)),
            ("async_get_bsb_points", (DHW_ADDRESS,)),
            *groups("heat_pump", "cooling_2", "plant_pressure"),
        ],
        hourly=[
            "async_get_automated_monitoring",
            *groups(
                "maintenance_message",
                "source_outlet_minimum",
                "other_settings_clock",
                *BSB_METERING_GROUPS,
            ),
        ],
        settings=groups("heating_circuit", "plant_auxiliary_2950542", "holiday_level"),
        daily=[
            "async_get_plant_user_data",
            "async_get_bsb_boiler_data",
            *groups(*(f"energy_history_{slot}" for slot in BSB_ENERGY_HISTORY_ADDRESSES)),
        ],
    )


async def test_galevo_polling_contract(hass, galevo_fixture):
    api, entry, _ = galevo_fixture
    api.async_get_features.return_value = {
        **api.async_get_features.return_value,
        "hasEm20": True,
        "hybridSys": True,
        "hasMetering": True,
        "dhwHidden": False,
        "dhwProgSupported": True,
    }
    api.async_get_menu_items.side_effect = lambda ids: {str(i): {"value": 1} for i in ids}
    api.async_get_galevo_plant_menu.return_value = {"U6_9_3": {"id": "U6_9_3", "value": 0}}
    api.async_get_metering.return_value = {}
    program = ("async_get_galevo_time_prog", "Dhw")
    await _check_schedule(
        hass,
        api,
        entry,
        live=["async_get_galevo_data", ("async_get_menu_items", MENU_ITEM_HP_STATUS_IDS)],
        hourly=[
            program,
            "async_get_galevo_consumption_sequences",
            ("async_get_menu_items", MENU_ITEM_BASE_IDS),
        ],
        settings=[("async_get_galevo_plant_menu", tuple(GALEVO_HYBRID_DHW_MENU))],
        daily=["async_get_galevo_bus_devices", "async_get_metering"],
        manual=[program],
    )
