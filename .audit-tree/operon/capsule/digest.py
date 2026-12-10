"""Plan digest of CAPSULE-MANIFEST-v1 section 6.

    H("CAPSULE-MANIFEST-v1\n" ||
      concat(for entry in entries sorted by path bytes:
                 path || "\0" || type || "\0" || mode || "\0" || sha256(content) || "\n"))

Directories carry ``d:<child-count>`` in place of a content digest and mode ``0755d``.
Sorting is byte-wise on the NFC-normalised path.
"""

import hashlib
import os
import stat
import unicodedata

from .errors import CapsuleError
from .paths import check_collisions, reject_link, validate_relative

PREFIX = b"CAPSULE-MANIFEST-v1\n"

_MODE_FILE = 0o644
_MODE_EXEC = 0o755
_MODE_DIR = 0o755


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _entry_line(relative: str, kind: str, mode: int, payload: str) -> bytes:
    return (
        relative.encode("utf-8")
        + b"\0"
        + kind.encode("ascii")
        + b"\0"
        + f"{mode:04o}".encode("ascii")
        + b"\0"
        + payload.encode("ascii")
        + b"\n"
    )


def _walk(root: str):
    entries = []
    directories = []
    paths = []
    for directory, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        rel_dir = os.path.relpath(directory, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        children = 0
        for name in dirnames:
            full = os.path.join(directory, name)
            relative = f"{rel_dir}/{name}" if rel_dir else name
            relative = validate_relative(unicodedata.normalize("NFC", relative))
            reject_link(full)
            children += 1
        for name in filenames:
            full = os.path.join(directory, name)
            relative = f"{rel_dir}/{name}" if rel_dir else name
            relative = validate_relative(unicodedata.normalize("NFC", relative))
            reject_link(full)
            with open(full, "rb") as handle:
                digest = _sha256_bytes(handle.read())
            mode = _MODE_EXEC if os.stat(full).st_mode & stat.S_IXUSR else _MODE_FILE
            entries.append((relative, "f", mode, digest))
            paths.append(relative)
            children += 1
        if rel_dir:
            directories.append((rel_dir, children))
            paths.append(rel_dir)
    check_collisions(paths)
    return entries, directories


def scan_plan_tree(root: str):
    """Return ``(files, directories)`` where files are (path, kind, mode, digest)."""
    return _walk(root)


def _digest_lines(lines) -> str:
    hasher = hashlib.sha256()
    hasher.update(PREFIX)
    for line in sorted(lines, key=lambda item: item.split(b"\0", 1)[0]):
        hasher.update(line)
    return hasher.hexdigest()


def plan_digest(root: str) -> str:
    """Compute the plan digest of a capsule directory (verification point 1)."""
    files, directories = scan_plan_tree(root)
    lines = [_entry_line(path, kind, mode, digest) for path, kind, mode, digest in files]
    for path, count in directories:
        lines.append(_entry_line(path, "d", _MODE_DIR, f"d:{count}"))
    return _digest_lines(lines)


def subtree_digest(root: str) -> str:
    """Plan digest of one operator/params/inputs slice."""
    return plan_digest(root)
