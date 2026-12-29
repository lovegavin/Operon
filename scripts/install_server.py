"""Install, update and uninstall an Operon 1.0.1 release.

``install --source ZIP --install-root PATH`` unpacks the deterministic release
archive into ``<install>/releases/<build>/``, writes ``current.json``, prepares
``<data>`` (``data/1``), mints a one-time bootstrap token and creates the
launcher shims in ``<install>/bin``.

Layout::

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
import shlex
import shutil
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

PRODUCT = "1.0.1"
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


def _unique_fields(pairs):
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError("duplicate release field")
    return doc


def read_manifest(archive: Path) -> dict:
    """Verify application identity independently of any execution parameters."""
    archive = Path(archive)
    if not archive.is_file():
        raise InstallerError("package_missing", "release archive not found: %s" % archive, EXIT_USAGE)
    try:
        with zipfile.ZipFile(archive) as handle:
            document = json.loads(handle.read("release.json").decode("utf-8"), object_pairs_hook=_unique_fields)
    except (KeyError, ValueError, RecursionError, zipfile.BadZipFile) as error:
        raise InstallerError("package_invalid", "release archive has no valid release.json") from error
    fields = {"schema", "product", "version", "build", "data_schema", "entry", "built_at", "files"}
    if (not isinstance(document, dict) or document.keys() != fields
            or document["schema"] != RELEASE_SCHEMA or document["data_schema"] != DATA_SCHEMA
            or document["product"] != "operon" or document["version"] != PRODUCT
            or type(document["build"]) is not int or document["build"] < 0
            or document["entry"] != "scripts/host_entry.py" or not isinstance(document["built_at"], str)
            or not isinstance(document["files"], list)):
        raise InstallerError("package_invalid", "unexpected release manifest or product identity")
    return document


def _safe_member(name: str) -> PurePosixPath:
    if (not isinstance(name, str) or name.startswith("/") or "\\" in name or ":" in name
            or any(part in _SKIP_NAMES or part.endswith((" ", ".")) for part in name.split("/"))):
        raise InstallerError("package_invalid", "invalid archive member name")
    return PurePosixPath(name)


def verify_archive(archive: Path, manifest: dict) -> None:
    """Require the same application files and digests at release check and install."""
    declared = {}
    for item in manifest["files"]:
        if (not isinstance(item, dict) or item.keys() != {"path", "sha256", "mode"}
                or item["mode"] not in ("0644", "0755") or not isinstance(item["sha256"], str)
                or not re.fullmatch("[0-9a-f]{64}", item["sha256"])):
            raise InstallerError("package_invalid", "release.json file entry is malformed")
        name = _safe_member(item["path"]).as_posix()
        if name in declared or name == "release.json":
            raise InstallerError("package_invalid", "duplicate release member")
        declared[name] = item["sha256"]
    required = {manifest["entry"], "operon/capsules/interpreter.py", "operon/capsules/frozen.py",
                "operon/capsules/sources.py", "operon/analysis_catalog.py",
                "operon/backup_files.py", "scripts/install_server.py", "operon/analysis.py",
                "operon/__init__.py", "operon/__build__.py", "operon/_version.txt", "operon/graphs/bindings.py",
                "operon/table_wheel.py", "operon/table_data.py", "operon/analysis_files.py",
                "scripts/portable_tables.py", "scripts/tables_entry.py"}
    if not required <= declared.keys():
        raise InstallerError("package_invalid", "missing application components")
    try:
        with zipfile.ZipFile(archive) as handle:
            names = handle.namelist()
            if set(names) != declared.keys() | {"release.json"} or len(set(names)) != len(names):
                raise InstallerError("package_invalid", "release members differ from the manifest")
            for name, digest in declared.items():
                if hashlib.sha256(handle.read(name)).hexdigest() != digest:
                    raise InstallerError("package_invalid", "archive member digest mismatch: %s" % name)
    except (KeyError, zipfile.BadZipFile) as error:
        raise InstallerError("package_invalid", "invalid release archive") from error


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


def _tables_shim(root: Path, launcher: Path, windows: bool) -> None:
    """Keep table maintenance separate from the user command catalog."""
    directory = root / "bin"

    def publish(name: str, content: bytes) -> None:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as staged:
            staged.write(content)
        temporary = Path(staged.name)
        try:
            temporary.chmod(0o755)
            os.replace(temporary, directory / name)
        finally:
            temporary.unlink(missing_ok=True)

    publish("tables_entry.py", launcher.with_name("tables_entry.py").read_bytes())
    # An archive installed without a bundled runtime uses its installing Python,
    # independent of PATH and of the current directory at maintenance time.
    installed_python = Path(sys.executable).absolute()
    if windows:
        python = (r"%~dp0..\python\python.exe" if (root / "python/python.exe").is_file()
                  else str(installed_python).replace("%", "%%"))
        command = "@echo off\r\nsetlocal DisableDelayedExpansion\r\n"
        if not python.isascii():
            # A .cmd file is decoded by the active console, which may differ
            # from the installer's OEM page. Only the path line needs UTF-8.
            command += (
                'set "OPERON_PAGE="\r\n'
                'for /f "tokens=2 delims=:" %%p in (\'chcp\') do set "OPERON_PAGE=%%p"\r\n'
                'if not defined OPERON_PAGE exit /b 2\r\n'
                'chcp 65001 >nul || exit /b 2\r\n'
                f'set "OPERON_TABLES_PY={python}"\r\n'
                'chcp %OPERON_PAGE% >nul || exit /b 2\r\n'
            )
            python = "%OPERON_TABLES_PY%"
        command += f'"{python}" -I -S -B -X utf8 "%~dp0tables_entry.py" %*\r\n'
        publish("tables.cmd", command.encode("utf-8"))
    else:
        python = ('"$here/../python/bin/python3"' if (root / "python/bin/python3").is_file()
                  else shlex.quote(str(installed_python)))
        command = ('#!/bin/sh\nset -eu\n'
                   'here="$(CDPATH= cd -- "${0%/*}" && pwd -P)"\n'
                   f'exec {python} -I -S -B -X utf8 "$here/tables_entry.py" "$@"\n')
        publish("tables", command.encode("utf-8"))


def _bin_shims(install_root: Path, *, windows: bool | None = None) -> None:
    """Write only the launcher shims for this platform.

    Windows installs get ``.cmd`` launchers only; POSIX installs get shell
    launchers only.  Files for the other platform are removed so upgraded
    roots do not keep foreign shell scripts.
    """
    install_root = Path(install_root)
    if windows is None:
        windows = os.name == "nt"
    bin_dir = install_root / "bin"
    _ensure_dir(bin_dir, 0o755)
    try:
        launcher = install_root / "releases" / str(current_build(install_root) or 0) / "scripts" / "host_entry.py"
    except TypeError:
        launcher = None
    if launcher and launcher.is_file():
        shutil.copyfile(launcher, bin_dir / "host_entry.py")
        try:
            os.chmod(bin_dir / "host_entry.py", 0o755)
        except OSError:
            pass
        _tables_shim(install_root, launcher, windows)
    posix_launchers = (bin_dir / "operon", bin_dir / "operon-host", bin_dir / "tables")
    windows_launchers = (bin_dir / "operon.cmd", bin_dir / "operon-host.cmd", bin_dir / "tables.cmd")
    uninstall_sh = install_root / "uninstall.sh"
    if windows:
        (bin_dir / "operon.cmd").write_text(
            '@echo off\r\n'
            'set "OPERON_PY=%~dp0..\\python\\python.exe"\r\n'
            'if not exist "%OPERON_PY%" set "OPERON_PY=python"\r\n'
            '"%OPERON_PY%" "%~dp0host_entry.py" %*\r\n',
            encoding="utf-8", newline="",
        )
        (bin_dir / "operon-host.cmd").write_text(
            '@echo off\r\n'
            'set "OPERON_PY=%~dp0..\\python\\python.exe"\r\n'
            'if not exist "%OPERON_PY%" set "OPERON_PY=python"\r\n'
            '"%OPERON_PY%" "%~dp0host_entry.py" host run %*\r\n',
            encoding="utf-8", newline="",
        )
        for path in (*posix_launchers, uninstall_sh):
            path.unlink(missing_ok=True)
    else:
        (bin_dir / "operon").write_text(
            '#!/bin/sh\n'
            'here="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\n'
            'py="$here/../python/bin/python3"\n'
            'if [ -x "$py" ]; then exec "$py" "$here/host_entry.py" "$@"; fi\n'
            'exec python3 "$here/host_entry.py" "$@"\n',
            encoding="utf-8", newline="",
        )
        (bin_dir / "operon-host").write_text(
            '#!/bin/sh\n'
            'here="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\n'
            'py="$here/../python/bin/python3"\n'
            'if [ -x "$py" ]; then exec "$py" "$here/host_entry.py" host run "$@"; fi\n'
            'exec python3 "$here/host_entry.py" host run "$@"\n',
            encoding="utf-8", newline="",
        )
        for path in posix_launchers:
            try:
                os.chmod(path, 0o755)
            except OSError:
                pass
        uninstall_sh.write_text(
            '#!/bin/sh\n'
            'set -eu\n'
            'here="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\n'
            'py="$here/python/bin/python3"\n'
            'if [ ! -x "$py" ]; then py=python3; fi\n'
            'exec "$py" "$here/bin/install_server.py" uninstall --install-root "$here" "$@"\n',
            encoding="utf-8", newline="",
        )
        try:
            os.chmod(uninstall_sh, 0o755)
        except OSError:
            pass
        for path in windows_launchers:
            path.unlink(missing_ok=True)
    current = current_build(install_root)
    if current:
        installer = install_root / "releases" / str(current) / "scripts" / "install_server.py"
        if installer.is_file():
            # Keep the standalone updater's filter next to the updater itself.
            helper = installer.parents[1] / "operon" / "backup_files.py"
            if helper.is_file():
                shutil.copyfile(helper, bin_dir / "operon_backup_files.py")
            shutil.copyfile(installer, bin_dir / "install_server.py")
            try:
                os.chmod(bin_dir / "install_server.py", 0o755)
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


# -- installation-root protection ------------------------------------------

def _windows_administrator() -> bool:
    """True when this process has an elevated Windows administrator token."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _require_windows_administrator(action: str) -> None:
    if not _windows_administrator():
        raise InstallerError(
            "administrator_required",
            "%s requires an elevated Windows administrator" % action,
            EXIT_USAGE,
        )


