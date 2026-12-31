"""Root-side bridge between the CLI and the 1.0.0 install/release layout.

The installer remains the only component that replaces a release on disk.
This module locates the installed ``scripts/install_server.py``, reads the
``current.json`` build number and exposes ``check``/``update``/``rollback``/
``status`` so ``root update`` can drive it from inside the running root.

Install layout (model §10): ``<install>/releases/<build>/``,
``<install>/current.json``, ``<install>/installation.json``; ``OPERONSI_ROOT``
points at ``<install>`` for every process started by ``bin/operonsi``.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

from .paths import default_root

SCHEMA = "release-update/1"


class UpdateError(Exception):
    """An installer failure mapped onto the CLI error vocabulary."""

    def __init__(self, code, message, exit_code=1):
        self.code = str(code)
        self.message = str(message or "")
        self.exit_code = int(exit_code)
        super().__init__(self.message)


def install_root_path(install_root=None) -> Path:
    if install_root is not None:
        return Path(install_root).expanduser()
    return default_root()


def current_build(install_root=None) -> int | None:
    try:
        document = json.loads((install_root_path(install_root) / "current.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        return int(document["build"])
    except (KeyError, TypeError, ValueError):
        return None


def installer_script(install_root) -> Path:
    """Find the installer shipped with the running (or the checked-out) release."""
    root = install_root_path(install_root)
    build = current_build(root)
    if build is not None:
        candidate = root / "releases" / str(build) / "scripts" / "install_server.py"
        if candidate.is_file():
            return candidate
    checkout = Path(__file__).resolve().parents[1] / "scripts" / "install_server.py"
    if checkout.is_file():
        return checkout
    raise UpdateError("installer_missing", "no scripts/install_server.py next to this release")


def _load_installer(install_root):
    path = installer_script(install_root)
    spec = importlib.util.spec_from_file_location("operonsi_install_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _call(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except Exception as error:  # InstallerError duck-typed (code/exit_code)
        if hasattr(error, "code") and hasattr(error, "exit_code"):
            raise UpdateError(error.code, str(error), error.exit_code) from error
        raise


def check(install_root=None, archive=None) -> dict:
    """Read a release archive's manifest and compare it with the installed build."""
    root = install_root_path(install_root)
    installer = _load_installer(root)
    if archive is None:
        installed = current_build(root)
        return {"schema": SCHEMA, "action": "check", "install_root": str(root),
                "installed_build": installed, "archive": None}
    manifest = _call(installer.read_manifest, Path(archive))
    installed = current_build(root)
    target = int(manifest["build"])
    return {
        "schema": SCHEMA, "action": "check", "install_root": str(root),
        "archive": str(Path(archive).resolve()),
        "version": manifest.get("product") or manifest.get("version"),
        "target_build": target, "installed_build": installed,
        "upgrade": installed is None or target > installed,
        "downgrade": installed is not None and target < installed,
        "protocols": manifest.get("protocols") or {},
    }


def update(install_root=None, archive=None) -> dict:
    root = install_root_path(install_root)
    if archive is None:
        raise UpdateError("usage_error", "root update --apply needs a release archive (--installer/--file)", 2)
    installer = _load_installer(root)
    report = _call(installer.update, Path(archive), root)
    report.setdefault("schema", SCHEMA)
    report["restart_required"] = True
    return report


def rollback(install_root=None) -> dict:
    root = install_root_path(install_root)
    installer = _load_installer(root)
    report = _call(installer.rollback, root)
    report.setdefault("schema", SCHEMA)
    report["restart_required"] = True
    return report


def status(install_root=None) -> dict:
    root = install_root_path(install_root)
    try:
        installer = _load_installer(root)
    except UpdateError as error:
        return {"schema": SCHEMA, "action": "status", "install_root": str(root),
                "current_build": current_build(root), "error": error.code}
    report = _call(installer.status, root)
    report["schema"] = SCHEMA
    return report
