"""Numeric RVS generator readings and their unavailable states."""

import pytest

from custom_components.elco_aerotop.bsb_controls import BSB_WRITABLE_ADDRESSES
from custom_components.elco_aerotop.const import (
    BSB_DISCOVERY_GROUPS,
    BSB_LIVE_POINTS,
    BSB_METERING_GROUPS,
)
from custom_components.elco_aerotop.models import bsb_live_number, bsb_runtime_hours


@pytest.mark.parametrize(
    ("point", "expected"),
    [
        ({"valueAsNumber": 0}, 0),
        ({"valueAsNumber": 1.21}, 1.21),
        ({"valueAsNumber": 0, "valueAsString": "4,25"}, 4.25),
        ({"valueAsNumber": 0, "valueAsString": "--"}, None),
        ({"valueAsNumber": 0, "osv": True}, None),
        ({"valueAsNumber": 0, "deviceFailure": True}, None),
        ({"valueAsNumber": 0, "commErrorCode": 12}, None),
        ({"valueAsNumber": 0, "bsbErrorCode": 1}, None),
        ({"valueAsNumber": 0, "anyError": True}, None),
        ({"valueAsNumber": False}, None),
        ({"valueAsNumber": 1, "enumOptions": [{"value": 1}]}, None),
        ({"valueAsNumber": 1, "fields": [{"name": "year"}]}, None),
        ({"valueAsNumber": float("nan")}, None),
        ({"valueAsNumber": "Infinity"}, None),
        ({"valueAsNumber": 10**400}, None),
        ({}, None),
        (None, None),
    ],
)
def test_bsb_live_number(point, expected):
    assert bsb_live_number(point) == expected


def test_generator_addresses_are_distinct_and_read_only():
    addresses = set(BSB_LIVE_POINTS.values())
    assert len(addresses) == 5
    assert addresses.isdisjoint(BSB_WRITABLE_ADDRESSES)


@pytest.mark.parametrize(
    ("text", "unit", "expected"),
    [
        ("12,5 kWh", "kWh", 12.5),
        (" 56\u00a0h ", "h", 56),
        ("0", "h", 0),
        ("---", "kWh", None),
        ("14 Wh", "kWh", None),
        ("1,234.5 kWh", "kWh", None),
        ("3 kWh", None, None),
    ],
)
def test_metering_number_uses_the_portal_text_and_expected_unit(text, unit, expected):
    assert bsb_live_number({"valueAsString": text, "valueAsNumber": 99}, unit=unit) == expected


@pytest.mark.parametrize(
    ("point", "expected"),
    [
        ({"valueAsNumber": 0}, 0),
        ({"valueAsNumber": 1800}, 0.5),
        ({"valueAsNumber": 72_360_000, "valueAsString": None}, 20_100),
        ({"valueAsString": "5400"}, 1.5),
        ({"valueAsString": "5400 s"}, 1.5),
        ({"valueAsString": " 12,5 H ", "valueAsNumber": 45_000}, 12.5),
        ({"valueAsNumber": 719_996_400}, 199_999),
        ({"valueAsNumber": 719_996_401}, None),
        ({"valueAsString": "200000 h"}, None),
        ({"valueAsNumber": -1}, None),
        ({"valueAsNumber": 0, "valueAsString": "--"}, None),
        ({"valueAsNumber": 0, "osv": True}, None),
        ({"valueAsString": "30 min"}, None),
        (None, None),
    ],
)
def test_bsb_runtime_hours(point, expected):
    assert bsb_runtime_hours(point) == expected


def test_metering_groups_use_distinct_read_only_addresses():
    addresses = [address for group in BSB_METERING_GROUPS.values() for address in group.values()]
    assert len(set(addresses)) == len(addresses) == 9
    assert set(addresses).isdisjoint(BSB_LIVE_POINTS.values())
    assert set(addresses).isdisjoint(BSB_WRITABLE_ADDRESSES)
    for name, points in BSB_METERING_GROUPS.items():
        assert BSB_DISCOVERY_GROUPS[name] == tuple(points.values())
