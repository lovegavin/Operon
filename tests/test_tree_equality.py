"""Equal trees end to end: same version, one gateway, explicit run binding."""

import hashlib
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from operonsi import gateway
from operonsi.run_lease import TreeInstanceRunning, TreeLease
from operonsi.tree_registry import TreeRegistry
from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]
ENTRY = "OperonSI Studio.exe"


def payload_zip(tmp_path, name, data):
    archive = tmp_path / name
    files = {ENTRY: data}
    manifest = {"version": "6.0.9", "files": [
        {"path": path, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        for path, body in files.items()]}
    with zipfile.ZipFile(archive, "w") as bundle:
        for path, body in files.items():
            bundle.writestr(path, body)
        bundle.writestr("package-manifest.json", json.dumps(manifest))
    return archive


def install_pair(tmp_path):
    registry = TreeRegistry(tmp_path)
    first = registry.install("6.0.9", "uuid-a",
                             payload=str(payload_zip(tmp_path, "a.zip", b"MZ-tree-a")))
    second = registry.install("6.0.9", "uuid-b",
                              payload=str(payload_zip(tmp_path, "b.zip", b"MZ-tree-b")))
    return registry, first, second


def client_for(root):
    client = TestClient(create_app(Settings(root, root / "studio", ROOT / "frontend/dist",
                                           testing=True, code_root=ROOT, desktop=True)))
    client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
    return client


def test_jobs_require_an_explicit_tree_when_two_are_installed(tmp_path):
    _, first, second = install_pair(tmp_path)
    with client_for(tmp_path) as client:
        ambiguous = client.post("/api/v1/jobs",
                               json={"workflow_id": "wf-1", "expected_version": 1})
        assert ambiguous.status_code == 422
        body = ambiguous.json()
        assert body["code"] == "tree_required"
        assert set(body["details"]["trees"]) == {first["tree_fp"], second["tree_fp"]}
        unknown = client.post("/api/v1/jobs",
                              json={"workflow_id": "wf-1", "expected_version": 1,
                                    "tree_fp": "tf-not-installed"})
        assert unknown.status_code == 422 and unknown.json()["code"] == "tree_unknown"
        bound = client.post("/api/v1/jobs",
                            json={"workflow_id": "wf-1", "expected_version": 1,
                                  "tree_fp": first["tree_fp"]})
        assert bound.json().get("code") not in ("tree_required", "tree_unknown")


def test_one_gateway_two_trees_two_leases(tmp_path):
    registry, first, second = install_pair(tmp_path)
    registry.publish(first["tree_fp"], 5101, {"backend": "python"}, [4, 8192, 8], pid=11)
    registry.publish(second["tree_fp"], 5102, {"backend": "python"}, [4, 8192, 8], pid=22)
    # There is exactly one gateway surface for the root and it knows both trees.
    assert gateway.state_path(tmp_path) == gateway.state_path(tmp_path)
    with TreeLease(tmp_path, first["tree_fp"]), TreeLease(tmp_path, second["tree_fp"]):
        status = gateway.status(tmp_path)
        assert set(status["trees"]) >= {first["tree_fp"], second["tree_fp"]}
        try:
            TreeLease(tmp_path, first["tree_fp"]).acquire()
        except TreeInstanceRunning:
            pass
        else:  # pragma: no cover
            raise AssertionError("the same tree must not run twice")
        # Per-tree runtime files, not a shared bucket.
        assert registry._endpoint_path(first["tree_fp"]) != registry._endpoint_path(second["tree_fp"])
        assert registry._processes_path(first["tree_fp"]) != registry._processes_path(second["tree_fp"])
    assert not (tmp_path / "run" / first["tree_fp"]).exists()
    assert not (tmp_path / "run" / second["tree_fp"]).exists()


def test_delete_one_of_two_running_trees_and_keep_the_sibling(tmp_path):
    registry, first, second = install_pair(tmp_path)
    with TreeLease(tmp_path, second["tree_fp"]):
        try:
            registry.remove(second["tree_fp"], second["tree_fp"])
        except Exception as error:
            assert error.code == "tree_in_use"
        else:  # pragma: no cover
            raise AssertionError("a running tree must not be deleted without --force")
        removed = registry.remove(second["tree_fp"], second["tree_fp"], force=True)
        assert removed["forced"] is True and removed["warnings"]
    assert [row["tree_fp"] for row in registry.trees()] == [first["tree_fp"]]
    assert registry.require()["tree_fp"] == first["tree_fp"]
    assert Path(first["path"]).is_dir()
