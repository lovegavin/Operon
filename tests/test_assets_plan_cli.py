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
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operon.assets.canonical import canonical_bytes

REPO = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
KEY_ID = "key-2026-12"


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _entry(kind, asset_id, version="1.0.0", requires=None, interpreter=None):
    entry = {
        "kind": kind,
        "id": asset_id,
        "version": version,
        "platform": "any",
        "size": 7,
        "sha256": _sha(f"{asset_id}:{version}"),
        "urls": [{"url": f"https://example.invalid/{asset_id}-{version}.zip",
                  "sha256": _sha(f"{asset_id}:{version}"), "size": 7}],
        "unpack": "none" if kind == "interpreter" else "zip",
    }
    if requires:
        entry["requires"] = list(requires)
    if interpreter:
        entry["interpreter"] = interpreter
    return entry


def _write_manifest(path: Path, entries, seq=7):
    key = Ed25519PrivateKey.generate()
    document = {
        "schema": "asset-manifest/1",
        "key_id": KEY_ID,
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
        json.dumps({"keys": {KEY_ID: base64.b64encode(key.public_key().public_bytes_raw()).decode()}}),
        encoding="utf-8",
    )
    return keyring


def _run(*args, cwd=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO)
    return subprocess.run(
        [sys.executable, "-m", "operon", *args],
        cwd=cwd or REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_cli_build_publish_list_show_prepare_remove(tmp_path):
    entries = [
        _entry("interpreter", "py", interpreter={"python": "3.11", "abi_tag": "cp311"}),
        _entry("dependency-set", "numpy-wheel"),
        _entry("resource", "weights-a"),
    ]
    manifest = tmp_path / "manifest.json"
    keyring = _write_manifest(manifest, entries)

    capsule = tmp_path / "capsule.json"
    capsule.write_text(json.dumps({
        "schema": "capsule-manifest/1",
        "required_dependencies": ["numpy-wheel"],
        "required_resources": ["weights-a"],
        "plan_sha256": "a" * 64,
        "environment_lock_sha256": "b" * 64,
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
    assert (store / "plans" / f"{plan['plan_id']}.json").is_file()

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

    from operon.assets.store import AssetStore

    store_view = AssetStore(store)
    for entry in plan["entries"]:
        store_view.entry_path(entry).mkdir(parents=True, exist_ok=True)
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
    from operon.assets.plan import build_operator_plan

    sha = _sha("pkg.demo:weights-a")
    plan = build_operator_plan("pkg.demo", [{
        "id": "weights-a", "version": "1.0.0", "kind": "resource", "platform": "any",
        "sha256": sha, "size": 5, "unpack": "zip",
        "urls": [{"url": "https://example.invalid/weights-a.zip", "sha256": sha, "size": 5}],
    }])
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
    assert report["entries"][0]["urls"] == ["https://example.invalid/weights-a.zip"]
    assert report["hint"].startswith("upload the capsule's operator plans")

    from operon.assets.store import AssetStore

    AssetStore(store).entry_path(
        {"kind": "resource", "id": "weights-a", "version": "1.0.0"}).mkdir(parents=True)
    ready = _run("assets", "plan", "prepare", plan_id, "--store", str(store), "--check")
    assert ready.returncode == 0, ready.stderr
    assert json.loads(ready.stdout)["status"] == "plan_ready"
