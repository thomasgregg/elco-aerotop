"""Pure helpers for safe ELCO diagnostic exports."""

from __future__ import annotations

import re
from datetime import date, datetime
from math import isfinite
from typing import Any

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
