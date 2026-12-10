"""Canonical plan-tree encoding (docs/design/sandbox-capsule.md section 7)."""

import os

from .errors import CAPSULE_CONTENT_VIOLATION, CapsuleError
from .paths import reject_link, validate_relative

_UTF8_BOM = b"\xef\xbb\xbf"


def _check_file(path: str, relative: str) -> None:
    if relative.startswith("inputs/") or relative == "inputs.json":
        # Reader inputs are opaque bytes; inputs.json itself is canonical JSON below.
        if relative == "inputs.json":
            _check_text(path, relative)
        return
    _check_text(path, relative)


def _check_text(path: str, relative: str) -> None:
    with open(path, "rb") as handle:
        data = handle.read()
    if data.startswith(_UTF8_BOM):
        raise CapsuleError(CAPSULE_CONTENT_VIOLATION, f"BOM in {relative}")
    if b"\x00" in data:
        raise CapsuleError(CAPSULE_CONTENT_VIOLATION, f"NUL byte in text file {relative}")
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CapsuleError(CAPSULE_CONTENT_VIOLATION, f"{relative} is not UTF-8: {exc}")
    if "\r\n" in decoded:
        raise CapsuleError(CAPSULE_CONTENT_VIOLATION, f"CRLF in {relative}")


def check_plan_encoding(root: str) -> None:
    """Enforce UTF-8, BOM-free, LF-only text outside ``inputs/``."""
    for directory, dirnames, filenames in os.walk(root):
        for name in dirnames:
            full = os.path.join(directory, name)
            relative = os.path.relpath(full, root).replace(os.sep, "/")
            validate_relative(relative)
            reject_link(full)
        for name in filenames:
            full = os.path.join(directory, name)
            relative = os.path.relpath(full, root).replace(os.sep, "/")
            validate_relative(relative)
            reject_link(full)
            _check_file(full, relative)
