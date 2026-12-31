"""Old stored requirements are inventory only. See docs/protocol/capsule.md and asset-plan.md."""

import hashlib
import json

import pytest

from operonsi import analysis, root_inventory, root_modules
from operonsi.assets import AssetError, blob_store, plan, requirements
from operonsi.capsules import build, frozen, interpreter
from operonsi.libraries import LibraryError, deploy_assets, fetch_library_assets
from test_capsules_v0 import _module_ctx, _saved, resolver


def _archive(tmp_path):
    data = tmp_path / "data"
    raw = tmp_path / "table.csv"
    raw.write_bytes(b"team,total\nA,12\nB,5\n")
    digest = blob_store.add_asset(data, str(raw))["sha256"]
    seed = tmp_path / "fixture"
    _saved(seed)
    original = build.build_capsule(seed / "data", "demo", resolver=resolver, created_by="alice",
                                   created_at="2026-01-01T00:00:00Z")
    assets = original["requirements"]["assets"]
    assets["schema"] = "asset-requirements/1"
    assets["requirements"][0]["selector"]["sha256"] = digest
    original["capsule_id"] = build.make_capsule_id(original)
    path = build.capsule_path(data, original["capsule_id"])
    path.parent.mkdir()
    path.write_bytes(json.dumps(original, indent=2).encode() + b"\n")
    return data, raw, path, original, digest


def _snapshot(data):
    return {str(path.relative_to(data)): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in data.rglob("*") if path.is_file()}


def test_archive_visible_to_authorized_readers_and_holds_blob(tmp_path, record_property):
    data, raw, path, original, digest = _archive(tmp_path)
    before = _snapshot(tmp_path)
    identifier = original["capsule_id"]
    rows, errors = build.scan_capsules(data)
    assert not errors and [row["capsule_id"] for row in rows] == [identifier]
    for account, role, allowed in (("alice", "agent", True), ("bob", "agent", False),
                                    ("admin", "admin", True)):
        ctx = _module_ctx(tmp_path, account, role=role)
        listed = root_modules.handle({"module": "capsule", "kind": "list"}, ctx)
        inventory = root_inventory._capsule_rows(data, account=account, role=role)
        assert listed["invalid_count"] == 0
        for result in (listed["capsules"], inventory):
            assert [row["capsule_id"] for row in result] == ([identifier] if allowed else [])
            assert all(not {"requirements", "slot_protocols", "steps"}.intersection(row) for row in result)
    assert blob_store.referencing_files(data, digest) == [str(path)]
    assert blob_store.list_assets(data)[0]["ref_count"] == 1
    assert _snapshot(tmp_path) == before
    with pytest.raises(blob_store.BlobStoreError) as held:
        blob_store.remove_asset(data, digest)
    assert held.value.code == "asset_in_use"
    after = _snapshot(tmp_path)
    # Opening the removal transaction may create its regular lock file.
    lock = str((data / ".assets.lock").relative_to(tmp_path))
    if lock not in before and lock in after:
        assert after.pop(lock)[0] == hashlib.sha256(b"").hexdigest()
    assert after == before
    assert raw.read_bytes() == (data / "assets/blobs" / digest).read_bytes()
    record_property("archive_inventory", json.dumps(dict(capsule_id=identifier, original=before[str(path.relative_to(tmp_path))],
                    asset=digest, removal=held.value.code, unchanged=True, visible=["alice", "admin"])))


def test_old_requirements_cannot_enter_new_work_or_replace_original(tmp_path, monkeypatch, record_property):
    data, raw, path, original, digest = _archive(tmp_path)
    before = _snapshot(tmp_path)
    identifier = original["capsule_id"]
    ctx = _module_ctx(tmp_path, "alice", role="admin")
    ws = analysis.Workspace(data, {"username": "alice", "created_at": "2026-01-01T00:00:00Z"})
    out = tmp_path / "export.json"

    def unexpected(*args, **kwargs):
        pytest.fail("Archive inspection cannot prepare an environment or execute an operator")

    monkeypatch.setattr(interpreter, "execute", unexpected)
    monkeypatch.setattr(analysis, "_catalog", unexpected)
    monkeypatch.setattr(build, "installed_operator_resolver", unexpected)
    with pytest.raises(AssetError):
        requirements.validate(original["requirements"]["assets"])
    with pytest.raises(ValueError):
        frozen.verify(original)
    with pytest.raises(analysis.AnalysisError):
        ws.run(identifier)
    with pytest.raises(AssetError):
        plan.build_plan_from_capsule(original, {})
    for fn in (deploy_assets, fetch_library_assets):
        with pytest.raises(LibraryError):
            fn(data, plan=str(path))
    for payload in ({"capsule": identifier}, {"requirements": original["requirements"]["assets"]}):
        denied = root_modules.handle({"module": "asset", "kind": "resolve", "save": True, **payload}, ctx)
        assert denied["status"] == "failed"
    for kind in ("build", "import", "verify", "export", "remove"):
        result = root_modules.handle({"module": "capsule", "kind": kind, "id": identifier,
                                      "file": str(path), "out": str(out)}, ctx)
        assert result["code"] == "history_read_only"
    for fn, args, options in (
        (build.validate_capsule, (original,), {}), (build.store_capsule, (data, original), {}),
        (build.import_capsule, (data, path), {"created_by": "bob"}),
        (build.verify_capsule, (data, identifier), {}), (build.load_capsule, (data, identifier), {}),
        (build.export_capsule, (data, identifier, out), {}), (build.remove_capsule, (data, identifier), {}),
    ):
        with pytest.raises(build.CapsuleError):
            fn(*args, **options)
    assert _snapshot(tmp_path) == before
    record_property("archive_refusal", json.dumps(dict(capsule_id=identifier, original=before[str(path.relative_to(tmp_path))],
                    asset=digest, unchanged=True, runs=0, exported=out.exists())))


@pytest.mark.parametrize("change", ["schema", "id", "extra", "duplicate", "invalid", "repeated_key", "wrong_name"])
def test_invalid_archived_requirements_never_hide_valid_sibling(tmp_path, change):
    data, _, path, original, _ = _archive(tmp_path)
    assets = original["requirements"]["assets"]
    original["created_by"] = "bob"
    if change == "schema":
        assets["schema"] = "asset-requirements/2"
    elif change == "extra":
        assets["protocol"] = "1"
    elif change == "duplicate":
        assets["requirements"] *= 2
    elif change == "invalid":
        assets["requirements"][0]["selector"]["sha256"] = "unknown"
    original["capsule_id"] = build.make_capsule_id(original)
    destination = build.capsule_path(data, original["capsule_id"])
    if change == "id":
        original["graph"]["name"] = "updated"
    if change == "wrong_name":
        destination = build.capsule_path(data, "cap1_" + "f" * 64)
    raw = json.dumps(original)
    if change == "repeated_key":
        raw = raw.replace('"schema": "asset-requirements/1"', '"schema":"other","schema":"asset-requirements/1"')
    destination.write_bytes(raw.encode())
    before = _snapshot(tmp_path)
    rows, errors = build.scan_capsules(data)
    assert [row["capsule_id"] for row in rows] == [path.stem]
    assert len(errors) == 1 and errors[0]["capsule_id"] == destination.stem
    assert _snapshot(tmp_path) == before
