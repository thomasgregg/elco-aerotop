"""Verify redaction of gateway identifiers in diagnostic exports."""

from custom_components.elco_aerotop.diagnostic_utils import sanitize_diagnostics


def test_gateway_alias_is_redacted_by_key():
    assert sanitize_diagnostics({"samples": [{"gw": "example"}, {"GW": 42}]}, set()) == {
        "samples": [{"gw": "<redacted>"}, {"GW": "<redacted>"}]
    }
