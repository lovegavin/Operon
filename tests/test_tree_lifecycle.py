"""Tree lifecycle: install -> list -> verify -> delete, plus equal standing.

Every installed tree can be listed, verified, run and deleted; several trees of
one version coexist and none is "current". The audit in
``docs/design/TREE-LIFECYCLE-AUDIT-2026-12-11.md`` maps every action to this
file; keep both in sync when the surface changes.
"""

import hashlib
import json
import os
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from operonsi import tree_cli
from operonsi.tree_registry import (
    TreeRegistry,
    TreeRegistryError,
    compute_tree_fp,
    compute_tree_fp_v3,
    installed_timestamp,
    machine_id,
    root_fingerprint,
)
from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]
ENTRY = "OperonSI Studio.exe"


def studio(tmp_path):
    return create_app(Settings(tmp_path, tmp_path / "studio", ROOT / "frontend/dist",
                               testing=True, code_root=ROOT, desktop=True))


def authed(tmp_path):
    client = TestClient(studio(tmp_path))
    client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
    return client


def tree_fixture(root, version="6.0.0", uuid_value="install-uuid-1", payload=None):
    """Create one consistent tree: record, payload receipt, manifest, entry."""
    payload = payload or hashlib.sha256(b"payload").hexdigest()
    import time
    while True:
        installed_at = installed_timestamp()
        tree_fp = compute_tree_fp_v3(root_fingerprint(root), version, installed_at)
        if not (root / "versions" / (version + "-" + tree_fp)).exists():
            break
        time.sleep(0.00002)
    tree_dir = root / "versions" / (version + "-" + tree_fp)
    tree_dir.mkdir(parents=True)
    entry_bytes = b"MZ-operonsi-entry"
    entry_path = tree_dir / ENTRY
    entry_path.write_bytes(entry_bytes)
    entry_path.chmod(0o755)
    (tree_dir / "installation.json").write_text(
        json.dumps({"payload_sha256": payload}), encoding="utf-8")
    (tree_dir / "package-manifest.json").write_text(json.dumps({
        "version": version,
        "files": [{"path": ENTRY, "bytes": len(entry_bytes),
                   "sha256": hashlib.sha256(entry_bytes).hexdigest()}],
    }), encoding="utf-8")
    TreeRegistry(root).add(version, payload, uuid_value, install_path=tree_dir,
                           installed_at=installed_at)
    return tree_fp, tree_dir, payload


def failed_checks(report):
    return {item["name"] for item in report["checks"] if item["ok"] is False}


def test_install_record_list_and_show(tmp_path):
    tree_fp, tree_dir, payload = tree_fixture(tmp_path)
    record = TreeRegistry(tmp_path).tree(tree_fp)
    assert record["version"] == "6.0.0"
    assert "state" not in record and "current" not in record
    listed = tree_cli.list_trees(tmp_path)
    assert [row["tree_fp"] for row in listed["trees"]] == [tree_fp]
    assert listed["trees"][0]["app_root"] == str(Path(tmp_path) / "versions" / tree_dir.name)
    with authed(tmp_path) as client:
        body = client.get("/api/v1/trees").json()
        assert body["fixed_root"] == str(tmp_path)
        assert [row["tree_fp"] for row in body["trees"]] == [tree_fp]
        assert "state" not in body["trees"][0]
        single = client.get("/api/v1/trees/" + tree_fp)
        assert single.status_code == 200
        assert single.json()["payload_sha256"] == payload
        assert "state" not in single.json()


def test_two_trees_of_one_version_are_listed_equally(tmp_path):
    first_fp, _, _ = tree_fixture(tmp_path, uuid_value="uuid-one")
    second_fp, _, _ = tree_fixture(tmp_path, uuid_value="uuid-two")
    listed = tree_cli.list_trees(tmp_path)
    assert sorted(row["tree_fp"] for row in listed["trees"]) == sorted([first_fp, second_fp])
    assert {row["same_version"] for row in listed["trees"]} == {2}
    assert not (tmp_path / "current").exists()


