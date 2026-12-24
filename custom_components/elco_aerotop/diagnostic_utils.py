"""Pure helpers for safe ELCO diagnostic exports."""

from __future__ import annotations

import re
from datetime import date, datetime
from math import isfinite
from typing import Any

from .const import GALEVO_TANK_MODE_ID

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


# Report only exact, known display terms. Never infer a mode from its position.
_TANK_LABELS = {
    "standard": "standard",
    "hp only": "heat_pump_only",
    "heat pump only": "heat_pump_only",
    "solo pdc": "heat_pump_only",
    "fast": "fast",
    "veloce": "fast",
}


def _small_code(value: Any) -> int | None:
    """Keep only small integer mode codes, including zero and numeric strings."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,2}(?:\.0+)?", value.strip()):
        value = int(value.strip().split(".")[0])
    if type(value) in (int, float) and 0 <= value <= 15 and int(value) == value:
        return int(value)
    return None


def hybrid_tank_evidence(item: dict[str, Any] | None) -> dict[str, Any]:
    """Project only the requested menu field, with no raw labels or other settings."""
    if not item or item.get("id") != GALEVO_TANK_MODE_ID:
        return {"status": "missing"}
    value = _small_code(item.get("value"))
    result: dict[str, Any] = {
        "status": "received" if value is not None else "invalid_value",
        "parameter": GALEVO_TANK_MODE_ID,
        "value": value,
    }
    for flag in (
        "readOnly",
        "isReadOnly",
        "ro",
        "writable",
        "editable",
        "enabled",
        "available",
        "isAvailable",
        "invalid",
        "error",
    ):
        if isinstance(item.get(flag), bool):
            result[flag] = item[flag]
    choices = item.get("dropDownOptions") or item.get("options")
    if not isinstance(choices, list) or not 1 <= len(choices) <= 8:
        return result
    options: list[dict[str, Any]] = []
    seen: set[int] = set()
    for choice in choices:
        option = choice if isinstance(choice, dict) else {"value": choice}
        code = _small_code(option.get("value"))
        if code is None or code in seen:
            result["invalid_options"] = True
            return result
        seen.add(code)
        row: dict[str, Any] = {"value": code}
        label = option.get("text")
        if isinstance(label, str) and (mode := _TANK_LABELS.get(label.strip().casefold())):
            row["mode"] = mode
        options.append(row)
    result["options"] = options
    if value is not None and value not in seen:
        result["status"] = "value_outside_options"
    return result
