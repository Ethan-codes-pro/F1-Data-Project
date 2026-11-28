"""Stable fingerprints for OpenF1 query parameters."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any


def canonicalize_params(params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Sort keys and normalize scalars so the same query always hashes the same way."""
    if not params:
        return {}
    canonical: dict[str, Any] = {}
    for key in sorted(params):
        value = params[key]
        if isinstance(value, bool) or value is None:
            canonical[key] = value
        elif isinstance(value, int) and not isinstance(value, bool):
            canonical[key] = value
        elif isinstance(value, float) and value.is_integer():
            canonical[key] = int(value)
        else:
            canonical[key] = str(value)
    return canonical


def fingerprint(endpoint: str, params: Mapping[str, Any] | None) -> str:
    payload = {
        "endpoint": endpoint,
        "params": canonicalize_params(params),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
