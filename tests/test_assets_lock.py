"""The fixed interpreter is outside docs/protocol/asset-plan.md."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operonsi.assets.canonical import canonical_bytes
from operonsi.assets.errors import AssetError
from operonsi.assets.download import Downloader
from operonsi.assets.install import install_plan
from operonsi.assets.materialize import materialize
from operonsi.assets.plan import build_operator_plan, build_plan_from_capsule, finalize_plan, validate_plan
from operonsi.assets.store import AssetStore
from operonsi.assets.manifest import Keyring, verify_manifest

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
KEY_ID = "key-2026-12"


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _entry(kind, asset_id, requires=None):
    entry = {
        "kind": kind,
        "id": asset_id,
        "version": "1.0.0",
        "platform": "any",
        "size": 1,
        "sha256": _sha(asset_id),
        "urls": [],
        "unpack": "none",
    }
    if requires:
        entry["requires"] = requires
    return entry


def _manifest(entries):
    key = Ed25519PrivateKey.generate()
    document = {
        "schema": "asset-manifest",
        "key_id": KEY_ID,
        "seq": 1,
        "issued_at": NOW.isoformat(),
        "expires_at": (NOW + timedelta(days=5)).isoformat(),
        "revoked_keys": [],
        "mirror_origin": "https://assets.example.invalid",
        "entries": entries,
    }
    signature = base64.b64encode(key.sign(canonical_bytes(document))).decode()
    keyring = Keyring(keys={KEY_ID: key.public_key().public_bytes_raw()})
    return verify_manifest({**document, "signature": signature}, keyring=keyring, now=NOW)


def test_capsule_selects_only_declared_artifacts_and_their_dependencies():
    manifest = _manifest([
        _entry("dependency-set", "aligner", requires=["models"]),
        _entry("resource", "models"),
        _entry("resource", "weights"),
        _entry("resource", "unused"),
    ])
    plan = build_plan_from_capsule({
        "required_dependencies": ["aligner"], "required_resources": ["weights", "models"],
    }, manifest, "win-x64")
    assert [(item["id"], item["sha256"]) for item in plan["entries"]] == [
        (name, _sha(name)) for name in ("aligner", "models", "weights")
    ]
    assert plan["platform"] == "win-x64"
    assert "interpreter" not in plan
    plan["entries"][0]["sha256"] = _sha("tampered")
    with pytest.raises(AssetError) as error:
        validate_plan(plan)
    assert error.value.code == "asset_plan_id_mismatch"


def test_missing_dependency_is_reported():
    manifest = _manifest([_entry("dependency-set", "tools", requires=["nope"])])
    with pytest.raises(AssetError) as error:
        build_plan_from_capsule({"required_dependencies": ["tools"]}, manifest, "any")
    assert error.value.code == "asset_entry_unknown"


@pytest.mark.parametrize("field", [
    "interpreter", "interpreter_version", "environment_lock", "environment_lock_sha256",
    "slot", "required_slots", "slot_version", "python", "python_version",
])
def test_runtime_selectors_rejected_before_projection_or_persistence(field, tmp_path):
    item = _entry("resource", "weights")
    manifest = _manifest([item])
    capsule = {"required_resources": ["weights"]}
    plan = build_plan_from_capsule(capsule, manifest, "any")
    extra = {field: {"python": "3.11"}}
    with pytest.raises(AssetError):
        build_plan_from_capsule({**capsule, **extra}, manifest, "any")
    with pytest.raises(AssetError):
        _manifest([{**item, **extra}])
    with pytest.raises(AssetError):
        build_operator_plan("demo", [{**item, **extra}])
    for bad in ({**plan, **extra}, {**plan, "source": {**plan["source"], **extra}},
                {**plan, "source": {"type": "lock", "lock_id": "old"}}):
        with pytest.raises(AssetError):
            finalize_plan(bad)
        with pytest.raises(AssetError):
            install_plan(bad, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("extra", [
    {"kind": "interpreter"}, {"interpreter": {"command": ["uv"]}}, {"slot": "3.11"},
])
def test_reject_before_download_materialization_or_index_write(extra, tmp_path):
    item = {**_entry("resource", "runtime"), **extra}
    with pytest.raises(AssetError):
        _manifest([item])
    with pytest.raises(AssetError):
        Downloader(opener=lambda *a, **kw: pytest.fail("network access")).download(
            item, tmp_path / "cache" / "file", url="https://example.invalid/artifact")
    with pytest.raises(AssetError) as error:
        materialize(item, tmp_path / "file", AssetStore(tmp_path / "assets"))
    assert error.value.code == "asset_schema_invalid"
    assert not list(tmp_path.iterdir())
