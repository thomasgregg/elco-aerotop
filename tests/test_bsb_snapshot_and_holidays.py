"""Regression tests for BSB snapshot completeness and holiday targeting."""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock

import pytest

from custom_components.elco_aerotop.api import ElcoApiClient, ElcoResponseError
from custom_components.elco_aerotop.models import PlantState, ZoneState


@pytest.fixture
def client():
    """Isolate snapshot parsing and writes from login and network traffic."""
    return ElcoApiClient(AsyncMock(), "", "", "test", "https://example.invalid")


@pytest.mark.parametrize("broken", [{}, {"zoneData": None}, {"zoneData": []}, {"zoneData": {}}])
async def test_partial_bsb_snapshot_fails_then_recovers(client, broken):
    first = {"data": {"plantData": {"outsideTemp": 5}, "zoneData": {"roomTemp": 20}}}
    second = {"data": {"plantData": {}, "zoneData": {"roomTemp": 18}}}
    client._request_json = AsyncMock(side_effect=[first, {"data": broken}, first, second])
    with pytest.raises(ElcoResponseError):
        await client.async_get_data([1, 2])
    recovered = await client.async_get_data([1, 2])
    assert recovered.plant.outside_temperature == 5
    assert recovered.zones[2].room_temperature == 18


async def test_bsb_snapshot_requires_plant_on_first_zone(client):
    client._request_json = AsyncMock(
        return_value={"data": {"plantData": {}, "zoneData": {"zone": 1}}}
    )
    with pytest.raises(ElcoResponseError):
        await client.async_get_data([1])


@pytest.mark.parametrize("flag", ["ro", "readOnly"])
async def test_read_only_holiday_remains_visible_but_cannot_be_edited(client, flag):
    client._post_set_data = AsyncMock()
    slot = {"index": 0, "from": "2027-01-03", "to": "2027-01-06", flag: True}
    zone = ZoneState.parse(1, {"holidays": [slot]})
    plant = PlantState.parse({})
    assert zone.holidays[0].active
    with pytest.raises(ValueError, match="read-only"):
        await client.async_cancel_zone_holiday(plant, zone)
    with pytest.raises(ValueError, match="read-only"):
        await client.async_set_zone_holiday(
            plant, zone, starts_at=datetime(2027, 1, 3, tzinfo=UTC), ends_on=date(2027, 1, 7)
        )
    client._post_set_data.assert_not_awaited()


@pytest.mark.parametrize("action", ["set", "cancel"])
async def test_holiday_write_uses_same_valid_slot_as_display(client, action):
    client._post_set_data = AsyncMock()
    ignored = [{"index": 0}, {"index": 1, "from": "2027-01-03", "to": "2027-01-06", "osv": 1}]
    active = {"index": 2, "from": "2027-01-03", "to": "2027-01-06", "extra": 7}
    zone = ZoneState.parse(1, {"holidays": [*ignored, active]})
    plant = PlantState.parse({})
    if action == "cancel":
        await client.async_cancel_zone_holiday(plant, zone)
    else:
        await client.async_set_zone_holiday(
            plant, zone, starts_at=datetime(2027, 1, 3, tzinfo=UTC), ends_on=date(2027, 1, 7)
        )
    sent = client._post_set_data.await_args.args[1]["holidays"]
    assert sent[:2] == ignored
    assert sent[2]["extra"] == 7
    assert sent[2]["deleted" if action == "cancel" else "changed"] is True
    assert zone.raw["holidays"][2] == active


@pytest.mark.parametrize(
    "slots",
    [
        [{"index": 1}],
        [{"index": 1, "from": "2027-01-03", "to": "2027-01-06", "deleted": True}],
        [{"index": 1, "from": "2027-01-03", "to": "2027-01-06"}, {"index": 1}],
    ],
)
async def test_holiday_does_not_write_to_unidentified_or_conflicting_slots(client, slots):
    client._post_set_data = AsyncMock()
    with pytest.raises(ValueError):
        await client.async_set_zone_holiday(
            PlantState.parse({}),
            ZoneState.parse(1, {"holidays": slots}),
            starts_at=datetime(2027, 1, 3, tzinfo=UTC),
            ends_on=date(2027, 1, 7),
        )
    client._post_set_data.assert_not_awaited()
