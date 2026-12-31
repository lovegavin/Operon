"""CAPSULE-PATH-v1 grammar (protocol section 5).

Every entry name in a plan tree must satisfy the grammar below; a violation always
raises ``capsule_path_rejected`` and fails closed.  The checks are filesystem
independent on purpose: a capsule built on POSIX must be verifiable on Windows.
"""

import os
import stat
import unicodedata

from .errors import CAPSULE_PATH_REJECTED, CapsuleError

MAX_COMPONENT_BYTES = 240
MAX_TOTAL_BYTES = 1200

_RESERVED_WINDOWS = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


CAPSULE_PATH_LIMITS = {
    "component_bytes": MAX_COMPONENT_BYTES,
    "total_bytes": MAX_TOTAL_BYTES,
}


def _reject(message: str) -> None:
    raise CapsuleError(CAPSULE_PATH_REJECTED, message)


def normalize_component(component: str) -> str:
    """NFC-normalise a single path component and reject grammar violations."""
    if not isinstance(component, str):
        _reject("entry name is not text")
    normalised = unicodedata.normalize("NFC", component)
    if normalised in ("", ".", ".."):
        _reject(f"forbidden component {component!r}")
    if "\x00" in normalised or "\\" in normalised or "/" in normalised:
        _reject(f"forbidden character in {component!r}")
    if ":" in normalised:
        _reject(f"colon is not allowed in {component!r}")
    if normalised.endswith(".") or normalised.endswith(" "):
        _reject(f"trailing dot or space in {component!r}")
    if normalised.startswith("."):
        _reject(f"dot-prefixed entry {component!r}")
    if normalised.split(".", 1)[0].casefold() in _RESERVED_WINDOWS:
        _reject(f"reserved Windows name {component!r}")
    if len(normalised.encode("utf-8")) > MAX_COMPONENT_BYTES:
        _reject(f"component longer than {MAX_COMPONENT_BYTES} bytes")
    return normalised


def validate_relative(relative: str) -> str:
    """Validate a whole relative path; return the NFC-normalised posix form."""
    if not isinstance(relative, str) or not relative:
        _reject("empty path")
    if relative.startswith("/") or (len(relative) > 1 and relative[1] == ":"):
        _reject(f"absolute path {relative!r}")
    parts = relative.split("/")
    normalised = [normalize_component(part) for part in parts]
    result = "/".join(normalised)
    if len(result.encode("utf-8")) > MAX_TOTAL_BYTES:
        _reject(f"path longer than {MAX_TOTAL_BYTES} bytes")
    return result


def check_collisions(paths) -> None:
    """Reject NFC-casefolded duplicates, including case-insensitive filesystems."""
    seen = {}
    for path in paths:
        key = path.casefold()
        if key in seen:
            _reject(f"{path!r} collides with {seen[key]!r}")
        seen[key] = path


def reject_link(path: str, follow: bool = True) -> None:
    """Reject symlinks, junctions, hard links, devices and sockets."""
    try:
        info = os.lstat(path)
    except OSError as exc:
        _reject(f"cannot inspect {path!r}: {exc}")
    if stat.S_ISLNK(info.st_mode):
        _reject(f"symlink {path!r}")
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        _reject(f"special file {path!r}")
    if follow and stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        _reject(f"hard link {path!r}")
