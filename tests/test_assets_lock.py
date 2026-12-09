"""Environment lock derivation and validation (design §10, M1)."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operon.assets.canonical import canonical_bytes
from operon.assets.errors import AssetError
from operon.assets.interpreter import assert_no_uv, choose_interpreter
from operon.assets.lock import build_environment_lock, validate_lock
from operon.assets.manifest import Keyring, verify_manifest

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
KEY_ID = "key-2026-12"


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _entry(kind, asset_id, requires=None, interpreter=None):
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
    if interpreter:
        entry["interpreter"] = interpreter
    return entry


def _manifest(entries):
    key = Ed25519PrivateKey.generate()
    document = {
        "schema": "asset-manifest/1",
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


def test_lock_records_interpreter_and_transitive_dependencies():
    manifest = _manifest(
        [
            _entry("interpreter", "cpython-3.11", interpreter={"python": "3.11", "abi_tag": "cp311", "standalone": True}),
            _entry("dependency-set", "aligner", requires=["models"]),
            _entry("resource", "models"),
            _entry("resource", "weights"),
        ]
    )
    lock = build_environment_lock(
        manifest,
        "cpython-3.11",
        dependency_ids=["aligner"],
        resource_ids=["weights"],
        platforms=["win-x64"],
    )
    assert lock["schema"] == "environment-lock/1"
    assert lock["interpreter"]["id"] == "cpython-3.11"
    assert lock["interpreter"]["sha256"] == _sha("cpython-3.11")
    assert [item["id"] for item in lock["resources"]] == ["models", "weights"]
    assert lock["platforms"] == ["win-x64"]
    assert lock["fingerprint"].startswith("sha256:")
    validate_lock(lock)


def test_python_tag_only_lock_is_rejected():
    with pytest.raises(AssetError) as error:
        validate_lock({"schema": "environment-lock/1", "interpreter": {"python": "3.11"}, "dependencies": [], "resources": []})
    assert error.value.code == "environment_incomplete"


def test_missing_dependency_is_reported():
    manifest = _manifest([_entry("interpreter", "cpython-3.11", interpreter={"python": "3.11"})])
    with pytest.raises(AssetError) as error:
        build_environment_lock(manifest, "cpython-3.11", dependency_ids=["nope"])
    assert error.value.code == "asset_entry_unknown"


def test_fingerprint_detects_edits():
    manifest = _manifest([_entry("interpreter", "cpython-3.11", interpreter={"python": "3.11"})])
    lock = build_environment_lock(manifest, "cpython-3.11")
    lock["interpreter"]["sha256"] = _sha("tampered")
    with pytest.raises(AssetError):
        validate_lock(lock)


def test_interpreter_selection_and_uv_guard():
    manifest = _manifest(
        [
            _entry("interpreter", "cpython-3.11-win", interpreter={"python": "3.11"}),
        ]
    )
    manifest = {**manifest, "entries": [{**manifest["entries"][0], "platform": "win-x64"}]}
    assert choose_interpreter(manifest, "win-x64")["id"] == "cpython-3.11-win"
    with pytest.raises(AssetError) as error:
        choose_interpreter(manifest, "linux-x64")
    assert error.value.code == "unsupported_platform"
    with pytest.raises(AssetError) as error:
        assert_no_uv(["uv", "pip", "install", "x"])
    assert error.value.code == "asset_uv_forbidden"
