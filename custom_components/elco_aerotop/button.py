"""Refresh and holiday buttons for ELCO Heat Pumps."""

from __future__ import annotations

from typing import override

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import EntityCategory

from .const import DOMAIN
from .coordinator import ElcoDataUpdateCoordinator
from .entity import ElcoAerotopEntity, async_setup_platform_entities
from .holiday import current_holiday, has_holiday_source


class ElcoRefreshButton(ElcoAerotopEntity, ButtonEntity):
    """Request fresh readings and controller settings, respecting server backoff."""

    _attr_icon = "mdi:refresh"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ElcoDataUpdateCoordinator) -> None:
        super().__init__(coordinator, "refresh")

    @override
    async def async_press(self) -> None:
        """Fetch fresh data from the gateway right now."""
        await self.coordinator.async_manual_refresh()


class ElcoCancelHolidayButton(ElcoAerotopEntity, ButtonEntity):
    """Cancel Remocon's current holiday for one zone."""

    _attr_icon = "mdi:calendar-remove"

    def __init__(self, coordinator: ElcoDataUpdateCoordinator, zone_number: int) -> None:
        super().__init__(coordinator, "cancel_holiday", zone_number=zone_number)
        self._zone_number = zone_number

    @property
    @override
    def available(self) -> bool:
        """Make cancellation available only while a usable holiday exists."""
        zone = self.coordinator.data.zones.get(self._zone_number)
        holiday = current_holiday(zone) if zone else None
        return super().available and holiday is not None and not holiday.read_only

    @override
    async def async_press(self) -> None:
        """Cancel the current holiday without changing the zone's resulting mode."""
        await self.coordinator.async_cancel_zone_holiday(self._zone_number)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    """Set up refresh and holiday controls and retire the b2/b3 diagnostic button."""
    registry = er.async_get(hass)
    legacy_id = registry.async_get_entity_id(
        "button", DOMAIN, f"{entry.runtime_data.api.gateway_id}_check_metering"
    )
    legacy = registry.async_get(legacy_id) if legacy_id else None
    if legacy and legacy.config_entry_id == entry.entry_id:
        registry.async_remove(legacy.entity_id)
    async_setup_platform_entities(entry, async_add_entities, _create_entities)


def _create_entities(
    coordinator: ElcoDataUpdateCoordinator,
    async_add_entities,
) -> None:
    async_add_entities(
        [
            ElcoRefreshButton(coordinator),
            *(
                ElcoCancelHolidayButton(coordinator, zone_number)
                for zone_number, zone in coordinator.data.zones.items()
                if has_holiday_source(zone)
            ),
        ]
    )
