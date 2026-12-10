"""Interpreter selection from the signed manifest (never ``uv``).

CF-22: a runtime code path that installs or invokes ``uv`` is a failure; the
only accepted interpreters are the signed, standalone builds in the manifest.
"""

from __future__ import annotations

import os
from typing import Any, Iterable, Mapping

from .errors import AssetError
from .manifest import AssetManifest, select_entry


def choose_interpreter(
    manifest: AssetManifest | Mapping[str, Any],
    platform: str,
    python: str = "3.11",
    abi_tag: str | None = None,
) -> Mapping[str, Any]:
    document = manifest.document if isinstance(manifest, AssetManifest) else manifest
    candidates = [entry for entry in document.get("entries", ()) if entry.get("kind") == "interpreter"]
    if not candidates:
        raise AssetError("asset_entry_unknown", "the manifest carries no interpreter")
    for entry in candidates:
        if entry.get("platform") not in (platform, "any"):
            continue
        info = entry.get("interpreter") or {}
        if str(info.get("python")) != str(python):
            continue
        if abi_tag and info.get("abi_tag") not in (abi_tag, None):
            continue
        command = [str(info.get("id", "")), *[str(part) for part in info.get("command", ()) or ()]]
        assert_no_uv(command)
        return entry
    raise AssetError(
        "unsupported_platform",
        f"no signed interpreter for python {python} on {platform}",
    )


_UV_NAMES = {"uv", "uv.exe"}


def assert_no_uv(command: Iterable[str]) -> None:
    """Raise if a runtime command would invoke the developer tool ``uv``."""

    for part in command:
        name = os.path.basename(str(part)).lower()
        if name in _UV_NAMES:
            raise AssetError("asset_uv_forbidden", "interpreter installs must use the signed manifest")
