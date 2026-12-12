"""Install, update and uninstall an Operon 0.0.0 release.

``install --source ZIP --install-root PATH`` unpacks the deterministic release
archive into ``<install>/releases/<build>/``, writes ``current.json``, prepares
``<data>`` (``data/1``), mints a one-time bootstrap token and creates the
launcher shims in ``<install>/bin``.

Layout (see ``docs/design/OPERON-MODEL-0.0.0.md`` §2.1 and §10)::

    <install>/releases/<build>/...      immutable application tree
    <install>/current.json              {"schema":"installation/1","build":N,...}
    <install>/installation.json         resolved install/data/root paths
    <install>/bin/operon(.cmd)          launcher -> scripts/host_entry.py
    <data>/data.json                    {"schema":"data/1","build":N,...}
    <data>/root/bootstrap-token         one-time install token (0600, 24 h)

The CLI binds one root directory (``OPERON_ROOT``) to ``<data>/..``; the
installer therefore records the data parent as the root directory instead of
assuming it equals the installation directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

PRODUCT = "0.0.0"
INSTALL_SCHEMA = "installation/1"
DATA_SCHEMA = "data/1"
UPDATE_STATE_SCHEMA = "operon-update-state/1"
RELEASE_SCHEMA = "release/1"
BOOTSTRAP_SCHEMA = "operon-bootstrap-token/1"
BOOTSTRAP_PREFIX = "bst1_"
BOOTSTRAP_RANDOM_BYTES = 32
BOOTSTRAP_TTL_SECONDS = 24 * 3600
STUDIO_SCHEMA = "studio-install/1"
STUDIO_MEMBERS = ("index.html", "app.js", "style.css")

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_TARGET = 3
EXIT_PORT = 4

_SKIP_NAMES = {"", ".", ".."}


class InstallerError(Exception):
    """One installer failure with a stable message and exit code."""

    def __init__(self, code: str, message: str, exit_code: int = EXIT_FAIL):
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


# -- locations --------------------------------------------------------------


def default_install_root() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Programs" / "Operon"
    if sys.platform == "darwin":
        return Path.home() / "Applications" / "Operon"
    return Path.home() / ".local" / "opt" / "operon"


def executable_python() -> str:
    """Python used to import the installed release (tests may override)."""
    return os.environ.get("OPERON_INSTALLER_PYTHON") or sys.executable


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure_dir(path: Path, mode: int = 0o700) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _write_json(path: Path, document, mode: int = 0o600) -> None:
    _ensure_dir(path.parent)
    payload = json.dumps(document, indent=2, sort_keys=True) + "\n"
    temp = path.with_name(path.name + ".tmp-%d" % os.getpid())
    temp.write_text(payload, encoding="utf-8")
    try:
        os.chmod(temp, mode)
    except OSError:
        pass
    os.replace(temp, path)


def _read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# -- archives ---------------------------------------------------------------


def read_manifest(archive: Path) -> dict:
    """Read and validate ``release.json`` from a release archive."""
    archive = Path(archive)
    if not archive.is_file():
        raise InstallerError("package_missing", "release archive not found: %s" % archive, EXIT_USAGE)
    try:
        with zipfile.ZipFile(archive) as handle:
            document = json.loads(handle.read("release.json").decode("utf-8"))
    except (KeyError, ValueError, zipfile.BadZipFile) as error:
        raise InstallerError("package_invalid", "release archive has no valid release.json: %s" % error) from error
    if document.get("schema") != RELEASE_SCHEMA:
        raise InstallerError("package_invalid", "release.json schema is not %s" % RELEASE_SCHEMA)
    if document.get("product") != "operon" or document.get("version") != PRODUCT:
        raise InstallerError("package_invalid", "release archive is not an Operon %s package" % PRODUCT)
    try:
        document["build"] = int(document["build"])
    except (KeyError, TypeError, ValueError) as error:
        raise InstallerError("package_invalid", "release.json has no integer build") from error
    if not isinstance(document.get("files"), list):
        raise InstallerError("package_invalid", "release.json has no file list")
    return document


def _safe_member(name: str) -> PurePosixPath:
    pure = PurePosixPath(name)
    if pure.is_absolute() or any(part in _SKIP_NAMES for part in pure.parts):
        raise InstallerError("package_invalid", "refusing unsafe archive member: %r" % name)
    if "\\" in name or ":" in name:
        raise InstallerError("package_invalid", "refusing unsafe archive member: %r" % name)
    return pure


def verify_archive(archive: Path, manifest: dict) -> None:
    """Verify every declared member exists with the recorded SHA-256."""
    declared = {}
    for item in manifest["files"]:
        if not isinstance(item, dict) or "path" not in item or "sha256" not in item:
            raise InstallerError("package_invalid", "release.json file entry is malformed")
        _safe_member(str(item["path"]))
        declared[str(item["path"])] = str(item["sha256"])
    with zipfile.ZipFile(archive) as handle:
        names = set(handle.namelist())
        for name, digest in declared.items():
            if name not in names:
                raise InstallerError("package_invalid", "archive member missing: %s" % name)
            actual = hashlib.sha256(handle.read(name)).hexdigest()
            if actual != digest:
                raise InstallerError(
                    "package_invalid", "archive member digest mismatch: %s (%s != %s)" % (name, actual, digest)
                )


def extract_release(archive: Path, manifest: dict, destination: Path) -> None:
    """Extract the declared members into an empty ``releases/<build>`` tree."""
    stage = destination.parent / (".staging-%d-%d" % (manifest["build"], os.getpid()))
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive) as handle:
            for item in manifest["files"]:
                name = str(item["path"])
                _safe_member(name)
                target = stage.joinpath(*PurePosixPath(name).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(handle.read(name))
                try:
                    os.chmod(target, 0o644)
                except OSError:
                    pass
        if destination.exists():
            shutil.rmtree(destination)
        os.replace(stage, destination)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


# -- state ------------------------------------------------------------------


def read_install(install_root: Path) -> dict | None:
    try:
        return _read_json(Path(install_root) / "installation.json")
    except (OSError, ValueError):
        return None


def current_build(install_root: Path) -> int | None:
    try:
        document = _read_json(Path(install_root) / "current.json")
        return int(document["build"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def release_dir(install_root: Path, build: int) -> Path:
    return Path(install_root) / "releases" / str(int(build))


def _root_dir(data_root: Path) -> Path:
    """Root directory understood by the CLI (``<data>`` lives inside it)."""
    data = Path(data_root).resolve()
    return data.parent if data.name == "data" else data


def switch_current(install_root: Path, build: int) -> None:
    _write_json(
        Path(install_root) / "current.json",
        {"schema": INSTALL_SCHEMA, "product": "operon", "version": PRODUCT,
         "build": int(build), "switched_at": _now()},
        mode=0o644,
    )


def _bin_shims(install_root: Path) -> None:
    bin_dir = Path(install_root) / "bin"
    _ensure_dir(bin_dir, 0o755)
    try:
        launcher = (Path(install_root) / "releases" / str(current_build(install_root) or 0) / "scripts" / "host_entry.py")
    except TypeError:
        launcher = None
    if launcher and launcher.is_file():
        shutil.copyfile(launcher, bin_dir / "host_entry.py")
        try:
            os.chmod(bin_dir / "host_entry.py", 0o755)
        except OSError:
            pass
    (bin_dir / "operon").write_text(
        '#!/bin/sh\nexec python3 "$(dirname "$0")/host_entry.py" "$@"\n', encoding="utf-8")
    (bin_dir / "operon.cmd").write_text(
        '@echo off\r\npython "%~dp0host_entry.py" %*\r\n', encoding="utf-8")
    (bin_dir / "operon-host").write_text(
        '#!/bin/sh\nexec python3 "$(dirname "$0")/host_entry.py" host run "$@"\n', encoding="utf-8")
    (bin_dir / "operon-host.cmd").write_text(
        '@echo off\r\npython "%~dp0host_entry.py" host run %*\r\n', encoding="utf-8")
    for name in ("operon", "operon-host"):
        try:
            os.chmod(bin_dir / name, 0o755)
        except OSError:
            pass


def _token_record() -> dict:
    import secrets

    now = datetime.now(timezone.utc)
    return {
        "schema": BOOTSTRAP_SCHEMA,
        "token": BOOTSTRAP_PREFIX + secrets.token_hex(BOOTSTRAP_RANDOM_BYTES),
        "created_at": now.isoformat(timespec="microseconds"),
        "expires_at": datetime.fromtimestamp(now.timestamp() + BOOTSTRAP_TTL_SECONDS, timezone.utc).isoformat(timespec="microseconds"),
    }


def _init_data(data_root: Path, root_dir: Path, build: int, token_out: Path | None) -> Path:
    data = Path(data_root)
    _ensure_dir(data)
    _ensure_dir(data / "root")
    data_file = data / "data.json"
    if not data_file.is_file():
        _write_json(data_file, {"schema": DATA_SCHEMA, "build": int(build), "created_at": _now()}, mode=0o644)
    # ``<data>/root/root.json`` is the data-schema marker (model 1.1 rule 5);
    # the stable installation identity lives at ``<data>/root_id``.
    identity_file = data / "root_id"
    identity = ""
    if identity_file.is_file():
        try:
            identity = identity_file.read_text(encoding="utf-8").strip()
        except OSError:
            identity = ""
    if not identity:
        identity = hashlib.sha256(os.urandom(32)).hexdigest()
        identity_file.write_text(identity + "\n", encoding="utf-8")
    root_file = data / "root" / "root.json"
    marker = None
    if root_file.is_file():
        try:
            marker = json.loads(root_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            marker = None
    if not isinstance(marker, dict) or marker.get("schema") != DATA_SCHEMA:
        _write_json(root_file, {"schema": DATA_SCHEMA, "build": int(build),
                                "created_at": _now()}, mode=0o644)
    mode_file = data / "root" / "mode.json"
    if not mode_file.is_file():
        _write_json(mode_file, {"mode": "loopback"}, mode=0o644)
    token_path = data / "root" / "bootstrap-token"
    accounts = data / "accounts" / "accounts.json"
    if not accounts.is_file() and not token_path.exists():
        record = _token_record()
        _write_json(token_path, record)
        if token_out is not None:
            out = Path(token_out)
            _ensure_dir(out.parent)
            _write_json(out, record)
            try:
                os.chmod(out, 0o600)
            except OSError:
                pass
    return token_path


def _check_writable(path: Path) -> None:
    try:
        _ensure_dir(path)
        probe = Path(path) / (".write-probe-%d" % os.getpid())
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as error:
        raise InstallerError("target_unwritable", "cannot write to %s: %s" % (path, error), EXIT_TARGET) from error



# -- studio product ---------------------------------------------------------


def _studio_build(zip_path: Path) -> int:
    match = re.search(r"studio-0\.0\.0-(\d+)\.zip$", zip_path.name)
    if not match:
        raise InstallerError(
            "studio_invalid",
            "cannot read the studio build from file name %r" % zip_path.name,
            EXIT_USAGE,
        )
    return int(match.group(1))


def install_studio(install_root: Path, studio_zip: Path) -> dict:
    """Install the Studios static product under ``<install>/studio``.

    The bundle is the deterministic ``studio-0.0.0-<build>.zip`` produced by
    ``scripts/package_studio.py``: exactly ``index.html``, ``app.js`` and
    ``style.css`` at the archive root. The installer validates the bundle,
    records ``studio.json`` and never touches the root data directory.
    """
    install_root = Path(install_root)
    zip_path = Path(studio_zip)
    try:
        archive = zipfile.ZipFile(zip_path, "r")
    except (OSError, zipfile.BadZipFile) as error:
        raise InstallerError("studio_invalid", "cannot read studio bundle: %s" % error, EXIT_USAGE) from error
    with archive:
        names = set(archive.namelist())
        if names != set(STUDIO_MEMBERS):
            raise InstallerError(
                "studio_invalid",
                "studio bundle must contain exactly %s" % ", ".join(STUDIO_MEMBERS),
                EXIT_USAGE,
            )
        target_dir = install_root / "studio"
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
        _ensure_dir(target_dir)
        for member in STUDIO_MEMBERS:
            target = target_dir / member
            target.write_bytes(archive.read(member))
    document = {
        "schema": STUDIO_SCHEMA,
        "product": "studio",
        "version": PRODUCT,
        "build": _studio_build(zip_path),
        "entry": "index.html",
        "sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
        "path": str(target_dir),
        "installed_at": _now(),
    }
    _write_json(install_root / "studio.json", document, mode=0o644)
    return document


def read_studio(install_root: Path) -> dict | None:
    try:
        document = _read_json(Path(install_root) / "studio.json")
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None

# -- commands ---------------------------------------------------------------


def install(source: Path, install_root: Path, data_root: Path | None = None,
            bootstrap_token_out: Path | None = None,
            studio: Path | None = None) -> dict:
    manifest = read_manifest(source)
    verify_archive(source, manifest)
    install_root = Path(install_root)
    _check_writable(install_root)
    destination = release_dir(install_root, manifest["build"])
    if destination.is_dir() and (destination / "operon" / "version.py").is_file():
        pass  # same build already unpacked: reuse
    else:
        extract_release(source, manifest, destination)

    studio_document = install_studio(install_root, studio) if studio else None
    data = Path(data_root) if data_root else install_root / "data"
    root_dir = _root_dir(data)
    token_path = _init_data(data, root_dir, manifest["build"], bootstrap_token_out)
    _write_json(Path(install_root) / "installation.json", {
        "schema": INSTALL_SCHEMA, "product": "operon", "version": PRODUCT,
        "build": int(manifest["build"]), "install_root": str(install_root),
        "data_root": str(data), "root_dir": str(root_dir),
        "secrets_root": str(Path(root_dir) / "secrets"), "installed_at": _now(),
        "studio": studio_document,
    }, mode=0o644)
    switch_current(install_root, manifest["build"])
    _bin_shims(install_root)
    return {
        "action": "install", "version": PRODUCT, "build": int(manifest["build"]),
        "install_root": str(install_root), "data_root": str(data),
        "root_dir": str(root_dir), "release": str(destination), "bootstrap_token": str(token_path),
        "studio": studio_document,
    }


def _update_marker(install_root: Path) -> Path:
    return Path(install_root) / "update-state.json"


def _read_marker(install_root: Path) -> dict | None:
    try:
        document = _read_json(_update_marker(install_root))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _backup_data(data_root: Path, build: int) -> Path | None:
    """Copy the data tree to ``<data>/backup/pre-<build>`` before switching."""
    data_root = Path(data_root)
    if not data_root.is_dir():
        return None
    target = data_root / "backup" / ("pre-%d" % int(build))
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(data_root, target, ignore=shutil.ignore_patterns("backup"))
    return target


def _restore_data(data_root: Path, backup: Path) -> None:
    if not Path(backup).is_dir():
        return
    shutil.copytree(Path(backup), Path(data_root), dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("backup"))


def status(install_root: Path) -> dict:
    install_root = Path(install_root)
    marker = _read_marker(install_root)
    state = read_install(install_root) or {}
    return {
        "action": "status", "install_root": str(install_root),
        "current": current_build(install_root), "releases": list_installation(install_root)["releases"],
        "interrupted": marker is not None,
        "marker": marker,
        "rollback_available": bool(marker and marker.get("previous_build") is not None),
        "data_root": state.get("data_root"),
        "studio": read_studio(install_root),
    }


def rollback(install_root: Path) -> dict:
    """Restore ``current.json`` (and the pre-upgrade data backup) after an interrupted update."""
    install_root = Path(install_root)
    marker = _read_marker(install_root)
    if not marker:
        raise InstallerError("no_rollback", "no interrupted update at %s" % install_root, EXIT_USAGE)
    previous = marker.get("previous_build")
    restored = False
    if previous is not None and release_dir(install_root, int(previous)).is_dir():
        switch_current(install_root, int(previous))
        restored = True
    backup = marker.get("backup")
    state = read_install(install_root) or {}
    data_root = state.get("data_root")
    if backup and data_root and Path(backup).is_dir():
        try:
            _restore_data(Path(data_root), Path(backup))
        except OSError as error:
            raise InstallerError("rollback_failed", "cannot restore data backup: %s" % error) from error
    _update_marker(install_root).unlink(missing_ok=True)
    target = marker.get("target_build")
    if target is not None and int(target) != previous:
        staged = release_dir(install_root, int(target))
        if staged.is_dir():
            shutil.rmtree(staged, ignore_errors=True)
    _bin_shims(install_root)
    return {"action": "rollback", "install_root": str(install_root),
            "current": current_build(install_root), "restored_release": restored,
            "previous_build": previous, "data_root": data_root}


def update(source: Path, install_root: Path, studio: Path | None = None) -> dict:
    manifest = read_manifest(source)
    verify_archive(source, manifest)
    install_root = Path(install_root)
    previous = current_build(install_root)
    if previous is None:
        raise InstallerError("not_installed", "no installation at %s; run install first" % install_root, EXIT_TARGET)
    if _read_marker(install_root):
        raise InstallerError(
            "update_in_progress",
            "an interrupted update is pending at %s; run rollback or update --status first" % install_root,
            EXIT_USAGE,
        )
    if int(manifest["build"]) <= previous:
        raise InstallerError(
            "update_downgrade",
            "package build %d is not newer than installed build %d" % (manifest["build"], previous),
            EXIT_USAGE,
        )
    install = read_install(install_root) or {}
    data_root = install.get("data_root")
    destination = release_dir(install_root, manifest["build"])
    marker = {
        "schema": UPDATE_STATE_SCHEMA, "stage": "staging",
        "target_build": int(manifest["build"]), "previous_build": previous,
        "backup": None, "started_at": _now(),
    }
    _write_json(_update_marker(install_root), marker, mode=0o644)
    backup_path = None
    try:
        extract_release(source, manifest, destination)
        if data_root:
            backup_path = _backup_data(Path(data_root), manifest["build"])
        marker["stage"] = "switching"
        marker["backup"] = str(backup_path) if backup_path else None
        _write_json(_update_marker(install_root), marker, mode=0o644)
        switch_current(install_root, manifest["build"])
        _bin_shims(install_root)
    except BaseException:
        # Any failure after the marker exists leaves a recoverable state.
        try:
            if current_build(install_root) != previous:
                switch_current(install_root, previous)
            if backup_path:
                _restore_data(Path(data_root), backup_path)
            _update_marker(install_root).unlink(missing_ok=True)
        except OSError:
            pass  # marker survives: status reports it and rollback can retry
        raise
    studio_document = install_studio(install_root, studio) if studio else read_studio(install_root)
    pruned = _prune_releases(install_root, keep=2)
    _update_marker(install_root).unlink(missing_ok=True)
    return {"action": "update", "version": PRODUCT, "build": int(manifest["build"]),
            "previous_build": previous, "pruned": pruned, "install_root": str(install_root),
            "backup": str(backup_path) if backup_path else None,
            "studio": studio_document}


def _prune_releases(install_root: Path, keep: int = 2) -> list[str]:
    releases = Path(install_root) / "releases"
    if not releases.is_dir():
        return []
    current = current_build(install_root)
    ordered = sorted((int(item.name) for item in releases.iterdir() if item.is_dir() and item.name.isdigit()), reverse=True)
    removed = []
    for index, build in enumerate(ordered):
        if build == current or index < keep:
            continue
        shutil.rmtree(releases / str(build), ignore_errors=True)
        removed.append(str(build))
    return removed


def uninstall(install_root: Path, *, purge_data: bool = False, confirmed: bool = False) -> dict:
    if not confirmed:
        raise InstallerError("confirmation_required", "uninstall requires --yes", EXIT_USAGE)
    install_root = Path(install_root)
    state = read_install(install_root)
    if state is None:
        raise InstallerError("not_installed", "no installation at %s" % install_root, EXIT_TARGET)
    data = Path(state.get("data_root") or install_root / "data")
    runs = data / "runs"
    if purge_data and runs.is_dir() and any(runs.iterdir()):
        raise InstallerError("runs_present", "refusing to purge data while runs/ is not empty", EXIT_USAGE)
    delegated = _delegate_uninstall(install_root, state)
    releases = install_root / "releases"
    if releases.is_dir():
        shutil.rmtree(releases, ignore_errors=True)
    for name in ("current.json", "installation.json"):
        target = install_root / name
        if target.exists():
            target.unlink()
    studio_dir = install_root / "studio"
    if studio_dir.is_dir():
        shutil.rmtree(studio_dir, ignore_errors=True)
    (install_root / "studio.json").unlink(missing_ok=True)
    bin_dir = install_root / "bin"
    if bin_dir.is_dir():
        shutil.rmtree(bin_dir, ignore_errors=True)
    if purge_data:
        shutil.rmtree(data, ignore_errors=True)
        shutil.rmtree(Path(state.get("secrets_root") or install_root / "secrets"), ignore_errors=True)
    return {"action": "uninstall", "install_root": str(install_root),
            "purged_data": bool(purge_data), "delegated": delegated}


def _delegate_uninstall(install_root: Path, state: dict) -> bool:
    """Ask the application's own ``root uninstall`` to do the semantic work."""
    entry = Path(install_root) / "bin" / "host_entry.py"
    if not entry.is_file():
        return False
    command = [executable_python(), str(entry), "root", "uninstall", "--yes"]
    env = dict(os.environ)
    env["OPERON_ROOT"] = str(state.get("root_dir") or install_root)
    env["PYTHONPATH"] = str(release_dir(install_root, int(state.get("build") or 0)))
    try:
        result = subprocess_run(command, env)
    except OSError:
        return False
    return result == 0


