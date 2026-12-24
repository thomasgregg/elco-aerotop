"""Tests for anonymized discovery diagnostics."""

import json
from pathlib import Path

from custom_components.elco_aerotop.diagnostic_utils import (
    hybrid_tank_evidence,
    sanitize_diagnostics,
)


def test_diagnostics_redact_identifiers_and_known_secrets() -> None:
    raw = {
        "gatewayId": "ABC123",
        "gateway-ABC123": {"value": "safe"},
        "zones": [{"name": "TEST_ZONE", "value": "ABC123 at home@example.test"}],
        "maintenance": {"technician": "SYNTHETIC_TECHNICIAN"},
        "plant_user_data": {
            "firstName": "SYNTHETIC_GIVEN",
            "lastName": "SYNTHETIC_FAMILY",
            "phone": "SYNTHETIC_PHONE",
            "mobilePhone": "SYNTHETIC_MOBILE",
        },
        "plant_header": {"plantAddress": "SYNTHETIC_STREET", "gwOnline": True},
        "plant": {
            "gwSerial": "SERIAL-987",
            "plantName": "SYNTHETIC_PLANT",
            "location": {"addr": "SYNTHETIC_STREET", "cityName": "SYNTHETIC_CITY"},
        },
        "safe": 23.5,
    }

    sanitized = sanitize_diagnostics(raw, {"ABC123", "home@example.test"})

    assert sanitized["gatewayId"] == "<redacted>"
    assert sanitized["gateway-<redacted>"] == {"value": "safe"}
    assert sanitized["zones"][0]["name"] == "<redacted>"
    assert sanitized["zones"][0]["value"] == "<redacted> at <redacted>"
    assert sanitized["maintenance"]["technician"] == "<redacted>"
    assert sanitized["plant_user_data"]["firstName"] == "<redacted>"
    assert sanitized["plant_user_data"]["lastName"] == "<redacted>"
    assert sanitized["plant_user_data"]["phone"] == "<redacted>"
    assert sanitized["plant_user_data"]["mobilePhone"] == "<redacted>"
    assert sanitized["plant_header"]["plantAddress"] == "<redacted>"
    assert sanitized["plant_header"]["gwOnline"] is True
    assert sanitized["plant"]["gwSerial"] == "<redacted>"
    assert sanitized["plant"]["plantName"] == "<redacted>"
    assert sanitized["plant"]["location"] == "<redacted>"
    assert sanitized["safe"] == 23.5


def test_nested_zone_labels_tokens_and_credentials_are_not_exported():
    item = {
        "id": "ZoneName",
        "value": 1,
        "optTexts": ["PRIVATE_LABEL"],
        "options": [1],
    }
    raw = {
        "plant": {"raw": {"dataItems": {"ZoneName:1": item}}},
        "discovery": {"system_items": {"ZoneName:1": item}},
        "items": [item, {"ID": "zone_name", "value": "PRIVATE_LABEL"}],
        "deviceName": "PRIVATE_DEVICE",
        "zone_name": "PRIVATE_ZONE",
        "headers": {"X-Access-Token": "PRIVATE_ACCESS", "authorization": "PRIVATE_AUTH"},
        "refresh_token": "PRIVATE_REFRESH",
        "sessionCookie": "PRIVATE_COOKIE",
        "folder": {"test-gateway": "mixed Test-Gateway value"},
        "number": {"value": 0, "readOnly": False},
    }
    safe = sanitize_diagnostics(raw, {"TEST-GATEWAY"})
    encoded = json.dumps(safe)
    assert "PRIVATE" not in encoded and "test-gateway" not in encoded.lower()
    assert safe["number"] == raw["number"]
    assert item["optTexts"] == ["PRIVATE_LABEL"]


def test_bounded_export_and_overlapping_secrets():
    safe = sanitize_diagnostics(
        {"values": list(range(105)), "note": "sample-credential"},
        {"sample", "sample-credential", ""},
    )
    assert safe["note"] == "<redacted>"
    assert safe["values"] == [*range(100), {"_truncated_items": 5}]


def test_anonymized_discovery_fixture_covers_every_endpoint_family() -> None:
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "discovery.json").read_text(encoding="utf-8")
    )

    assert fixture["gateway_id"] == "<redacted>"
    assert fixture["features_response"]["data"]["features"]
    assert fixture["get_data_responses"][0]["data"]["plantData"]
    for family in (
        "system_items",
        "plant_header",
        "plant_user_data",
        "schedules",
        "metering",
        "maintenance",
        "automated_monitoring",
        "bsb_boiler_data",
        "bus_errors",
        "bsb_points",
        "bsb_plant_data",
        "menu_items",
    ):
        assert family in fixture


def test_real_gateway_fixture_is_anonymized_and_preserves_sentinel_fields() -> None:
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "aerotop_one_zone.json").read_text(encoding="utf-8")
    )

    assert fixture["gateway_id"] == "<redacted>"
    assert fixture["features"]["hpSys"] is True
    assert fixture["features"]["hasMetering"] is False
    assert fixture["plant_metadata"]["gwSerial"] == "<redacted>"
    assert fixture["plant_header"]["gwOnline"] is True
    assert fixture["plant_user_data"]["firstName"] == "<redacted>"
    assert fixture["get_data"]["zoneData"]["hasRoomSensor"] is False
    assert fixture["get_data"]["zoneData"]["roomTemp"] == 0
    assert fixture["get_data"]["zoneData"]["coolComfortTemp"]["value"] == 0
    assert fixture["system_items"]["ChFlowTemp:0"]["readOnly"] is True
    assert "<redacted>" in json.dumps(fixture)


def test_tank_menu_evidence_is_strict_and_does_not_infer_option_order():
    assert hybrid_tank_evidence(None) == {"status": "missing"}
    assert hybrid_tank_evidence({"id": "U6_9_2", "value": 1}) == {"status": "missing"}
    item = {
        "id": "U6_9_3",
        "value": "0.0",
        "name": "PRIVATE_LABEL",
        "readOnly": True,
        "dropDownOptions": [
            {"text": "Veloce", "value": 0.0},
            {"text": "Solo PdC", "value": "2"},
            {"text": "Standard", "value": 4},
            {"text": "PRIVATE_LABEL", "value": 6},
        ],
    }
    assert hybrid_tank_evidence(item) == {
        "status": "received",
        "parameter": "U6_9_3",
        "readOnly": True,
        "value": 0,
        "options": [
            {"value": 0, "mode": "fast"},
            {"value": 2, "mode": "heat_pump_only"},
            {"value": 4, "mode": "standard"},
            {"value": 6},
        ],
    }


def test_tank_menu_rejects_bad_codes_and_incomplete_option_lists():
    for value in ["private", True, 1.5, 16, -1, float("inf"), float("nan"), {}, None]:
        item = {"id": "U6_9_3", "value": value, "options": [0, value], "ro": "PRIVATE"}
        assert hybrid_tank_evidence(item) == {
            "status": "invalid_value",
            "parameter": "U6_9_3",
            "value": None,
            "invalid_options": True,
        }
    valid = {"id": "U6_9_3", "value": 2}
    assert hybrid_tank_evidence({**valid, "options": [1, "1"]})["invalid_options"]
    assert hybrid_tank_evidence({**valid, "options": [0, 1]})["status"] == "value_outside_options"
    assert "options" not in hybrid_tank_evidence({**valid, "options": list(range(9))})
    assert "readOnly" not in hybrid_tank_evidence(valid)
