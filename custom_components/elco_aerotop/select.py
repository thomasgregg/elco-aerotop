"""Writable modes for ELCO Heat Pumps."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory

from .bsb_controls import (
    HOLIDAY_OPERATING_LEVEL_ADDRESS,
    HOLIDAY_OPERATING_LEVEL_OPTIONS,
    holiday_level_option,
)
from .const import (
    GALEVO_HYBRID_DHW_MENU,
    GALEVO_PLANT_MODE_WRITE_ENABLED,
    GALEVO_WRITABLE_MENU_IDS,
    GALEVO_WRITES_ENABLED,
    SYSTEM_TYPE_GALEVO,
)
from .control_mapping import dhw_modes_are_mapped, zone_modes_are_mapped
from .coordinator import ElcoDataUpdateCoordinator
from .entity import ElcoAerotopEntity, async_setup_platform_entities
from .models import (
    ElcoData,
    SelectVariable,
    bsb_point_available,
    bsb_point_value,
    item_read_only,
)


class ElcoModeSelect(ElcoAerotopEntity, SelectEntity):
    """Expose a normalized mode while the coordinator owns command validation."""

    def __init__(
        self,
        coordinator: ElcoDataUpdateCoordinator,
        key: str,
        read: Callable[[ElcoData], SelectVariable],
        write: Callable[[int], Awaitable[None]],
        *,
        zone_number: int | None = None,
        category: EntityCategory | None = EntityCategory.CONFIG,
    ) -> None:
        super().__init__(coordinator, key, zone_number=zone_number)
        self._read = read
        self._write = write
        self._attr_entity_category = category

    @property
    def current_option(self) -> str | None:
        return self._read(self.coordinator.data).current_label

    @property
    def options(self) -> list[str]:
        mode = self._read(self.coordinator.data)
        if mode.read_only:
            return []
        return [option.label for option in mode.options]

    @property
    def available(self) -> bool:
        return super().available and bool(self.options)

    async def async_select_option(self, option: str) -> None:
        if not self.available:
            raise ValueError("Mode is unavailable or read-only")
        await self._write(self._read(self.coordinator.data).value_for_label(option))


def _zone_mode(number: int, data: ElcoData) -> SelectVariable:
    zone = data.zones.get(number)
    return zone.mode if zone else SelectVariable(None)


class ElcoHolidayOperatingLevelSelect(ElcoAerotopEntity, SelectEntity):
    """Control the BSB heating-circuit 1 holiday operating level."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(HOLIDAY_OPERATING_LEVEL_OPTIONS)

    def __init__(self, coordinator: ElcoDataUpdateCoordinator) -> None:
        super().__init__(coordinator, "holiday_operating_level", zone_number=1)

    @property
    def available(self) -> bool:
        point = self.coordinator.data.discovery.bsb_points.get(HOLIDAY_OPERATING_LEVEL_ADDRESS)
        return super().available and not item_read_only(point)

    @property
    def current_option(self) -> str | None:
        point = self.coordinator.data.discovery.bsb_points.get(HOLIDAY_OPERATING_LEVEL_ADDRESS)
        if bsb_point_available(point) and (option := holiday_level_option(bsb_point_value(point))):
            return option
        zone = self.coordinator.data.zones.get(1)
        if zone is None or zone.use_reduced_operation_mode_on_holiday is None:
            return None
        return "Reduced" if zone.use_reduced_operation_mode_on_holiday else "Frost protection"

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_holiday_operating_level(option)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    async_setup_platform_entities(entry, async_add_entities, _create_entities)


def _create_entities(
    coordinator: ElcoDataUpdateCoordinator,
    async_add_entities,
) -> None:
    entities: list[SelectEntity] = []
    galevo = coordinator.data.discovery.system_type == SYSTEM_TYPE_GALEVO
    if not galevo or GALEVO_WRITES_ENABLED:
        dhw_select = ElcoModeSelect(
            coordinator,
            "dhw_mode",
            lambda data: data.plant.dhw_mode,
            lambda value: coordinator.async_set_dhw(mode=value),
        )
        if not dhw_modes_are_mapped(
            coordinator.data.plant.dhw_mode
        ) or dhw_select.has_registry_entry("select"):
            entities.append(dhw_select)
        for zone_number, zone in coordinator.data.zones.items():
            zone_select = ElcoModeSelect(
                coordinator,
                "mode",
                partial(_zone_mode, zone_number),
                partial(coordinator.async_set_zone_mode, zone_number),
                zone_number=zone_number,
            )
            if not zone_modes_are_mapped(zone.mode) or zone_select.has_registry_entry("select"):
                entities.append(zone_select)
    if galevo and GALEVO_WRITES_ENABLED:
        for parameter, (key, _) in GALEVO_HYBRID_DHW_MENU.items():
            if parameter not in GALEVO_WRITABLE_MENU_IDS:
                continue
            menu = ElcoModeSelect(
                coordinator,
                key,
                lambda data, name=key: data.discovery.plant_menu.get(
                    name, SelectVariable(None, read_only=True)
                ),
                partial(coordinator.async_set_galevo_plant_menu, parameter),
            )
            if menu.options or menu.has_registry_entry("select"):
                entities.append(menu)
    if galevo and GALEVO_PLANT_MODE_WRITE_ENABLED:
        plant = ElcoModeSelect(
            coordinator,
            "plant_mode",
            lambda data: data.discovery.plant_mode,
            coordinator.async_set_plant_mode,
            category=None,
        )
        if plant.options or plant.has_registry_entry("select"):
            entities.append(plant)
    # Holiday operating level is a BSB data point; no Galevo equivalent.
    if 1 in coordinator.data.zones and not galevo:
        holiday = ElcoHolidayOperatingLevelSelect(coordinator)
        if holiday.confirmed(
            "select",
            holiday.available and holiday.current_option is not None,
            address=HOLIDAY_OPERATING_LEVEL_ADDRESS,
        ):
            entities.append(holiday)
    async_add_entities(entities)
