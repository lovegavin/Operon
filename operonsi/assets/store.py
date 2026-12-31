"""On-disk asset store: layout, index, quota precheck, read-only hygiene.

The store lives outside ``APP_ROOT`` (``OperonSI-assets/``); no function here
downloads or executes anything.
"""

from __future__ import annotations

from collections import Counter
import os
import shutil
import stat
import uuid
from pathlib import Path
from typing import Any, Iterable, Mapping

from .errors import AssetError
from .manifest import PLATFORMS, check_artifact_fields

INDEX_SCHEMA = "asset-index/1"
_SUBDIRS = {"dependency-set": "dependencies", "resource": "resources"}
_UNTRUSTED_NAMES = {"sitecustomize.py", "usercustomize.py"}
_WINDOWS_EXECUTABLES = {".exe", ".com", ".cmd", ".bat", ".ps1", ".vbs", ".msi"}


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
        return Path(app_root).resolve().parent / "OperonSI-assets"

    # -- layout ---------------------------------------------------------
    @staticmethod
    def _check_directory(directory: Path) -> None:
        # Concurrent first installs can change the Windows path prefix returned
        # by resolve() between two calls. Inspect each store component directly.
        try:
            info = directory.lstat()
        except FileNotFoundError:
            return
        except OSError as error:
            raise _fail("cannot check asset directory", "asset_link_escape") from error
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise _fail("unexpected asset directory", "asset_link_escape")

    def entry_path(self, entry: Mapping[str, Any]) -> Path:
        kind = entry.get("kind")
        check_artifact_fields(entry)
        if not isinstance(kind, str) or kind not in _SUBDIRS:
            raise _fail(f"unknown asset kind {kind!r}", "asset_schema_invalid")
        for field in ("id", "version"):
            value = entry.get(field)
            if (not isinstance(value, str) or not value or value in (".", "..")
                    or any(c in value for c in ("/", chr(92), ":", chr(0)))):
                raise _fail(f"invalid asset {field}", "asset_schema_invalid")
        directory = self.root / _SUBDIRS[kind]
        self._check_directory(directory)
        platform = entry.get("platform", "any")
        if not isinstance(platform, str) or platform not in PLATFORMS:
            raise _fail("unknown asset platform", "asset_schema_invalid")
        name = f"{entry['id']}-{entry['version']}"
        # An unqualified id/version pair can itself spell a platform name.
        if platform != "any" or name.rstrip(" .").casefold() in PLATFORMS:
            directory = directory / platform
            self._check_directory(directory)
        return directory / name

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

    def register(self, entry, tree_sha256: str | None = None,
                 metadata: Mapping[str, Any] | None = None) -> dict:
        record = self.index.register(entry, self.entry_path(entry), tree_sha256,
                                     metadata=metadata)
        return record

    def lookup(self, sha256: str) -> dict | None:
        return self.index.lookup(sha256)

    def gc(self, keep_recent: int = 20, protected_keys: Iterable[str] = ()) -> dict[str, Any]:
        """Collect unreferenced, unpinned entries (design D5).

        Running and pinned materialisations are never collected: the caller
        passes their index keys as ``protected_keys`` and workspaces keep a
        reference through ``AssetIndex.touch``.

        Only collect uniquely owned directories and installed local files.
        The key and path must match the registered entry. Anything else
        (path traversal, a symlink that escapes, the store root itself, a
        store-root ancestor, a path outside the store, a file where a directory
        is expected) is kept and reported in ``skipped`` with a reason; a
        suspicious record must never make ``gc`` delete an arbitrary tree.
        """
        with self.index.lock():
            return self._collect(keep_recent, protected_keys)

    def _collect(self, keep_recent, protected_keys):
        document = self.index.load()
        records = sorted(
            document["entries"].items(),
            key=lambda item: (item[1].get("last_used_at") or "", item[0]),
        )
        root = self.root.resolve()
        keep: set[str] = {key for key, _ in records[-keep_recent:]} if keep_recent > 0 else set()
        keep |= {key for key, record in records if record.get("references")}
        keep |= set(protected_keys) & set(document["entries"])
        owners = Counter(os.path.normcase(os.path.abspath(r["path"])) for _, r in records
                         if isinstance(r.get("path"), str) and r["path"] and "\0" not in r["path"])
        removed: list[str] = []
        skipped: list[dict[str, str]] = []
        pending = []
        try:
            for key, record in records:
                if key in keep:
                    continue
                reason = self._unsafe_gc_reason(root, key, record, owners)
                if reason:
                    skipped.append({"key": key, "path": str(record.get("path", "")), "skipped_reason": reason})
                    continue
                path = self.entry_path(record)
                # Use the same parent so the old tree keeps its exact permissions.
                retired = path.with_name(".retired-" + uuid.uuid4().hex)
                os.replace(path, retired)
                pending.append((path, retired))
                document["entries"].pop(key, None)
                removed.append(key)
            if removed:
                self.index.save(document)
        except BaseException:
            for path, retired in reversed(pending):
                os.replace(retired, path)
            raise
        for _, retired in pending:
            if retired.is_dir():
                self.unlock_directories(retired)
                shutil.rmtree(retired)
            else:
                retired.unlink()
        result: dict[str, Any] = {"removed": removed, "kept": sorted(keep)}
        if skipped:
            result["skipped"] = skipped
        return result

    def _unsafe_gc_reason(self, root: Path, key: str, record: Mapping[str, Any], owners: Counter) -> str | None:
        """Return why ``record`` is not a safe GC target, or ``None``."""
        raw = record.get("path")
        if not isinstance(raw, str) or not raw:
            return "path_missing"
        kind = record.get("kind")
        if not isinstance(kind, str) or kind not in _SUBDIRS:
            return "kind_unregistered"
        asset_id = record.get("id")
        version = record.get("version")
        if not isinstance(asset_id, str) or not asset_id or not isinstance(version, str) or not version:
            return "entry_identity_missing"
        try:
            resolved = Path(raw).resolve()
            location = self.entry_path(record)
            expected = location.resolve()
        except (OSError, RuntimeError, ValueError, AssetError, KeyError):
            return "path_unresolvable"
        if resolved == root:
            return "store_root"
        if root.is_relative_to(resolved):
            return "store_root_ancestor"
        try:
            resolved.relative_to(root)
        except ValueError:
            return "outside_store"
        if key != f"{kind}:{asset_id}:{version}:{record.get('platform')}":
            return "entry_key_mismatch"
        canonical = os.path.normcase(os.path.abspath(location))
        if resolved != expected or canonical != os.path.normcase(os.path.abspath(raw)):
            return "not_registered_entry"
        # A symlinked entry could resolve to a different registered tree; only
        # a real directory directly below the store root is collectable.
        probe = self.root
        for part in location.relative_to(self.root).parts:
            probe = probe / part
            try:
                info = probe.lstat()
            except FileNotFoundError:
                return "entry_missing"
            except OSError:
                return "path_unreadable"
            if (stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return "symlink"
        if owners[canonical] != 1:
            return "shared_path"
        if not resolved.is_dir():
            if (record.get("source_type") != "local" or record.get("actual_mode") not in ("copy", "hardlink")
                    or not resolved.is_file()):
                return "not_directory"
        return None

    # -- read-only materialisation -------------------------------------
    @staticmethod
    def unlock_directories(path: Path) -> None:
        """Make a discarded tree removable without chmod on linked source files."""
        def plain_directory(item: Path) -> bool:
            info = item.lstat()
            return (stat.S_ISDIR(info.st_mode)
                    and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)

        if not plain_directory(path):
            return
        for root, names, _ in os.walk(path, followlinks=False):
            directory = Path(root)
            names[:] = [name for name in names if plain_directory(directory / name)]
            directory.chmod(directory.stat().st_mode | stat.S_IWUSR)

    @staticmethod
    def mark_readonly(path: str | os.PathLike[str]) -> None:
        root = Path(path)
        for item in [root, *root.rglob("*")]:
            try:
                if item.is_symlink() or (item.is_file() and item.stat().st_nlink > 1):
                    continue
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
            if item.is_symlink() or os.name == "nt":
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
            if rel in allowed:
                continue
            executable = (item.suffix.lower() in _WINDOWS_EXECUTABLES if os.name == "nt"
                          else bool(item.stat().st_mode & 0o111))
            if executable or item.name.lower() in _UNTRUSTED_NAMES or item.suffix.lower() == ".pth":
                findings.append(rel)
        return findings

    @classmethod
    def ensure_clean(cls, root: str | os.PathLike[str], exec_bits: Iterable[str] = ()) -> None:
        findings = cls.untrusted_content(root, exec_bits)
        if findings:
            raise _fail(
                "undeclared executable or import hook files: " + ", ".join(sorted(findings)),
                "asset_untrusted_content",
            )
