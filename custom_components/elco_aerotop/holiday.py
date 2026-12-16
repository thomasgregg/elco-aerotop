"""Shared helpers for Remocon's current-holiday workflow."""

from __future__ import annotations

from typing import Any

from .models import BsbHoliday, ZoneState, parse_number


def slot_index_count(slots: list[Any], index: int) -> int:
    """Count reports for an index, including slots with unreadable dates."""
    return sum(isinstance(raw, dict) and parse_number(raw.get("index")) == index for raw in slots)


def current_holiday_slot(holidays: list[Any]) -> dict[str, Any] | None:
    """Select the same active period as the calendar and require an unambiguous write target."""
    for raw in holidays:
        if isinstance(raw, dict) and (period := BsbHoliday.parse(raw)) and period.active:
            if period.index is not None and slot_index_count(holidays, period.index) > 1:
                raise ValueError("Holiday slot index is ambiguous")
            if period.read_only:
                raise ValueError("The current holiday is read-only")
            return raw
    return None


def current_holiday(zone: ZoneState) -> BsbHoliday | None:
    """Return the controller's current usable holiday period."""
    return next((period for period in zone.holidays if period.active), None)


def has_holiday_source(zone: ZoneState) -> bool:
    """Return whether the core zone response advertises holiday periods."""
    return isinstance(zone.raw.get("holidays"), list)