def test_forget_requires_confirmation_and_deletes_without_a_state(tmp_path):
    tree_fp, tree_dir, _ = tree_fixture(tmp_path)
    with TestClient(studio(tmp_path)) as client:
        unauthorized = client.post("/api/v1/trees/" + tree_fp + "/forget",
                                   json={"delete": True, "confirm": tree_fp})
        assert unauthorized.status_code in (401, 403)
        client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
        refused = client.post("/api/v1/trees/" + tree_fp + "/forget", json={"delete": True})
        assert refused.status_code == 422 and refused.json()["code"] == "invalid_request"
        keep = client.post("/api/v1/trees/" + tree_fp + "/forget", json={})
        assert keep.status_code == 200 and keep.json()["forgotten"] == tree_fp
        assert tree_dir.is_dir() and TreeRegistry(tmp_path).trees() == []
        gone = client.post("/api/v1/trees/" + tree_fp + "/forget", json={})
        assert gone.status_code == 404 and gone.json()["code"] == "tree_unknown"
    second_fp, second_dir, _ = tree_fixture(tmp_path, uuid_value="uuid-second")
    registry = TreeRegistry(tmp_path)
    assert registry.forget(second_fp, delete=True)["tree_fp"] == second_fp
    assert not second_dir.exists()


def test_delete_refuses_a_tree_in_use_without_force(tmp_path):
    tree_fp, tree_dir, _ = tree_fixture(tmp_path)
    registry = TreeRegistry(tmp_path)
    registry.publish(tree_fp, 5001, {"backend": "python"}, [4, 8192, 8], pid=4242)
    with pytest.raises(TreeRegistryError) as blocked:
        registry.forget(tree_fp, delete=True)
    assert blocked.value.code == "tree_in_use"
    assert "stop it first or pass --force" in str(blocked.value)
    assert tree_dir.is_dir()
    forced = registry.forget(tree_fp, delete=True, force=True)
    assert forced["tree_fp"] == tree_fp
    assert not tree_dir.exists() and registry.trees() == []
    assert not (tmp_path / "run" / (tree_fp + ".json")).exists()


