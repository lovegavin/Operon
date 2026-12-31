"""Standard-library data copier shared by root maintenance and the standalone installer."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath


PREFERENCE_VALUES = {
    "theme": {"auto", "light", "dark"},
    "language": {"zh", "en"},
    "run_queue": {"expanded", "collapsed"},
    "start_page": {"canvas", "operators", "libraries", "assets", "capsules", "receipts", "remotes",
                   "profile", "workspace", "preferences", "accounts", "update"},
}
SESSION_FILES = frozenset({
    "root/session.json", "accounts/sessions.json", "accounts/mcp_keys.json",
    "accounts/elevated.json", "remote_sessions.json",
})
_TRANSIENT = SESSION_FILES | {
    "root/bootstrap-token", "mcp-service.json", "mcp-endpoint.json", "service.lock", "service.log",
    "root/tls.json", "root/host.json", "gateway.json", "root/gateway.json", "remote_sessions.lock",
}
_REMOTE_RECORD = re.compile(r"(?:[0-9a-f]{64}\.json|\.[0-9a-f]{32}\.tmp)", re.IGNORECASE)
_PROFILE_FIELDS = frozenset({
    "name", "channel", "ssh_host", "ssh_user", "remote_root", "identity", "target", "account",
    "exec", "root_id", "version", "created_at", "created_by", "last_connected",
})


def _plain(info):
    return not (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def directory(path):
    info = path.lstat()
    if not _plain(info) or not stat.S_ISDIR(info.st_mode):
        raise OSError("Expected an ordinary backup directory")
    return path


def _file(info, *, linked=None):
    if not _plain(info) or not stat.S_ISREG(info.st_mode):
        return False
    if linked is None:
        return info.st_nlink == 1
    return os.path.samestat(info, linked) and info.st_nlink == linked.st_nlink


def relative_path(value):
    """Require exactly one portable spelling, including on a Windows restore."""
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\x00" in value:
        raise ValueError("Invalid backup path")
    for part in value.split("/"):
        if not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved():
            raise ValueError("Invalid backup component")
    return Path(value)


def _join(base, relative, *, create=False):
    folder = directory(base)
    for name in relative.parts[:-1]:
        folder = folder / name
        if create:
            folder.mkdir(mode=0o700, exist_ok=True)
        directory(folder)
    return folder / relative.name


@contextmanager
def reader(base, relative, *, linked=None):
    path = _join(base, relative)
    before = path.lstat()
    if not _file(before, linked=linked):
        raise OSError("Expected an ordinary backup file without aliases")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not _file(opened, linked=linked) or not os.path.samestat(before, opened):
            raise OSError("Backup file changed before reading")
        yield stream
        after = os.fstat(stream.fileno())
        if (not _file(after, linked=linked) or not os.path.samestat(after, _join(base, relative).lstat())
                or opened.st_size != after.st_size or opened.st_mtime_ns != after.st_mtime_ns
                or opened.st_ctime_ns != after.st_ctime_ns):
            raise OSError("Backup file changed during reading")


def digest(base, relative):
    with reader(base, relative) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest(), os.fstat(stream.fileno()).st_size


def _token_record(stream):
    # Bootstrap tokens may be emitted at a caller-selected path with no extension.
    # Recognise the dedicated OperonSI record, never arbitrary user JSON with a token field.
    if os.fstat(stream.fileno()).st_size > 4096:
        return False
    raw = stream.read(4096)
    stream.seek(0)
    if b'"token"' not in raw or b'"operonsi-' not in raw:
        return False
    try:
        record = json.loads(raw)
    except (ValueError, RecursionError):
        return False
    return (isinstance(record, dict) and isinstance(record.get("token"), str)
            and record.get("schema") in ("operonsi-bootstrap-token/1", "operonsi-root-session/1"))


def _profile(document):
    if not isinstance(document, dict) or not all(isinstance(document.get(key), str) for key in ("name", "channel")):
        return None
    fields = {key: value for key, value in document.items() if key in _PROFILE_FIELDS and isinstance(value, str)}
    target = fields.get("target", "")
    if any(symbol in target for symbol in ("@", "?", "#", "\n", "\r")):
        fields.pop("target")
    if fields["channel"] == "https":
        if not re.fullmatch(r"https://[\w.\[\]:-]+/?", fields.get("target", ""), re.I):
            return None
        fields = {key: fields[key] for key in ("name", "channel", "target", "created_at", "created_by")
                  if key in fields}
    return fields


def _personal_connection(name, row):
    fields = _profile(row)
    if (fields and fields["channel"] == "https" and name == fields["name"] and name != "local"
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name)):
        # Restoration creates a new, unverified profile identity before sign-in.
        return {key: fields[key] for key in ("name", "channel", "target")}
    return None


def _personal_settings(document, owner):
    if (not isinstance(document, dict) or document.get("owner") != owner
            or not isinstance(document.get("preferences"), dict)
            or not isinstance(document.get("connections"), dict)):
        return None
    preferences = {key: value for key, value in document["preferences"].items()
                   if isinstance(value, str) and value in PREFERENCE_VALUES.get(key, ())}
    connections = {}
    for name, row in document["connections"].items():
        if fields := _personal_connection(name, row):
            connections[name] = fields
    return {"owner": owner, "preferences": preferences, "connections": connections}


def _private_metadata(relative):
    name = relative.as_posix().lower()
    return name.startswith(("root/remotes/", "accounts/settings/"))


def _clean_metadata(stream, relative, expected):
    raw = stream.read()
    if expected is not None and hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Saved configuration changed during restore")
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if relative.parent.as_posix().lower() == "accounts/settings":
        fields = _personal_settings(document, relative.stem)
    elif len(relative.parts) == 4:
        fields = _personal_connection(relative.stem, document)
    elif relative.suffix.lower() == ".json":
        fields = _profile(document)
    else:
        return None
    if fields is None:
        return None
    return (json.dumps(fields, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


class Copy:
    """Preserve ordinary data while excluding authentication and transient state."""

    def __init__(self, data, *, secrets=None, operational=False):
        data = Path(data).resolve()
        self.excluded = {Path("secrets"), Path("tls"), Path("backup")}
        self.private = {data / "secrets", data / "tls"}
        self.operational = operational
        self.skipped = 0
        self.sessions = 0
        self.linked = {}
        for raw in (secrets, os.environ.get("OPERONSI_SECRETS")):
            if not raw:
                continue
            private = Path(raw).expanduser().resolve()
            if data.is_relative_to(private):
                raise ValueError("The secrets directory overlaps the entire data root")
            self.private.add(private)
            if private.is_relative_to(data):
                self.excluded.add(private.relative_to(data))

    def check_location(self, path):
        directory = Path(path).resolve()
        if any(directory.is_relative_to(folder) or folder.is_relative_to(directory) for folder in self.private):
            raise ValueError("The backup location overlaps an active secrets directory")

    def exclude_private_store(self, relative):
        """Recognise moved key stores after the configured secrets path changes."""
        if relative.name.lower() == "session.key":
            folder = relative.parent
        elif relative.parent.name.lower() == "remote-sessions" and _REMOTE_RECORD.fullmatch(relative.name):
            folder = relative.parent.parent
        else:
            return
        if folder == Path("."):
            folder = relative if relative.parent == Path(".") else relative.parent
        self.excluded.add(folder)

    def omit(self, relative):
        if any(relative.is_relative_to(part) for part in self.excluded):
            return True
        name = relative.as_posix().lower()
        if name in _TRANSIENT or name.startswith((".stop-", ".mcp-service-", ".mcp-endpoint-", ".remote_sessions.json.")):
            return True
        if name == "accounts/mcp-service" or name.startswith("accounts/mcp-service/"):
            return True
        if name.startswith("accounts/settings/"):
            return not re.fullmatch(r"accounts/settings/[0-9a-f]{64}\.json", name)
        if name.startswith("root/remotes/"):
            return not re.fullmatch(r"root/remotes/(?:[0-9a-f]{64}|(?:[0-9a-f]{64}/)?[^/]+\.json)", name)
        if relative.name.lower() == "session.key" or (
                relative.parent.name.lower() == "remote-sessions" and _REMOTE_RECORD.fullmatch(relative.name)):
            return True
        if any(name.startswith((file + ".tmp", "." + file + ".")) for file in _TRANSIENT):
            return True
        if relative.parent in (Path("root"), Path("accounts")) and relative.name.startswith(".") and ".tmp" in name:
            return True
        if len(relative.parts) >= 3 and relative.parts[0] in ("analysis", "incoming") and relative.parts[2] == "cache":
            return True
        return not self.operational and (relative.parts[0] == "tmp" or
                                         (relative.parts[0] == "mailbox" and "running" in relative.parts))

    def files(self, base, target):
        """Never descend into a private directory, link or this backup's own output."""
        base = directory(Path(base))
        target = target.resolve()
        links = {}

        def walk(parent):
            for child in sorted(directory(parent).iterdir()):
                relative = child.relative_to(base)
                if self.omit(relative):
                    self.skipped += 1
                    continue
                info = child.lstat()
                if not _plain(info) or child.resolve() == target:
                    self.skipped += 1
                elif stat.S_ISDIR(info.st_mode):
                    # Discover old private stores before visiting any of their siblings.
                    if (child / "session.key").is_file():
                        self.exclude_private_store(relative / "session.key")
                    remote = child / "remote-sessions"
                    if remote.is_dir() and _plain(remote.lstat()):
                        for record in remote.iterdir():
                            self.exclude_private_store(record.relative_to(base))
                    if self.omit(relative) or ((child / "backup.json").is_file() and (child / "root_id").is_file()):
                        self.skipped += 1
                        continue
                    yield from walk(child)
                elif _file(info):
                    yield relative_path(relative.as_posix())
                elif (stat.S_ISREG(info.st_mode) and info.st_nlink > 1
                      and not _private_metadata(relative)):
                    links.setdefault((info.st_dev, info.st_ino), []).append((relative, info))
                else:
                    self.skipped += 1

        yield from walk(base)
        # A verified local asset can also have a workspace name. Only copy it
        # when every hard link is accounted for outside the excluded trees.
        for group in links.values():
            if all(len(group) == info.st_nlink for _, info in group):
                for relative, info in group:
                    self.linked[relative] = info
                    yield relative_path(relative.as_posix())
            else:
                self.skipped += len(group)

    def copy(self, source, dest, relative, *, preserve_current=False, expected=None):
        if self.omit(relative):
            self.skipped += 1
            if relative.as_posix().lower() in SESSION_FILES:
                self.sessions += 1
            return None
        target = _join(dest, relative, create=True)
        metadata = _private_metadata(relative)
        if target.exists() or target.is_symlink():
            info = target.lstat()
            if not _plain(info) or not stat.S_ISREG(info.st_mode):
                raise OSError("Refusing to replace a linked backup target")
            if preserve_current:
                # Upgrades leave live data in place. Rollback only repairs missing files.
                self.skipped += 1
                return None
            raise OSError("Duplicate backup destination")
        temporary = None
        try:
            with reader(source, relative, linked=self.linked.get(relative)) as stream:
                if not metadata and _token_record(stream):
                    self.skipped += 1
                    return None
                cleaned = None
                if metadata:
                    cleaned = _clean_metadata(stream, relative, expected)
                    if cleaned is None:
                        self.skipped += 1
                        return None
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
                    temporary = Path(output.name)
                    if metadata:
                        output.write(cleaned)
                    else:
                        shutil.copyfileobj(stream, output, length=1 << 20)
                if not metadata:
                    os.chmod(temporary, stat.S_IMODE(os.fstat(stream.fileno()).st_mode) & 0o777)
            if expected is not None and not metadata:
                with temporary.open("rb") as copied:
                    if hashlib.file_digest(copied, "sha256").hexdigest() != expected:
                        raise ValueError("Backup changed during restore")
            if preserve_current:
                # Publish without replacing a file created since the existence check.
                if os.name == "nt":
                    os.rename(temporary, target)
                    temporary = None
                else:
                    os.link(temporary, target)
            else:
                os.replace(temporary, target)
                temporary = None
            return target
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
