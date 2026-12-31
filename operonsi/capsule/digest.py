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


def file_mode(path: str) -> int:
    """Plan digest entry mode for a regular file: always ``0644``.

    CAPSULE-MANIFEST-v1 fixes the file mode so a capsule built on Windows, on
    Linux, or on a network mount digests identically.  The executable bit is a
    POSIX notion and is deliberately *not* part of a capsule's identity; the
    archive carries the same constant, so extraction restores exactly what was
    digested.
    """
    del path
    return _MODE_FILE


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


def _walk(root: str, exclude=()):
    entries = []
    directories = []
    paths = []
    skip = set(exclude)
    for directory, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        rel_dir = os.path.relpath(directory, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        children = 0
        for name in list(dirnames):
            full = os.path.join(directory, name)
            relative = f"{rel_dir}/{name}" if rel_dir else name
            relative = validate_relative(unicodedata.normalize("NFC", relative))
            if relative in skip:
                dirnames.remove(name)
                continue
            reject_link(full)
            children += 1
        for name in filenames:
            full = os.path.join(directory, name)
            relative = f"{rel_dir}/{name}" if rel_dir else name
            relative = validate_relative(unicodedata.normalize("NFC", relative))
            if relative in skip:
                continue
            reject_link(full)
            with open(full, "rb") as handle:
                digest = _sha256_bytes(handle.read())
            mode = file_mode(full)
            entries.append((relative, "f", mode, digest))
            paths.append(relative)
            children += 1
        if rel_dir:
            directories.append((rel_dir, children))
            paths.append(rel_dir)
    check_collisions(paths)
    return entries, directories


def scan_plan_tree(root: str, exclude=()):
    """Return ``(files, directories)`` where files are (path, kind, mode, digest)."""
    return _walk(root, exclude)


def _digest_lines(lines) -> str:
    hasher = hashlib.sha256()
    hasher.update(PREFIX)
    for line in sorted(lines, key=lambda item: item.split(b"\0", 1)[0]):
        hasher.update(line)
    return hasher.hexdigest()


def _digest_entries(files, directories) -> str:
    lines = [_entry_line(path, kind, mode, digest) for path, kind, mode, digest in files]
    for path, count in directories:
        lines.append(_entry_line(path, "d", _MODE_DIR, f"d:{count}"))
    return _digest_lines(lines)


def plan_digest(root: str) -> str:
    """Compute the plan digest of a capsule directory (verification point 1)."""
    return _digest_entries(*scan_plan_tree(root))


RUN_RECEIPT_NAME = "receipt.json"


def run_tree_digest(root: str) -> str:
    """Digest one ``runs/<run_id>`` tree, excluding the top-level receipt.

    ``runs/<run_id>/receipt.json`` travels back inside the result capsule and
    records the digest of everything *else* in the run directory, so it cannot
    be part of its own digest.  It sits at the run root, and a root never
    contributes a directory entry, so excluding it changes no child count.

    Runs live in the mutable run tree, never in the plan tree: a run digest is
    evidence of what the executor produced, not part of the capsule's identity.
    """
    return _digest_entries(*_walk(root, exclude={RUN_RECEIPT_NAME}))


def subtree_digest(root: str) -> str:
    """Plan digest of one operator/params/inputs slice."""
    return plan_digest(root)