def _windows_sid() -> str:
    """SID of the account running the installer (the owning OS user)."""
    import csv
    import io
    import subprocess
    completed = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"],
        capture_output=True, text=True, errors="replace",
    )
    if completed.returncode != 0:
        raise InstallerError("install_permissions_failed", "cannot read current Windows user SID", EXIT_FAIL)
    row = next(csv.reader(io.StringIO(completed.stdout.strip())), None)
    if not row or not row[-1].startswith("S-"):
        raise InstallerError("install_permissions_failed", "cannot parse current Windows user SID", EXIT_FAIL)
    return row[-1]


def _icacls(*arguments: str) -> None:
    import subprocess
    completed = subprocess.run(["icacls", *arguments], capture_output=True, text=True, errors="replace")
    if completed.returncode != 0:
        raise InstallerError(
            "install_permissions_failed",
            "cannot set installation permissions: " + (completed.stdout + completed.stderr).strip(),
            EXIT_FAIL,
        )


def _harden_windows_install_root(install_root: Path, data_root: Path,
                                 secrets_root: Path | None = None) -> None:
    """Make the installed program tree administrator-owned/read-only.

    Only installed product code is protected from direct filesystem changes.
    Application state is different: UI, CLI, MCP and HTTP all run with the
    normal (non-elevated) installing-user token, so both ``data`` and
    ``secrets`` must stay fully controllable by that account.  In particular
    session-key creation/rotation must never require Windows elevation.
    """
    if os.name != "nt":
        return
    root = Path(install_root).resolve()
    data = Path(data_root).resolve()
    secrets = Path(secrets_root).resolve() if secrets_root is not None else (root / "secrets")
    admin = "*S-1-5-32-544"
    system = "*S-1-5-18"
    users = "*S-1-5-32-545"
    _icacls(
        str(root), "/inheritance:r", "/grant:r",
        admin + ":(OI)(CI)F",
        system + ":(OI)(CI)F",
        users + ":(OI)(CI)RX",
    )
    _icacls(str(root), "/setowner", admin)
    for entry in list(root.iterdir()):
        _icacls(str(entry), "/reset", "/T", "/C", "/Q")
    # State trees are ordinary application data and intentionally exempt from
    # the read-only program-file boundary.  No DELETE deny: app operations may
    # create, rewrite, rotate and clear their own state using the normal token.
    sid = "*" + _windows_sid()
    for state_dir in (data, secrets):
        if not state_dir.is_dir():
            _ensure_dir(state_dir)
        _icacls(str(state_dir), "/grant", sid + ":(OI)(CI)F")


