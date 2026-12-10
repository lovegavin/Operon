"""Platform tree and receipt endpoints (design 2.5 section 14)."""
import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from operon.capsule.receipt import ZERO, sign_event
from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]
EXECUTOR = "tf-" + "a" * 32
OWNER = "tf-" + "b" * 32
SANDBOX = "sbx1_" + "c" * 64


def studio(tmp_path):
    return create_app(Settings(tmp_path, tmp_path / "studio", ROOT / "frontend/dist",
                               testing=True, code_root=ROOT, desktop=True))


def make_tree(root, tree_fp, public_key_b64, state="active"):
    tree_dir = root / "versions" / ("6.0.0-" + tree_fp)
    tree_dir.mkdir(parents=True, exist_ok=True)
    return {"tree_fp": tree_fp, "version": "6.0.0", "path": str(tree_dir),
            "state": state, "public_key_b64": public_key_b64}


def write_registry(root, entries):
    payload = {"schema": "operon-trees/1", "fixed_root": str(root),
               "machine_id": "machine-1",
               "trees": {entry["tree_fp"]: entry for entry in entries}}
    (root / "trees.json").write_text(json.dumps(payload), encoding="utf-8")


def keypair():
    private = Ed25519PrivateKey.generate()
    public = base64.b64encode(private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
    return private, public


def event(private, seq=1, prev=ZERO):
    return sign_event({
        "v": 1, "seq": seq, "ts": "2026-12-10T00:00:00Z", "epoch": 1,
        "origin": EXECUTOR, "executor": EXECUTOR, "node_id": "n1", "holder": EXECUTOR,
        "sandbox_id": SANDBOX, "step_id": "step", "attempt": 1,
        "state": "completed", "executed_by": EXECUTOR,
        "input_sha256": "1" * 64, "output_sha256": "2" * 64,
        "tree_sha256": "3" * 64, "effect": "none", "prev_sha256": prev,
    }, private)


def test_tree_lifecycle_and_receipt_delta(tmp_path):
    private, public = keypair()
    write_registry(tmp_path, [make_tree(tmp_path, EXECUTOR, public)])
    with TestClient(studio(tmp_path)) as client:
        client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]

        body = client.get("/api/v1/trees").json()
        assert body["fixed_root"] == str(tmp_path)
        assert body["trees"][0]["tree_fp"] == EXECUTOR

        assert client.get("/api/v1/trees/nope").status_code == 404
        assert client.post("/api/v1/trees/" + EXECUTOR + "/state",
                           json={"state": "gone"}).status_code == 422
        assert client.post("/api/v1/trees/" + EXECUTOR + "/state",
                           json={"state": "retired"}).status_code == 200
        assert json.loads((tmp_path / "trees.json").read_text())[
            "trees"][EXECUTOR]["state"] == "retired"

        signed = event(private)
        response = client.post("/api/v1/receipts/delta", json={
            "origin": EXECUTOR, "run_id": "run-r18", "events": [signed]})
        assert response.status_code == 200, response.text
        applied = response.json()
        assert applied["applied"] == 1
        shown = client.get("/api/v1/receipts/" + applied["run_id"]).json()
        assert shown["anchor"]["head_seq"] == 1
        assert shown["events"][0]["sha256"] == signed["sha256"]

        tampered = dict(signed)
        tampered["state"] = "failed"
        response = client.post("/api/v1/receipts/delta", json={
            "origin": EXECUTOR, "run_id": "run-r18", "events": [tampered]})
        assert response.status_code == 409
        assert response.json()["code"] == "receipt_signature_invalid"

        assert client.post("/api/v1/trees/" + EXECUTOR + "/forget",
                           json={"delete": True}).status_code == 422
        response = client.post("/api/v1/trees/" + EXECUTOR + "/forget",
                               json={"delete": True, "confirm": EXECUTOR})
        assert response.status_code == 200
        assert not (tmp_path / "versions" / ("6.0.0-" + EXECUTOR)).exists()


def test_tree_delete_requires_retired_and_quiet(tmp_path):
    private, public = keypair()
    write_registry(tmp_path, [make_tree(tmp_path, EXECUTOR, public)])
    with TestClient(studio(tmp_path)) as client:
        client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
        path = tmp_path / "versions" / ("6.0.0-" + EXECUTOR)

        response = client.post("/api/v1/trees/" + EXECUTOR + "/forget",
                               json={"delete": True, "confirm": EXECUTOR})
        assert response.status_code == 409
        assert response.json()["code"] == "tree_active"

        client.post("/api/v1/trees/" + EXECUTOR + "/state", json={"state": "retired"})
        (tmp_path / "run").mkdir(exist_ok=True)
        endpoint = tmp_path / "run" / (EXECUTOR + ".json")
        endpoint.write_text("{}", encoding="utf-8")
        response = client.post("/api/v1/trees/" + EXECUTOR + "/forget",
                               json={"delete": True, "confirm": EXECUTOR})
        assert response.status_code == 409
        assert response.json()["code"] == "tree_instance_running"
        endpoint.unlink()

        current = tmp_path / "current"
        current.symlink_to(path)
        response = client.post("/api/v1/trees/" + EXECUTOR + "/forget",
                               json={"delete": True, "confirm": EXECUTOR})
        assert response.status_code == 409
        assert response.json()["code"] == "tree_is_current"
        current.unlink()

        response = client.post("/api/v1/trees/" + EXECUTOR + "/forget",
                               json={"delete": True, "confirm": EXECUTOR})
        assert response.status_code == 200
        assert not path.exists()
