"""Safe materialisation of a verified archive into the read-only asset store.

Guarantees: no path escapes, no links, no duplicate entries, no partial tree,
declared exec bits only, and one atomic rename of the staged directory
(ASSET-MANIFEST-v1 §3, design §10).
"""

from __future__ import annotations

from contextlib import contextmanager
import errno
import hashlib
import os
import posixpath
import shutil
import stat
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Mapping

from .errors import AssetError
from .sources import declared_size
from .store import AssetStore

MAX_DECODED = 8 * 1024**3


def _fail(message: str, code: str = "asset_archive_invalid") -> AssetError:
    return AssetError(code, message)


def _safe_member(name: str) -> str:
    candidate = posixpath.normpath(name.replace("\\", "/").strip())
    parts = candidate.split("/")
    if not candidate or candidate == "." or candidate.startswith("/") or ".." in parts:
        raise _fail(f"unsafe archive member {name!r}")
    if len(candidate) > 1 and candidate[1] == ":":
        raise _fail(f"absolute archive member {name!r}")
    return candidate


def _link_member(name: str) -> str:
    candidate = posixpath.normpath(str(name).replace("\\", "/").strip())
    parts = candidate.split("/")
    if not candidate or candidate == "." or candidate.startswith("/") or ".." in parts:
        raise _fail(f"link path {name!r} escapes the asset root", "asset_link_escape")
    if len(candidate) > 1 and candidate[1] == ":":
        raise _fail(f"link path {name!r} is absolute", "asset_link_escape")
    return candidate


def _extract_zip(archive: Path, dest: Path, limit: int) -> None:
    try:
        with zipfile.ZipFile(archive) as bundle:
            members = bundle.infolist()
            total = sum(info.file_size for info in members)
            if total > limit:
                raise _fail(f"decoded payload exceeds {limit} bytes", "asset_archive_invalid")
            seen: set[str] = set()
            for info in members:
                name = _safe_member(info.filename)
                if name in seen:
                    raise _fail(f"duplicate archive member {name!r}")
                seen.add(name)
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise _fail(f"symlink member {name!r}", "asset_link_escape")
                target = dest / name
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink, 1024 * 1024)
    except zipfile.BadZipFile as error:
        raise _fail(f"not a zip archive: {error}") from error


