"""Signed-manifest verification (ASSET-MANIFEST-v1 §2)."""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operon.assets.canonical import canonical_bytes
from operon.assets.errors import AssetError
from operon.assets.manifest import (
    Keyring,
    load_keyring,
    resolve_requires,
    select_entry,
    strict_loads,
    verify_manifest,
)

KEY_ID = "key-2026-12"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _sha(seed: str) -> str:
    import hashlib

    return hashlib.sha256(seed.encode()).hexdigest()


def _entry(kind: str, asset_id: str, platform: str = "any", **extra):
    entry = {
        "kind": kind,
        "id": asset_id,
        "version": "1.0.0",
        "platform": platform,
        "size": 10,
        "sha256": _sha(asset_id + platform),
        "urls": [{"url": f"https://example.invalid/{asset_id}.zip", "sha256": _sha(asset_id), "size": 10}],
        "unpack": "zip",
    }
    entry.update(extra)
    return entry


def _document(entries, seq=7, issued=NOW, expires=None, **extra):
    document = {
        "schema": "asset-manifest/1",
        "key_id": KEY_ID,
        "seq": seq,
        "issued_at": issued.isoformat(),
        "expires_at": (expires or issued + timedelta(days=10)).isoformat(),
        "revoked_keys": [],
        "mirror_origin": "https://assets.example.invalid",
        "entries": entries,
    }
    document.update(extra)
    return document


def _signed(document, key, key_id=KEY_ID):
    unsigned = {k: v for k, v in document.items() if k != "signature"}
    unsigned["key_id"] = key_id
    signature = base64.b64encode(key.sign(canonical_bytes(unsigned))).decode()
    body = dict(unsigned)
    body["signature"] = signature
    return body


def _keyring(key, revoked=()):
    raw = key.public_key().public_bytes_raw()
    return Keyring(keys={KEY_ID: raw}, revoked=frozenset(revoked))


def test_verifies_and_selects_platform_entry():
    key = Ed25519PrivateKey.generate()
    manifest = verify_manifest(
        _signed(
            _document(
                [
                    _entry("interpreter", "cpython-3.11", "win-x64", interpreter={"python": "3.11", "abi_tag": "cp311"}),
                    _entry("resource", "seqkit", "any"),
                ]
            ),
            key,
        ),
        keyring=_keyring(key),
        floor_seq=6,
        now=NOW,
    )
    assert manifest["seq"] == 7
    assert select_entry(manifest, "seqkit", "linux-x64")["platform"] == "any"
    assert select_entry(manifest, "cpython-3.11", "win-x64")["kind"] == "interpreter"


def test_tampered_manifest_is_rejected():
    key = Ed25519PrivateKey.generate()
    body = _signed(_document([_entry("resource", "seqkit")]), key)
    body["entries"][0]["size"] = 99
    with pytest.raises(AssetError) as error:
        verify_manifest(body, keyring=_keyring(key), now=NOW)
    assert error.value.code == "manifest_signature_invalid"


def test_revoked_and_unknown_keys_are_rejected():
    key = Ed25519PrivateKey.generate()
    alive = _signed(_document([_entry("resource", "seqkit")]), key)
    with pytest.raises(AssetError) as error:
        verify_manifest(alive, keyring=_keyring(key, revoked={KEY_ID}), now=NOW)
    assert error.value.code == "manifest_key_unknown"
    other = Ed25519PrivateKey.generate()
    with pytest.raises(AssetError) as error:
        verify_manifest(
            _signed(_document([_entry("resource", "seqkit")]), other, key_id="key-unknown"),
            keyring=_keyring(key),
            now=NOW,
        )
    assert error.value.code == "manifest_key_unknown"


def test_floor_stale_and_expired():
    key = Ed25519PrivateKey.generate()
    body = _signed(_document([_entry("resource", "seqkit")], seq=3), key)
    with pytest.raises(AssetError) as error:
        verify_manifest(body, keyring=_keyring(key), floor_seq=4, now=NOW)
    assert error.value.code == "manifest_stale"

    old = _signed(
        _document([_entry("resource", "seqkit")], issued=NOW - timedelta(days=20), expires=NOW - timedelta(days=1)),
        key,
    )
    with pytest.raises(AssetError) as error:
        verify_manifest(old, keyring=_keyring(key), now=NOW)
    assert error.value.code == "manifest_expired"


def test_validity_window_and_missing_sha_are_rejected():
    key = Ed25519PrivateKey.generate()
    long_window = _signed(
        _document([_entry("resource", "seqkit")], issued=NOW, expires=NOW + timedelta(days=31)),
        key,
    )
    with pytest.raises(AssetError):
        verify_manifest(long_window, keyring=_keyring(key), now=NOW)

    no_sha = _entry("resource", "seqkit")
    del no_sha["sha256"]
    with pytest.raises(AssetError):
        verify_manifest(_signed(_document([no_sha]), key), keyring=_keyring(key), now=NOW)


def test_duplicate_json_keys_are_rejected():
    with pytest.raises(AssetError) as error:
        strict_loads('{"seq": 1, "seq": 2}')
    assert error.value.code == "manifest_duplicate_key"


def test_keyring_roundtrip():
    key = Ed25519PrivateKey.generate()
    encoded = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    ring = load_keyring(json.dumps({"keys": {KEY_ID: encoded}, "revoked": []}))
    assert ring.public_key(KEY_ID) == key.public_key().public_bytes_raw()


def test_resolve_requires_is_transitive():
    key = Ed25519PrivateKey.generate()
    manifest = verify_manifest(
        _signed(
            _document(
                [
                    _entry("dependency-set", "aligner", requires=["models"]),
                    _entry("resource", "models"),
                ]
            ),
            key,
        ),
        keyring=_keyring(key),
        now=NOW,
    )
    assert [entry["id"] for entry in resolve_requires(manifest, "aligner")] == ["models", "aligner"]
