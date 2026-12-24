"""Pure helpers for safe ELCO diagnostic exports."""

from __future__ import annotations

import re
from datetime import date, datetime
from hashlib import sha256
from math import isfinite
from typing import Any

from .const import GALEVO_GLOBAL_DATA_ITEM_IDS

SENSITIVE_KEYS = {
    "authorization",
    "address",
    "apikey",
    "devicename",
    "label",
    "opttexts",
    "allowedoptiontexts",
    "sessionid",
    "clientsecret",
    "addr",
    "adm1name",
    "adm2name",
    "city",
    "email",
    "firstname",
    "gateway",
    "gatewayid",
    "gw",
    "gwid",
    "latitude",
    "location",
    "lastname",
    "longitude",
    "name",
    "nickname",
    "password",
    "phone",
    "mobilephone",
    "plantaddress",
    "postalcode",
    "plantname",
    "serial",
    "sn",
    "token",
    "authtoken",
    "arauthtoken",
    "cookie",
    "technician",
    "username",
}
MAX_DIAGNOSTIC_LIST_ITEMS = 100


def _normalized_key(key: str) -> str:
    return "".join(character for character in key.lower() if character.isalnum())


def _is_sensitive_key(key: str) -> bool:
    normalized = _normalized_key(key)
    return (
        normalized in SENSITIVE_KEYS
        or normalized.startswith("zonename")
        or any(
            marker in normalized for marker in ("gatewayid", "serial", "userid", "token", "cookie")
        )
    )


def _redact_secrets(value: str, secrets: set[str]) -> str:
    redacted = value
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            redacted = re.sub(re.escape(secret), "<redacted>", redacted, flags=re.IGNORECASE)
    return redacted


def sanitize_diagnostics(value: Any, secrets: set[str], *, key: str = "") -> Any:
    """Recursively redact identifiers and bound large diagnostic arrays."""
    if key and _is_sensitive_key(key):
        return "<redacted>"
    if isinstance(value, dict):
        if any(
            _normalized_key(str(k)) == "id" and _normalized_key(str(v)) == "zonename"
            for k, v in value.items()
        ):
            return "<redacted>"
        return {
            _redact_secrets(str(child_key), secrets): sanitize_diagnostics(
                child_value,
                secrets,
                key=str(child_key),
            )
            for child_key, child_value in value.items()
        }
    if isinstance(value, list | tuple):
        sanitized = [
            sanitize_diagnostics(item, secrets) for item in value[:MAX_DIAGNOSTIC_LIST_ITEMS]
        ]
        if len(value) > MAX_DIAGNOSTIC_LIST_ITEMS:
            sanitized.append({"_truncated_items": len(value) - MAX_DIAGNOSTIC_LIST_ITEMS})
        return sanitized
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, str):
        return _redact_secrets(value, secrets)
    if isinstance(value, float) and not isfinite(value):
        return None
    return value


# Only disclose field names composed entirely of known controller terms.
_TANK_FIELD = re.compile(
    r"(?:Dhw|Tank|Cylinder|Storage|Water|Hot|Hybrid|Hp|Heat|Pump|Boiler|Mode|Charge|Charging|"
    r"Load|Loading|Production|Strategy|Fast|Comfort|Function|Source|Type|Fill|Filling|Set|Is)+",
    re.ASCII | re.IGNORECASE,
)


def _small_code(value: Any) -> int | None:
    """Keep only small integer mode codes, including zero."""
    if type(value) in (int, float) and 0 <= value <= 15 and int(value) == value:
        return int(value)
    return None


def hybrid_tank_candidates(items: dict[str, dict[str, Any]]) -> dict[str, dict]:
    """Compare plant-level modes without leaking arbitrary item names or labels."""
    result: dict[str, dict] = {}
    for key, item in items.items():
        name, _, zone = key.partition(":")
        if zone != "0" or not name or len(name) > 64 or name in GALEVO_GLOBAL_DATA_ITEM_IDS:
            continue
        options = item.get("options")
        codes = []
        if isinstance(options, list) and 2 <= len(options) <= 8:
            codes = [_small_code(option) for option in options]
        named = _TANK_FIELD.fullmatch(name) is not None
        if not named and (not codes or None in codes):
            continue
        # A stable alias lets the tester compare unfamiliar enums across downloads.
        alias = name if named else "option_" + sha256(name.encode()).hexdigest()[:12]
        row: dict[str, Any] = {"value": _small_code(item.get("value"))}
        if codes and None not in codes:
            row["options"] = codes
        for flag in ("readOnly", "ro", "available", "isAvailable", "invalid", "error"):
            if isinstance(item.get(flag), bool):
                row[flag] = item[flag]
        result[alias] = row
        if len(result) >= 24:
            break
    return result