def _extract_tar(archive: Path, dest: Path, limit: int) -> None:
    try:
        with tarfile.open(archive, "r:gz") as bundle:
            members = bundle.getmembers()
            total = sum(info.size for info in members)
            if total > limit:
                raise _fail(f"decoded payload exceeds {limit} bytes", "asset_archive_invalid")
            seen: set[str] = set()
            for info in members:
                name = _safe_member(info.name)
                if name in seen:
                    raise _fail(f"duplicate archive member {name!r}")
                seen.add(name)
                if info.issym() or info.islnk():
                    raise _fail(f"link member {name!r}", "asset_link_escape")
                if info.ischr() or info.isblk() or info.isfifo():
                    raise _fail(f"device member {name!r}")
                target = dest / name
                if info.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                source = bundle.extractfile(info)
                if source is None:
                    raise _fail(f"unreadable member {name!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink, 1024 * 1024)
    except tarfile.TarError as error:
        raise _fail(f"not a tar archive: {error}") from error


def extract(archive: str | os.PathLike[str], dest: str | os.PathLike[str], unpack: str, limit: int = MAX_DECODED) -> None:
    archive_path, target = Path(archive), Path(dest)
    target.mkdir(parents=True, exist_ok=True)
    try:
        if unpack == "zip":
            _extract_zip(archive_path, target, limit)
        elif unpack in ("tar.gz", "tgz"):
            _extract_tar(archive_path, target, limit)
        elif unpack == "none":
            raise _fail("unpack 'none' carries no archive")
        else:
            raise _fail(f"unknown unpack mode {unpack!r}")
    except OSError as error:
        raise _os_error(error) from error


def _os_error(error: OSError) -> AssetError:
    if error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
        return AssetError("asset_quota_exceeded", "disk full while materializing; free space and retry")
    return AssetError("asset_archive_invalid", str(error))


def _measure_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _file_sha256(path: Path) -> str:
    return _measure_file(path)[0]


def tree_sha256(root: str | os.PathLike[str]) -> str:
    return measure_tree(root)[0]


def measure_tree(root: str | os.PathLike[str], *, observe=None) -> tuple[str, int]:
    """Measure installed contents separately from the original package."""
    digest = hashlib.sha256()
    size = 0
    base = Path(root)
    for item in sorted(p for p in base.rglob("*")):
        rel = item.relative_to(base).as_posix()
        if observe is not None:
            observe(item)
        if item.is_dir():
            if item.is_symlink():
                raise _fail(f"cannot verify linked directory {rel}", "asset_link_invalid")
            digest.update(f"d {rel}\n".encode())
        else:
            if not item.is_file():
                raise _fail(f"not a regular file: {rel}", "asset_link_invalid")
            file_digest, length = _measure_file(item)
            size += length
            digest.update(f"f {rel} {file_digest}\n".encode())
    return digest.hexdigest(), size


@contextmanager
def publish_staged(store: AssetStore, staged: Path, target: Path, force: bool):
    """Keep the previous bytes recoverable until index publication succeeds."""
    with store.index.lock():
        target.parent.mkdir(parents=True, exist_ok=True)
        previous = None
        mode = None
        published = False
        if target.exists() or target.is_symlink():
            if not force:
                raise _fail(f"{target} already materialized", "asset_install_target_exists")
            previous = staged.parent / "previous"
            # Moving a directory across parents on POSIX updates its '..' entry.
            if os.name != "nt" and not target.is_symlink() and target.is_dir():
                mode = stat.S_IMODE(target.stat().st_mode)
                target.chmod(mode | stat.S_IWUSR)
        try:
            if previous is not None:
                os.replace(target, previous)
            os.replace(staged, target)
            published = True
            yield
        except BaseException:
            if published:
                store.unlock_directories(target)
                os.replace(target, staged)
            if previous is not None and (previous.exists() or previous.is_symlink()):
                os.replace(previous, target)
            if mode is not None:
                target.chmod(mode)
            raise
        if previous is not None:
            store.unlock_directories(previous)


def materialize(
    entry: Mapping[str, Any],
    archive: str | os.PathLike[str],
    store: AssetStore,
    *,
    index: Any | None = None,
    force: bool = False,
    limit: int = MAX_DECODED,
) -> Path:
    """Extract, verify and atomically install one manifest entry."""

    store.precheck([entry])
    target = store.entry_path(entry)
    if not force and (target.exists() or target.is_symlink()):
        raise _fail(f"{target} already materialized")
    archive_path = Path(archive)
    if not archive_path.is_file():
        raise AssetError(
            "asset_not_cached",
            f"{entry.get('id')}: local artifact {str(archive)!r} is not cached; "
            "download and verify it before materialising",
        )
    store.root.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix=f".{entry['id']}-", dir=store.root) as folder:
            stage = Path(folder) / "tree"
            stage.mkdir()
            unpack = entry.get("unpack", "none")
            if unpack == "none":
                name = str(entry.get("filename") or f"{entry['id']}-{entry['version']}.bin")
                snapshot = stage / name
                if stage.resolve() not in snapshot.resolve().parents:
                    raise _fail(f"unpacked filename {name!r} escapes the entry", "asset_uv_forbidden")
                snapshot.parent.mkdir(parents=True, exist_ok=True)
            else:
                snapshot = Path(folder) / "source"
            shutil.copyfile(archive_path, snapshot)
            size = snapshot.stat().st_size
            raw_digest = _file_sha256(snapshot)
            if (declared_size(entry) not in (None, size)
                    or (entry.get("sha256") and entry["sha256"] != raw_digest)):
                raise _fail("artifact size or digest differs from the plan", "asset_signature_invalid")
            if unpack != "none":
                extract(snapshot, stage, unpack, limit=limit)
            for link in entry.get("links", ()):
                _materialize_link(stage, link, store_root=store.root)
            AssetStore.ensure_clean(stage, exec_bits=entry.get("exec_bits", ()))
            digest = tree_sha256(stage)
            with publish_staged(store, stage, target, force):
                AssetStore.mark_readonly(target)
                AssetStore.assert_readonly(target)
                if index is not None:
                    index.register({**entry, "sha256": raw_digest, "size": size}, target, tree_sha256=digest,
                                   metadata={"actual_mode": "materialize", "unpack": unpack, "content_sha256": digest})
    except OSError as error:
        raise _os_error(error) from error
    return target


def _materialize_link(root: Path, link: Mapping[str, Any], *,
                      store_root: Path) -> None:
    """Declared resource links (ASSET-MANIFEST-v1 section 3, CF-11).

    The target is resolved against the asset-store root; the link is only
    published after the target exists and its bytes match ``target_sha256``.
    """

    rel = _link_member(str(link.get("path", "")))
    raw_target = str(link.get("target", link.get("target_path", "")))
    mode = str(link.get("mode", "copy"))
    if not raw_target:
        raise _fail(f"link {rel} has no target", "asset_link_invalid")
    root_real = store_root.resolve()
    target_candidate = Path(raw_target)
    if not target_candidate.is_absolute():
        target_candidate = root_real / raw_target
    target = target_candidate.resolve()
    if target != root_real and root_real not in target.parents:
        raise _fail(f"link {rel} escapes the asset store root", "asset_link_escape")
    if not target.exists():
        raise _fail(f"link {rel} target {raw_target} is missing", "asset_link_invalid")
    expected = link.get("target_sha256")
    if target.is_dir():
        actual = tree_sha256(target)
    else:
        actual = _file_sha256(target)
    if actual != expected:
        raise _fail(f"link {rel} target digest mismatch", "asset_link_invalid")
    destination = root / rel
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise _fail(f"link {rel} already exists", "asset_link_invalid")
    if mode == "symlink":
        try:
            os.symlink(target, destination,
                       target_is_directory=target.is_dir())
        except (OSError, NotImplementedError) as error:
            raise _fail(f"link {rel} cannot be created: {error}", "asset_link_invalid") from error
        return
    if target.is_dir():
        shutil.copytree(target, destination, dirs_exist_ok=False)
    else:
        shutil.copy2(target, destination)
