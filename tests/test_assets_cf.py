"""CF-1..CF-22 guard fixtures driven through the real asset/capsule modules.

Each test loads ``fixtures/protocols/CF-*/fixture.json`` and exercises the
guard named by the fixture.  The fixtures are the contract: protocol tests
assert a stable ``AssetError.code`` and OS tests assert an ``errno``.
"""

import base64
import copy
import errno
import json
import shutil
import subprocess
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operon.assets.errors import AssetError
from operon.assets.interpreter import assert_no_uv, choose_interpreter
from operon.assets.manifest import (
    load_keyring,
    load_manifest,
    sign_manifest,
    verify_manifest,
)
from operon.assets.materialize import materialize
from operon.assets.store import AssetStore

ROOT = Path(__file__).resolve().parent
PROTOCOLS = ROOT / "fixtures" / "protocols"
KEY_ID = "test-key-1"


def _spec(guard):
    return json.loads((PROTOCOLS / guard / "fixture.json").read_text(encoding="utf-8"))


def _entry(**overrides):
    entry = {
        "id": "demo",
        "version": "1.0.0",
        "kind": "resource",
        "platform": "linux-x64",
        "sha256": "a" * 64,
        "size": 4,
        "unpack": "zip",
        "urls": [{"url": "https://example.invalid/demo.zip", "sha256": "a" * 64, "size": 4}],
    }
    entry.update(overrides)
    return entry


def _key_material():
    private = Ed25519PrivateKey.generate()
    raw = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return private, raw


