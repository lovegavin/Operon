"""RFC 8785 (JCS) canonical JSON for signatures and fingerprints.

Only the subset used by the asset protocols is supported: objects with string
keys, arrays, strings, integers and booleans/null. Floats are rejected: no
frozen protocol emits them, and accepting them would make signatures depend on
locale-specific formatting.
"""

from __future__ import annotations

import json
from typing import Any

from .errors import AssetError


def _sort_key(key: str) -> bytes:
    # RFC 8785 sorts by UTF-16 code units; UTF-16BE bytes compare identically
    # for the BMP and correctly order surrogate pairs.
    return key.encode("utf-16-be")


def canonical_bytes(value: Any) -> bytes:
    """Serialize ``value`` deterministically, or raise ``asset_schema_invalid``."""

    if value is None:
        return b"null"
    if value is True:
        return b"true"
    if value is False:
        return b"false"
    if isinstance(value, int):
        return str(value).encode("ascii")
    if isinstance(value, float):
        # Graphs and capsule parameters legitimately carry floats (e.g. 0.5).
        # repr() is the shortest round-trip form of a binary64 value and is
        # stable across platforms; non-finite values stay rejected because
        # they cannot round-trip through JSON.
        if value != value or value in (float("inf"), float("-inf")):
            raise AssetError("asset_schema_invalid", "non-finite numbers are not canonically serialisable")
        return repr(value).encode("ascii")
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).encode("utf-8")
    if isinstance(value, (list, tuple)):
        return b"[" + b",".join(canonical_bytes(item) for item in value) + b"]"
    if isinstance(value, dict):
        parts = []
        if not all(isinstance(key, str) for key in value):
            raise AssetError("asset_schema_invalid", "object keys must be strings")
        for key in sorted(value, key=_sort_key):
            parts.append(json.dumps(key, ensure_ascii=False).encode("utf-8") + b":" + canonical_bytes(value[key]))
        return b"{" + b",".join(parts) + b"}"
    raise AssetError("asset_schema_invalid", f"unsupported JSON value: {type(value).__name__}")
