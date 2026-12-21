"""Single source of truth for product identity and the build number.

Operon 1.0.0 reports one product version (``1.0.0``) plus a monotonic integer
build.  Protocol identity lives in :mod:`operon.protocols` as named namespaces
(``operator-sdk/1``, ``capsule/1``, ...); no global protocol revision number is
reintroduced here.

The build integer is resolved in this order:

1. ``OPERON_BUILD`` in the environment (installers and tests);
2. ``operon/__build__.py`` written by :mod:`scripts.package_release` (the
   packaged release);
3. ``0`` for a plain source checkout.

``APP_VERSION`` and the legacy schema constants stay importable because older
modules (selfcheck, developer, capsule) still read them; new code should use
:func:`identity` and :func:`build_int`.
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
    from .protocols import PROTOCOLS

    return {
        "product": PRODUCT,
        "version": PRODUCT,
        "build": BUILD,
        "data_schema": DATA_SCHEMA,
        "protocols": dict(PROTOCOLS),
    }


#: Legacy revision string of the pre-1.0.0 frozen protocol set.  Deprecated:
#: consumers must compare the namespaced ids from :mod:`operon.protocols`.
PROTOCOL_REVISION = "2.5"

#: Schema identifiers embedded in older documents.  The number is the *major*
#: schema version; new documents use the namespaced ids in ``protocols``.
CAPSULE_SCHEMA = 1
CAPSULE_IDENTITY_SCHEMA = 1
RECEIPT_SCHEMA = 1
ASSET_MANIFEST_SCHEMA = 1
ASSET_INDEX_SCHEMA = 1
REMOTE_SCHEMA = 1

#: Legacy list of frozen documents kept for ``operon.selfcheck``.
FROZEN_PROTOCOLS = (
    "CAPSULE-MANIFEST-v1.md",
    "RECEIPT-STATE-v1.md",
    "SLOT-ABI-v1.md",
    "REMOTE-CAPSULE-v1.md",
    "ASSET-MANIFEST-v1.md",
)

#: Legacy slot ABI constants kept while the slot-interpreter migration runs.
SLOT_ABI = 1
SLOT_MINORS = {1: ("1.0.0",)}
COMPATIBLE_SLOT_ABIS = (1,)

__all__ = [
    "PRODUCT",
    "APP_VERSION",
    "BUILD",
    "build_int",
    "identity",
    "DATA_SCHEMA",
    "PROTOCOL_REVISION",
    "CAPSULE_SCHEMA",
    "CAPSULE_IDENTITY_SCHEMA",
    "RECEIPT_SCHEMA",
    "ASSET_MANIFEST_SCHEMA",
    "ASSET_INDEX_SCHEMA",
    "REMOTE_SCHEMA",
    "FROZEN_PROTOCOLS",
    "SLOT_ABI",
    "SLOT_MINORS",
    "COMPATIBLE_SLOT_ABIS",
]
