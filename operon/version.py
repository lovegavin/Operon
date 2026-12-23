"""Product identity, release build and local data format.

The build comes from OPERON_BUILD, the packaged __build__.py, or zero
in a source checkout. See docs/protocol/README.md for the fixed contracts.
"""

from __future__ import annotations

import os
from typing import Any

#: One product version for an entire release; the build integer distinguishes
#: two packages of the same version.
PRODUCT = "1.0.0"

#: Backwards-compatible alias.  ``operon.__version__`` resolves the same value
#: from ``pyproject.toml`` or ``_version.txt`` at import time.
APP_VERSION = PRODUCT

#: Schema identifier of the mutable ``<data>`` directory.
DATA_SCHEMA = "data/1"


def _read_build() -> int:
    explicit = os.environ.get("OPERON_BUILD")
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
