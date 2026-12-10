"""CF-1..CF-22 guard fixtures driven through the real asset/capsule modules.

Each test loads ``fixtures/protocols/CF-*/fixture.json`` and exercises the
guard named by the fixture.  The fixtures are the contract: protocol tests
assert a stable ``AssetError.code`` and OS tests assert an ``errno``.  The
fixture ``expected`` field uses the design §17 form ``protocol:<code>`` or
``os:<errno>``; shared ``cases`` add per-scenario coverage (CF-18, CF-22).
"""

from __future__ import annotations

import base64
import copy
import errno
import inspect
import json
import os
import shutil
import subprocess
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operon.assets import download as asset_download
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
GUARDS = sorted(path.parent.name for path in PROTOCOLS.glob("CF-*/fixture.json"))


def _spec(guard):
    return json.loads((PROTOCOLS / guard / "fixture.json").read_text(encoding="utf-8"))


def _code(expected):
    assert isinstance(expected, str) and expected.startswith("protocol:"), expected
    return expected.split(":", 1)[1]


def _case(fixture, case_id):
    cases = fixture.get("cases") or []
    matches = [case for case in cases if case.get("id") == case_id]
    assert len(matches) == 1, (fixture["id"], case_id, [case.get("id") for case in cases])
    return matches[0]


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


