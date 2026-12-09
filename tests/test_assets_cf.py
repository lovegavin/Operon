"""One test per M1 CF fixture (design §17).

Every CF row owned by M1 has a fixture directory; a row without a fixture is
``not_run`` and cannot satisfy the M1 gate.
"""

from __future__ import annotations

import base64
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from operon.assets.canonical import canonical_bytes
from operon.assets.download import Downloader
from operon.assets.errors import AssetError
from operon.assets.interpreter import assert_no_uv
from operon.assets.materialize import materialize
from operon.assets.manifest import load_keyring, verify_manifest

cryptography = pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from operon.assets.store import AssetStore  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "protocols"


def _entry(**overrides):
    entry = {
        "kind": "resource",
        "id": "tool",
        "version": "1.0.0",
        "platform": "any",
        "size": 3,
        "sha256": "a" * 64,
        "urls": [{"url": "https://mirror.example.invalid/x.zip", "sha256": "a" * 64, "size": 3}],
        "unpack": "zip",
    }
    entry.update(overrides)
    return entry


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _key_material():
    key = Ed25519PrivateKey.generate()
    raw = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return key, raw


def _keyring(tmp_path, raw_public):
    payload = {
        "schema": "keyring/1",
        "serial": 1,
        "keys": {"key-1": base64.b64encode(raw_public).decode("ascii")},
        "revoked": [],
    }
    path = tmp_path / "keyring.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload, path


def _signed(tmp_path, *, entries=None, key_id="key-1", serial=1):
    key, raw_public = _key_material()
    expires = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
    document = {
        "schema": "asset-manifest/1",
        "seq": serial,
        "issued_at": _now(),
        "expires_at": expires.isoformat(),
        "key_id": key_id,
        "entries": entries or [_entry()],
    }
    signature = base64.b64encode(key.sign(canonical_bytes(document))).decode("ascii")
    keyring, _ = _keyring(tmp_path, raw_public)
    return {**document, "signature": signature}, keyring


def _archive(tmp_path, members):
    path = tmp_path / "asset.zip"
    with zipfile.ZipFile(path, "w") as bundle:
        for name, payload in members.items():
            bundle.writestr(name, payload)
    return path


def _store(tmp_path):
    store = AssetStore(tmp_path / "assets")
    store.root.mkdir(parents=True)
    return store


def _scenario_cf2(tmp_path):
    document, keyring = _signed(tmp_path)
    document["signature"] = "AA=="
    verify_manifest(document, keyring=load_keyring(keyring))


def _scenario_cf5(tmp_path, monkeypatch):
    import errno

    import operon.assets.materialize as module

    document, _ = _signed(tmp_path)
    archive = _archive(tmp_path, {"bin/tool": b"x"})

    def boom(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(module, "extract", boom)
    materialize(document["entries"][0], archive, _store(tmp_path))


def _scenario_cf8(tmp_path):
    document, _ = _signed(tmp_path)
    materialize(
        document["entries"][0], _archive(tmp_path, {"lib/evil.pth": b"import os\n"}), _store(tmp_path)
    )


def _scenario_cf9(tmp_path):
    document, keyring = _signed(tmp_path, serial=1)
    verify_manifest(document, keyring=load_keyring(keyring), floor_seq=2)


def _scenario_cf10(tmp_path):
    document, _ = _signed(tmp_path, key_id="other-key")
    other_keyring = _signed(tmp_path)[1]
    verify_manifest(document, keyring=load_keyring(other_keyring))


def _scenario_cf11(tmp_path):
    entry = _entry(links=[{"path": "data/x", "target": "../../usr/bin/x"}])
    document, _ = _signed(tmp_path, entries=[entry])
    materialize(document["entries"][0], _archive(tmp_path, {"bin/tool": b"x"}), _store(tmp_path))


def _scenario_cf12(tmp_path):
    downloader = Downloader(opener=lambda url: b"", max_bytes=1)
    downloader.download({"id": "big", "sha256": "a" * 64, "size": 100, "urls": []}, tmp_path / "x.zip")


def _scenario_cf18(tmp_path):
    path = tmp_path / "keyring.json"
    path.write_text(
        '{"schema": "keyring/1", "serial": 1, "keys": {}, "revoked": [], "serial": 2}',
        encoding="utf-8",
    )
    load_keyring(path.read_text(encoding="utf-8"))


def _scenario_cf19(tmp_path):
    document, _ = _signed(tmp_path)
    materialize(
        document["entries"][0],
        _archive(tmp_path, {"lib/sitecustomize.py": b"import os\n"}),
        _store(tmp_path),
    )


def _scenario_cf21(tmp_path):
    document, keyring = _signed(tmp_path)
    document["serial"] = 99
    verify_manifest(document, keyring=load_keyring(keyring))


def _scenario_cf22(tmp_path):
    assert_no_uv(["uv", "pip", "install", "openmm"])


SCENARIOS = {
    "CF-2": _scenario_cf2,
    "CF-5": _scenario_cf5,
    "CF-8": _scenario_cf8,
    "CF-9": _scenario_cf9,
    "CF-10": _scenario_cf10,
    "CF-11": _scenario_cf11,
    "CF-12": _scenario_cf12,
    "CF-18": _scenario_cf18,
    "CF-19": _scenario_cf19,
    "CF-21": _scenario_cf21,
    "CF-22": _scenario_cf22,
}


@pytest.mark.parametrize("fixture_id", sorted(SCENARIOS))
def test_cf_fixture(fixture_id, tmp_path, monkeypatch):
    spec = json.loads((FIXTURES / fixture_id / "fixture.json").read_text(encoding="utf-8"))
    assert spec["id"] == fixture_id and spec["milestone"] == "M1"
    with pytest.raises(AssetError) as error:
        if fixture_id == "CF-5":
            SCENARIOS[fixture_id](tmp_path, monkeypatch)
        else:
            SCENARIOS[fixture_id](tmp_path)
    assert error.value.code == spec["expected_error"], (fixture_id, error.value.code, error.value.message)
