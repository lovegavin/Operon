"""Gateway dispatch binds a tree by capability, never by ``current``/``active``.

A dispatch sent back to this gateway ("target: self") chooses among the trees of
this fixed root.  The choice is capability based — slot ABI and minor slot — so
a tree without a v2 slot can hand a capsule to a sibling tree of the same
version that has one.  The chosen ``tree_fp`` is recorded in the run record and
in the receipt ledger, and every other tree stays listable, verifiable and
runnable.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from operon.capsule import service as capsule_service
from operon.capsule.errors import CapsuleError
from operon.capsule.service import CapsuleService
from operon.tree_capability import select_executor, tree_capability
from operon.tree_registry import TreeRegistry

ENTRY = "Operon Studio.exe"
LIBRARY_CHECK = lambda operators: {"ok": True, "detail": "test library", "missing": []}  # noqa: E731


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def make_source(root: Path) -> Path:
    _write(root / "graph.json", json.dumps({"nodes": [{"id": "load", "operator": "acf.read"}]}))
    _write(root / "operators" / "acf" / "operator.json", json.dumps({"id": "acf.read"}))
    _write(root / "operators" / "acf" / "main.py", "VALUE = 1\n")
    _write(root / "params" / "load" / "parameters.json", "{}")
    _write(root / "inputs" / "load" / "sample.json", '{"value": 1}\n')
    _write(root / "environment.lock.json", "{}")
    return root


class _FakeBindings:
    @staticmethod
    def validate_graph_bindings(graph, *, installed=None, **kwargs):
        return []


@pytest.fixture()
def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CapsuleService:
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: _FakeBindings)
    return CapsuleService(tmp_path / "store", created_by="tester", library_check=LIBRARY_CHECK)


def _version_module(version: str, slot_abi: int | None, minors: dict | None) -> str:
    lines = [f'VERSION = "{version}"']
    if slot_abi is not None:
        lines.append(f"SLOT_ABI = {slot_abi}")
    if minors:
        rendered = ", ".join(f"{key}: {tuple(value)!r}" for key, value in minors.items())
        lines.append(f"SLOT_MINORS = {{{rendered}}}")
    return "\n".join(lines) + "\n"


def install_tree(root: Path, *, uuid_value: str, slot_abi: int | None = 2,
                 minors: dict | None = None, version: str = "6.0.9") -> str:
    """Install one consistent tree payload and return its fingerprint."""
    payload_root = root / "versions" / ("v-" + uuid_value)
    payload_root.mkdir(parents=True)
    entry_bytes = b"MZ-operon-entry"
    entry = payload_root / ENTRY
    entry.write_bytes(entry_bytes)
    entry.chmod(0o755)
    _write(payload_root / "operon" / "version.py", _version_module(version, slot_abi, minors))
    payload = hashlib.sha256(entry_bytes + uuid_value.encode()).hexdigest()
    _write(payload_root / "installation.json", json.dumps({"payload_sha256": payload}))
    _write(payload_root / "package-manifest.json", json.dumps({
        "version": version,
        "files": [{"path": ENTRY, "bytes": len(entry_bytes),
                   "sha256": hashlib.sha256(entry_bytes).hexdigest()}],
    }))
    return TreeRegistry(root).add(version, payload, uuid_value, install_path=payload_root)["tree_fp"]


def _run(service: CapsuleService, tmp_path: Path, **options) -> dict:
    source = make_source(tmp_path / "source")
    built = service.build(source)
    return service.run(built["capsule_id"], execute=False, **options)


def _events(service: CapsuleService, run: dict) -> list[dict]:
    path = service.history_events(run["run_id"])
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_sibling_tree_with_v2_slot_executes_self_dispatch(tmp_path: Path, service: CapsuleService) -> None:
    root = tmp_path / "root"
    a_fp = install_tree(root, uuid_value="uuid-a", slot_abi=1)
    b_fp = install_tree(root, uuid_value="uuid-b", slot_abi=2, minors={2: ("2.0.0",)})

    registry = TreeRegistry(root)
    assert tree_capability(registry.tree(a_fp))["slot_abi"] == 1
    assert tree_capability(registry.tree(b_fp))["slot_abi"] == 2
    assert select_executor(registry, abi=2, minor_version="2.0.0")["tree_fp"] == b_fp

    run = _run(service, tmp_path, target="self", tree_root=root, need_slot_abi=2, need_slot_minor="2.0.0")
    assert run["tree_fp"] == b_fp
    record = json.loads((Path(run["path"]) / "run.json").read_text(encoding="utf-8"))
    assert record["tree_fp"] == b_fp
    assert [event.get("executor") for event in _events(service, run)] == [b_fp]
    # The tree that could not do this work is still a first-class tree.
    assert {row["tree_fp"] for row in registry.trees()} == {a_fp, b_fp}
    assert registry.verify(a_fp)["ok"] is True
    assert registry.verify(b_fp)["ok"] is True


def test_local_run_stays_unbound(tmp_path: Path, service: CapsuleService) -> None:
    root = tmp_path / "root"
    install_tree(root, uuid_value="uuid-a", slot_abi=2)
    run = _run(service, tmp_path)
    assert run["tree_fp"] is None


def test_self_dispatch_without_capable_tree_lists_the_trees(tmp_path: Path, service: CapsuleService) -> None:
    root = tmp_path / "root"
    a_fp = install_tree(root, uuid_value="uuid-a", slot_abi=1)
    with pytest.raises(CapsuleError) as caught:
        _run(service, tmp_path, target="self", tree_root=root, need_slot_abi=2, need_slot_minor="2.0.0")
    assert caught.value.code == "tree_required"
    assert [item["tree_fp"] for item in caught.value.details["trees"]] == [a_fp]


def test_explicit_tree_wins_over_capability(tmp_path: Path, service: CapsuleService) -> None:
    root = tmp_path / "root"
    a_fp = install_tree(root, uuid_value="uuid-a", slot_abi=1)
    install_tree(root, uuid_value="uuid-b", slot_abi=2, minors={2: ("2.0.0",)})
    run = _run(service, tmp_path, target="self", tree_fp=a_fp, tree_root=root,
               need_slot_abi=2, need_slot_minor="2.0.0")
    assert run["tree_fp"] == a_fp


def test_unknown_explicit_tree_is_refused(tmp_path: Path, service: CapsuleService) -> None:
    root = tmp_path / "root"
    install_tree(root, uuid_value="uuid-a", slot_abi=2)
    with pytest.raises(CapsuleError) as caught:
        _run(service, tmp_path, target="self", tree_fp="tf-does-not-exist", tree_root=root)
    assert caught.value.code == "tree_unknown"
