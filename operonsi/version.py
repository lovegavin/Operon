"""Product identity, release build and local data format.

The build comes from OPERONSI_BUILD, the packaged __build__.py, or zero
in a source checkout. See docs/protocol/README.md for the fixed contracts.
"""

from __future__ import annotations

import os
from typing import Any

PRODUCT = "1.1.1"

#: Backwards-compatible alias.  ``operonsi.__version__`` resolves the same value
#: from ``pyproject.toml`` or ``_version.txt`` at import time.
APP_VERSION = PRODUCT

#: Schema identifier of the mutable ``<data>`` directory.
DATA_SCHEMA = "data/1"


def release_stamp(version: str = PRODUCT) -> int:
    """Encode three 16-bit version components for existing numeric receipts."""
    major, minor, patch = map(int, version.split("."))
    if not all(0 <= n < 65536 for n in (major, minor, patch)) or version != f"{major}.{minor}.{patch}":
        raise ValueError("Expected three canonical release version components")
    return (major << 32) | (minor << 16) | patch


def _read_build() -> int:
    explicit = os.environ.get("OPERONSI_BUILD")
    if explicit:
        try:
            return max(0, int(explicit.strip()))
        except ValueError:
            pass
    try:  # written into a packaged release, absent in a source checkout
        from .__build__ import BUILD as bundled  # type: ignore[attr-defined]

        return max(0, int(bundled))
    except Exception:  # noqa: BLE001 - any import failure means "no build"
        return 0


#: Monotonic build integer of this package.
BUILD = _read_build()


def build_int() -> int:
    """Return the build integer of the running package."""
    return BUILD


def identity() -> dict[str, Any]:
    """Return the machine-readable identity of the running product."""
    return {
        "product": PRODUCT,
        "version": PRODUCT,
        "build": BUILD,
        "data_schema": DATA_SCHEMA,
    }


__all__ = ["PRODUCT", "APP_VERSION", "BUILD", "build_int", "identity", "DATA_SCHEMA"]
