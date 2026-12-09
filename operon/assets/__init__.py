"""Offline asset store, signed manifests, environment locks (M1).

Public API mirrors docs/design/protocols/ASSET-MANIFEST-v1.md. Everything in this
package is pure Python (no network side effects at import time); download and
materialisation live in later M1 commits.
"""

from .errors import AssetError
from .manifest import (
    AssetManifest,
    Keyring,
    load_keyring,
    load_manifest,
    select_entry,
    verify_manifest,
)
from .lock import build_environment_lock, validate_lock

__all__ = [
    "AssetError",
    "AssetManifest",
    "Keyring",
    "load_keyring",
    "load_manifest",
    "select_entry",
    "verify_manifest",
    "build_environment_lock",
    "validate_lock",
]