def _posix_state_owner(data_root: Path) -> tuple[int, int]:
    """UID/GID of the unprivileged account that owns mutable root state."""
    try:
        status = os.stat(data_root)
        if status.st_uid != 0:
            return int(status.st_uid), int(status.st_gid)
    except OSError:
        pass
    sudo_uid = os.environ.get("SUDO_UID", "")
    sudo_gid = os.environ.get("SUDO_GID", "")
    if sudo_uid.isdigit():
        return int(sudo_uid), int(sudo_gid) if sudo_gid.isdigit() else int(sudo_uid)
    return os.getuid(), os.getgid()


def _posix_chown_tree(root: Path, uid: int, gid: int) -> None:
    for directory, directories, files in os.walk(root):
        os.chown(directory, uid, gid)
        for name in directories:
            os.chown(os.path.join(directory, name), uid, gid, follow_symlinks=False)
        for name in files:
            os.chown(os.path.join(directory, name), uid, gid, follow_symlinks=False)


def _harden_posix_install_root(install_root: Path, data_root: Path,
                               secrets_root: Path | None = None) -> None:
    """Protect program files only when installation was started via root/sudo.

    * Run as an ordinary user: this is a no-op. Files stay user-owned and the
      user can directly manage them (normal filesystem permissions).
    * Run as root (typically ``sudo install.sh``): the program tree becomes
      root-owned/read-only; data and secrets are chowned to the invoking
      account (SUDO_UID/SUDO_GID) so the application still runs normally.
    """
    if os.name == "nt" or os.geteuid() != 0:
        return
    import stat as _stat
    root = Path(install_root).resolve()
    data = Path(data_root).resolve()
    secrets = Path(secrets_root).resolve() if secrets_root is not None else (root / "secrets")
    for state_dir in (data, secrets):
        if not state_dir.is_dir():
            _ensure_dir(state_dir)
    uid, gid = _posix_state_owner(data)
    for state_dir in (data, secrets):
        _posix_chown_tree(state_dir, uid, gid)
        for directory, _, files in os.walk(state_dir):
            os.chmod(directory, 0o700)
            for name in files:
                path = os.path.join(directory, name)
                if os.path.islink(path):
                    continue
                os.chmod(path, 0o700 if os.stat(path).st_mode & 0o111 else 0o600)
    state_paths = {data, secrets}
    for directory, directories, files in os.walk(root):
        here = Path(directory)
        directories[:] = [name for name in directories if (here / name).resolve() not in state_paths]
        os.chown(directory, 0, 0)
        os.chmod(directory, 0o555)
        for name in files:
            path = os.path.join(directory, name)
            os.chown(path, 0, 0, follow_symlinks=False)
            if os.path.islink(path):
                continue
            mode = os.stat(path).st_mode
            os.chmod(path, 0o555 if mode & _stat.S_IXUSR else 0o444)


