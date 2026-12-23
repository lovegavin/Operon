"""Root maintenance: retention collection, shared mounts, backup/restore, TLS.

These operations belong to the root itself, not to a module: they are executed
synchronously by the root process under ``data/`` and ``secrets/``.  Every
mutating entry point is called from the CLI after the caller has proven a
privileged ticket for that exact command (see :func:`require_ticket`).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import backup_files
from .receipts import ReceiptStore

SCHEMA_SHARED = "shared-mounts/1"
SCHEMA_BACKUP = "backup/1"
SCHEMA_TLS = "tls/1"
BACKUP_INDEX = "backup.json"
DEFAULT_RETENTION_DAYS = 30
TICKET_ENV = "OPERON_TICKET"
_SAFE_TOKEN = None


class MaintenanceError(Exception):
    """A maintenance command that cannot proceed."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _now():
    return datetime.now(timezone.utc)


def _iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _ensure_dir(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path, value, mode=0o600):
    path = Path(path)
    _ensure_dir(path.parent)
    temporary = path.with_name(path.name + ".tmp")
    data = json.dumps(value, indent=2, sort_keys=True) + "\n"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(data)
    os.chmod(temporary, mode)
    os.replace(temporary, path)
    return path


def _read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError):
        return default
    return document


# -- tickets ---------------------------------------------------------#
def require_ticket(accounts, command_id):
    """Consume the one-shot ticket that authorises ``command_id``.

    The ticket travels in ``OPERON_TICKET`` so it never lands in plans, shell
    history or logs; ``elevated issue --purpose <command_id>`` produces it.
    """
    token = os.environ.get(TICKET_ENV, "").strip()
    if not token:
        raise MaintenanceError(
            "ticket_required",
            "this command needs a one-shot ticket in %s; issue one with "
            "`operon elevated issue --purpose %s`" % (TICKET_ENV, command_id),
        )
    try:
        return accounts.consume_elevated(token, command_id)
    except Exception as error:  # AccountsError and friends share the code attr
        code = getattr(error, "code", "invalid_elevated")
        raise MaintenanceError(code, str(error)) from error


# -- retention -------------------------------------------------------#
def _retention_days(value):
    if value is None:
        return DEFAULT_RETENTION_DAYS
    try:
        days = int(value)
    except (TypeError, ValueError) as error:
        raise MaintenanceError("invalid_retention", "retention must be whole days") from error
    if days < 0:
        raise MaintenanceError("invalid_retention", "retention must not be negative")
    return days


def _prune_receipt_index(store):
    """Remove only rows whose receipts are gone, while the root's index lock is held."""
    entries = _read_json(store.index_path, [])
    if not isinstance(entries, list) or not entries:
        return
    surviving = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        command = str(item.get("command") or "")
        family = command.partition(".")[0] or str(item.get("kind") or "")
        identifier = str(item.get("receipt_id") or item.get("id") or "")
        if family and identifier and (store.root / family / (identifier + ".json")).is_file():
            surviving.append(item)
    if len(surviving) != len(entries):
        _write_json(store.index_path, surviving)


def gc(data, retention_days=None):
    """Remove files older than the retention window and prune receipt rows."""
    data = Path(data)
    days = _retention_days(retention_days)
    cutoff = time.time() - days * 86400
    removed_files = 0
    removed_bytes = 0
    pruned_receipts = 0
    store = ReceiptStore(data)
    roots = [data / "runs", data / "console", store.root]
    for root in roots:
        if not root.is_dir():
            continue
        with store.index_lock() if root == store.root else nullcontext():
            for path in sorted(root.rglob("*")):
                if path in (store.index_path, store.lock_path) or not path.is_file():
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if stat.st_mtime >= cutoff:
                    continue
                try:
                    size = stat.st_size
                    path.unlink()
                except OSError:
                    continue
                removed_files += 1
                removed_bytes += size
                if root == store.root and path.parent != store.root:
                    pruned_receipts += 1
            if root == store.root:
                _prune_receipt_index(store)
            for directory in sorted(root.rglob("*"), reverse=True):
                if directory.is_dir():
                    try:
                        directory.rmdir()
                    except OSError:
                        pass
    return {
        "retention_days": days,
        "removed_files": removed_files,
        "removed_bytes": removed_bytes,
        "pruned_receipts": pruned_receipts,
    }