def test_forget_delete_refuses_live_lease_then_cleans_stale_lease(tmp_path):
    tree_fp, tree_dir, _ = tree_fixture(tmp_path)
    registry = TreeRegistry(tmp_path)
    lease = tmp_path / "run" / "trees" / (tree_fp + ".lock")
    lease.parent.mkdir(parents=True)
    lease.write_bytes(b"{}")
    handle = lease.open("r+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(TreeRegistryError) as blocked:
            registry.forget(tree_fp, delete=True)
        assert blocked.value.code == "tree_in_use"
        assert tree_dir.is_dir()
    finally:
        if os.name == "nt":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()
    # A lease left behind by a crash must not block deletion forever.
    registry.forget(tree_fp, delete=True)
    assert not tree_dir.exists() and not lease.exists()


def test_forget_delete_stays_inside_fixed_root(tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    outside.mkdir()
    registry = TreeRegistry(tmp_path)
    install_uuid_value = "outside-uuid"
    installed_at = installed_timestamp()
    tree_fp = compute_tree_fp_v3(root_fingerprint(tmp_path), "6.0.0", installed_at)
    registry.add("6.0.0", "a" * 64, install_uuid_value, install_path=outside,
                 installed_at=installed_at)
    try:
        with pytest.raises(TreeRegistryError) as blocked:
            registry.forget(tree_fp, delete=True)
        assert blocked.value.code == "tree_path_invalid"
        assert outside.is_dir()
        report = registry.verify(tree_fp)
        assert report["ok"] is False
        assert "tree_path_invalid" in dict(
            (item["name"], item["detail"]) for item in report["checks"])["directory"]
    finally:
        import shutil
        shutil.rmtree(outside, ignore_errors=True)


def test_verify_passes_for_a_consistent_tree(tmp_path):
    tree_fp, _, _ = tree_fixture(tmp_path)
    report = TreeRegistry(tmp_path).verify(tree_fp, deep=True)
    assert report["ok"] is True and report["code"] is None
    names = {item["name"] for item in report["checks"]}
    assert {"directory", "registry", "fingerprint", "payload_sha256",
            "receipt", "manifest", "entry"} <= names
    assert "state" not in names


def test_verify_reports_integrity_failures(tmp_path):
    tree_fp, tree_dir, payload = tree_fixture(tmp_path)
    registry = TreeRegistry(tmp_path)
    (tree_dir / ENTRY).write_bytes(b"tampered entry")
    report = registry.verify(tree_fp, deep=True)
    assert report["ok"] is False and report["code"] == "tree_integrity_failed"
    assert "manifest" in failed_checks(report)
    (tree_dir / "package-manifest.json").unlink()
    report = registry.verify(tree_fp)
    assert report["ok"] is False and "manifest" in failed_checks(report)
    (tree_dir / "installation.json").write_text(
        json.dumps({"payload_sha256": "b" * 64}), encoding="utf-8")
    report = registry.verify(tree_fp)
    assert report["ok"] is False and "receipt" in failed_checks(report)
    assert report["code"] == "tree_integrity_failed"


def test_verify_reports_a_missing_directory(tmp_path):
    tree_fp, tree_dir, _ = tree_fixture(tmp_path)
    registry = TreeRegistry(tmp_path)
    tree_dir.rename(tmp_path / "versions" / "moved-away")
    report = registry.verify(tree_fp)
    assert report["ok"] is False and "directory" in failed_checks(report)
    with pytest.raises(TreeRegistryError) as unknown:
        registry.verify("tf-does-not-exist")
    assert unknown.value.code == "tree_unknown"


def test_verify_http_route_and_permission(tmp_path):
    tree_fp, tree_dir, _ = tree_fixture(tmp_path)
    with TestClient(studio(tmp_path)) as client:
        unauthorized = client.post("/api/v1/trees/" + tree_fp + "/verify", json={})
        assert unauthorized.status_code in (401, 403)
        client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
        ok = client.post("/api/v1/trees/" + tree_fp + "/verify", json={"deep": True})
        assert ok.status_code == 200 and ok.json()["ok"] is True
        (tree_dir / ENTRY).unlink()
        broken = client.post("/api/v1/trees/" + tree_fp + "/verify", json={})
        assert broken.status_code == 409
        assert broken.json()["code"] == "tree_integrity_failed"
        assert "entry" in {item["name"] for item in broken.json()["checks"] if item["ok"] is False}
        unknown = client.post("/api/v1/trees/tf-missing/verify", json={})
        assert unknown.status_code == 404 and unknown.json()["code"] == "tree_unknown"


def test_verify_cli_exit_codes(tmp_path, capsys):
    tree_fp, tree_dir, _ = tree_fixture(tmp_path)
    assert tree_cli.main(["--root", str(tmp_path), "verify", tree_fp, "--deep"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    (tree_dir / ENTRY).unlink()
    assert tree_cli.main(["--root", str(tmp_path), "verify", tree_fp]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "tree_integrity_failed"
    assert tree_cli.main(["--root", str(tmp_path), "verify", "tf-unknown"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "tree_unknown"


def test_registry_save_preserves_foreign_document_keys(tmp_path):
    tree_fp, _, _ = tree_fixture(tmp_path)
    document = json.loads((tmp_path / "trees.json").read_text(encoding="utf-8"))
    document["host_id"] = "host-1"
    (tmp_path / "trees.json").write_text(json.dumps(document), encoding="utf-8")
    TreeRegistry(tmp_path).set_public_key(tree_fp, "public-key")
    after = json.loads((tmp_path / "trees.json").read_text(encoding="utf-8"))
    assert after["host_id"] == "host-1"
    assert after["trees"][tree_fp]["public_key_b64"] == "public-key"
    assert "state" not in after["trees"][tree_fp]


def make_payload(tmp_path, name="payload.zip", version="6.1.0"):
    archive = tmp_path / name
    files = {ENTRY: b"MZ-tree-entry", "runtime/app.py": b"print('ok')\n"}
    manifest = {"version": version, "python_bundled": True, "files": [
        {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        for path, data in files.items()]}
    with zipfile.ZipFile(archive, "w") as bundle:
        for path, data in files.items():
            bundle.writestr(path, data)
        bundle.writestr("package-manifest.json", json.dumps(manifest))
    return archive


def test_install_payload_adds_a_second_tree(tmp_path):
    tree_fp, _, _ = tree_fixture(tmp_path)
    archive = make_payload(tmp_path)
    result = tree_cli.install(tmp_path, "6.1.0", payload=str(archive),
                              install_uuid="install-uuid-2")
    assert result["version"] == "6.1.0"
    assert "state" not in result
    assert Path(result["path"]).is_dir() and Path(result["path"]).parent.name == "versions"
    assert result["payload_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    listed = tree_cli.list_trees(tmp_path)
    assert len(listed["trees"]) == 2 and tree_fp in [row["tree_fp"] for row in listed["trees"]]
    assert TreeRegistry(tmp_path).verify(result["tree_fp"])["ok"] is True


def test_install_never_overwrites_or_leaves_the_root(tmp_path):
    archive = make_payload(tmp_path)
    first = tree_cli.install(tmp_path, "6.1.0", payload=str(archive), install_uuid="dup")
    second = tree_cli.install(tmp_path, "6.1.0", payload=str(archive), install_uuid="dup")
    assert "idempotent" not in second
    assert second["tree_fp"] != first["tree_fp"]
    assert Path(first["path"]).is_dir() and Path(second["path"]).is_dir()
    assert first["path"] != second["path"]
    assert len([row for row in (tmp_path / "versions").iterdir() if row.is_dir()]) == 2
    outside = tmp_path.parent / (tmp_path.name + "-staged")
    outside.mkdir()
    try:
        with pytest.raises(TreeRegistryError) as escape:
            tree_cli.install(tmp_path, "6.2.0", source=str(outside), install_uuid="escape")
        assert escape.value.code == "tree_path_invalid"
        with pytest.raises(TreeRegistryError) as bad_version:
            tree_cli.install(tmp_path, "../../evil", payload=str(archive), install_uuid="evil")
        assert bad_version.value.code == "tree_invalid"
    finally:
        import shutil
        shutil.rmtree(outside, ignore_errors=True)
    assert not (tmp_path / "versions" / ".." / "evil").exists()


def test_remove_keeps_the_data_root(tmp_path):
    first_fp, first_dir, _ = tree_fixture(tmp_path, version="5.0.0", uuid_value="uuid-a")
    archive = make_payload(tmp_path)
    second = tree_cli.install(tmp_path, "6.1.0", payload=str(archive), install_uuid="uuid-b")
    data = tmp_path / "data" / "library" / "asset.bin"
    data.parent.mkdir(parents=True)
    data.write_bytes(b"payload")
    removed = tree_cli.remove(tmp_path, first_fp, first_fp)
    assert Path(removed["removed"]) == first_dir.resolve()
    assert not first_dir.exists() and data.is_file()
    assert [row["tree_fp"] for row in TreeRegistry(tmp_path).trees()] == [second["tree_fp"]]


def test_remove_one_of_two_same_version_trees_keeps_the_other(tmp_path):
    first_fp, first_dir, _ = tree_fixture(tmp_path, version="6.1.0", uuid_value="uuid-old")
    second_fp, second_dir, _ = tree_fixture(tmp_path, version="6.1.0", uuid_value="uuid-new")
    registry = TreeRegistry(tmp_path)
    removed = registry.remove(second_fp, second_fp)
    assert removed["tree_fp"] == second_fp and removed["forced"] is False
    assert not second_dir.exists() and first_dir.is_dir()
    assert [row["tree_fp"] for row in registry.trees()] == [first_fp]
    assert registry.require()["tree_fp"] == first_fp
    registry.remove(first_fp, first_fp)
    assert registry.trees() == []
    assert not (tmp_path / "current").exists()


def test_remove_requires_the_exact_confirmation(tmp_path):
    tree_fp, tree_dir, _ = tree_fixture(tmp_path)
    with pytest.raises(TreeRegistryError) as refused:
        TreeRegistry(tmp_path).remove(tree_fp, "not-the-fp")
    assert refused.value.code == "invalid_request" and tree_dir.is_dir()
    assert tree_cli.main(["--root", str(tmp_path), "remove", tree_fp, "--confirm", "nope"]) == 2


def test_delete_http_route_and_control_alias(tmp_path):
    tree_fp, tree_dir, _ = tree_fixture(tmp_path)
    with authed(tmp_path) as client:
        alias = client.post("/api/v1/control/trees/" + tree_fp + "/verify", json={"deep": True})
        assert alias.status_code == 200 and alias.json()["ok"] is True
        missing_confirm = client.delete("/api/v1/trees/" + tree_fp)
        assert missing_confirm.status_code == 422
        assert missing_confirm.json()["code"] == "invalid_request"
        removed = client.delete("/api/v1/trees/" + tree_fp, params={"confirm": tree_fp})
        assert removed.status_code == 200 and removed.json()["removed"] == str(tree_dir.resolve())
        assert not tree_dir.exists()
        gone = client.delete("/api/v1/trees/" + tree_fp, params={"confirm": tree_fp})
        assert gone.status_code == 404 and gone.json()["code"] == "tree_unknown"


def test_state_route_is_gone(tmp_path):
    tree_fp, _, _ = tree_fixture(tmp_path)
    with authed(tmp_path) as client:
        for path, method in (("/api/v1/trees/" + tree_fp + "/state", client.post),
                             ("/api/v1/trees/current", client.post),
                             ("/api/v1/trees/activate", client.post)):
            assert method(path, json={"state": "active"}).status_code in (404, 405)


def test_verify_action_is_catalogued():
    from operonsi.action_registry import ACTIONS

    action = ACTIONS["tree.verify"]
    assert "/api/v1/trees/{tree_fp}/verify" in action.http_paths
    assert "/api/v1/control/trees/{tree_fp}/verify" in action.http_paths
    assert "tree_integrity_failed" in action.errors