def _studio_build(zip_path: Path) -> int:
    match = re.search(r"studio-%s-(\d+)\.zip$" % re.escape(PRODUCT), zip_path.name)
    if not match:
        raise InstallerError(
            "studio_invalid",
            "cannot read the studio build from file name %r" % zip_path.name,
            EXIT_USAGE,
        )
    return int(match.group(1))


def install_studio(install_root: Path, studio_zip: Path) -> dict:
    """Install the Studios static product under ``<install>/studio``.

    The bundle is the deterministic ``studio-1.0.1-<build>.zip`` produced by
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

def _copy_bundled_tree(source: Path, target: Path, label: str) -> None:
    """Copy a bundled runtime/docs tree into the installation root."""
    src = Path(source)
    if not src.is_dir():
        raise InstallerError("bundle_invalid", "%s directory is missing: %s" % (label, src), EXIT_USAGE)
    dest = Path(target)
    if dest.is_symlink() or dest.is_file():
        dest.unlink()
    elif dest.is_dir():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, symlinks=True)


# -- commands ---------------------------------------------------------------


def install(source: Path, install_root: Path, data_root: Path | None = None,
            bootstrap_token_out: Path | None = None,
            studio: Path | None = None,
            runtime: Path | None = None,
            docs: Path | None = None) -> dict:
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
    runtime_document = None
    if runtime is not None:
        runtime_dir = Path(install_root) / "python"
        _copy_bundled_tree(runtime, runtime_dir, "Python runtime")
        runtime_document = {"path": str(runtime_dir), "bundled": True}
    if docs is not None:
        _copy_bundled_tree(docs, Path(install_root) / "docs", "documentation")
    install_root = Path(install_root).resolve()
    data = Path(data_root).resolve() if data_root else install_root / "data"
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
    _harden_windows_install_root(install_root, data, Path(root_dir) / "secrets")
    _harden_posix_install_root(install_root, data, Path(root_dir) / "secrets")
    return {
        "action": "install", "version": PRODUCT, "build": int(manifest["build"]),
        "install_root": str(install_root), "data_root": str(data),
        "root_dir": str(root_dir), "release": str(destination), "bootstrap_token": str(token_path),
        "studio": studio_document, "runtime": runtime_document,
    }


def _current_release(install_root: Path) -> Path:
    """The installed release tree for the current build."""
    install_root = Path(install_root)
    build = current_build(install_root)
    if build is None:
        raise InstallerError(
            "not_installed", "no installed release at %s" % install_root, EXIT_FAIL
        )
    return release_dir(install_root, build)


def create_admin(install_root: Path, username: str, password: str,
                 role: str = "owner") -> dict:
    """Create the first account with a password the user chose.

    ``install`` mints a one-time bootstrap token; the desktop installer never
    shows it.  This creates the owner directly with the password from the setup
    form and then deletes the unused token, so no one-time credential stays on
    disk.
    """
    install_root = Path(install_root)
    state = read_install(install_root) or {}
    release = _current_release(install_root)
    data_root = Path(state.get("data_root") or (install_root / "data"))
    secrets_root = Path(state.get("secrets_root") or (data_root / "secrets"))
    if len(password or "") < 8:
        raise InstallerError(
            "password_invalid",
            "the %s password needs 8 characters or more" % role,
            EXIT_USAGE,
        )
    sys.path.insert(0, str(release))
    try:
        from operon.accounts import Accounts, AccountsError
    except ImportError as error:  # pragma: no cover - broken release tree
        raise InstallerError(
            "release_unusable", "cannot import operon.accounts: %s" % error
        ) from error
    finally:
        sys.path.pop(0)
    accounts = Accounts(data_root, secrets_root)
    try:
        result = accounts.create(username, role=role, password=password)
    except AccountsError as error:
        raise InstallerError(
            "account_create_failed", "%s: %s" % (error.code, error), EXIT_FAIL
        ) from error
    token = data_root / "root" / "bootstrap-token"
    removed = False
    if token.exists():
        token.unlink()
        removed = True
    return {
        "action": "create-admin",
        "account": result["account"],
        "bootstrap_token_removed": removed,
    }


def _owner_account_exists(install_root: Path) -> bool:
    """True when this root already has an accounts file (for example an upgrade)."""
    state = read_install(install_root) or {}
    data_root = Path(state.get("data_root") or (Path(install_root) / "data"))
    return (data_root / "accounts" / "accounts.json").is_file()


def _prompt_admin_credentials() -> tuple[str, str]:
    """Ask a terminal user for the first owner account during installation.

    Linux's install.sh calls this for an interactive install so it behaves like
    the Windows Setup wizard: the owner password is chosen by the user and the
    one-time bootstrap token is consumed immediately.
    """
    import getpass

    print("Set up the owner of this Operon root. The default username is admin.")
    print("Only add an administrator later if you want to delegate maintenance.")
    while True:
        try:
            username = input("Owner username [admin]: ").strip() or "admin"
            break
        except (EOFError, KeyboardInterrupt):
            print("", file=sys.stderr)
            raise InstallerError(
                "interactive_admin_cancelled",
                "owner account setup was cancelled",
                EXIT_USAGE,
            )

    while True:
        try:
            password = getpass.getpass("Owner password (at least 8 characters): ")
            if len(password) < 8:
                print("The password needs 8 characters or more.")
                continue
            confirm = getpass.getpass("Confirm owner password: ")
            if password != confirm:
                print("The passwords do not match.")
                continue
            return username, password
        except (EOFError, KeyboardInterrupt):
            print("", file=sys.stderr)
            raise InstallerError(
                "interactive_admin_cancelled",
                "owner account setup was cancelled",
                EXIT_USAGE,
            )


def _update_marker(install_root: Path) -> Path:
    return Path(install_root) / "update-state.json"


def _read_marker(install_root: Path) -> dict | None:
    try:
        document = _read_json(_update_marker(install_root))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _backup_helper():
    # Resolve against this installer, never a candidate release or a mutable data directory.
    import importlib.util

    here = Path(__file__).resolve().parent
    source = (here / "operon_backup_files.py" if here.name == "bin"
              else here.parent / "operon" / "backup_files.py")
    if source.is_symlink() or not source.is_file():
        raise InstallerError("backup_unavailable", "Installer backup component is missing")
    spec = importlib.util.spec_from_file_location("_operon_backup_files", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _backup_data(data_root: Path, build: int, *, secrets_root=None) -> Path | None:
    """Keep a rollback snapshot without collecting active credentials."""
    import tempfile

    data_root = Path(data_root)
    if not data_root.is_dir():
        return None
    helper = _backup_helper()
    try:
        helper.directory(data_root)
        copier = helper.Copy(data_root, secrets=secrets_root, operational=True)
        parent = data_root / "backup"
        target = parent / ("pre-%d" % int(build))
        copier.check_location(target)
        parent.mkdir(mode=0o700, exist_ok=True)
        helper.directory(parent)
        if target.exists():
            helper.directory(target)
        # A retry must not erase the previous snapshot while a copy is incomplete.
        with tempfile.TemporaryDirectory(dir=parent, prefix=".pre-") as stage:
            staged = Path(stage) / "data"
            staged.mkdir(mode=0o700)
            for relative in copier.files(data_root, staged):
                copier.copy(data_root, staged, relative)
            # Keep the older copy outside automatic cleanup if both renames fail.
            previous = Path(stage + ".previous")
            if target.exists():
                target.rename(previous)
            try:
                staged.rename(target)
            except OSError:
                if previous.exists():
                    previous.rename(target)
                raise
            if previous.exists():
                shutil.rmtree(previous)
    except (OSError, ValueError) as error:
        raise InstallerError("backup_failed", "Cannot safely snapshot installer data") from error
    return target


def _restore_data(data_root: Path, backup: Path, *, secrets_root=None) -> None:
    """Rollback never reinstates an old sign-in or replaces current account credentials."""
    helper = _backup_helper()
    data_root, backup = Path(data_root), Path(backup)
    try:
        helper.directory(data_root)
        helper.directory(data_root / "backup")
        helper.directory(backup)
        if backup.resolve().parent != (data_root / "backup").resolve() or not re.fullmatch(r"pre-[0-9]+", backup.name):
            raise OSError("Unexpected rollback source")
        copier = helper.Copy(data_root, secrets=secrets_root, operational=True)
        copier.check_location(backup)
        for relative in copier.files(backup, data_root):
            copier.copy(backup, data_root, relative, preserve_current=True)
    except ValueError as error:
        raise OSError("Invalid rollback snapshot") from error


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
    target = marker.get("target_build")
    if previous is None or not release_dir(install_root, int(previous)).is_dir():
        raise InstallerError("rollback_failed", "Previous release unavailable")
    backup = marker.get("backup")
    state = read_install(install_root) or {}
    data_root = state.get("data_root")
    if backup:
        if not data_root or Path(backup).name != "pre-%s" % target:
            raise InstallerError("rollback_failed", "Unexpected rollback data location")
        try:
            _restore_data(Path(data_root), Path(backup), secrets_root=state.get("secrets_root"))
        except OSError as error:
            raise InstallerError("rollback_failed", "Cannot restore data backup") from error
    switch_current(install_root, int(previous))
    _update_marker(install_root).unlink(missing_ok=True)
    if target is not None and int(target) != previous:
        staged = release_dir(install_root, int(target))
        if staged.is_dir():
            shutil.rmtree(staged, ignore_errors=True)
    _bin_shims(install_root)
    _harden_posix_install_root(
        install_root,
        Path(state.get("data_root") or install_root / "data"),
        Path(state.get("secrets_root") or install_root / "secrets"),
    )
    return {"action": "rollback", "install_root": str(install_root),
            "current": current_build(install_root), "restored_release": True,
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
            backup_path = _backup_data(Path(data_root), manifest["build"], secrets_root=install.get("secrets_root"))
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
                _restore_data(Path(data_root), backup_path, secrets_root=install.get("secrets_root"))
            _update_marker(install_root).unlink(missing_ok=True)
        except OSError:
            pass  # marker survives: status reports it and rollback can retry
        raise
    studio_document = install_studio(install_root, studio) if studio else read_studio(install_root)
    pruned = _prune_releases(install_root, keep=2)
    _update_marker(install_root).unlink(missing_ok=True)
    _harden_posix_install_root(
        install_root,
        Path(data_root) if data_root else install_root / "data",
        Path(install.get("secrets_root") or install_root / "secrets"),
    )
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



def _verify_uninstall_admin(install_root: Path, state: dict, username: str, password: str) -> dict:
    """Require an active owner/admin account before anything is removed.

    Exit codes match scripts/uninstall_auth.py: 10 bad credentials, 11 disabled,
    12 locked, 13 not an admin, 2 verification unavailable.
    """
    release = _current_release(install_root)
    added = str(release) not in sys.path
    if added:
        sys.path.insert(0, str(release))
    try:
        from operon import paths
        from operon.accounts import Accounts, AccountsError
        root = Path(state.get("root_dir") or install_root)
        accounts = Accounts(paths.data_dir(root), paths.secrets_dir(root))
        try:
            account = accounts.verify_password(username, password)
        except AccountsError as error:
            code = 10
            if error.code == "account_disabled":
                code = 11
            elif error.code == "account_locked":
                code = 12
            raise InstallerError("uninstall_admin_auth_failed", str(error), code) from error
        if str(account.get("role") or "") not in ("owner", "admin"):
            raise InstallerError("uninstall_admin_required", "account is not a root administrator", 13)
        return account
    except InstallerError:
        raise
    except Exception as error:
        raise InstallerError("uninstall_auth_unavailable", "cannot verify root administrator: %s" % error, 2) from error
    finally:
        if added:
            try:
                sys.path.remove(str(release))
            except ValueError:
                pass


def uninstall(install_root: Path, *, purge_data: bool = False, confirmed: bool = False,
              username: str | None = None, password: str | None = None) -> dict:
    _require_windows_administrator("uninstall")
    if not confirmed:
        raise InstallerError("confirmation_required", "uninstall requires --yes", EXIT_USAGE)
    install_root = Path(install_root)
    state = read_install(install_root)
    if state is None:
        raise InstallerError("not_installed", "no installation at %s" % install_root, EXIT_TARGET)
    if (os.name != "nt" and os.geteuid() != 0 and install_root.is_dir()
            and not os.access(install_root, os.W_OK)):
        raise InstallerError(
            "administrator_required",
            "this root was installed by an administrator; rerun uninstall with sudo",
            EXIT_USAGE,
        )
    if not username or not password:
        raise InstallerError(
            "uninstall_admin_required",
            "uninstall requires a root administrator login: pass --username NAME --password-stdin",
            EXIT_USAGE,
        )
    _verify_uninstall_admin(install_root, state, str(username), str(password))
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
    (install_root / "uninstall.sh").unlink(missing_ok=True)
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
    """Legacy shim: 1.0.1 never deletes an installed tree implicitly."""
    return []


# -- CLI --------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="install_server.py", description="Operon 1.0.1 installer")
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
    install_cmd.add_argument("--runtime", default=None,
                             help="bundled portable Python runtime directory (installed as <root>/python)")
    install_cmd.add_argument("--docs", default=None,
                             help="bundled documentation directory (installed as <root>/docs)")
    install_cmd.add_argument("--admin-user", default=None,
                             help="owner username (default: admin) when setting a password during installation")
    install_cmd.add_argument("--admin-password-stdin", action="store_true",
                             help="read the owner password from stdin and create the owner account")
    install_cmd.add_argument("--interactive-admin", action="store_true",
                             help="prompt on a terminal for the owner username and password")

    admin_cmd = common(sub.add_parser("create-admin"))
    admin_cmd.add_argument("--user", default="admin", help="username (default: admin)")
    admin_cmd.add_argument("--role", default="owner", choices=("owner", "admin"),
                           help="owner (default) or admin for delegated maintenance")
    admin_cmd.add_argument(
        "--password-stdin", action="store_true", help="read the password from stdin"
    )

    update_cmd = common(sub.add_parser("update"))
    update_cmd.add_argument("--source", required=True)
    update_cmd.add_argument("--studio", default=None)

    remove_cmd = common(sub.add_parser("uninstall"))
    remove_cmd.add_argument("--yes", action="store_true")
    remove_cmd.add_argument("--purge-data", action="store_true")
    remove_cmd.add_argument("--keep-data", action="store_true")
    remove_cmd.add_argument("--username", default=None,
                            help="Operon root administrator account authorizing the uninstall")
    remove_cmd.add_argument("--password-stdin", action="store_true",
                            help="read the root administrator password from stdin")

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
            admin_password = None
            admin_user = getattr(args, "admin_user", None)
            if getattr(args, "interactive_admin", False):
                if getattr(args, "admin_password_stdin", False):
                    print("error: --interactive-admin and --admin-password-stdin cannot be combined", file=sys.stderr)
                    return EXIT_USAGE
                if not sys.stdin.isatty():
                    print("error: interactive_admin_requires_terminal: run install.sh from a terminal", file=sys.stderr)
                    return EXIT_USAGE
                if _owner_account_exists(install_root):
                    if not silent:
                        print("existing account store found, skipping owner setup")
                    admin_user = None
                else:
                    admin_user, admin_password = _prompt_admin_credentials()
            elif getattr(args, "admin_password_stdin", False):
                admin_password = sys.stdin.readline().rstrip("\r\n")
                if not admin_password:
                    print("error: password_required: pass the owner password on stdin", file=sys.stderr)
                    return EXIT_USAGE
                admin_user = admin_user or "admin"
            elif admin_user:
                print("error: admin_password_required: use --admin-password-stdin with --admin-user", file=sys.stderr)
                return EXIT_USAGE

            report = install(Path(args.source), install_root,
                             Path(args.data_root) if args.data_root else None,
                             Path(args.bootstrap_token_out) if args.bootstrap_token_out else None,
                             Path(args.studio) if args.studio else None,
                             runtime=Path(args.runtime) if args.runtime else None,
                             docs=Path(args.docs) if args.docs else None)
            if admin_password is not None:
                created = create_admin(Path(report["install_root"]), admin_user or "admin", admin_password, role="owner")
                report["admin"] = created["account"].get("username", admin_user or "admin")
                report["bootstrap_token_removed"] = created["bootstrap_token_removed"]
                _harden_posix_install_root(
                    Path(report["install_root"]), Path(report["data_root"]),
                    Path(report["root_dir"]) / "secrets",
                )
            if not silent:
                print("installed operon %s build %d at %s" % (report["version"], report["build"], report["install_root"]))
                print("data: %s" % report["data_root"])
                tables = Path(report["install_root"]) / "bin" / ("tables.cmd" if os.name == "nt" else "tables")
                print('For table operators, run "%s" install "<path-to-table-wheel>" separately.' % tables)
                print("Each operator needs its declared Python runtime. Ask an administrator to deploy it "
                      "through the asset plan on each execution host.")
                print("Only table.m49_region needs m49-regions.csv in addition to the runtime.")
                token_path = report.get("bootstrap_token")
                if token_path and Path(token_path).exists():
                    print("bootstrap token: %s" % token_path)
                elif report.get("bootstrap_token_removed"):
                    print("bootstrap token: removed after owner setup")
                if report.get("admin"):
                    print("owner account: %s" % report["admin"])
                if report.get("studio"):
                    print("studio: build %d at %s" % (report["studio"]["build"], report["studio"]["path"]))
            return EXIT_OK
        if args.command == "create-admin":
            password = sys.stdin.readline().rstrip("\r\n") if args.password_stdin else ""
            if not password:
                print("error: password_required: pass the password on stdin", file=sys.stderr)
                return EXIT_USAGE
            report = create_admin(install_root, args.user, password, role=args.role)
            _state_after_admin = read_install(install_root) or {}
            _data_after_admin = Path(_state_after_admin.get("data_root") or install_root / "data")
            _harden_posix_install_root(
                install_root, _data_after_admin,
                Path(_state_after_admin.get("secrets_root") or install_root / "secrets"),
            )
            if not silent:
                print("created %s account '%s' at %s (bootstrap token removed: %s)"
                      % (report["account"]["role"], report["account"]["username"],
                         install_root, "yes" if report["bootstrap_token_removed"] else "no"))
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
            password = None
            if getattr(args, "password_stdin", False):
                password = sys.stdin.readline().rstrip("\r\n")
            report = uninstall(install_root, purge_data=bool(args.purge_data), confirmed=bool(args.yes),
                               username=getattr(args, "username", None), password=password)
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
