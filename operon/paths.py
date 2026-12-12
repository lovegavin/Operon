"""Portable resolution of root, data, secrets and product directories.

C1.9: exactly one module decides where mutable state lives.  The default is a
self-contained root directory (``<root>/data`` and ``<root>/secrets``); an
installer or host may place the model's ``<data>`` and ``<secrets>`` elsewhere
by exporting ``OPERON_DATA`` / ``OPERON_SECRETS``.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_ROOT_NAME = ".operon"


def default_root() -> Path:
    value = os.environ.get("OPERON_ROOT")
    if value:
        return Path(value).expanduser()
    return Path.home() / DEFAULT_ROOT_NAME


def _override(name: str, fallback: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser() if value else fallback


def data_dir(root) -> Path:
    return _override("OPERON_DATA", Path(root).expanduser() / "data")


def secrets_dir(root) -> Path:
    return _override("OPERON_SECRETS", Path(root).expanduser() / "secrets")


def slots_dir(root) -> Path:
    return data_dir(root) / "slots"


def libraries_dir(root) -> Path:
    return data_dir(root) / "libraries"


def modules_dir(root) -> Path:
    return data_dir(root) / "modules"


def workspaces_dir(root) -> Path:
    return data_dir(root) / "workspaces"


def mailbox_dir(root) -> Path:
    return data_dir(root) / "mailbox"


def receipts_dir(root) -> Path:
    return data_dir(root) / "receipts"


def journal_dir(root) -> Path:
    return data_dir(root) / "journal"


def graphs_dir(root) -> Path:
    return data_dir(root) / "graphs"


def capsules_dir(root) -> Path:
    return data_dir(root) / "capsules"


def assets_dir(root) -> Path:
    return data_dir(root) / "assets"


def root_meta_dir(root) -> Path:
    return data_dir(root) / "root"


def logs_dir(root) -> Path:
    return data_dir(root) / "logs"