# -- shared mounts ---------------------------------------------------#
def _shared_store(data):
    return Path(data) / "root" / "shared-mounts.json"


def shared_mount_list(data):
    document = _read_json(_shared_store(data), {})
    rows = document.get("mounts") if isinstance(document, dict) else None
    return [row for row in (rows or []) if isinstance(row, dict)]


def shared_mount_add(data, name, path, actor=None):
    name = str(name or "").strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise MaintenanceError("shared_mount_invalid", "mount name must be a simple label")
    target = Path(str(path or "")).expanduser()
    if not str(target):
        raise MaintenanceError("shared_mount_invalid", "add needs a host path")
    try:
        resolved = target.resolve()
    except OSError as error:
        raise MaintenanceError("shared_mount_invalid", "path cannot be resolved") from error
    if not resolved.is_dir():
        raise MaintenanceError("shared_mount_invalid", "path is not a directory")
    rows = shared_mount_list(data)
    if any(row.get("name") == name for row in rows):
        raise MaintenanceError("shared_mount_exists", "a mount with that name already exists")
    if any(Path(str(row.get("path") or "")).resolve() == resolved for row in rows):
        raise MaintenanceError("shared_mount_exists", "that path is already mounted")
    record = {
        "name": name,
        "path": str(resolved),
        "added_at": _iso(_now()),
        "added_by": actor,
    }
    rows.append(record)
    _write_json(_shared_store(data), {"schema": SCHEMA_SHARED, "mounts": rows})
    return record


def shared_mount_remove(data, name):
    rows = shared_mount_list(data)
    kept = [row for row in rows if row.get("name") != name]
    if len(kept) == len(rows):
        raise MaintenanceError("shared_mount_unknown", "no mount has that name")
    _write_json(_shared_store(data), {"schema": SCHEMA_SHARED, "mounts": kept})
    return {"removed": name, "mounts": len(kept)}


# -- backup ----------------------------------------------------------#
def _running_envelopes(data):
    active = []
    for directory in sorted((Path(data) / "mailbox").glob("*/*/running")):
        for path in sorted(directory.glob("*.json")):
            active.append(str(path.relative_to(Path(data))))
    return active


def _identity(data):
    for name in ("root_id", "machine_id"):
        path = data / name
        if path.is_file():
            with backup_files.reader(data, Path(name)) as stream:
                text = stream.read().decode("utf-8").strip()
            if text:
                return text
    return None


def backup(data, out, verify=False, allow_running=False, actor=None):
    data = Path(data)
    if not out or not str(out).strip():
        raise MaintenanceError("backup_target_invalid", "backup needs an output directory")
    out = Path(out).expanduser()
    active = _running_envelopes(data)
    if active and not allow_running:
        raise MaintenanceError(
            "root_busy",
            "the root has running plans; wait for them or pass --allow-running",
        )
    try:
        copier = backup_files.Copy(data)
        backup_files.directory(data)
        destination = out.resolve()
        if data.resolve().is_relative_to(destination):
            raise ValueError
        copier.check_location(destination)
        out.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(backup_files.directory(out).iterdir()):
            raise ValueError
    except (OSError, ValueError):
        raise MaintenanceError("backup_target_invalid", "Expected separate data and empty backup directories") from None
    files = []
    try:
        identity = _identity(data)
        if not identity:
            identity = hashlib.sha256(os.urandom(32)).hexdigest()
            with (data / "root_id").open("x", encoding="ascii") as stream:
                stream.write(identity + "\n")
        for relative in copier.files(data, out):
            if relative == Path(BACKUP_INDEX):
                raise ValueError("Reserved backup index path")
            target = copier.copy(data, out, relative)
            if target is None:
                continue
            digest, size = backup_files.digest(out, relative)
            files.append({"path": relative.as_posix(), "sha256": digest, "size": size})
    except (OSError, ValueError):
        raise MaintenanceError("backup_failed", "Cannot safely copy data files") from None
    document = {
        "schema": SCHEMA_BACKUP,
        "build": _app_build(),
        "root_id": identity,
        "created_at": _iso(_now()),
        "created_by": actor,
        "files": files,
        "secrets_included": False,
    }
    _write_json(out / BACKUP_INDEX, document)
    result = {
        "out": str(out),
        "files": len(files),
        "bytes": sum(item["size"] for item in files),
        "root_id": identity,
        "verified": False,
        "excluded": copier.skipped,
    }
    if verify:
        result.update(_verify_backup(out))
        result["verified"] = True
    return result


