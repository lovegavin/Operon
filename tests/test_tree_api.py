"""HTTP tree surface: trees are equal, stateless and independently deletable."""

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from operonsi.tree_registry import TreeRegistry, compute_tree_fp, machine_id
from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


def studio(root):
    return create_app(Settings(root, root / "studio", ROOT / "frontend/dist",
                               testing=True, code_root=ROOT, desktop=True))


def authed(root):
    client = TestClient(studio(root))
    client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
    return client


def make_tree(root, install_uuid_value, version="6.0.0", legacy_state="active"):
    """Install one tree straight into trees.json, optionally with a legacy state."""
    tree_fp = compute_tree_fp(machine_id(root), install_uuid_value)
    tree_dir = Path(root) / "versions" / (version + "-" + tree_fp)
    tree_dir.mkdir(parents=True, exist_ok=True)
    document_path = Path(root) / "trees.json"
    document = json.loads(document_path.read_text(encoding="utf-8")) if document_path.is_file() else {}
    entries = document.get("trees") if isinstance(document.get("trees"), dict) else {}
    entries[tree_fp] = {
        "version": version,
        "name": version + "-" + tree_fp,
        "path": str(tree_dir),
        "payload_sha256": hashlib.sha256(install_uuid_value.encode()).hexdigest(),
        "install_uuid": install_uuid_value,
        "created_at": 1,
        "installed_at": 1,
        "source": "payload",
    }
    if legacy_state:
        entries[tree_fp]["state"] = legacy_state
        entries[tree_fp]["current"] = legacy_state == "active"
    document.update({"schema": "operonsi-trees/1", "fixed_root": str(Path(root)),
                     "machine_id": machine_id(root), "trees": entries})
    document_path.write_text(json.dumps(document), encoding="utf-8")
    return tree_fp, tree_dir


def test_list_and_show_hide_legacy_state(tmp_path):
    first_fp, _ = make_tree(tmp_path, "uuid-one", legacy_state="active")
    second_fp, _ = make_tree(tmp_path, "uuid-two", legacy_state="retired")
    with authed(tmp_path) as client:
        listed = client.get("/api/v1/trees")
        assert listed.status_code == 200
        body = listed.json()
        assert body["fixed_root"] == str(tmp_path)
        assert sorted(row["tree_fp"] for row in body["trees"]) == sorted([first_fp, second_fp])
        for row in body["trees"]:
            assert "state" not in row and "current" not in row
        single = client.get("/api/v1/trees/" + second_fp)
        assert single.status_code == 200 and single.json()["tree_fp"] == second_fp
        assert "state" not in single.json()


def test_unknown_tree_is_404(tmp_path):
    make_tree(tmp_path, "uuid-one")
    with authed(tmp_path) as client:
        missing = client.get("/api/v1/trees/tf-missing")
        assert missing.status_code == 404 and missing.json()["code"] == "tree_unknown"


def test_state_routes_are_gone(tmp_path):
    tree_fp, _ = make_tree(tmp_path, "uuid-one")
    with authed(tmp_path) as client:
        assert client.post("/api/v1/trees/" + tree_fp + "/state",
                           json={"state": "retired"}).status_code in (404, 405)
        assert client.post("/api/v1/trees/current", json={}).status_code in (404, 405)
        assert client.post("/api/v1/trees/activate", json={}).status_code in (404, 405)


def test_delete_needs_the_tree_fingerprint(tmp_path):
    tree_fp, tree_dir = make_tree(tmp_path, "uuid-one")
    with authed(tmp_path) as client:
        refused = client.delete("/api/v1/trees/" + tree_fp)
        assert refused.status_code == 422 and refused.json()["code"] == "invalid_request"
        assert tree_dir.is_dir()
        removed = client.delete("/api/v1/trees/" + tree_fp, params={"confirm": tree_fp})
        assert removed.status_code == 200 and removed.json()["removed"] == str(tree_dir.resolve())
        assert not tree_dir.exists()
        assert TreeRegistry(tmp_path).trees() == []


def test_delete_in_use_is_409_unless_forced(tmp_path):
    tree_fp, tree_dir = make_tree(tmp_path, "uuid-one")
    TreeRegistry(tmp_path).publish(tree_fp, 5001, {"backend": "python"}, [4, 8192, 8], pid=4242)
    with authed(tmp_path) as client:
        blocked = client.delete("/api/v1/trees/" + tree_fp, params={"confirm": tree_fp})
        assert blocked.status_code == 409 and blocked.json()["code"] == "tree_in_use"
        assert tree_dir.is_dir()
        forced = client.delete("/api/v1/trees/" + tree_fp,
                               params={"confirm": tree_fp, "force": "true"})
        assert forced.status_code == 200
        assert forced.json()["forced"] is True and forced.json()["warnings"]
        assert not tree_dir.exists()


def test_forget_keeps_the_directory_unless_asked(tmp_path):
    tree_fp, tree_dir = make_tree(tmp_path, "uuid-one")
    with authed(tmp_path) as client:
        kept = client.post("/api/v1/trees/" + tree_fp + "/forget", json={})
        assert kept.status_code == 200 and kept.json()["deleted"] is False
        assert tree_dir.is_dir() and TreeRegistry(tmp_path).trees() == []
        again = client.post("/api/v1/trees/" + tree_fp + "/forget", json={})
        assert again.status_code == 404 and again.json()["code"] == "tree_unknown"


def test_two_trees_of_one_version_are_both_usable_over_http(tmp_path):
    first_fp, _ = make_tree(tmp_path, "uuid-one")
    second_fp, _ = make_tree(tmp_path, "uuid-two")
    with authed(tmp_path) as client:
        both = client.get("/api/v1/trees").json()["trees"]
        assert {row["version"] for row in both} == {"6.0.0"}
        assert len({row["tree_fp"] for row in both}) == 2
        for tree_fp in (first_fp, second_fp):
            report = client.post("/api/v1/trees/" + tree_fp + "/verify", json={})
            assert report.status_code in (200, 409)
            assert report.json()["tree_fp"] == tree_fp
        assert client.post("/api/v1/trees/" + first_fp + "/forget", json={}).status_code == 200
        assert [row["tree_fp"] for row in client.get("/api/v1/trees").json()["trees"]] == [second_fp]