def _signed(*, entry=None, seq=1, revoked=()):
    private, raw = _key_material()
    now = datetime.now(timezone.utc)
    document = {
        "schema": "asset-manifest/1",
        "seq": seq,
        "issued_at": (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": (now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "entries": [entry or _entry()],
    }
    signed = sign_manifest(document, private, KEY_ID)
    keyring = {
        "schema": "keyring/1",
        "keys": {KEY_ID: base64.b64encode(raw).decode("ascii")},
        "revoked": list(revoked),
    }
    return signed, keyring


def _zip(path, members):
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in members.items():
            bundle.writestr(name, data)
    return path


def _store(tmp_path, **kwargs):
    return AssetStore(tmp_path / "assets", **kwargs)


def test_fixtures_declare_their_guard_and_expected_result():
    expected = {
        "CF-1": "capsule_identity_mismatch",
        "CF-2": "manifest_signature_invalid",
        "CF-4": "capsule_path_rejected",
        "CF-8": "asset_untrusted_content",
        "CF-9": "manifest_stale",
        "CF-10": "manifest_key_unknown",
        "CF-11": "asset_link_escape",
        "CF-12": "asset_quota_exceeded",
        "CF-13": "capsule_identity_mismatch",
        "CF-18": "manifest_duplicate_key",
        "CF-19": "asset_untrusted_content",
        "CF-21": "manifest_signature_invalid",
        "CF-22": "asset_uv_forbidden",
    }
    for guard, code in expected.items():
        fixture = _spec(guard)
        assert fixture["id"] == guard == fixture["guard"]
        assert fixture["scenario"]
        assert fixture["assert_no_partial"] is True
        assert fixture["expected"]["kind"] == "protocol"
        assert fixture["expected"]["code"] == code
    assert _spec("CF-5")["expected"] == {"kind": "os", "errno": "ENOSPC"}


def test_cf2_wrong_signature_is_rejected():
    fixture = _spec("CF-2")
    signed, keyring = _signed()
    tampered = copy.deepcopy(signed)
    tampered["signature"] = base64.b64encode(b"0" * 64).decode("ascii")
    with pytest.raises(AssetError) as info:
        verify_manifest(tampered, keyring=load_keyring(keyring))
    assert info.value.code == fixture["expected"]["code"]


def test_cf5_store_precheck_propagates_enospc(tmp_path, monkeypatch):
    fixture = _spec("CF-5")
    store = _store(tmp_path)

    def no_space(_path):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(shutil, "disk_usage", no_space)
    with pytest.raises(OSError) as info:
        store.precheck([])
    assert info.value.errno == errno.ENOSPC
    assert fixture["expected"]["errno"] == "ENOSPC"


def test_cf8_declared_archive_pth_is_untrusted(tmp_path):
    fixture = _spec("CF-8")
    archive = _zip(tmp_path / "demo.zip", {"lib/evil.pth": b"import os\n"})
    store = _store(tmp_path)
    with pytest.raises(AssetError) as info:
        materialize(_entry(), archive, store)
    assert info.value.code == fixture["expected"]["code"]
    assert not store.entry_path(_entry()).exists()


def test_cf9_manifest_below_floor_seq_is_stale():
    fixture = _spec("CF-9")
    signed, keyring = _signed(seq=1)
    with pytest.raises(AssetError) as info:
        verify_manifest(signed, keyring=load_keyring(keyring), floor_seq=2)
    assert info.value.code == fixture["expected"]["code"]


def test_cf10_revoked_key_is_unknown_but_valid_control_passes():
    fixture = _spec("CF-10")
    signed, keyring = _signed()
    verify_manifest(signed, keyring=load_keyring(keyring))  # control

    revoked = dict(keyring, revoked=[KEY_ID])
    with pytest.raises(AssetError) as info:
        verify_manifest(signed, keyring=load_keyring(revoked))
    assert info.value.code == fixture["expected"]["code"]


def test_cf11_link_target_outside_store_is_rejected(tmp_path):
    fixture = _spec("CF-11")
    archive = _zip(tmp_path / "demo.zip", {"demo/payload.bin": b"data"})
    entry = _entry(
        links=[
            {
                "path": "demo/link",
                "target": "../../usr/bin/x",
                "target_sha256": "a" * 64,
            }
        ]
    )
    with pytest.raises(AssetError) as info:
        materialize(entry, archive, _store(tmp_path))
    assert info.value.code == fixture["expected"]["code"]


def test_cf12_download_exceeding_quota_is_rejected(tmp_path):
    fixture = _spec("CF-12")
    archive = _zip(tmp_path / "demo.zip", {"payload.bin": b"data"})
    store = _store(tmp_path, quota_bytes=1)
    with pytest.raises(AssetError) as info:
        materialize(_entry(), archive, store)
    assert info.value.code == fixture["expected"]["code"]
    assert not store.entry_path(_entry()).exists()


def test_cf18_duplicate_top_level_key_is_replayed():
    fixture = _spec("CF-18")
    signed, keyring = _signed()
    text = json.dumps(signed)
    text = text.replace('"seq": 1', '"seq": 1, "seq": 2', 1)
    with pytest.raises(AssetError) as info:
        load_manifest(text, load_keyring(keyring))
    assert info.value.code == fixture["expected"]["code"]


def test_cf18_duplicate_key_inside_an_entry_is_rejected():
    fixture = _spec("CF-18")
    signed, keyring = _signed()
    text = json.dumps(signed)
    text = text.replace('"id": "demo"', '"id": "demo", "id": "other"', 1)
    with pytest.raises(AssetError) as info:
        load_manifest(text, load_keyring(keyring))
    assert info.value.code == fixture["expected"]["code"]


def test_cf19_sitecustomize_in_archive_is_untrusted(tmp_path):
    fixture = _spec("CF-19")
    archive = _zip(tmp_path / "demo.zip", {"sitecustomize.py": b"import os\n"})
    store = _store(tmp_path)
    with pytest.raises(AssetError) as info:
        materialize(_entry(), archive, store)
    assert info.value.code == fixture["expected"]["code"]


def test_cf21_tampered_signed_manifest_is_rejected(tmp_path):
    fixture = _spec("CF-21")
    store = _store(tmp_path)
    entry = _entry()
    staged = store.entry_path(entry)
    staged.mkdir(parents=True)
    (staged / "payload.bin").write_bytes(b"data")
    AssetStore.mark_readonly(staged)

    signed, keyring = _signed(entry=entry)
    verify_manifest(signed, keyring=load_keyring(keyring))  # control
    before = sorted(path.relative_to(staged) for path in staged.rglob("*"))

    tampered = copy.deepcopy(signed)
    tampered["entries"][0]["sha256"] = "b" * 64
    with pytest.raises(AssetError) as info:
        verify_manifest(tampered, keyring=load_keyring(keyring))
    assert info.value.code == fixture["expected"]["code"]
    AssetStore.assert_readonly(staged)
    assert sorted(path.relative_to(staged) for path in staged.rglob("*")) == before


def _uv_manifest():
    entry = _entry(
        id="uv",
        kind="interpreter",
        version="0.5.0",
        sha256="c" * 64,
        size=1,
        unpack="none",
        interpreter={"python": "3.11", "id": "uv", "command": ["uv", "venv"]},
    )
    return _signed(entry=entry)


def test_cf22_uv_interpreter_entry_is_rejected_without_spawning(tmp_path, monkeypatch):
    fixture = _spec("CF-22")
    signed, keyring = _uv_manifest()
    manifest = load_manifest(json.dumps(signed), load_keyring(keyring))

    spawned = []

    def forbidden(*args, **kwargs):
        spawned.append(args)
        raise AssertionError("CF-22: a subprocess was spawned for uv")

    for name in ("run", "Popen", "call", "check_call", "check_output"):
        monkeypatch.setattr(subprocess, name, forbidden)

    with pytest.raises(AssetError) as info:
        choose_interpreter(manifest, "linux-x64")
    assert info.value.code == fixture["expected"]["code"]
    assert spawned == []


def test_cf22_undeclared_exec_bit_is_untrusted(tmp_path):
    """CF-22 also forbids executable runtime helpers that are not signed.

    ``AssetStore.untrusted_content`` must inspect mode bits, not only known
    import-hook names; this is the exec-bit half of the uv guard.
    """
    tree = tmp_path / "tree"
    (tree / "bin").mkdir(parents=True)
    uv = tree / "bin" / "uv"
    uv.write_bytes(b"#!/bin/sh\nexit 0\n")
    uv.chmod(0o755)
    with pytest.raises(AssetError) as info:
        AssetStore.ensure_clean(tree)
    assert info.value.code == "asset_untrusted_content"


def test_cf22_unpacked_filename_cannot_escape_the_stage(tmp_path):
    """A manifest ``filename`` must not escape the materialisation stage."""
    archive = tmp_path / "payload.bin"
    archive.write_bytes(b"data")
    store = _store(tmp_path)
    with pytest.raises(AssetError):
        materialize(_entry(unpack="none", filename="../escape"), archive, store)
    assert not (store.root / "escape").exists()
    assert not store.entry_path(_entry(unpack="none", filename="../escape")).exists()


def test_assert_no_uv_control_rejects_the_developer_tool():
    with pytest.raises(AssetError) as info:
        assert_no_uv(["python", "-m", "uv", "pip", "install", "requests"])
    assert info.value.code == "asset_uv_forbidden"
    assert_no_uv(["python", "-m", "pip", "install", "requests"])