def _read_index(source):
    try:
        with backup_files.reader(source, Path(BACKUP_INDEX)) as stream:
            document = json.load(stream)
        if (not isinstance(document, dict) or document.get("schema") != SCHEMA_BACKUP
                or not isinstance(document.get("files"), list)):
            raise ValueError
        return document
    except (OSError, ValueError, RecursionError):
        raise MaintenanceError("backup_invalid", "backup.json is missing or invalid") from None


def _verify_backup(directory, document=None):
    directory = Path(directory)
    document = _read_index(directory) if document is None else document
    seen = set()
    try:
        if (not isinstance(document, dict) or document.get("schema") != SCHEMA_BACKUP
                or not isinstance(document.get("files"), list)):
            raise ValueError
        for item in document["files"]:
            if not isinstance(item, dict):
                raise ValueError
            relative = backup_files.relative_path(item.get("path"))
            if relative in seen or relative == Path(BACKUP_INDEX):
                raise ValueError
            seen.add(relative)
            digest, size = backup_files.digest(directory, relative)
            if (digest != item.get("sha256") or type(item.get("size")) is not int or size != item["size"]):
                raise ValueError
    except (ValueError, OSError):
        raise MaintenanceError("backup_invalid", "Backup contains an invalid, missing or changed file") from None
    return {"missing": 0, "mismatched": 0, "files": len(seen)}


def _app_build():
    """Return the packaging build integer, or 0 for a source checkout."""

    try:
        from .__build__ import BUILD
    except ImportError:
        return 0
    try:
        return int(BUILD)
    except (TypeError, ValueError):
        return 0


# -- restore ---------------------------------------------------------#
def _only_schema_marker(data):
    """CLI startup may already have created a schema marker and a root identity."""
    try:
        for child in backup_files.directory(data).iterdir():
            if child.name == "root":
                for nested in backup_files.directory(child).iterdir():
                    if nested.name != "root.json":
                        return False
                    with backup_files.reader(data, Path("root/root.json")):
                        pass
            elif child.name == "root_id":
                with backup_files.reader(data, Path("root_id")):
                    pass
            else:
                return False
        return True
    except OSError:
        return False


