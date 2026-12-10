"""Keyring ceremony: generate, sign, rotate, verify (ASSET-MANIFEST-v1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from operon.assets.errors import AssetError
from operon.assets.manifest import (
    Keyring,
    generate_keypair,
    keyring_document,
    sign_manifest,
    verify_manifest,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _entry() -> dict:
    return {
        "kind": "interpreter",
        "id": "cpython-win-x64",
        "version": "3.11.9",
        "platform": "win-x64",
        "size": 1024,
        "sha256": "a" * 64,
        "urls": [{"url": "https://example.invalid/py.zip", "sha256": "b" * 64, "size": 1024}],
        "unpack": "zip",
        "interpreter": {"python": "3.11", "abi_tag": "cp311"},
    }


def _document(seq: int = 7) -> dict:
    return {
        "schema": "asset-manifest/1",
        "key_id": "key-a",
        "seq": seq,
        "issued_at": NOW.isoformat(),
        "expires_at": (NOW + timedelta(days=10)).isoformat(),
        "revoked_keys": [],
        "mirror_origin": "https://assets.example.invalid",
        "entries": [_entry()],
    }


def test_signed_manifest_verifies_against_published_keyring():
    private, public = generate_keypair()
    signed = sign_manifest(_document(), private, "key-a")
    keyring = keyring_document({"key-a": public})
    assert keyring["schema"] == "keyring/1" and keyring["revoked"] == []
    manifest = verify_manifest(signed, keyring=Keyring(keys={"key-a": public}, revoked=frozenset()))
    assert manifest["entries"][0]["id"] == "cpython-win-x64"


def test_rotation_retires_the_old_key():
    old_private, old_public = generate_keypair()
    new_private, new_public = generate_keypair()
    old_signed = sign_manifest(_document(), old_private, "key-a")
    new_signed = sign_manifest(_document(), new_private, "key-b")
    keyring = Keyring(keys={"key-a": old_public, "key-b": new_public}, revoked=frozenset({"key-a"}))
    verify_manifest(new_signed, keyring=keyring)
    with pytest.raises(AssetError) as error:
        verify_manifest(old_signed, keyring=keyring)
    assert error.value.code == "manifest_key_unknown"


def test_floor_seq_rejects_a_rolled_back_manifest():
    private, public = generate_keypair()
    signed = sign_manifest(_document(seq=7), private, "key-a")
    with pytest.raises(AssetError) as error:
        verify_manifest(signed, keyring=Keyring(keys={"key-a": public}, revoked=frozenset()), floor_seq=8)
    assert error.value.code == "manifest_stale"