def _stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _signed(*, entry=None, seq=1, revoked=(), issued=None, expires=None):
    private, raw = _key_material()
    now = datetime.now(timezone.utc)
    document = {
        "schema": "asset-manifest/1",
        "seq": seq,
        "issued_at": _stamp(issued or (now - timedelta(minutes=5))),
        "expires_at": _stamp(expires or (now + timedelta(days=1))),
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


@pytest.mark.parametrize("guard", GUARDS)
def test_fixtures_declare_their_guard_and_expected_result(guard):
    fixture = _spec(guard)
    assert fixture["id"] == guard == fixture["guard"]
    assert fixture["scenario"]
    assert fixture["assert_no_partial"] is True
    outcome = fixture["expected"]
    assert isinstance(outcome, str), "P1-8: expected must be a protocol:/os: string"
    if outcome.startswith("protocol:"):
        assert isinstance(fixture.get("protocol"), str) and fixture["protocol"]
    else:
        assert outcome == f"os:{fixture['os']}"


def test_cf2_wrong_signature_is_rejected():
    fixture = _spec("CF-2")
    signed, keyring = _signed()
    tampered = copy.deepcopy(signed)
    tampered["signature"] = base64.b64encode(b"0" * 64).decode("ascii")
    with pytest.raises(AssetError) as info:
        verify_manifest(tampered, keyring=load_keyring(keyring))
    assert info.value.code == _code(fixture["expected"])


def test_cf5_store_precheck_propagates_enospc(tmp_path, monkeypatch):
    fixture = _spec("CF-5")
    assert fixture["expected"] == "os:ENOSPC"
    store = _store(tmp_path)

    def no_space(_path):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(shutil, "disk_usage", no_space)
    with pytest.raises(OSError) as info:
        store.precheck([])
    assert info.value.errno == errno.ENOSPC


def test_cf8_declared_archive_pth_is_untrusted(tmp_path):
    fixture = _spec("CF-8")
    archive = _zip(tmp_path / "demo.zip", {"lib/evil.pth": b"import os\n"})
    store = _store(tmp_path)
    with pytest.raises(AssetError) as info:
        materialize(_entry(), archive, store)
    assert info.value.code == _code(fixture["expected"])
    assert not store.entry_path(_entry()).exists()


def test_cf9_manifest_below_floor_seq_is_stale():
    fixture = _spec("CF-9")
    signed, keyring = _signed(seq=1)
    with pytest.raises(AssetError) as info:
        verify_manifest(signed, keyring=load_keyring(keyring), floor_seq=2)
    assert info.value.code == _code(fixture["expected"])


def test_cf10_revoked_key_is_unknown_but_valid_control_passes():
    fixture = _spec("CF-10")
    signed, keyring = _signed()
    verify_manifest(signed, keyring=load_keyring(keyring))  # control

    revoked = dict(keyring, revoked=[KEY_ID])
    with pytest.raises(AssetError) as info:
        verify_manifest(signed, keyring=load_keyring(revoked))
    assert info.value.code == _code(fixture["expected"])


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
    assert info.value.code == _code(fixture["expected"])


def test_cf12_download_exceeding_quota_is_rejected(tmp_path):
    fixture = _spec("CF-12")
    archive = _zip(tmp_path / "demo.zip", {"payload.bin": b"data"})
    store = _store(tmp_path, quota_bytes=1)
    with pytest.raises(AssetError) as info:
        materialize(_entry(), archive, store)
    assert info.value.code == _code(fixture["expected"])
    assert not store.entry_path(_entry()).exists()


def test_cf18_fixture_lists_the_four_required_cases():
    fixture = _spec("CF-18")
    cases = {case["id"]: case for case in fixture["cases"]}
    assert set(cases) == {"duplicate_key", "unknown_key", "expired", "replay"}
    assert len({case["expected"] for case in cases.values()}) == 4
    assert fixture["expected"] in {case["expected"] for case in cases.values()}


def test_cf18_duplicate_top_level_key_is_rejected():
    fixture = _spec("CF-18")
    signed, keyring = _signed()
    text = json.dumps(signed)
    text = text.replace('"seq": 1', '"seq": 1, "seq": 2', 1)
    with pytest.raises(AssetError) as info:
        load_manifest(text, load_keyring(keyring))
    assert info.value.code == _code(_case(fixture, "duplicate_key")["expected"])


def test_cf18_duplicate_key_inside_an_entry_is_rejected():
    fixture = _spec("CF-18")
    signed, keyring = _signed()
    text = json.dumps(signed)
    text = text.replace('"id": "demo"', '"id": "demo", "id": "other"', 1)
    with pytest.raises(AssetError) as info:
        load_manifest(text, load_keyring(keyring))
    assert info.value.code == _code(_case(fixture, "duplicate_key")["expected"])


def test_cf18_unknown_signing_key_is_rejected():
    fixture = _spec("CF-18")
    signed, keyring = _signed()
    stranger = dict(keyring, keys={"stranger": keyring["keys"][KEY_ID]})
    with pytest.raises(AssetError) as info:
        load_manifest(json.dumps(signed), load_keyring(stranger))
    assert info.value.code == _code(_case(fixture, "unknown_key")["expected"])


def test_cf18_expired_manifest_is_rejected():
    fixture = _spec("CF-18")
    now = datetime.now(timezone.utc)
    signed, keyring = _signed(
        issued=now - timedelta(days=20),
        expires=now - timedelta(days=1),
    )
    with pytest.raises(AssetError) as info:
        verify_manifest(signed, keyring=load_keyring(keyring))
    assert info.value.code == _code(_case(fixture, "expired")["expected"])


def test_cf18_replayed_sequence_is_rejected():
    fixture = _spec("CF-18")
    signed, keyring = _signed(seq=2)
    keys = load_keyring(keyring)
    verify_manifest(signed, keyring=keys, floor_seq=1)  # control: seq above the floor
    with pytest.raises(AssetError) as info:
        verify_manifest(signed, keyring=keys, floor_seq=2)
    assert info.value.code == _code(_case(fixture, "replay")["expected"])


def test_cf19_sitecustomize_in_archive_is_untrusted(tmp_path):
    fixture = _spec("CF-19")
    archive = _zip(tmp_path / "demo.zip", {"sitecustomize.py": b"import os\n"})
    store = _store(tmp_path)
    with pytest.raises(AssetError) as info:
        materialize(_entry(), archive, store)
    assert info.value.code == _code(fixture["expected"])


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
    assert info.value.code == _code(fixture["expected"])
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


def _interpreter_manifest(command, *, asset_id="cpython-3.11"):
    entry = _entry(
        id=asset_id,
        kind="interpreter",
        version="3.11.9",
        sha256="d" * 64,
        size=1,
        unpack="none",
        interpreter={"python": "3.11", "id": asset_id, "command": list(command)},
    )
    return _signed(entry=entry)


def test_cf22_fixture_lists_uv_and_network_install_cases():
    cases = {case["id"]: case for case in _spec("CF-22")["cases"]}
    assert set(cases) == {"uv_binary", "network_install"}
    assert cases["uv_binary"]["expected"] == "protocol:asset_uv_forbidden"
    assert cases["network_install"]["expected"].startswith("protocol:")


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
    assert info.value.code == _code(_case(fixture, "uv_binary")["expected"])
    assert spawned == []


def test_cf22_choose_interpreter_never_returns_uv_or_venv_paths():
    fixture = _spec("CF-22")
    case = _case(fixture, "uv_binary")

    signed, keyring = _interpreter_manifest(["bin/python3.11"])
    manifest = load_manifest(json.dumps(signed), load_keyring(keyring))
    entry = choose_interpreter(manifest, "linux-x64")
    parts = [str(entry["id"]), *map(str, entry["interpreter"]["command"])]
    assert all(os.path.basename(part).lower() not in {"uv", "uv.exe"} for part in parts)
    assert all(
        segment.lower() not in {".venv", "venv"}
        for part in parts
        for segment in part.replace("\\", "/").split("/")
    )

    for command in (["uv", "venv"], ["/home/demo/.venv/bin/python"], ["venv/bin/python"]):
        signed, keyring = _interpreter_manifest(command)
        manifest = load_manifest(json.dumps(signed), load_keyring(keyring))
        with pytest.raises(AssetError) as info:
            choose_interpreter(manifest, "linux-x64")
        assert info.value.code == _code(case["expected"])


def test_cf22_materialize_requires_a_local_artifact(tmp_path, monkeypatch):
    fixture = _spec("CF-22")
    case = _case(fixture, "network_install")
    downloads = []
    spawned = []

    class FakeDownloader:
        def __init__(self, *args, **kwargs):
            pass

        def download(self, entry, destination, **kwargs):
            downloads.append((entry["id"], str(destination)))
            raise AssertionError("CF-22: materialisation must not download")

    def forbidden(*args, **kwargs):
        spawned.append(args)
        raise AssertionError("CF-22: a subprocess was spawned to install an artifact")

    monkeypatch.setattr(asset_download, "Downloader", FakeDownloader)
    for name in ("run", "Popen", "call", "check_call", "check_output"):
        monkeypatch.setattr(subprocess, name, forbidden)

    parameters = inspect.signature(materialize).parameters
    assert "url" not in parameters
    assert "downloader" not in parameters

    store = _store(tmp_path)
    entry = _entry()
    for remote in ("https://example.invalid/demo.zip", str(tmp_path / "missing.zip")):
        with pytest.raises(AssetError) as info:
            materialize(entry, remote, store)
        assert info.value.code == _code(case["expected"])
    assert downloads == []
    assert spawned == []
    assert not store.entry_path(entry).exists()
    assert not store.root.exists()


def test_cf22_download_path_rejects_network_install_urls(tmp_path):
    opened = []

    def opener(url):
        opened.append(url)
        raise AssertionError("CF-22: network install attempted")

    downloader = asset_download.Downloader(opener=opener)
    entry = _entry(urls=[{"url": "http://mirror.invalid/uv", "sha256": "a" * 64, "size": 4}])
    with pytest.raises(AssetError) as info:
        downloader.download(entry, tmp_path / "out")
    assert info.value.code == "asset_url_rejected"
    assert opened == []
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "out.part").exists()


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