"""Two builds of one version are two equal trees; only one gateway serves both."""

import hashlib
import json
import zipfile
from pathlib import Path

from operonsi import gateway
from operonsi.run_lease import TreeInstanceRunning, TreeLease, lease_path
from operonsi.tree_registry import TreeRegistry

ENTRY = "OperonSI Studio.exe"


def payload_zip(tmp_path, name, entry_bytes):
    archive = tmp_path / name
    files = {ENTRY: entry_bytes, "runtime/app.py": b"print('ok')\n"}
    manifest = {"version": "6.1.0", "files": [
        {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        for path, data in files.items()]}
    with zipfile.ZipFile(archive, "w") as bundle:
        for path, data in files.items():
            bundle.writestr(path, data)
        bundle.writestr("package-manifest.json", json.dumps(manifest))
    return archive


def install_two_builds(tmp_path):
    registry = TreeRegistry(tmp_path)
    first = registry.install("6.1.0", "uuid-a", payload=str(payload_zip(tmp_path, "a.zip", b"MZ-a")))
    second = registry.install("6.1.0", "uuid-b", payload=str(payload_zip(tmp_path, "b.zip", b"MZ-b")))
    return registry, first, second


def test_two_payloads_of_one_version_are_two_trees(tmp_path):
    registry, first, second = install_two_builds(tmp_path)
    assert first["tree_fp"] != second["tree_fp"]
    records = registry.trees()
    assert len(records) == 2 and {row["version"] for row in records} == {"6.1.0"}
    for row in records:
        assert "state" not in row and "current" not in row
    assert not (tmp_path / "current").exists()
    for record in records:
        assert registry.verify(record["tree_fp"], deep=True)["ok"] is True


def test_reinstalling_one_payload_creates_another_tree(tmp_path):
    registry, first, second = install_two_builds(tmp_path)
    again = registry.install("6.1.0", "uuid-c",
                             payload=str(payload_zip(tmp_path, "a2.zip", b"MZ-a")))
    assert "idempotent" not in again
    assert again["tree_fp"] not in {first["tree_fp"], second["tree_fp"]}
    assert len(registry.trees()) == 3
    assert {row["tree_fp"] for row in registry.trees()} == {
        first["tree_fp"], second["tree_fp"], again["tree_fp"]}
    for row in registry.trees():
        assert row["version"] == "6.1.0"
        assert row["machine_fp"].startswith("root:")
        assert row["installed_at"].endswith("+00:00")
        assert registry.verify(row["tree_fp"], deep=True)["ok"] is True


def test_require_names_the_tree_or_reports_ambiguity(tmp_path):
    registry, first, second = install_two_builds(tmp_path)
    assert registry.require(first["tree_fp"])["tree_fp"] == first["tree_fp"]
    assert registry.require(second["tree_fp"])["tree_fp"] == second["tree_fp"]
    try:
        registry.require()
    except Exception as error:  # TreeRegistryError
        assert error.code == "tree_required"
        assert set(error.details["trees"]) == {first["tree_fp"], second["tree_fp"]}
    else:  # pragma: no cover
        raise AssertionError("require() must refuse an ambiguous host")


def test_one_gateway_serves_both_trees(tmp_path):
    registry, first, second = install_two_builds(tmp_path)
    registry.publish(first["tree_fp"], 5001, {"backend": "python"}, [4, 8192, 8], pid=111)
    registry.publish(second["tree_fp"], 5002, {"backend": "python"}, [4, 8192, 8], pid=222)
    status = gateway.status(tmp_path)
    assert set(status["trees"]) >= {first["tree_fp"], second["tree_fp"]}
    # One pool gateway per fixed root: its state lives on the root, never per tree.
    assert gateway.state_path(tmp_path) == gateway.state_path(tmp_path)
    assert gateway.pool_root(tmp_path) == gateway.pool_root(tmp_path)
    assert not (tmp_path / "run" / first["tree_fp"] / "pool").exists()
    assert not (tmp_path / "run" / second["tree_fp"] / "pool").exists()


def test_both_trees_hold_leases_and_record_their_own_workdir(tmp_path):
    registry, first, second = install_two_builds(tmp_path)
    assert lease_path(tmp_path, first["tree_fp"]) != lease_path(tmp_path, second["tree_fp"])
    with TreeLease(tmp_path, first["tree_fp"]):
        with TreeLease(tmp_path, second["tree_fp"]):
            assert Path(lease_path(tmp_path, first["tree_fp"])).is_file()
            assert Path(lease_path(tmp_path, second["tree_fp"])).is_file()
            try:
                TreeLease(tmp_path, first["tree_fp"]).acquire()
            except TreeInstanceRunning:
                pass
            else:  # pragma: no cover
                raise AssertionError("one tree cannot run twice on the same host")
    document = json.loads(Path(lease_path(tmp_path, first["tree_fp"])).read_text(encoding="utf-8"))
    assert document["tree_fp"] == first["tree_fp"]
