"""Dispatch target resolution tests (REMOTE-CAPSULE-v1 section 2.2).

The pool's target set is flat: a capsule sent to the local root is a normal
target, not a self-connection.  These tests cover local tree selection and the
two resolution outcomes; no network or peer registration is involved.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from operon import tree_cli as tree_cli_module
from operon.dispatch import (
    DispatchError,
    dispatch_capsule,
    resolve_target,
    select_local_tree,
)
from operon.tree_cli import main as tree_main
from operon.tree_registry import TreeRegistry


def _payload(directory: Path, name: str, body: bytes) -> Path:
    archive = Path(directory) / (name + ".zip")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("Operon Studio.exe", body)
        handle.writestr("package-manifest.json",
                        json.dumps({"schema": "operon-package/1", "entry": "Operon Studio.exe"}))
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


def test_single_tree_needs_no_requirement(root):
    installed = _install(root, "6.0.9", "alpha")
    selected = select_local_tree(root)
    assert selected["tree_fp"] == installed["tree_fp"]
    assert selected["version"] == "6.0.9"
    assert selected["path"] == installed["path"]
    assert selected["slot_abi"] is None
    assert selected["slot_version"] is None
    assert [item["tree_fp"] for item in selected["candidates"]] == [installed["tree_fp"]]


def test_requirement_skips_tree_without_the_slot(root):
    plain = _install(root, "6.0.9", "plain")
    capable = _install(root, "6.0.10", "capable", slots=[(2, "2.0")])
    selected = select_local_tree(root, required_slot_abi=2)
    assert plain["tree_fp"] != capable["tree_fp"]
    assert selected["tree_fp"] == capable["tree_fp"]
    assert selected["slot_abi"] == "2"
    assert selected["slot_version"] == "2.0"
    assert [item["tree_fp"] for item in selected["candidates"]] == [capable["tree_fp"]]


def test_newer_version_then_smaller_fingerprint_wins(root):
    older = _install(root, "6.0.9", "older", slots=[(2, "2.0")])
    newer_a = _install(root, "6.0.10", "newer-a", slots=[(2, "2.0")])
    newer_b = _install(root, "6.0.10", "newer-b", slots=[(2, "2.0")])
    same_version = sorted([newer_a["tree_fp"], newer_b["tree_fp"]])
    selected = select_local_tree(root, required_slot_abi="2")
    assert selected["version"] == "6.0.10"
    assert selected["tree_fp"] == same_version[0]
    order = [item["tree_fp"] for item in selected["candidates"]]
    assert order == [same_version[0], same_version[1], older["tree_fp"]]


def test_missing_slot_requirement_reports_required_abi(root):
    _install(root, "6.0.9", "only", slots=[(1, "1.0")])
    with pytest.raises(DispatchError) as caught:
        select_local_tree(root, required_slot_abi=7)
    error = caught.value
    assert error.code == "slot_abi_unavailable"
    assert error.details["required_slot_abi"] == 7
    assert error.details["required_slot_version"] is None


@pytest.mark.parametrize("target", [None, "self", "local"])
def test_local_targets_resolve_without_egress(root, target):
    installed = _install(root, "6.0.9", "self-tree", slots=[(2, "2.0")])
    resolved = resolve_target(root, target=target, required_slot_abi=2)
    assert resolved["kind"] == "local"
    assert resolved["egress"] is False
    assert resolved["tree"]["tree_fp"] == installed["tree_fp"]
    assert resolved["tree"]["slot_version"] == "2.0"


def test_remote_profile_is_resolved_with_egress(root):
    resolved = resolve_target(root, target="peer-x")
    assert resolved == {"kind": "remote", "profile": "peer-x", "egress": True}


def test_cli_select_prints_tree_and_candidates(root, capsys):
    installed = _install(root, "6.0.9", "cli-ok", slots=[(2, "2.0")])
    code = tree_main(["--root", str(root), "select", "--slot-abi", "2", "--json"])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["tree_fp"] == installed["tree_fp"]
    assert payload["slot_version"] == "2.0"
    assert payload["candidates"][0]["tree_fp"] == installed["tree_fp"]


def test_cli_select_failure_exits_two(root, capsys):
    _install(root, "6.0.9", "cli-miss", slots=[(1, "1.0")])
    code = tree_main(["--root", str(root), "select", "--slot-abi", "9"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    error = json.loads(captured.err)["error"]
    assert error["code"] == "slot_abi_unavailable"
    assert error["details"]["required_slot_abi"] == 9


class _Pool:
    """Minimal pool handle: records the one run dispatch asks for."""

    def __init__(self):
        self.calls = []

    def run(self, capsule_id, **kwargs):
        self.calls.append((capsule_id, kwargs))
        return {"run_id": "run-test", "status": "completed", "executed": True}


def test_dispatch_without_a_pool_is_pool_unavailable(root):
    _install(root, "6.0.9", "no-pool", slots=[(2, "2.0")])
    with pytest.raises(DispatchError) as caught:
        dispatch_capsule(root, "cap-1", required_slot_abi=2)
    assert caught.value.code == "pool_unavailable"
    assert caught.value.details["root"] == str(root)


def test_dispatch_self_executes_on_the_selected_tree(root):
    installed = _install(root, "6.0.9", "self-run", slots=[(2, "2.0")])
    pool = _Pool()
    result = dispatch_capsule(root, "cap-1", required_slot_abi=2, pool=pool)
    assert result["kind"] == "local"
    assert result["egress"] is False
    assert result["tree"]["tree_fp"] == installed["tree_fp"]
    assert result["run"]["status"] == "completed"
    capsule_id, kwargs = pool.calls[0]
    assert capsule_id == "cap-1"
    assert kwargs["target"] == "self"
    assert kwargs["tree_fp"] == installed["tree_fp"]
    assert kwargs["need_slot_abi"] == 2
    assert kwargs["tree_root"] == root


def test_dispatch_profile_forwards_with_egress(root):
    calls = []

    def forward(profile, capsule_id, *, execute=True):
        calls.append((profile, capsule_id, execute))
        return {"job_id": "job-1"}

    result = dispatch_capsule(root, "cap-2", target="peer-x", forward=forward)
    assert result["kind"] == "remote"
    assert result["egress"] is True
    assert result["forwarded"] is True
    assert result["profile"] == "peer-x"
    assert result["run"] == {"job_id": "job-1"}
    assert calls == [("peer-x", "cap-2", True)]


def test_preselected_tree_is_never_reselected(root, monkeypatch):
    installed = _install(root, "6.0.9", "preselected", slots=[(2, "2.0")])
    _install(root, "6.1.0", "newer", slots=[(2, "2.0")])

    def refuse(*args, **kwargs):
        raise AssertionError("dispatch must use the preselected tree, not select again")

    monkeypatch.setattr("operon.dispatch.select_local_tree", refuse)
    pool = _Pool()
    result = dispatch_capsule(root, "cap-9", tree_fp=installed["tree_fp"], pool=pool)
    assert result["tree"]["tree_fp"] == installed["tree_fp"]
    assert result["tree"]["version"] == "6.0.9"
    capsule_id, kwargs = pool.calls[0]
    assert capsule_id == "cap-9"
    assert kwargs["tree_fp"] == installed["tree_fp"]


def test_tree_has_no_public_run_entry(root):
    _install(root, "6.0.9", "no-run")
    with pytest.raises(SystemExit) as caught:
        tree_main(["--root", str(root), "run"])
    assert caught.value.code == 2
    assert not hasattr(tree_cli_module, "run_tree")


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_no_public_tree_run_entry():
    """The tree exposes no run verb and never runs a capsule directly."""
    tree_source = (REPO_ROOT / "operon" / "tree_cli.py").read_text(encoding="utf-8")
    assert 'add_parser("run"' not in tree_source
    assert "run_capsule_local" not in tree_source
    api_source = (REPO_ROOT / "src" / "web" / "capsule_api.py").read_text(encoding="utf-8")
    assert "dispatch_capsule" not in api_source
    assert "service().run(" not in api_source
