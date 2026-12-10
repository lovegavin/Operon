"""Single source of truth for the application and protocol versions.

Every runtime consumer that needs to know which protocol revision it speaks
imports the values below; ``scripts/check_version_consistency.py`` validates
them against the frozen protocol status.  Changing a protocol value is a
release decision: bump ``PROTOCOL_REVISION``, regenerate the freeze, and obtain
a fresh owner approval before committing.
"""

from __future__ import annotations

APP_VERSION = "6.0.0"

#: Revision of the five frozen protocols (CAPSULE-MANIFEST, RECEIPT-STATE,
#: SLOT-ABI, REMOTE-CAPSULE, ASSET-MANIFEST).
PROTOCOL_REVISION = "2.5"

#: Schema identifiers embedded in the documents themselves.  The number is the
#: *major* schema version; minors are additive and never change these strings.
CAPSULE_SCHEMA = 1
CAPSULE_IDENTITY_SCHEMA = 1
RECEIPT_SCHEMA = 1
ASSET_MANIFEST_SCHEMA = 1
ASSET_INDEX_SCHEMA = 1
REMOTE_SCHEMA = 1

#: The five frozen protocol documents this revision consists of.  The
#: consistency check and the freeze file must agree with this tuple.
FROZEN_PROTOCOLS = (
    "CAPSULE-MANIFEST-v1.md",
    "RECEIPT-STATE-v1.md",
    "SLOT-ABI-v1.md",
    "REMOTE-CAPSULE-v1.md",
    "ASSET-MANIFEST-v1.md",
)

#: Slot ABI.  ``SLOT_ABI`` is the major the shell implements; ``SLOT_MINORS``
#: lists the slot minors the installation bundles, highest per major.
SLOT_ABI = 1
SLOT_MINORS = {1: ("1.0.0",)}

#: The N/N-1 compatibility matrix: capsules built for the previous protocol
#: major must remain runnable.  Kept next to the versions so a release that
#: drops a slot major has to change this table, which the consistency check
#: then reports as a deliberate break.
COMPATIBLE_SLOT_ABIS = (1,)

__all__ = [
    "APP_VERSION",
    "PROTOCOL_REVISION",
    "CAPSULE_SCHEMA",
    "CAPSULE_IDENTITY_SCHEMA",
    "RECEIPT_SCHEMA",
    "ASSET_MANIFEST_SCHEMA",
    "ASSET_INDEX_SCHEMA",
    "REMOTE_SCHEMA",
    "SLOT_ABI",
    "SLOT_MINORS",
    "COMPATIBLE_SLOT_ABIS",
]