def subprocess_run(command, env) -> int:
    import subprocess

    try:
        completed = subprocess.run(command, env=env, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return EXIT_FAIL
    return int(completed.returncode)


def list_installation(install_root: Path) -> dict:
    install_root = Path(install_root)
    state = read_install(install_root) or {}
    releases = []
    directory = install_root / "releases"
    if directory.is_dir():
        releases = sorted((int(item.name) for item in directory.iterdir() if item.is_dir() and item.name.isdigit()))
    return {"install_root": str(install_root), "current": current_build(install_root),
            "releases": releases, "data_root": state.get("data_root"),
            "root_dir": state.get("root_dir"), "installed": state is not None,
            "studio": read_studio(install_root)}


def prune_versions(root, kept) -> list[str]:
    """Legacy shim: 0.0.0 never deletes an installed tree implicitly."""
    return []


# -- CLI --------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="install_server.py", description="Operon 0.0.0 installer")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(command, **extra):
        command.add_argument("--install-root", default=None)
        command.add_argument("--silent", action="store_true")
        return command

    install_cmd = common(sub.add_parser("install"))
    install_cmd.add_argument("--source", required=True)
    install_cmd.add_argument("--data-root", default=None)
    install_cmd.add_argument("--bootstrap-token-out", default=None)
    install_cmd.add_argument("--studio", default=None)

    update_cmd = common(sub.add_parser("update"))
    update_cmd.add_argument("--source", required=True)
    update_cmd.add_argument("--studio", default=None)

    remove_cmd = common(sub.add_parser("uninstall"))
    remove_cmd.add_argument("--yes", action="store_true")
    remove_cmd.add_argument("--purge-data", action="store_true")
    remove_cmd.add_argument("--keep-data", action="store_true")

    common(sub.add_parser("list"))
    common(sub.add_parser("status"))
    common(sub.add_parser("rollback"))
    return parser


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    install_root = Path(args.install_root) if args.install_root else default_install_root()
    silent = bool(getattr(args, "silent", False))
    try:
        if args.command == "install":
            report = install(Path(args.source), install_root,
                             Path(args.data_root) if args.data_root else None,
                             Path(args.bootstrap_token_out) if args.bootstrap_token_out else None,
                             Path(args.studio) if args.studio else None)
            if not silent:
                print("installed operon %s build %d at %s" % (report["version"], report["build"], report["install_root"]))
                print("data: %s" % report["data_root"])
                print("bootstrap token: %s" % report["bootstrap_token"])
                if report.get("studio"):
                    print("studio: build %d at %s" % (report["studio"]["build"], report["studio"]["path"]))
            return EXIT_OK
        if args.command == "update":
            report = update(Path(args.source), install_root,
                            Path(args.studio) if args.studio else None)
            if not silent:
                print("updated operon to build %d (from %d) at %s"
                      % (report["build"], report["previous_build"], report["install_root"]))
                if report.get("studio"):
                    print("studio: build %d" % report["studio"]["build"])
            return EXIT_OK
        if args.command == "uninstall":
            report = uninstall(install_root, purge_data=bool(args.purge_data), confirmed=bool(args.yes))
            if not silent:
                print("uninstalled operon from %s%s"
                      % (report["install_root"], " (data purged)" if report["purged_data"] else " (data kept)"))
            return EXIT_OK
        if args.command == "status":
            report = status(install_root)
            print(json.dumps(report, indent=2, sort_keys=True))
            return EXIT_OK
        if args.command == "rollback":
            report = rollback(install_root)
            if not silent:
                print("rolled back to build %d at %s" % (report["current"] or -1, report["install_root"]))
            return EXIT_OK
        if args.command == "list":
            report = list_installation(install_root)
            if not silent:
                print(json.dumps(report, indent=2, sort_keys=True))
            return EXIT_OK
    except InstallerError as error:
        if not silent:
            print("error: %s: %s" % (error.code, error), file=sys.stderr)
        return error.exit_code
    return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
