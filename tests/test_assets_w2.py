"""W2 asset-plan closure: sync, publish, inject, install, prepare and HTTP.

These tests run against a synthetic library so the counts are stable; the real
library is exercised by the W2 acceptance run reported alongside this change.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from operonsi.assets.inject import inject_from_capsule, inject_from_library
from operonsi.assets.install import install_plan
from operonsi.assets.plan import (
    ASSET_PLAN_DIR,
    SCHEMA_ID,
    STATUS_MISMATCH,
    STATUS_MISSING,
    STATUS_READY,
    STATUS_STALE,
    STATUS_TRANSPORT,
    AssetError,
    build_library_plan,
    finalize_plan,
    list_plans,
    load_plan,
    prepare_store_plan,
    publish_plan,
    sync_operator_plans,
)
from operonsi.assets.store import AssetStore
from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]
HEX = "a" * 64


# ---------------------------------------------------------------------------
# synthetic library
# ---------------------------------------------------------------------------
def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    seed = root / "seed"
    _write_json(seed / "operator_index.json", [
        {"id": "demo_op", "kind": "operator", "title": "Demo", "category": "Demo",
         "version": "1.0.0", "doc": "operators/demo_op.md", "status": "generated"},
        {"id": "bare_op", "kind": "operator", "title": "Bare", "category": "Demo",
         "version": "1.0.0", "doc": "operators/bare_op.md", "status": "generated"},
    ])
    (seed / "operators").mkdir(parents=True, exist_ok=True)
    (seed / "operators" / "demo_op.md").write_text("# Demo\n", encoding="utf-8")
    (seed / "operators" / "bare_op.md").write_text("# Bare\n", encoding="utf-8")
    (seed / "operators" / "demo_op.py").write_text(
        "# Reads demo-resource through the environment.\n"
        "required_assets = []\n",
        encoding="utf-8",
    )
    (seed / "operators" / "bare_op.py").write_text("required_assets = []", encoding="utf-8")
    steps = seed / "src" / "task" / "step" / "steps"
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "demo_op.py").write_text(
        "# Reads demo-resource through the environment.\n"
        "required_assets = []\n",
        encoding="utf-8",
    )
    (steps / "bare_op.py").write_text("required_assets = []\n", encoding="utf-8")
    _write_json(steps / "resources.json", {"resources": [{
        "id": "demo-resource",
        "title": "Demo resource",
        "url": "https://example.test/demo",
        "downloads": [{"path": "demo.bin", "url": "https://example.test/demo.bin",
                       "bytes": 4, "sha256": HEX}],
    }]})
    _write_json(seed / "operonsi" / "environments.json", {"environments": {
        "demo-env": {"title": "Demo env", "python": "3.12",
                     "requirements": ["numpy"],
                     "weights": [{"path": "demo/model.bin",
                                  "url": "https://example.test/model.bin"}]},
        "core": {"title": "Core", "python": "3.12", "requirements": []},
    }})
    _write_json(seed / "operonsi" / "environment_assignments.json", {"operators": {
        "demo_op": "demo-env",
        "bare_op": "core",
    }})
    return root


def _declared_library(tmp_path: Path) -> Path:
    root = tmp_path / "declared-library"
    seed = root / "seed"
    _write_json(seed / "operator_index.json", [
        {"id": "declared_op", "kind": "operator", "title": "Declared", "category": "Demo",
         "version": "1.0.0", "doc": "operators/declared_op.md", "status": "generated"},
    ])
    (seed / "operators").mkdir(parents=True, exist_ok=True)
    (seed / "operators" / "declared_op.md").write_text("# Declared\n", encoding="utf-8")
    steps = seed / "src" / "task" / "step" / "steps"
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "declared_op.py").write_text(
        'required_assets = ["missing-resource"]\n', encoding="utf-8")
    return root


def _local_plan(tmp_path: Path, payload: bytes, *, sha256: str | None = None,
                unpack: str = "none") -> tuple[dict, Path]:
    source = tmp_path / "source.bin"
    source.write_bytes(payload)
    digest = sha256 or hashlib.sha256(payload).hexdigest()
    entry = {
        "id": "demo-bytes", "version": "1.0.0", "kind": "resource",
        "platform": "any", "unpack": unpack, "sha256": digest, "size": len(payload),
        "sources": [{"type": "local", "path": str(source)}],
    }
    plan = finalize_plan({
        "schema": SCHEMA_ID,
        "source": {"type": "operator", "operator": "demo"},
        "platform": "any",
        "manifest": None,
        "entries": [entry],
        "bytes_total": len(payload),
    })
    return plan, source


# ---------------------------------------------------------------------------
# sync + library union
# ---------------------------------------------------------------------------
def test_sync_is_idempotent_and_reports_real_counts(tmp_path):
    library = _library(tmp_path)
    first = sync_operator_plans(library)
    assert first["created"], first
    assert first["updated"] == []
    assert first["operators"] == 2
    assert first["entries"] == 2  # one resource + one environment weight

    demo = load_plan(library / "seed" / "operators" / "demo_op.asset-plan.json")
    identifiers = {entry["id"] for entry in demo["entries"]}
    assert "demo-resource" in identifiers
    assert any(item.startswith("weights-model-") for item in identifiers)
    assert "environment" not in demo and "requirements" not in demo
    bare = load_plan(library / "seed" / "operators" / "bare_op.asset-plan.json")
    assert bare["entries"] == [] and "requires" not in bare

    second = sync_operator_plans(library)
    assert second["created"] == [] and second["updated"] == []
    assert second["unchanged"] == first["created"]
    assert second["entries"] == first["entries"]


def test_sync_preserves_authored_manifest(tmp_path):
    library = _library(tmp_path)
    seed = library / "seed"
    kept = finalize_plan({
        "schema": SCHEMA_ID,
        "source": {"type": "operator", "operator": "demo_op", "version": "1.0.0"},
        "platform": "any",
        "manifest": {"key_id": HEX, "seq": 7},
        "entries": [],
        "bytes_total": 0,
    })
    _write_json(seed / "operators" / "demo_op.asset-plan.json", kept)
    sync_operator_plans(library)
    plan = load_plan(seed / "operators" / "demo_op.asset-plan.json")
    assert plan["manifest"] == {"key_id": HEX, "seq": 7}
    assert plan["entries"]


def test_library_union_has_entries(tmp_path):
    library = _library(tmp_path)
    sync_operator_plans(library)
    union = build_library_plan(library)
    assert union["entries"], union
    assert union["bytes_total"] == sum(entry.get("size", 0) for entry in union["entries"])
    assert set(union["operators"]) == {"demo_op", "bare_op"}


def test_declared_but_empty_plan_fails_at_publish_and_library_build(tmp_path):
    library = _declared_library(tmp_path)
    sync_operator_plans(library)
    path = library / "seed" / "operators" / "declared_op.asset-plan.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["requires"] == ["missing-resource"]
    assert raw["entries"] == []

    with pytest.raises(AssetError) as failure:
        load_plan(path)
    assert failure.value.code == "asset_plan_incomplete"

    with pytest.raises(AssetError) as failure:
        publish_plan(tmp_path / "assets", raw)
    assert failure.value.code == "asset_plan_incomplete"

    with pytest.raises(AssetError) as failure:
        build_library_plan(library)
    assert failure.value.code == "asset_plan_incomplete"


# ---------------------------------------------------------------------------
# publish / legacy read
# ---------------------------------------------------------------------------
def test_publish_uses_asset_plans_and_origin_prefix(tmp_path):
    plan, _ = _local_plan(tmp_path, b"payload")
    store = tmp_path / "assets"
    path = publish_plan(store, plan, origin={"kind": "external", "name": "My Import"},
                        publisher="tester")
    assert path.parent.name == ASSET_PLAN_DIR
    assert path.name == f"external-my-import-{plan['plan_id'][:16]}.json"
    assert path.stat().st_mode & 0o777 == 0o444
    document = load_plan(path)
    assert document["origin"]["kind"] == "external"
    assert document["origin"]["name"] == "my-import"
    assert document["origin"]["publisher"] == "tester"
    assert document["origin"]["published_at"]

    assert publish_plan(store, plan, origin={"kind": "manual", "name": "manual"},
                        publisher="tester") == path.with_name(
        f"manual-manual-{plan['plan_id'][:16]}.json")
    assert list_plans(store)


def test_legacy_plans_directory_is_still_read(tmp_path):
    plan, _ = _local_plan(tmp_path, b"legacy")
    legacy = tmp_path / "assets" / "plans"
    legacy.mkdir(parents=True)
    _write_json(legacy / f"{plan['plan_id']}.json", plan)
    listed = list_plans(tmp_path / "assets")
    assert [item["plan_id"] for item in listed] == [plan["plan_id"]]


# ---------------------------------------------------------------------------
# import / inject
# ---------------------------------------------------------------------------
def test_inject_from_library_is_idempotent(tmp_path):
    library = _library(tmp_path)
    sync_operator_plans(library)
    store = tmp_path / "assets"
    first = inject_from_library(store, library)
    assert first["injected"] is True
    assert first["entries"] >= 1
    target = Path(first["path"])
    assert target.parent.name == ASSET_PLAN_DIR
    assert target.name.startswith("library-")

    second = inject_from_library(store, library)
    assert second["injected"] is False
    assert second["plan_id"] == first["plan_id"]
    assert Path(second["path"]) == target


def test_inject_from_capsule_is_idempotent(tmp_path):
    plan, _ = _local_plan(tmp_path, b"capsule")
    capsule = tmp_path / "capsule"
    capsule.mkdir()
    _write_json(capsule / "asset-plan.json", plan)
    store = tmp_path / "assets"
    first = inject_from_capsule(store, capsule)
    assert first["injected"] is True
    assert Path(first["plans"][0]["path"]).name.startswith("capsule-capsule-")
    second = inject_from_capsule(store, capsule)
    assert second["injected"] is False
    assert second["plans"][0]["plan_id"] == plan["plan_id"]


# ---------------------------------------------------------------------------
# install: local links, digest failure, transports
# ---------------------------------------------------------------------------
def _install_mode(monkeypatch, tmp_path: Path, store_name: str, *, poison) -> str:
    plan, source = _local_plan(tmp_path, b"link payload")
    monkeypatch.setattr(os, poison, _raise_oserror)
    result = install_plan(plan, tmp_path / store_name, base_dir=tmp_path)
    return result["installed"][0]["mode"]


def _raise_oserror(*args, **kwargs):
    raise OSError("unsupported")


def test_install_local_links_and_records_actual_mode(tmp_path):
    plan, source = _local_plan(tmp_path, b"link payload")
    store_root = tmp_path / "store"
    result = install_plan(plan, store_root, base_dir=tmp_path)
    assert result["installed"][0]["mode"] == "symlink"
    record = list(AssetStore(store_root).load_index()["entries"].values())[0]
    assert record["actual_mode"] == "symlink"
    assert record["link_target"] == str(source.resolve())
    assert record["content_sha256"] == hashlib.sha256(b"link payload").hexdigest()
    assert Path(record["path"]).is_symlink()


def test_install_local_falls_back_to_hardlink(monkeypatch, tmp_path):
    mode = _install_mode(monkeypatch, tmp_path, "hard", poison="symlink")
    assert mode == "hardlink"


def test_install_local_falls_back_to_copy(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "symlink", _raise_oserror)
    monkeypatch.setattr(os, "link", _raise_oserror)
    plan, _ = _local_plan(tmp_path, b"copy payload")
    store_root = tmp_path / "store"
    result = install_plan(plan, store_root, base_dir=tmp_path)
    assert result["installed"][0]["mode"] == "copy"
    record = list(AssetStore(store_root).load_index()["entries"].values())[0]
    assert record["actual_mode"] == "copy"


def test_install_rejects_bad_digest(tmp_path):
    plan, _ = _local_plan(tmp_path, b"payload", sha256="0" * 64)
    with pytest.raises(AssetError) as failure:
        install_plan(plan, tmp_path / "store", base_dir=tmp_path)
    assert failure.value.code == "asset_signature_invalid"
    assert "asset_signature_invalid" in str(failure.value)


def test_install_requires_a_valid_plan(tmp_path):
    with pytest.raises(AssetError):
        install_plan({"schema": SCHEMA_ID}, tmp_path / "store")


def test_install_reports_transport_unavailable(tmp_path):
    plan = finalize_plan({
        "schema": SCHEMA_ID,
        "source": {"type": "operator", "operator": "demo"},
        "platform": "any", "manifest": None,
        "entries": [{"id": "remote", "version": "1.0.0", "kind": "resource",
                     "platform": "any", "unpack": "none",
                     "sources": [{"type": "git", "url": "https://example.test/repo.git"}]}],
        "bytes_total": 0,
    })
    with pytest.raises(AssetError) as failure:
        install_plan(plan, tmp_path / "store")
    assert failure.value.code == "transport_unavailable"


# ---------------------------------------------------------------------------
# prepare: statuses come from the store
# ---------------------------------------------------------------------------
def test_prepare_reports_store_backed_statuses(tmp_path):
    plan, _ = _local_plan(tmp_path, b"prepared")
    store_root = tmp_path / "store"
    missing = prepare_store_plan(plan, store_root)
    assert missing["status"] == STATUS_MISSING

    install_plan(plan, store_root, base_dir=tmp_path)
    ready = prepare_store_plan(plan, store_root)
    assert ready["status"] == STATUS_READY

    store = AssetStore(store_root)
    index = store.load_index()
    record = next(iter(index["entries"].values()))
    record["sha256"] = "0" * 64
    store.save_index(index)
    mismatch = prepare_store_plan(plan, store_root)
    assert mismatch["status"] == STATUS_MISMATCH
    assert "demo-bytes" in mismatch["needs_assets"]


def test_prepare_reports_stale_when_bytes_disappear(tmp_path):
    plan, _ = _local_plan(tmp_path, b"stale")
    store_root = tmp_path / "store"
    install_plan(plan, store_root, base_dir=tmp_path)
    target = Path(next(iter(AssetStore(store_root).load_index()["entries"].values()))["path"])
    target.unlink()
    stale = prepare_store_plan(plan, store_root)
    assert stale["status"] == STATUS_STALE


def test_prepare_reports_transport_only_plans(tmp_path):
    plan = finalize_plan({
        "schema": SCHEMA_ID,
        "source": {"type": "operator", "operator": "demo"},
        "platform": "any", "manifest": None,
        "entries": [{"id": "remote", "version": "1.0.0", "kind": "resource",
                     "platform": "any", "unpack": "none",
                     "sources": [{"type": "scp", "url": "host:/tmp/x"}]}],
        "bytes_total": 0,
    })
    assert prepare_store_plan(plan, tmp_path / "store")["status"] == STATUS_TRANSPORT


def test_install_rejects_transport_sources(tmp_path):
    from operonsi.assets.errors import AssetError

    plan = finalize_plan({
        "schema": SCHEMA_ID,
        "source": {"type": "operator", "operator": "demo"},
        "platform": "any", "manifest": None,
        "entries": [{"id": "remote", "version": "1.0.0", "kind": "resource",
                     "platform": "any", "unpack": "none",
                     "sources": [{"type": "rsync", "url": "host:/tmp/x"}]}],
        "bytes_total": 0,
    })
    with pytest.raises(AssetError) as raised:
        install_plan(plan, tmp_path / "store")
    assert raised.value.code == "transport_unavailable"


# ---------------------------------------------------------------------------
# HTTP read-only entry points
# ---------------------------------------------------------------------------
def test_http_plans_endpoints_are_read_only(tmp_path):
    app = create_app(Settings(tmp_path, tmp_path / "studio", ROOT / "frontend/dist",
                              testing=True, code_root=ROOT, desktop=True))
    plan, _ = _local_plan(tmp_path, b"http")
    published = publish_plan(tmp_path / "studio" / "plugins", plan)
    with TestClient(app) as client:
        client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
        listing = client.get("/api/v1/assets/plans")
        assert listing.status_code == 200
        body = listing.json()
        assert body["count"] == 1
        assert body["plans"][0]["plan_id"] == plan["plan_id"]
        shown = client.get(f"/api/v1/assets/plans/{plan['plan_id']}")
        assert shown.status_code == 200
        assert shown.json()["plan"]["plan_id"] == plan["plan_id"]
        assert client.get("/api/v1/assets/plans/" + "0" * 64).status_code == 404
        target = "/api/v1/assets/plans/" + plan["plan_id"]
        for method, route in (
            ("POST", "/api/v1/assets/plans"), ("PATCH", target), ("POST", target + "/install"),
            ("POST", "/api/studio/plans"), ("POST", "/api/studio/plans/import"),
        ):
            denied = client.request(method, route, json={"plan": plan})
            assert denied.status_code == 410, denied.text
            assert denied.json()["error"]["code"] == "asset_plan_read_only"
    assert client.get("/api/v1/assets/plans").json()["count"] == 1
    assert published.parent.name == ASSET_PLAN_DIR
