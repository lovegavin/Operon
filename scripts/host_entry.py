"""Launcher for one installed OperonSI release.

The installer copies this file to ``<install>/bin/host_entry.py`` (the packaged
copy under ``<install>/releases/<build>/scripts/`` is available as a fallback)
and writes thin ``bin/operonsi`` / ``bin/operonsi.cmd`` shims next to it.

It resolves ``<install>/current.json``, puts that release first on ``sys.path``,
exports ``OPERONSI_ROOT`` (the root directory the CLI already understands:
``<data> = <root>/data``, ``<secrets> = <root>/secrets``) and delegates to
``operonsi.entry``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _install_root() -> Path:
    """Return the installation root for an installed launcher."""
    base = Path(__file__).resolve().parent
    if (base / "current.json").is_file():
        return base
    if (base.parent / "current.json").is_file():
        return base.parent
    # ``<install>/releases/<build>/scripts/host_entry.py``
    if base.parent.parent.parent.name == "releases":
        return base.parent.parent.parent.parent
    return base.parent


def current_release(install: Path) -> Path | None:
    try:
        document = json.loads((install / "current.json").read_text(encoding="utf-8"))
        build = int(document["build"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    candidate = install / "releases" / str(build)
    return candidate if candidate.is_dir() else None


def installation(install: Path) -> dict | None:
    """Return the installer's ``installation.json`` when it is readable."""

    try:
        document = json.loads((install / "installation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def explicit_root(argv) -> bool:
    """Whether argv carries the CLI's global ``--root`` option."""

    return any(item == "--root" or item.startswith("--root=") for item in argv)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    install = _install_root()
    release = current_release(install)
    if release is not None and str(release) not in sys.path:
        sys.path.insert(0, str(release))
    state = installation(install) or {}

    def absolute(value: str) -> str:
        path = Path(value)
        return str(path if path.is_absolute() else (install / path).resolve())

    # An explicit ``--root`` must win over the installed root defaults.  The
    # installer also records OPERONSI_DATA/OPERONSI_SECRETS; those environment
    # overrides would otherwise silently redirect every data access (including
    # accounts and login state) back to the installation's own root.
    if not explicit_root(argv):
        if state.get("root_dir"):
            os.environ["OPERONSI_ROOT"] = absolute(str(state["root_dir"]))
            if state.get("data_root"):
                os.environ["OPERONSI_DATA"] = absolute(str(state["data_root"]))
            if state.get("secrets_root"):
                os.environ["OPERONSI_SECRETS"] = absolute(str(state["secrets_root"]))
        else:
            os.environ.setdefault("OPERONSI_ROOT", str(install))
    from operonsi.entry import main as entry_main

    return entry_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
