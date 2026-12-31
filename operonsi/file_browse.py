"""File selection on the serving host. See docs/protocol/remote-connection.md."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import stat

from .accounts import Accounts, AccountsError
from .authorization import is_admin
from .analysis import AnalysisError, Workspace
from .analysis_files import directory, _binding_path, _lstat, _open, _pinned_directory, _plain, _regular
from .bytecode import io_path
from .paths import secrets_dir
from .reader_files import EXTENSIONS

MAX_ENTRIES = 500
PERSONAL = ("graphs", "capsules", "receipts", "data", "mailbox",
            "mailbox/inbox", "mailbox/sent", "mailbox/drafts", "mailbox/notifications", "mailbox/trash")
MATERIALS = {"library": "operator-packages", "studio": "root-packages",
             "shared_capsule": "capsules", "plan": "asset-plans"}
SHARED = tuple(MATERIALS.values())


def provision(ws, *, shared=False):
    base = maintenance_root(ws) if shared else workspace_root(ws)
    if not shared and os.path.lexists(io_path(ws.base / 'inputs')):
        directory(ws)
    _provision(ws, base, shared=shared)


def _provision(ws, base, *, shared):
    if (not base or base.resolve() != base or any(
            base.is_relative_to(p.resolve()) for p in (secrets_dir(ws.root), ws.root / "secrets"))):
        _deny()
    data = ws.data.resolve()
    for name in SHARED if shared else PERSONAL:
        parts = (base / name).relative_to(data).parts
        with _pinned_directory(data, parts, create=True, traverse_only=True):
            pass


def reserved(access, path):
    base = access.boundary(path)
    return path == base or path in {base / name for name in
                                    (PERSONAL if base == access.personal else SHARED)}


def managed(access, path):
    base = access.boundary(path)
    return any(path.is_relative_to(base / name) for name in
               (("mailbox", "receipts") if base == access.personal else ("asset-plans",)))


def ordinary(access, path, *, personal=False):
    if (personal and access.boundary(path) != access.personal) or managed(access, path) or reserved(access, path):
        _deny()
    return path



def _deny():
    raise AnalysisError("permission_denied", "This account cannot access the selected path")


def workspace_root(ws):
    """The only caller-controlled filesystem tree on this root."""
    try:
        folder = Accounts.workspace_directory(
            ws.data, ws.username, created_at=ws.created_at)
        if any(folder.is_relative_to(p.resolve()) for p in (secrets_dir(ws.root), ws.root / "secrets")):
            _deny()
        return folder
    except (AccountsError, OSError, RuntimeError, ValueError):
        _deny()


def maintenance_root(ws):
    """Shared package staging. Never expose the installation or its internal data."""
    if not ws.admin:
        return None
    data = ws.data.resolve()
    row = Accounts._read_accounts(data / "accounts" / "accounts.json")["accounts"].get(ws.username)
    if (not row or row.get("created_at") != ws.created_at or row.get("status") != "active"
            or not is_admin(row)):
        _deny()
    folder = data / "root-workspace"
    if folder.resolve() != folder or any(folder.is_relative_to(p.resolve()) for p in
                                          (secrets_dir(ws.root), ws.root / "secrets")):
        _deny()
    return folder


def is_address(value):
    return isinstance(value, str) and value.startswith(("~/", "@root/"))


def client_path(value):
    """Reject host addresses before any host filesystem lookup, on either OS."""
    if (not isinstance(value, str) or not value or value.startswith(("/", "\\"))
            or ":" in value or "\\" in value or value in ("~", "@root")):
        _deny()
    return value


def workspace_path(ws, value):
    """Resolve a workspace name. Native paths are for checked internal references only."""
    base = workspace_root(ws)
    if is_address(value):
        client_path(value)
        token, tail = value.split("/", 1)
        if token == "@root":
            base = maintenance_root(ws)
            if not base:
                _deny()
        if not tail:
            return base
        path = _binding_path(tail.removesuffix("/"))
        if path.is_absolute() or path.drive or path.root:
            _deny()
        return base / path
    path = _binding_path(value)
    if not path.is_absolute():
        return base / path
    if not path.is_relative_to(base):
        shared = maintenance_root(ws)
        if not shared or not path.is_relative_to(shared):
            _deny()
    return path


def _address(path, base, prefix):
    return prefix + "/".join(path.relative_to(base).parts)


def public_path(ws, path):
    path = Path(path)
    base = workspace_root(ws)
    if path.is_relative_to(base):
        return _address(path, base, "~/")
    shared = maintenance_root(ws)
    if shared and path.is_relative_to(shared):
        return _address(path, shared, "@root/")
    _deny()


class Visibility:
    def __init__(self, ws: Workspace):
        self.workspace = ws
        self.data = ws.data.resolve()
        self.secrets = {secrets_dir(ws.root).resolve(), ws.root / "secrets"}
        self.personal = workspace_root(ws)
        self.inputs = directory(ws)
        self.shared = maintenance_root(ws)

    def boundary(self, path):
        if path.is_relative_to(self.personal):
            return self.personal
        if self.shared and path.is_relative_to(self.shared):
            return self.shared
        _deny()

    def check(self, path, info):
        self.boundary(path)
        if not _plain(info):
            _deny()
        folder = stat.S_ISDIR(info.st_mode)
        if not folder and not stat.S_ISREG(info.st_mode):
            _deny()
        if not os.access(io_path(path), os.R_OK | (os.X_OK if folder else 0)):
            _deny()


@contextmanager
def _pinned_folder(access, folder, *, create=False, listing=False):
    boundary = access.boundary(folder)
    with _pinned_directory(access.data, folder.relative_to(access.data).parts, create=create,
                           protected=access.secrets, traverse_only=not listing) as item:
        if listing:
            access.check(folder, os.fstat(item[1]))
        yield item
        if (access.personal != workspace_root(access.workspace)
                or boundary == access.shared and boundary != maintenance_root(access.workspace)):
            _deny()


@contextmanager
def pinned_file_parent(workspace: Workspace, path: str):
    """Use the same visibility checks when picking, building and executing."""
    source = workspace_path(workspace, path)
    if not source.is_absolute():
        _deny()
    access = Visibility(workspace)
    with _pinned_folder(access, source.parent) as (folder, fd, verify):
        def recheck():
            verify()
            info = _lstat(source, fd)
            if not stat.S_ISREG(info.st_mode):
                _deny()
            access.check(source, info)
        recheck()
        yield folder, fd, recheck
        recheck()


@contextmanager
def open_visible_file(workspace: Workspace, path: str):
    with pinned_file_parent(workspace, path) as (folder, fd, verify):
        source = folder / Path(path).name
        info = _lstat(source, fd)
        if not _regular(info):
            _deny()
        with os.fdopen(_open(source, fd, folder=False), "rb") as stream:
            opened = os.fstat(stream.fileno())
            # Windows reports different change times for path and handle queries
            # after an atomic rename. Compare each with its own baseline.
            def check():
                verify()
                for baseline, observed in ((opened, os.fstat(stream.fileno())), (info, _lstat(source, fd))):
                    if (not _regular(observed) or not os.path.samestat(info, observed)
                            or observed.st_size != info.st_size or observed.st_mtime_ns != info.st_mtime_ns
                            or observed.st_ctime_ns != baseline.st_ctime_ns):
                        _deny()
            check()
            yield source, stream, info.st_size, check
            check()


def visible_file(workspace: Workspace, path: str) -> Path:
    with open_visible_file(workspace, path) as (source, *_):
        return source


IMPORT_EXTENSIONS = {
    "shared_capsule": (".opcapsule",), "graph": (".opgraph",), "capsule": (".opcapsule",), "record": (".json",),
    "plan": (".json",), "library": (".whl",), "studio": (".zip", ".tar.gz"), "csv": (".csv",),
}


def checked_material(ws, value, kind):
    if kind not in IMPORT_EXTENSIONS or not is_address(value):
        _deny()
    path = workspace_path(ws, client_path(value))
    access = Visibility(ws)
    if kind in MATERIALS:
        if not access.shared or not path.is_relative_to(access.shared / MATERIALS[kind]):
            _deny()
    else:
        ordinary(access, path, personal=True)
    if not (path.name if kind == "library" else path.name.lower()).endswith(IMPORT_EXTENSIONS[kind]):
        raise AnalysisError("invalid_argument", "Invalid file extension")
    return visible_file(ws, value)


def list_directory(workspace: Workspace, path="", *, asset=False, offset=0, extensions=(), kind="",
                   search="", sort="name", descending=False, personal=False):
    """List one page of readable files without sending file contents to the browser."""
    if asset:
        _deny()
    if (sort not in ("name", "bytes", "type", "modified") or not isinstance(search, str)
            or type(descending) is not bool or type(offset) is not int or offset < 0):
        raise AnalysisError("invalid_argument", "Invalid offset")
    if not isinstance(path, str):
        raise AnalysisError("invalid_argument", "Expected a workspace path")
    if kind:
        if kind not in IMPORT_EXTENSIONS or asset or extensions:
            raise AnalysisError("invalid_argument", "Invalid file selection")
        extensions = IMPORT_EXTENSIONS[kind]
    elif not set(extensions) <= EXTENSIONS:
        raise AnalysisError("invalid_argument", "Unsupported reader extension")
    access = Visibility(workspace)
    provision(workspace)
    if access.shared:
        provision(workspace, shared=True)
    scope = None
    if kind in MATERIALS:
        if not access.shared:
            _deny()
        scope = access.shared / MATERIALS[kind]
    elif personal or extensions or kind:
        scope = access.personal
    def address(path):
        base = access.boundary(path)
        return _address(path, base, "~/" if base == access.personal else "@root/")

    def page(folder, parent, entries):
        return {"path": address(folder), "parent": address(parent) if parent else "",
                "workspace": "~/", **({"root_workspace": "@root/"} if access.shared and not scope else {}),
                "input_dir": address(access.inputs), "entries": entries[offset:offset + MAX_ENTRIES],
                "offset": offset, "truncated": len(entries) > offset + MAX_ENTRIES}

    selected = (scope or access.personal) if path == "" else workspace_path(workspace, client_path(path))
    if scope and (not selected.is_relative_to(scope) or (scope == access.personal and managed(access, selected))):
        _deny()
    boundary = scope or access.boundary(selected)
    if selected == access.personal:
        with _pinned_folder(access, access.inputs, create=True):
            pass
    entries = []
    with _pinned_folder(access, selected, create=selected in (boundary, access.inputs), listing=True) as (folder, fd, _):
        for name in os.listdir(io_path(folder) if os.name == "nt" else fd):
            child = folder / name
            if search.casefold() not in name.casefold() or (scope == access.personal and managed(access, child)):
                continue
            try:
                _binding_path(name)
                info = _lstat(child, fd)
                is_dir = stat.S_ISDIR(info.st_mode)
                if not is_dir and extensions and not (name if kind == "library" else name.lower()).endswith(tuple(extensions)):
                    continue
                if not is_dir and not _regular(info):
                    continue
                access.check(child, info)
            except (AnalysisError, OSError, ValueError):
                continue
            entries.append({"name": name, "path": address(child), "is_dir": is_dir,
                            "bytes": 0 if is_dir else int(info.st_size),
                            "modified_ms": info.st_mtime_ns // 1_000_000,
                            "protected": reserved(access, child), "managed": managed(access, child)})
    parent = None if selected == boundary else selected.parent
    if sort == "modified":
        # One timeline for files and folders. Keep ties stable across directions and pages.
        direction = -1 if descending else 1
        entries.sort(key=lambda item: (direction * item["modified_ms"], item["name"].casefold(), item["name"]))
        return page(selected, parent, entries)

    def order(item):
        name = item["name"]
        primary = {"bytes": item["bytes"], "type": Path(name).suffix.casefold(), "name": name.casefold()}
        return primary[sort], name.casefold(), name
    entries.sort(key=order, reverse=descending)
    entries.sort(key=lambda item: not item["is_dir"])
    return page(selected, parent, entries)

def checked_directory(ws, value, *, personal=False):
    access = Visibility(ws)
    path = workspace_path(ws, value)
    if managed(access, path) or (personal and access.boundary(path) != access.personal):
        _deny()
    if path.resolve() != path:
        _deny()
    ancestor = path
    while not ancestor.exists():
        if ancestor.is_symlink():
            _deny()
        if ancestor == access.boundary(path):
            break
        ancestor = ancestor.parent
    if ancestor.exists():
        with _pinned_folder(access, ancestor):
            pass
    return path


def checked_file(ws, value):
    return ordinary(Visibility(ws), visible_file(ws, client_path(value)), personal=True)


def command_paths(ws, command, args):
    """Apply path policy after authentication on every command adapter."""
    keys = {
        "analysis": ("capsule_file", "graph_file"),
        "root.update": ("installer", "release_file"),
        "mailbox.put": ("file",),
        "library-installer": ("file", "plan", "registries"),
    }
    family = command.partition(".")[0]
    for field in keys.get(command, keys.get(family, ())):
        value = getattr(args, field, None)
        if value is None:
            continue
        kind = {"capsule_file":"capsule", "graph_file":"graph", "installer":"studio",
                "release_file":"studio", "plan":"plan"}.get(field)
        if family == "library-installer" and field == "file":
            kind = "library"
        if kind:
            selected = checked_material(ws, value, kind)
        else:
            selected = ordinary(Visibility(ws), checked_file(ws, client_path(value)), personal=True)
        setattr(args, field, str(selected))
    if family == "library-installer":
        for field in ("dest", "fetched_dir", "store"):
            value = getattr(args, field, None)
            if value is not None:
                setattr(args, field, str(checked_directory(ws, client_path(value), personal=True)))
    if family == "analysis" and getattr(args, "output_dir", None) is not None:
        args.output_dir = str(checked_directory(ws, client_path(args.output_dir), personal=True))
    if command == "root.audit" and args.bundle:
        destination = ordinary(Visibility(ws), workspace_path(ws, client_path(args.bundle)), personal=True)
        checked_directory(ws, str(destination.parent))
        if destination.exists() or destination.is_symlink():
            _deny()
        args.bundle = str(destination)
