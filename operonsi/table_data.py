"""Prepare the independent table reference before linking (docs/protocol/asset-library.md)."""

import hashlib
import os
import stat
import time
from contextlib import contextmanager

from . import analysis_files as files
from .accounts import Accounts, AccountsError
from .analysis import AnalysisError, Workspace
from .assets import blob_store

# Distribution and staging must work without an installed operator. The
# independent publication tests compare these pins with the approved declaration.
REGION_FILE = "m49-regions.csv"
REGION_SIZE = 68
REGION_DIGEST = "c6ddcd90c728bc0c7a4996df9c3d4ff21242b8666c772f878db39fbe2f624fc1"


def matches(content: bytes) -> bool:
    return len(content) == REGION_SIZE and hashlib.sha256(content).hexdigest() == REGION_DIGEST


def read_input(stream):
    try:
        raw = getattr(stream, "buffer", stream).read(REGION_SIZE + 1)
        return raw.decode("utf-8") if isinstance(raw, bytes) else raw
    except (OSError, ValueError):
        raise AnalysisError("asset_mismatch", "Cannot read the M49 file as UTF-8") from None


def read_reference(path, parent=None, *, data=None):
    """Return only the bytes checked on this handle. Public downloads reject all links."""
    before = files._lstat(path, parent)
    if (not files._plain(before) or not stat.S_ISREG(before.st_mode) or before.st_size != REGION_SIZE
            or before.st_nlink not in ((1,) if data is None else (1, 2))):
        return None
    with os.fdopen(files._open(path, parent, folder=False), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not files._plain(info) or not stat.S_ISREG(info.st_mode) or not os.path.samestat(before, info):
            return None
        content = handle.read(REGION_SIZE + 1)
        if not matches(content):
            return None
        if before.st_nlink == 2:
            # An explicit deployment can have linked this exact file since staging.
            try:
                blob_store.supply(data, {"sha256": REGION_DIGEST}, None)
                linked = blob_store._blob_path(data, REGION_DIGEST).lstat()
            except blob_store.BlobStoreError:
                return None
            if not files._plain(linked) or not os.path.samestat(info, linked):
                return None
        after = os.fstat(handle.fileno())
        current = files._lstat(path, parent)
        if (not files._plain(current) or not os.path.samestat(info, current)
                or info.st_nlink != before.st_nlink or current.st_nlink != before.st_nlink
                or info.st_size != REGION_SIZE or after.st_size != REGION_SIZE
                or info.st_mtime_ns != after.st_mtime_ns or info.st_ctime_ns != after.st_ctime_ns):
            return None
        return content


@contextmanager
def _workspace_guard(data):
    if os.name != "nt":
        yield
        return
    from .windows_mutex import try_mutex

    # The first writer can create several shared ancestors. Serialize before
    # resolving the workspace, not just at the final rename.
    info = files._lstat(data, None)
    with try_mutex(f"Global\\OperonSITableSource-{info.st_dev:x}-{info.st_ino:x}", timeout_ms=15000) as acquired:
        if not acquired:
            raise AnalysisError("asset_source_conflict", "The workspace is busy. Retry with the same file.")
        yield


def _read_staged(path, fd, data):
    for attempt in range(6):
        try:
            return read_reference(path, fd, data=data)
        except PermissionError as error:
            # Only retry a Windows sharing violation. Never repeat publication.
            if os.name != "nt" or getattr(error, "winerror", None) != 32 or attempt == 5:
                raise
            time.sleep(0.01 * (attempt + 1))


def stage(workspace: Workspace, *, path: str, sha256: str, csv: str, authorize) -> dict:
    """Stage a checked source in the approving account. Linking is a separate operation."""
    if not workspace.admin:
        raise AnalysisError("forbidden", "Only an administrator can stage shared file sources")
    if not isinstance(path, str) or len(path) > 1024 or path.count("/") >= 32:
        raise AnalysisError("invalid_argument", "Choose a shorter relative CSV path")
    parts = files._parts(path, file=True)
    if len(path.encode("utf-8")) > 1024:
        raise AnalysisError("invalid_argument", "Choose a shorter relative CSV path")
    try:
        content = csv.encode("utf-8") if isinstance(csv, str) and len(csv) == REGION_SIZE else b""
    except ValueError:
        content = b""
    if sha256 != REGION_DIGEST or not matches(content):
        raise AnalysisError("asset_mismatch", "Select the original 68-byte M49 file and check its SHA-256")

    authorize()
    try:
        with _workspace_guard(workspace.data):
            if os.name == "nt":
                authorize()
            return _save_source(workspace, parts, path, content, sha256, authorize)
    except AnalysisError as error:
        if error.code not in ("input_unavailable", "input_changed"):
            raise
    except OSError as exc:
        if blob_store._storage_error(exc).code == "asset_disk_full":
            raise AnalysisError("asset_disk_full", "Free space in your workspace and retry") from None
    except (AccountsError, RuntimeError, ValueError):
        pass
    raise AnalysisError("asset_source_conflict", "Check the workspace path, permissions and available space")


def _save_source(workspace, parts, path, content, sha256, authorize):
    base = Accounts.workspace_directory(workspace.data, workspace.username, created_at=workspace.created_at)
    directories = (*base.relative_to(workspace.data).parts, *parts[:-1])
    with files._pinned_directory(workspace.data, directories, create=True) as (folder, fd, verify):
        if os.name == "posix":
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
            authorize()

        def confirm():
            authorize()
            verify()

        created = False
        destination = folder / parts[-1]
        try:
            files._lstat(destination, fd)
        except FileNotFoundError:
            try:
                with workspace.storage.admit(extra=len(content)):
                    files._publish_csv(folder, fd, confirm, parts[-1], content)
                created = True
            except FileExistsError:
                pass  # Recheck the winner without opening anything for writing.
        if _read_staged(destination, fd, workspace.data) != content:
            raise AnalysisError("asset_source_conflict", "Choose another path. Existing file unchanged")
        confirm()
        return {"path": path, "bytes": len(content), "sha256": sha256, "created": created}
