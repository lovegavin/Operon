"""Historical trees cannot route work. See docs/protocol/capsule-run.md."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from operonsi import tree_cli as tree_cli_module
from operonsi.tree_cli import main as tree_main
from operonsi.tree_registry import TreeRegistry


def _payload(directory: Path, name: str, body: bytes) -> Path:
    archive = Path(directory) / (name + ".zip")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("OperonSI Studio.exe", body)
        handle.writestr("package-manifest.json",
                        json.dumps({"schema": "operonsi-package/1", "entry": "OperonSI Studio.exe"}))
    return archive


@pytest.fixture()
def root(tmp_path):
    fixed = tmp_path / "root"
    fixed.mkdir()
    return fixed


def _install(root, version, token, slots=()):
    archive = _payload(root.parent / "payloads", f"{version}-{token}", token.encode("utf-8"))
    result = TreeRegistry(root).install(version, token, payload=archive)
    tree_path = Path(result["path"])
    for abi, slot_version in slots:
        (tree_path / "slots" / str(abi) / str(slot_version)).mkdir(parents=True, exist_ok=True)
    return result


@pytest.mark.parametrize("module", ["dispatch", "tree_capability"])
def test_cannot_select_or_forward_through_old_dispatcher(module):
    from importlib.util import find_spec

    assert find_spec("operonsi." + module) is None


@pytest.mark.parametrize("value", ["2", "9"])
def test_tree_cannot_select_an_interpreter(root, capsys, value):
    _install(root, "6.0.9", "cli", slots=[(2, "2.0")])
    with pytest.raises(SystemExit) as caught:
        tree_main(["--root", str(root), "select", "--slot-abi", value])
    assert caught.value.code == 2
    assert not capsys.readouterr().out
    assert not hasattr(tree_cli_module, "select_tree")
    assert tree_main(["--root", str(root), "list"]) == 0


def test_tree_has_no_public_run_entry(root):
    _install(root, "6.0.9", "no-run")
    with pytest.raises(SystemExit) as caught:
        tree_main(["--root", str(root), "run"])
    assert caught.value.code == 2
    assert not hasattr(tree_cli_module, "run_tree")


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_no_public_tree_run_entry():
    """The tree exposes no run verb and never runs a capsule directly."""
    tree_source = (REPO_ROOT / "operonsi" / "tree_cli.py").read_text(encoding="utf-8")
    assert 'add_parser("run"' not in tree_source
    assert "run_capsule_local" not in tree_source
    api_source = (REPO_ROOT / "src" / "web" / "capsule_api.py").read_text(encoding="utf-8")
    assert "dispatch_capsule" not in api_source
    assert "service().run(" not in api_source
