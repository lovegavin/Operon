"""On-disk asset store: layout, index, quota precheck, read-only hygiene.

The store lives outside ``APP_ROOT`` (``Operon-assets/``); no function here
downloads or executes anything.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .errors import AssetError
from .manifest import strict_loads

INDEX_SCHEMA = "asset-index/1"
_SUBDIRS = {"interpreter": "interpreters", "dependency-set": "dependencies", "resource": "resources"}
_UNTRUSTED_NAMES = {"sitecustomize.py", "usercustomize.py"}


def _fail(message: str, code: str) -> AssetError:
    return AssetError(code, message)


class AssetStore:
    def __init__(self, root: str | os.PathLike[str], quota_bytes: int | None = None,
                 quota_inodes: int | None = None):
        self.root = Path(root)
        self.quota_bytes = quota_bytes
        self.quota_inodes = quota_inodes

    @staticmethod
    def default_root(app_root: str | os.PathLike[str]) -> Path:
        """The asset store is a sibling of the application root (design D1)."""
        return Path(app_root).resolve().parent / "Operon-assets"

    # -- layout ---------------------------------------------------------
    def entry_path(self, entry: Mapping[str, Any]) -> Path:
        kind = entry.get("kind")
        if kind not in _SUBDIRS:
            raise _fail(f"unknown asset kind {kind!r}", "asset_schema_invalid")
        return self.root / _SUBDIRS[kind] / f"{entry['id']}-{entry['version']}"

    # -- quota ----------------------------------------------------------
    def precheck(self, entries: Iterable[Mapping[str, Any]], reserve: int = 0, inodes: int = 0) -> None:
        if self.quota_inodes is not None:
            used = sum(1 for _ in self.root.rglob("*")) if self.root.exists() else 0
            if used + int(inodes) > self.quota_inodes:
                raise _fail(
                    f"needs {used + int(inodes)} inodes, store quota is {self.quota_inodes}",
                    "asset_quota_exceeded",
                )
        sizes = [int(entry.get("size", 0)) for entry in entries]
        needed = sum(sizes) + int(reserve)
        if self.quota_bytes is not None and needed > self.quota_bytes:
            raise _fail(
                f"needs {needed} bytes, store quota is {self.quota_bytes}",
                "asset_quota_exceeded",
            )
        probe = self.root
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        free = shutil.disk_usage(probe).free
        if needed > free:
            raise _fail(
                f"needs {needed} bytes but only {free} are free - free space and retry",
                "asset_quota_exceeded",
            )

    # -- index ----------------------------------------------------------
    @property
    def index(self):
        from .index import AssetIndex

        return AssetIndex(self.root)

    @property
    def index_file(self):
        return self.index.path

    def load_index(self) -> dict:
        return self.index.load()

    def save_index(self, document) -> None:
        self.index.save(document)

    def register(self, entry, tree_sha256: str | None = None) -> dict:
        record = self.index.register(entry, self.entry_path(entry), tree_sha256)
        return record

    def lookup(self, sha256: str) -> dict | None:
        return self.index.lookup(sha256)

    def gc(self, keep_recent: int = 20, protected_keys: Iterable[str] = ()) -> dict[str, list[str]]:
        """Collect unreferenced, unpinned entries (design D5).

        Running and pinned materialisations are never collected: the caller
        passes their index keys as ``protected_keys`` and workspaces keep a
        reference through ``AssetIndex.touch``.
        """
        document = self.index.load()
        records = sorted(
            document["entries"].items(),
            key=lambda item: (item[1].get("last_used_at") or "", item[0]),
        )
        keep: set[str] = {key for key, _ in records[-keep_recent:]} if keep_recent > 0 else set()
        keep |= {key for key, record in records if record.get("references")}
        keep |= set(protected_keys) & set(document["entries"])
        removed: list[str] = []
        for key, record in records:
            if key in keep:
                continue
            path = Path(record.get("path", ""))
            try:
                resolved = path.resolve()
                resolved.relative_to(self.root.resolve())
            except (OSError, ValueError):
                pass
            else:
                if resolved.is_dir():
                    shutil.rmtree(resolved)
                elif resolved.exists():
                    resolved.unlink()
            document["entries"].pop(key, None)
            removed.append(key)
        if removed:
            self.index.save(document)
        return {"removed": removed, "kept": sorted(keep)}

    # -- read-only materialisation -------------------------------------
    @staticmethod
    def mark_readonly(path: str | os.PathLike[str]) -> None:
        root = Path(path)
        for item in [root, *root.rglob("*")]:
            try:
                mode = item.stat().st_mode
                if os.name == "nt":
                    item.chmod(mode | stat.S_IREAD)
                else:
                    item.chmod(mode & ~0o222)
            except FileNotFoundError:
                continue

    @staticmethod
    def assert_readonly(path: str | os.PathLike[str]) -> None:
        root = Path(path)
        for item in [root, *root.rglob("*")]:
            if os.name == "nt":
                continue  # the Windows attribute is advisory; ACLs are verified in M2.5
            if item.stat().st_mode & 0o222:
                raise _fail(f"{item} is writable", "asset_readonly")

    @staticmethod
    def untrusted_content(root: str | os.PathLike[str], exec_bits: Iterable[str] = ()) -> list[str]:
        base = Path(root)
        allowed = {str(Path(item).as_posix()) for item in exec_bits}
        findings: list[str] = []
        for item in base.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(base).as_posix()
            if item.name in _UNTRUSTED_NAMES or item.suffix == ".pth":
                if rel not in allowed:
                    findings.append(rel)
            elif os.name != "nt" and item.stat().st_mode & 0o111 and rel not in allowed:
                findings.append(rel)
        return findings

    @classmethod
    def ensure_clean(cls, root: str | os.PathLike[str], exec_bits: Iterable[str] = ()) -> None:
        findings = cls.untrusted_content(root, exec_bits)
        if findings:
            raise _fail(
                "untracked import hook files: " + ", ".join(sorted(findings)),
                "asset_untrusted_content",
            )
