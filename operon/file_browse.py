"""Read a directory for the Studio asset-plan path picker.

The caller has already authenticated and proved administrative access to the
selected root.  This helper only lists names and metadata; it never opens a
file, creates a directory or follows a symlink while walking.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

MAX_ENTRIES = 500


class FileBrowseError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def list_directory(start: str | os.PathLike[str], *, limit: int = MAX_ENTRIES) -> dict[str, Any]:
    raw = str(start or "").strip()
    if not raw:
        raise FileBrowseError("invalid_path", "a directory path is required")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise FileBrowseError("invalid_path", "the path must be absolute")
    try:
        path = path.resolve()
        if not path.exists():
            raise FileBrowseError("path_not_found", f"no such directory: {path}")
        if not path.is_dir():
            raise FileBrowseError("not_a_directory", f"not a directory: {path}")
        children = list(path.iterdir())
    except FileBrowseError:
        raise
    except (OSError, ValueError) as error:
        raise FileBrowseError("file_unreadable", f"{path}: {error}") from None
    entries: list[dict[str, Any]] = []
    for child in children:
        try:
            info = child.stat()
            is_dir = child.is_dir()
        except OSError:
            continue
        entries.append(
            {
                "name": child.name,
                "path": str(child),
                "is_dir": is_dir,
                "bytes": 0 if is_dir else int(info.st_size),
            }
        )
    entries.sort(key=lambda item: (not item["is_dir"], item["name"].lower(), item["name"]))
    truncated = len(entries) > limit
    entries = entries[:limit]
    parent = str(path.parent) if path.parent != path else ""
    return {
        "path": str(path),
        "parent": parent,
        "entries": entries,
        "truncated": truncated,
    }