def restore(root, data, from_dir, adopt_identity=False, actor=None):
    from .accounts import Accounts, AccountsError
    from .paths import secrets_dir

    root, data = Path(root), Path(data)
    source = Path(str(from_dir)).expanduser()
    document = _read_index(source)
    if data.exists() and not _only_schema_marker(data):
        raise MaintenanceError(
            "restore_target_not_empty",
            "restore needs an empty data directory; move the old one aside first",
        )
    _verify_backup(source, document)
    try:
        copier = backup_files.Copy(data, secrets=secrets_dir(root))
        paths = {backup_files.relative_path(item["path"]) for item in document["files"]}
        for relative in paths:
            copier.exclude_private_store(relative)
            if relative.name == BACKUP_INDEX and relative.with_name("root_id") in paths:
                copier.excluded.add(relative.parent)
        existing = _identity(data) if data.exists() else None
        identity = document.get("root_id") if adopt_identity else existing or hashlib.sha256(os.urandom(32)).hexdigest()
        if (not isinstance(identity, str) or not identity or identity.strip() != identity
                or any(c in identity for c in "\r\n\x00")):
            raise ValueError
        if adopt_identity and Path("root_id") in paths and _identity(source) != identity:
            raise ValueError
        data.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=data.parent, prefix=".operon-restore-") as temporary:
            staged = Path(temporary) / "restored"
            staged.mkdir(mode=0o700)
            copied = 0
            for item in document["files"]:
                relative = backup_files.relative_path(item["path"])
                if relative in (Path("root_id"), Path("machine_id")):
                    continue
                target = copier.copy(source, staged, relative, expected=item["sha256"])
                if target is not None:
                    copied += 1
            (staged / "root_id").write_text(identity + "\n", encoding="utf-8")
            accounts = Accounts(staged, Path(temporary) / "secrets")
            if not accounts._load_accounts()["accounts"]:
                accounts.mint_bootstrap_token()
            previous = Path(temporary) / "previous"
            if data.exists():
                if not _only_schema_marker(data):
                    raise MaintenanceError("restore_target_not_empty", "The restore destination changed")
                data.rename(previous)
            try:
                staged.rename(data)
            except OSError:
                if previous.exists():
                    previous.rename(data)
                raise
    except (OSError, ValueError, AccountsError):
        raise MaintenanceError("backup_invalid", "Cannot safely restore the backup") from None
    bootstrap = data / "root" / "bootstrap-token"
    return {
        "source": str(source),
        "files": copied,
        "root_id": identity,
        "adopted_identity": bool(adopt_identity),
        "bootstrap_token": str(bootstrap) if bootstrap.is_file() else None,
        "sessions_cleared": copier.sessions,
        "excluded": copier.skipped,
    }


# -- uninstall -------------------------------------------------------#
def uninstall(root, data, secrets, purge_data=False, keep_data=False, yes=False,
              actor=None):
    root = Path(root)
    data = Path(data)
    secrets = Path(secrets)
    if purge_data and keep_data:
        raise MaintenanceError("uninstall_invalid", "choose either --keep-data or --purge-data")
    if not yes:
        raise MaintenanceError(
            "uninstall_confirmation_required",
            "uninstall needs --yes; nothing was changed",
        )
    stopped = _stop_host(data)
    removed = []
    if purge_data:
        for directory in (data, secrets):
            if directory.exists():
                shutil.rmtree(directory)
                removed.append(str(directory))
    for directory in (root / "releases", root / "bin"):
        if directory.is_dir():
            shutil.rmtree(directory)
            removed.append(str(directory))
    return {
        "purged": bool(purge_data),
        "removed": removed,
        "host_stopped": stopped,
        "data": str(data),
    }


def _stop_host(data):
    document = _read_json(Path(data) / "root" / "host.json", {})
    pid = document.get("pid") if isinstance(document, dict) else None
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return False
    try:
        if sys.platform == "win32":
            kernel32 = __import__("ctypes").windll.kernel32
            handle = kernel32.OpenProcess(0x0001, False, pid)
            if not handle:
                return False
            kernel32.TerminateProcess(handle, 0)
            kernel32.CloseHandle(handle)
        else:
            os.kill(pid, 15)
    except OSError:
        return False
    for _ in range(50):
        if not _pid_alive(pid):
            return True
        time.sleep(0.1)
    return False


def _pid_alive(pid):
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# -- TLS -------------------------------------------------------------#
def tls_status(data):
    """Return the recorded TLS material state without touching it."""

    path = Path(data) / "root" / "tls.json"
    document = _read_json(path, None)
    if not isinstance(document, dict):
        return {"status": "absent", "ca_sha256": None}
    return {
        "status": "present",
        "ca_sha256": document.get("ca_sha256"),
        "rotated_at": document.get("rotated_at"),
        "expires_at": document.get("expires_at"),
    }


