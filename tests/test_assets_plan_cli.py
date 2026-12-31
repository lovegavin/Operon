"""End-to-end CLI flow for asset plans (M1c)."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from asset_payloads import install_zips, pinned_zip
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operonsi.assets.canonical import canonical_bytes

REPO = Path(__file__).resolve().parents[1]
NOW = datetime.now(timezone.utc)
KEY_ID = "key-2026-12"


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _entry(kind, asset_id, version="1.0.0", requires=None):
    entry = {
        "kind": kind,
        "id": asset_id,
        "version": version,
        "platform": "any",
        "size": 7,
        "sha256": _sha(f"{asset_id}:{version}"),
        "urls": [{"url": f"https://example.invalid/{asset_id}-{version}.zip",
                  "sha256": _sha(f"{asset_id}:{version}"), "size": 7}],
        "unpack": "zip",
    }
    if requires:
        entry["requires"] = list(requires)
    return entry


def _write_manifest(path: Path, entries, seq=7, key=None, key_id=KEY_ID):
    key = key or Ed25519PrivateKey.generate()
    document = {
        "schema": "asset-manifest",
        "key_id": key_id,
        "seq": seq,
        "issued_at": NOW.isoformat(),
        "expires_at": (NOW + timedelta(days=5)).isoformat(),
        "revoked_keys": [],
        "mirror_origin": "https://assets.example.invalid",
        "entries": entries,
    }
    signature = base64.b64encode(key.sign(canonical_bytes(document))).decode()
    path.write_text(json.dumps({**document, "signature": signature}), encoding="utf-8")
    keyring = Path(path.with_suffix(".keyring.json"))
    keyring.write_text(
        json.dumps({"keys": {key_id: base64.b64encode(key.public_key().public_bytes_raw()).decode()}}),
        encoding="utf-8",
    )
    return keyring


@pytest.fixture(autouse=True)
def _isolated_root(tmp_path, monkeypatch):
    monkeypatch.setenv("OPERONSI_ROOT", str(tmp_path / "root"))
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")


def _run(*args, cwd=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO)
    return subprocess.run(
        [sys.executable, "-B", "-c", "from operonsi.cli import main; main()", *args],
        cwd=cwd or REPO,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=180,
    )


def test_cli_build_publish_list_show_prepare_remove(tmp_path):
    entries = [
        pinned_zip(_entry("dependency-set", "numpy-wheel")),
        pinned_zip(_entry("resource", "weights-a")),
    ]
    manifest = tmp_path / "manifest.json"
    keyring = _write_manifest(manifest, entries)

    capsule = tmp_path / "capsule.json"
    capsule.write_text(json.dumps({
        "schema": "capsule-manifest/1",
        "required_dependencies": ["numpy-wheel"],
        "required_resources": ["weights-a"],
        "plan_sha256": "a" * 64,
    }), encoding="utf-8")

    plan_file = tmp_path / "plan.json"
    store = tmp_path / "store"
    built = _run("assets", "plan", "build", "--manifest", str(manifest),
                 "--keyring", str(keyring), "--from-capsule", str(capsule),
                 "--out", str(plan_file), "--publish", "--store", str(store))
    assert built.returncode == 0, built.stderr
    plan = json.loads(built.stdout)["plan"]
    assert plan["source"]["type"] == "capsule"
    assert {entry["id"] for entry in plan["entries"]} == {"numpy-wheel", "weights-a"}
    assert json.loads(built.stdout)["out"] == str(plan_file)
    origin = plan.get("origin") or {"kind": "capsule", "name": capsule.stem}
    published = "{0}-{1}-{2}.json".format(origin["kind"], origin["name"], plan["plan_id"][:16])
    assert (store / "asset-plans" / published).is_file()

    listed = json.loads(_run("assets", "plan", "list", "--store", str(store)).stdout)
    assert [item["plan_id"] for item in listed["plans"]] == [plan["plan_id"]]

    shown = _run("assets", "plan", "show", plan["plan_id"], "--store", str(store))
    assert shown.returncode == 0, shown.stderr
    assert json.loads(shown.stdout)["plan_id"] == plan["plan_id"]

    pending = _run("assets", "plan", "prepare", plan["plan_id"], "--store", str(store),
                   "--manifest", str(manifest), "--keyring", str(keyring),
                   "--from-capsule", str(capsule), "--check")
    assert pending.returncode == 3, pending.stderr
    assert json.loads(pending.stdout)["status"] == "plan_missing"

    from operonsi.assets.store import AssetStore

    store_view = AssetStore(store)
    for entry in plan["entries"]:
        store_view.entry_path(entry).mkdir(parents=True, exist_ok=True)
    still_pending = _run("assets", "plan", "prepare", plan["plan_id"], "--store", str(store),
                         "--manifest", str(manifest), "--keyring", str(keyring),
                         "--from-capsule", str(capsule), "--check")
    assert still_pending.returncode == 3, still_pending.stderr
    assert json.loads(still_pending.stdout)["status"] == "plan_missing"

    for entry in plan["entries"]:
        (store_view.entry_path(entry) / "payload.bin").write_bytes(b"x")
    bogus = _run("assets", "plan", "prepare", plan["plan_id"], "--store", str(store),
                 "--manifest", str(manifest), "--keyring", str(keyring), "--check")
    assert bogus.returncode == 3 and json.loads(bogus.stdout)["status"] == "plan_missing"
    install_zips(tmp_path, store_view, plan["entries"])
    ready = _run("assets", "plan", "prepare", plan["plan_id"], "--store", str(store),
                 "--manifest", str(manifest), "--keyring", str(keyring),
                 "--from-capsule", str(capsule), "--check")
    assert ready.returncode == 0, ready.stderr
    assert json.loads(ready.stdout)["status"] == "plan_ready"

    removed = json.loads(_run("assets", "plan", "remove", plan["plan_id"], "--store", str(store)).stdout)
    assert removed["removed"] is True
    assert json.loads(_run("assets", "plan", "list", "--store", str(store)).stdout)["count"] == 0


def test_cli_prepare_exits_three_when_manifest_drifted(tmp_path):
    entries = [_entry("resource", "weights-a")]
    manifest = tmp_path / "manifest.json"
    keyring = _write_manifest(manifest, entries)
    capsule = tmp_path / "capsule.json"
    capsule.write_text(json.dumps({
        "schema": "capsule-manifest/1",
        "required_resources": ["weights-a"],
    }), encoding="utf-8")

    store = tmp_path / "store"
    built = _run("assets", "plan", "build", "--manifest", str(manifest),
                 "--keyring", str(keyring), "--from-capsule", str(capsule),
                 "--publish", "--store", str(store))
    assert built.returncode == 0, built.stderr
    plan_id = json.loads(built.stdout)["plan"]["plan_id"]

    drifted = [_entry("resource", "weights-a", version="2.0.0")]
    _write_manifest(manifest, drifted, seq=8)
    prepared = _run("assets", "plan", "prepare", plan_id, "--store", str(store),
                    "--manifest", str(manifest), "--keyring", str(keyring), "--check")
    assert prepared.returncode == 3, prepared.stderr
    assert json.loads(prepared.stdout)["status"] == "plan_entry_mismatch"


def test_cli_verify_catalog_reports_legacy_drift(tmp_path):
    entries = [_entry("resource", "weights-a")]
    manifest = tmp_path / "manifest.json"
    keyring = _write_manifest(manifest, entries)
    catalog_dir = tmp_path / "library-seed"
    catalog_dir.mkdir()
    catalog = catalog_dir / "resources.json"
    catalog.write_text(json.dumps({
        "resources": [
            {"id": "weights-a", "downloads": [
                {"path": "w/a.bin", "url": ["https://example.invalid/weights-a-1.0.0.zip"],
                 "sha256": _sha("weights-a:1.0.0")}]},
            {"id": "ghost", "downloads": []},
        ]
    }), encoding="utf-8")

    result = _run("assets", "plan", "verify-catalog", "--manifest", str(manifest),
                  "--keyring", str(keyring), "--catalog", str(catalog_dir))
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["missing"] == ["ghost"]
    assert report["ok"] is False


def test_cli_imports_capsule_operator_plans_and_prepares_without_manifest(tmp_path):
    from operonsi.assets.plan import build_operator_plan

    plan = build_operator_plan("pkg.demo", [pinned_zip(_entry("resource", "weights-a"))])
    capsule = tmp_path / "capsule"
    target = capsule / "operators" / "pkg.demo" / "asset-plan.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(plan), encoding="utf-8")
    store = tmp_path / "store"

    imported = _run("assets", "plan", "import", "--from-capsule", str(capsule),
                    "--store", str(store))
    assert imported.returncode == 0, imported.stderr
    receipts = json.loads(imported.stdout)["plans"]
    assert receipts[0]["operator"] == "pkg.demo"
    plan_id = receipts[0]["plan_id"]

    pending = _run("assets", "plan", "prepare", plan_id, "--store", str(store), "--check")
    assert pending.returncode == 3, pending.stderr
    report = json.loads(pending.stdout)
    assert report["status"] == "plan_missing"
    assert report["entries"][0]["state"] == "plan_missing"
    assert report["hint"].startswith("install the missing bytes")

    from operonsi.assets.store import AssetStore

    entry_dir = AssetStore(store).entry_path(
        {"kind": "resource", "id": "weights-a", "version": "1.0.0"})
    entry_dir.mkdir(parents=True)
    still_pending = _run("assets", "plan", "prepare", plan_id, "--store", str(store), "--check")
    assert still_pending.returncode == 3, still_pending.stderr
    assert json.loads(still_pending.stdout)["status"] == "plan_missing"
    (entry_dir / "payload.bin").write_bytes(b"x")
    from operonsi.assets.materialize import tree_sha256

    AssetStore(store).register(plan["entries"][0], tree_sha256(entry_dir))
    bogus = _run("assets", "plan", "prepare", plan_id, "--store", str(store), "--check")
    assert bogus.returncode == 3 and json.loads(bogus.stdout)["status"] == "plan_entry_mismatch"
    install_zips(tmp_path, AssetStore(store), plan["entries"])
    ready = _run("assets", "plan", "prepare", plan_id, "--store", str(store), "--check")
    assert ready.returncode == 0, ready.stderr
    assert json.loads(ready.stdout)["status"] == "plan_ready"


@pytest.mark.parametrize("action", ["build", "prepare"])
def test_cli_rejects_environment_lock(tmp_path, action):
    store = tmp_path / "store"
    args = ["--manifest", "manifest", "--keyring", "keys", "--from-capsule", "capsule"]
    result = _run("assets", "plan", action, *args, "--store", str(store), "--lock", "lock.json")
    assert result.returncode == 2
    assert "--lock" in result.stderr
    assert not store.exists()


def test_cli_prepare_reports_stale_after_key_rotation_with_capsule(tmp_path):
    entries = [_entry("resource", "weights-a")]
    manifest = tmp_path / "manifest.json"
    keyring = _write_manifest(manifest, entries)
    capsule = tmp_path / "capsule.json"
    capsule.write_text(json.dumps({"required_resources": ["weights-a"]}), encoding="utf-8")

    store = tmp_path / "store"
    built = _run("assets", "plan", "build", "--manifest", str(manifest),
                 "--keyring", str(keyring), "--from-capsule", str(capsule),
                 "--publish", "--store", str(store))
    assert built.returncode == 0, built.stderr
    plan = json.loads(built.stdout)["plan"]
    assert plan["manifest"] == {"key_id": KEY_ID, "seq": 7}

    rotated_key = Ed25519PrivateKey.generate()
    rotated = _write_manifest(manifest, entries, seq=8, key=rotated_key,
                              key_id="key-2027-01")
    prepared = _run("assets", "plan", "prepare", plan["plan_id"], "--store", str(store),
                    "--manifest", str(manifest), "--keyring", str(rotated),
                    "--from-capsule", str(capsule), "--check")
    assert prepared.returncode == 3, prepared.stderr
    report = json.loads(prepared.stdout)
    assert report["status"] == "plan_stale"
    assert report["reason"] == "manifest key changed"


def test_cli_verify_catalog_checks_environments_json(tmp_path):
    entries = [_entry("resource", "weights-a")]
    manifest = tmp_path / "manifest.json"
    keyring = _write_manifest(manifest, entries)
    catalog_dir = tmp_path / "library-seed"
    catalog_dir.mkdir()
    (catalog_dir / "resources.json").write_text(json.dumps({"resources": [
        {"id": "weights-a", "downloads": [
            {"path": "w/a.bin",
             "url": ["https://example.invalid/weights-a-1.0.0.zip"],
             "sha256": _sha("weights-a:1.0.0"), "bytes": 7}]}]}),
        encoding="utf-8")
    (catalog_dir / "environments.json").write_text(json.dumps({"environments": {"core": {
        "resources": ["ghost-resource"],
        "weights": [{"path": "w/b.bin",
                     "url": ["https://example.invalid/weights-a-1.0.0.zip"],
                     "sha256": _sha("weights-a:1.0.0"), "bytes": 7}]}}}),
        encoding="utf-8")

    result = _run("assets", "plan", "verify-catalog", "--manifest", str(manifest),
                  "--keyring", str(keyring), "--catalog", str(catalog_dir))
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["missing"] == ["ghost-resource"]
    assert report["resources_checked"] == 1
    assert report["environments_checked"] == 1
    assert report["ok"] is False

    as_file = _run("assets", "plan", "verify-catalog", "--manifest", str(manifest),
                   "--keyring", str(keyring), "--catalog", str(catalog_dir / "resources.json"))
    assert as_file.returncode == 1, as_file.stderr
    assert json.loads(as_file.stdout)["environments_checked"] == 1


def test_cli_import_plan_file_marks_external_and_is_idempotent(tmp_path):
    from operonsi.assets.plan import build_operator_plan

    plan = build_operator_plan("pkg.demo", [])
    source = tmp_path / "incoming.json"
    source.write_text(json.dumps(plan), encoding="utf-8")
    store = tmp_path / "store"

    first = _run("assets", "plan", "import", str(source), "--store", str(store))
    assert first.returncode == 0, first.stderr
    receipt = json.loads(first.stdout)["plans"][0]
    published = Path(receipt["path"])
    assert published.parent.name == "asset-plans"
    assert published.name.startswith("external-incoming-")
    document = json.loads(published.read_text(encoding="utf-8"))
    assert document["origin"]["kind"] == "external"
    assert document["origin"]["name"] == "incoming"

    second = _run("assets", "plan", "import", str(source), "--store", str(store))
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout)["plans"][0]["path"] == str(published)
