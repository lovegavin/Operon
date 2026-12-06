"""Operon application interfaces. Public extension API: operon_sdk.

The version is not hard-coded here (P0-1: one machine-readable version source).
While running from a source checkout the value is read from ``pyproject.toml``
next to this package; in an installed runtime it comes from the distribution
metadata written at build time.
"""

from __future__ import annotations

import re
from importlib import metadata
from pathlib import Path

_DECLARED_VERSION = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
_UNKNOWN_VERSION = "0.0.0+unknown"


def read_declared_version(pyproject: Path) -> str | None:
    """Return the version declared in ``pyproject`` or ``None`` when unreadable."""
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return None
    match = _DECLARED_VERSION.search(text)
    return match.group(1) if match else None


def _version() -> str:
    declared = read_declared_version(Path(__file__).resolve().parent.parent / "pyproject.toml")
    if declared:
        return declared
    try:
        return metadata.version("operon-studio")
    except metadata.PackageNotFoundError:
        return _UNKNOWN_VERSION


__version__ = _version()