def tls_rotate(data):
    data = Path(data)
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError as error:  # pragma: no cover - dependency is declared
        raise MaintenanceError(
            "tls_unavailable", "the cryptography package is required for TLS rotation"
        ) from error
    directory = _ensure_dir(data / "tls")
    now = _now()
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Operon Root CA")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Operon Root")])
    server_cert = (
        x509.CertificateBuilder()
        .subject_name(server_name)
        .issuer_name(ca_name)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=397))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.DNSName("localhost"),
                x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1")),
                x509.IPAddress(__import__("ipaddress").ip_address("::1")),
            ]),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    # Write raw PEM, not JSON strings. Restrict keys from the first write.
    for stem, cert, key in (("ca", ca_cert, ca_key), ("server", server_cert, server_key)):
        private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())
        for suffix, material in (("key", private), ("pem", cert.public_bytes(serialization.Encoding.PEM))):
            fd, temporary = tempfile.mkstemp(dir=directory)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(material)
                if suffix == "pem":
                    os.chmod(temporary, 0o644)
                os.replace(temporary, directory / f"{stem}.{suffix}")
            finally:
                Path(temporary).unlink(missing_ok=True)
    ca_sha256 = hashlib.sha256((directory / "ca.pem").read_bytes()).hexdigest()
    state = {
        "schema": SCHEMA_TLS,
        "ca_sha256": ca_sha256,
        "rotated_at": _iso(now),
        "expires_at": _iso(now + timedelta(days=397)),
    }
    _write_json(data / "root" / "tls.json", state)
    return state


# -- operator catalog ------------------------------------------------#
def operator_index(data):
    directory = Path(data) / "operators"
    index = _read_json(directory / "index.json", {})
    return directory, index if isinstance(index, dict) else {}


def _library_operator_rows(data, library=None):
    from .libraries import list_operators

    rows = []
    for row in list_operators(Path(data), library=library):
        rows.append(
            {
                "id": row.get("id"),
                "kind": "operator",
                "library": row.get("library"),
                "library_version": row.get("version"),
                "entry_point": row.get("entry"),
                "title": row.get("title"),
            }
        )
    return rows


def operator_list(data, library=None):
    rows = _library_operator_rows(data)
    if library:
        rows = [row for row in rows if row.get("library") == library]
    return rows


def operator_show(data, identifier):
    if not isinstance(identifier, str) or "." not in identifier:
        raise MaintenanceError(
            "operator_unknown", "operator ids look like <library>.<operator>"
        )
    library = identifier.split(".", 1)[0]
    from .libraries import show_operator

    try:
        document = show_operator(Path(data), library, identifier)
    except Exception as error:  # LibraryError keeps a code and detail
        code = getattr(error, "code", "operator_unknown")
        detail = getattr(error, "detail", None) or {}
        raise MaintenanceError(code, str(error)) from None
    return {
        "id": document.get("id"),
        "kind": "operator",
        "library": document.get("library"),
        "library_version": document.get("version"),
        "entry_point": document.get("entry"),
        "title": document.get("title"),
        "description": document.get("description", ""),
        "params_schema": document.get("params_schema", {}),
        "outputs": document.get("outputs"),
        "artifacts": document.get("artifacts"),
        "runtime": document.get("runtime"),
    }


def list_readers(data, library=None):
    """List reader descriptors bundled in installed library payloads."""
    import json as _json

    rows = []
    seen = set()
    for operator in operator_list(data, library=library):
        version = operator.get("library_version") or operator.get("version") or ""
        key = (operator["library"], version)
        if key in seen:
            continue
        seen.add(key)
        payload = (
            Path(data)
            / "libraries"
            / operator["library"]
            / version
            / "operon_library"
            / operator["library"]
        )
        packages_path = payload / "operon" / "builtin_packages.json"
        if not packages_path.is_file():
            continue
        try:
            packages = _json.loads(packages_path.read_text(encoding="utf-8")).get("packages", [])
        except (OSError, ValueError):
            continue
        for package in packages:
            for descriptor in package.get("descriptors", []) or []:
                if descriptor.get("kind") != "reader":
                    continue
                short = descriptor.get("id") or ""
                if not short:
                    continue
                rows.append(
                    {
                        "id": operator["library"] + "." + short,
                        "library": operator["library"],
                        "library_version": version,
                        "kind": "reader",
                        "title": descriptor.get("title") or short,
                        "category": descriptor.get("category") or "",
                        "description": descriptor.get("description") or "",
                        "entry_point": descriptor.get("entry_point") or "",
                        "extensions": descriptor.get("extensions") or [],
                    }
                )
    rows.sort(key=lambda row: (row["library"], row["id"]))
    return rows
