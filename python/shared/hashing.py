"""Canonical-JSON SHA256 for fit cache keys.

The fx_fair_value_fits table keys on inputs_hash. Two callers (Python fitter
and TypeScript route handler) must agree on the hash for any given config —
so we serialize via JSON with sort_keys, the tightest separators, ISO-format
dates, and lists pre-sorted/deduped before they enter the dict.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any


def _normalize(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        # Lists in our schema (regressors) are conceptually sets — sort+dedupe
        # before hashing so the same logical config always produces the same
        # hash regardless of the caller's input order.
        return sorted({_normalize(v) for v in value}) if all(
            isinstance(v, str) for v in value
        ) else [_normalize(v) for v in value]
    return value


def canonical_json(spec: dict[str, Any]) -> str:
    return json.dumps(_normalize(spec), sort_keys=True, separators=(",", ":"))


def inputs_hash(spec: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(spec).encode("utf-8")).hexdigest()
