"""FIX-080: the installer must hash the same tree the desktop advertises.

An installed build keeps the package inside ``runtime/python/Lib/site-packages``
while the installer hashes the application tree (``runtime`` + ``library``).
``application_root()`` used to fall back to site-packages when no source
checkout existed, so ``build_identity`` produced a different ``build_id`` than
the desktop computed at connect time and every install aborted with
``build_changed`` before uploading anything.
"""
import importlib
import json
import sys
import types
from pathlib import Path

import pytest


def _install_tree(tmp_path: Path) -> Path:
    root = tmp_path / "versions" / "5.12.99-abc123"
    package = root / "runtime" / "python" / "Lib" / "site-packages" / "operonsi" / "remote"
    package.mkdir(parents=True)
    (root / "library").mkdir()
    (root / "library" / "registry.json").write_text('{"libraries": []}', encoding="utf-8")
    module = package / "provision.py"
    module.write_text("SOURCE = 1\n", encoding="utf-8")
    return module


def _load(module_path: Path):
    """Exec the real module body from the install path.

    A source checkout can resolve ``operonsi.environments.code_root()``, so the
    stub reproduces the installed runtime where no source tree exists.
    """
    source = Path("operonsi/remote/provision.py").read_text(encoding="utf-8")
    stub = types.ModuleType("operonsi.environments")

    def code_root():  # pragma: no cover - only reached when the stub is dropped
        raise RuntimeError("cannot locate the OperonSI source tree for the environment bridge")

    stub.code_root = code_root
    previous = sys.modules.get("operonsi.environments")
    sys.modules["operonsi.environments"] = stub
    try:
        namespace = {"__name__": "operonsi.remote.provision_fixture", "__file__": str(module_path)}
        exec(compile(source, str(module_path), "exec"), namespace)
        # Call while the stub is installed: the function imports code_root lazily.
        namespace["root"] = namespace["application_root"]()
    finally:
        if previous is None:
            sys.modules.pop("operonsi.environments", None)
        else:
            sys.modules["operonsi.environments"] = previous
    return namespace


def test_application_root_walks_to_the_installation_tree(tmp_path):
    module_path = _install_tree(tmp_path)
    root = _load(module_path)["root"]
    assert root == tmp_path / "versions" / "5.12.99-abc123"


def test_application_root_never_answers_site_packages(tmp_path, monkeypatch):
    module_path = _install_tree(tmp_path)
    root = _load(module_path)["root"]
    assert not any(part in {"site-packages", "dist-packages"} for part in Path(root).parts)
