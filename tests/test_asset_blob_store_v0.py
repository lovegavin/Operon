from __future__ import annotations

import hashlib
import json
from pathlib import Path

from operonsi import root_modules
from operonsi.assets import blob_store, resolver


def _ctx(tmp_path):
    return {"root": tmp_path, "data": tmp_path / "data", "account": "owner", "role": "owner"}


def test_asset_add_materialises_verified_blob_and_resolver_can_read_it(tmp_path):
    source = tmp_path / "input.bin"
    payload = b"asset-store payload\x00\x01"
    source.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    ctx = _ctx(tmp_path)
    result = root_modules.handle(
        {"module": "asset", "kind": "add", "file": str(source), "media_type": "application/octet-stream"},
        ctx,
    )
    assert result["status"] == "succeeded", result
    assert result["sha256"] == digest and result["size"] == len(payload)
    assert (tmp_path / "data" / "assets" / "blobs" / digest).read_bytes() == payload
    store = json.loads((tmp_path / "data" / "assets" / "store.json").read_text(encoding="utf-8"))
    assert store["schema"] == "asset-store/1"
    assert [row["sha256"] for row in store["assets"]] == [digest]
    assert resolver._match_store(tmp_path / "data", digest).is_file()

    again = root_modules.handle({"module": "asset", "kind": "add", "file": str(source)}, ctx)
    assert again["status"] == "succeeded" and again["sha256"] == digest
    assert len(json.loads((tmp_path / "data" / "assets" / "store.json").read_text(encoding="utf-8"))["assets"]) == 1

    listed = root_modules.handle({"module": "asset", "kind": "list"}, ctx)
    assert listed["store"][0]["sha256"] == digest and listed["store"][0]["blob_present"] is True
    assert listed["store"][0]["origin_note"] == str(source)
    viewer = root_modules.handle({"module": "asset", "kind": "list"}, {**ctx, "account": "alice", "role": "agent"})
    assert "origin_note" not in viewer["store"][0] and viewer["store"][0]["sha256"] == digest
    state = root_modules.handle({"module": "asset", "kind": "status"}, ctx)
    assert state["store_assets"] == 1 and state["blobs"] == 1 and state["store_bytes"] == len(payload)


def test_asset_remove_protects_references_and_force_collects(tmp_path):
    source = tmp_path / "input.txt"
    source.write_text("referenced asset", encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    ctx = _ctx(tmp_path)
    assert root_modules.handle({"module": "asset", "kind": "add", "file": str(source)}, ctx)["status"] == "succeeded"
    plan_dir = tmp_path / "data" / "assets" / "asset-plans"
    plan_dir.mkdir(parents=True, exist_ok=True)
    plan = plan_dir / "holder.plan.json"
    plan.write_text(json.dumps({"sha256": digest}), encoding="utf-8")

    blocked = root_modules.handle({"module": "asset", "kind": "remove", "sha256": digest, "force": False}, ctx)
    assert blocked["status"] == "failed" and blocked["code"] == "asset_in_use"
    assert (tmp_path / "data" / "assets" / "blobs" / digest).is_file()
    plan.unlink()
    forced = root_modules.handle({"module": "asset", "kind": "remove", "sha256": digest, "force": True}, ctx)
    assert forced["status"] == "succeeded" and forced["removed_blob"] is True
    assert not (tmp_path / "data" / "assets" / "blobs" / digest).exists()
    missing = root_modules.handle({"module": "asset", "kind": "remove", "sha256": digest, "force": False}, ctx)
    assert missing["status"] == "failed" and missing["code"] == "asset_not_found"


def test_blob_store_rejects_bad_inputs_and_corrupt_blob(tmp_path):
    ctx = _ctx(tmp_path)
    missing = root_modules.handle({"module": "asset", "kind": "add", "file": str(tmp_path / "absent")}, ctx)
    assert missing["status"] == "failed" and missing["code"] == "asset_source_missing"
    bad = root_modules.handle({"module": "asset", "kind": "remove", "sha256": "not-a-digest", "force": False}, ctx)
    assert bad["status"] == "failed" and bad["code"] == "invalid_sha256"
    # A pre-existing corrupt blob must not be reported as an idempotent add.
    source = tmp_path / "good.bin"
    source.write_bytes(b"good")
    digest = hashlib.sha256(b"good").hexdigest()
    blob = tmp_path / "data" / "assets" / "blobs" / digest
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"evil")
    try:
        blob_store.add_asset(tmp_path / "data", str(source))
    except blob_store.BlobStoreError as error:
        assert error.code == "asset_store_corrupt"
    else:
        raise AssertionError("corrupt blob was accepted")
    assert blob.read_bytes() == b"evil"
