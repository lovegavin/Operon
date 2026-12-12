"""Deterministic asset plans (design section 2.9.5 / D50)."""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operon.assets.canonical import canonical_bytes
from operon.assets.errors import AssetError
from operon.assets.lock import build_environment_lock
from operon.assets.manifest import Keyring, verify_manifest
from operon.assets.plan import (
    STATUS_MISMATCH,
    STATUS_MISSING,
    STATUS_READY,
    STATUS_STALE,
    build_plan_from_capsule,
    build_plan_from_lock,
    check_legacy_catalog,
    list_plans,
    load_plan,
    plan_path,
    prepare_plan,
    publish_plan,
    remove_plan,
    validate_plan,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
KEY_ID = "key-2026-12"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _entry(kind, asset_id, platform="any", requires=None, version="1.0.0", interpreter=None):
    entry = {
        "kind": kind,
        "id": asset_id,
        "version": version,
        "platform": platform,
        "size": len(asset_id) + 1,
        "sha256": _sha(f"{asset_id}:{version}:{platform}"),
        "urls": [
            {
                "url": f"https://example.invalid/{asset_id}-{version}.zip",
                "sha256": _sha(f"{asset_id}:{version}:{platform}"),
                "size": len(asset_id) + 1,
            }
        ],
        "unpack": "none" if kind == "interpreter" else "zip",
    }
    if requires:
        entry["requires"] = list(requires)
    if interpreter:
        entry["interpreter"] = interpreter
    return entry


def _manifest(entries, seq=7, key=None, key_id=KEY_ID):
    key = key or Ed25519PrivateKey.generate()
    document = {
        "schema": "asset-manifest/1",
        "key_id": key_id,
        "seq": seq,
        "issued_at": NOW.isoformat(),
        "expires_at": (NOW + timedelta(days=5)).isoformat(),
        "revoked_keys": [],
        "mirror_origin": "https://assets.example.invalid",
        "entries": entries,
    }
    signature = base64.b64encode(key.sign(canonical_bytes(document))).decode()
    keyring = Keyring(keys={key_id: key.public_key().public_bytes_raw()})
    return verify_manifest({**document, "signature": signature}, keyring=keyring, now=NOW), key


def _entries():
    return [
        _entry("interpreter", "py", interpreter={"python": "3.11", "abi_tag": "cp311"}),
        _entry("dependency-set", "numpy-wheel"),
        _entry("dependency-set", "analysis-pack", requires=["numpy-wheel"]),
        _entry("resource", "weights-a"),
    ]


def _lock(manifest):
    return build_environment_lock(
        manifest, "py", dependency_ids=["analysis-pack"], resource_ids=["weights-a"]
    )


def test_build_from_lock_records_selectors_only():
    manifest, _ = _manifest(_entries())
    plan = build_plan_from_lock(_lock(manifest), manifest)

    assert plan["schema"] == "asset-plan/1"
    assert plan["source"]["type"] == "lock"
    assert plan["manifest"] == {"key_id": KEY_ID, "seq": 7}
    assert [entry["id"] for entry in plan["entries"]] == ["analysis-pack", "numpy-wheel", "py", "weights-a"]
    for entry in plan["entries"]:
        assert set(entry) == {"id", "version", "kind", "platform", "sha256", "size", "unpack"}
    assert plan["bytes_total"] == sum(entry["size"] for entry in plan["entries"])


def test_plan_identity_ignores_created_at():
    manifest, _ = _manifest(_entries())
    lock = _lock(manifest)
    first = build_plan_from_lock(lock, manifest)
    second = build_plan_from_lock(lock, manifest)
    assert first["plan_id"] == second["plan_id"]


def test_validation_rejects_addresses_and_tampering():
    manifest, _ = _manifest(_entries())
    plan = build_plan_from_lock(_lock(manifest), manifest)

    with_urls = {**plan, "entries": [{**plan["entries"][0], "urls": ["https://evil.invalid/x"]}]}
    with pytest.raises(AssetError, match="each entry url must be an object"):
        validate_plan(with_urls)

    tampered = {**plan, "entries": [
        {**entry, "sha256": "0" * 64} if index == 0 else entry
        for index, entry in enumerate(plan["entries"])
    ]}
    with pytest.raises(AssetError) as caught:
        validate_plan(tampered)
    assert caught.value.code == "asset_plan_id_mismatch"


def test_publish_list_load_remove_roundtrip(tmp_path):
    manifest, _ = _manifest(_entries())
    plan = build_plan_from_lock(_lock(manifest), manifest)

    path = publish_plan(tmp_path, plan)
    assert path == tmp_path / "asset-plans" / f"manual-plan-{plan['plan_id'][:16]}.json"
    loaded = load_plan(path)
    assert loaded["plan_id"] == plan["plan_id"]
    assert loaded["origin"]["kind"] == "manual"
    assert loaded["origin"]["name"] == "plan"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o444
    assert [item["plan_id"] for item in list_plans(tmp_path)] == [plan["plan_id"]]
    assert publish_plan(tmp_path, plan) == path
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o444
    assert not list(path.parent.glob(".plan-*.json"))

    assert remove_plan(tmp_path, plan["plan_id"]) is True
    assert remove_plan(tmp_path, plan["plan_id"]) is False
    assert list_plans(tmp_path) == []


def test_prepare_ready_then_stale_when_key_changes():
    manifest, _ = _manifest(_entries())
    plan = build_plan_from_lock(_lock(manifest), manifest)
    assert prepare_plan(plan, manifest)["status"] == STATUS_READY

    newer, _ = _manifest(_entries(), seq=8)
    assert prepare_plan(plan, newer)["status"] == STATUS_READY

    other_key = Ed25519PrivateKey.generate()
    rotated, _ = _manifest(_entries(), seq=8, key=other_key, key_id="key-2027-01")
    released = prepare_plan(plan, rotated)
    assert released["status"] == STATUS_STALE
    assert released["reason"] == "manifest key changed"


def test_prepare_reports_mismatch_and_missing(tmp_path):
    manifest, _ = _manifest(_entries())
    plan = build_plan_from_lock(_lock(manifest), manifest)

    drifted = [dict(entry) for entry in _entries()]
    for entry in drifted:
        if entry["id"] == "numpy-wheel":
            entry["version"] = "2.0.0"
            entry["sha256"] = _sha("numpy-wheel:2.0.0:any")
    changed, _ = _manifest(drifted, seq=8)
    result = prepare_plan(plan, changed)
    assert result["status"] == STATUS_MISMATCH
    assert result["needs_assets"] == ["numpy-wheel"]

    missing = prepare_plan(plan, manifest, store_root=tmp_path)
    assert missing["status"] == STATUS_MISSING
    assert set(missing["needs_assets"]) == {"py", "analysis-pack", "numpy-wheel", "weights-a"}


def test_capsule_plan_derives_from_required_assets():
    manifest, _ = _manifest(_entries())
    capsule = {
        "schema": "capsule-manifest/1",
        "required_dependencies": ["analysis-pack"],
        "required_resources": ["weights-a"],
        "plan_sha256": "a" * 64,
        "environment_lock_sha256": "b" * 64,
    }
    plan = build_plan_from_capsule(capsule, manifest)
    assert plan["source"]["type"] == "capsule"
    assert [entry["id"] for entry in plan["entries"]] == ["analysis-pack", "numpy-wheel", "weights-a"]
    assert build_plan_from_capsule(capsule, manifest)["source"]["capsule_sha256"] == plan["source"]["capsule_sha256"]

    with pytest.raises(AssetError) as caught:
        build_plan_from_capsule({"schema": "capsule-manifest/1"}, manifest)
    assert caught.value.code == "asset_plan_empty"


def test_legacy_catalog_consistency_flags_drift():
    entries = _entries()
    manifest, _ = _manifest(entries)
    matched = [entry for entry in entries if entry["id"] == "weights-a"][0]
    catalog = {
        "resources": [
            {
                "id": "weights-a",
                "downloads": [
                    {
                        "path": "weights/a.bin",
                        "url": ["https://example.invalid/weights-a-1.0.0.zip"],
                        "sha256": matched["urls"][0]["sha256"],
                    }
                ],
            }
        ]
    }
    result = check_legacy_catalog(manifest, catalog)
    assert result["ok"] is True
    assert result["undigested_downloads"] == 0

    catalog["resources"].append({"id": "ghost", "downloads": []})
    catalog["resources"].append(
        {"id": "weights-a", "downloads": [{"path": "weights/b.bin", "url": ["https://elsewhere.invalid/b.bin"]}]}
    )
    drifted = check_legacy_catalog(manifest, catalog)
    assert drifted["ok"] is False
    assert drifted["missing"] == ["ghost"]
    assert drifted["url_mismatches"]
    assert drifted["undigested_downloads"] == 1


# ---------------------------------------------------------------------------
# Operator-authored plans (one asset plan, authored next to the operator)
# ---------------------------------------------------------------------------
def _author_plan(operator="pkg.demo", asset_id="weights-a", version="1.0.0", digest=None):
    from operon.assets.plan import build_operator_plan

    sha = digest or _sha(f"{operator}:{asset_id}")
    return build_operator_plan(operator, [{
        "id": asset_id, "version": version, "kind": "resource", "platform": "any",
        "sha256": sha, "size": 5, "unpack": "zip",
        "urls": [{"url": f"https://example.invalid/{asset_id}.zip", "sha256": sha, "size": 5}],
    }])


def test_operator_plan_carries_urls_and_prepares_without_manifest(tmp_path):
    from operon.assets.plan import prepare_authored_plan
    from operon.assets.store import AssetStore

    plan = _author_plan()
    assert validate_plan(plan)["source"] == {"type": "operator", "operator": "pkg.demo"}
    assert plan["manifest"] is None
    published = publish_plan(tmp_path, plan)
    assert load_plan(published)["plan_id"] == plan["plan_id"]

    pending = prepare_authored_plan(plan, tmp_path)
    assert pending["status"] == STATUS_MISSING
    assert pending["entries"][0]["urls"] == ["https://example.invalid/weights-a.zip"]
    assert pending["hint"].startswith("upload the capsule's operator plans")

    entry_dir = AssetStore(tmp_path).entry_path(
        {"kind": "resource", "id": "weights-a", "version": "1.0.0"})
    entry_dir.mkdir(parents=True)
    assert prepare_authored_plan(plan, tmp_path)["status"] == STATUS_MISSING
    (entry_dir / "payload.bin").write_bytes(b"x")
    assert prepare_authored_plan(plan, tmp_path)["status"] == STATUS_READY


def test_operator_plan_rejects_non_http_addresses():
    from operon.assets.plan import build_operator_plan

    with pytest.raises(AssetError) as caught:
        build_operator_plan("pkg.demo", [{
            "id": "weights-a", "version": "1.0.0", "kind": "resource", "platform": "any",
            "sha256": _sha("a"), "size": 5, "unpack": "zip",
            "urls": [{"url": "ftp://example.invalid/a.zip"}],
        }])
    assert caught.value.code == "asset_schema_invalid"


def test_import_operator_plans_from_capsule(tmp_path):
    from operon.assets.plan import import_operator_plans

    capsule = tmp_path / "capsule"
    for operator, asset_id in (("pkg.one", "weights-a"), ("pkg.two", "weights-b")):
        target = capsule / "operators" / operator / "asset-plan.json"
        target.parent.mkdir(parents=True)
        target.write_text(
            __import__("json").dumps(_author_plan(operator, asset_id)), encoding="utf-8")

    receipts = import_operator_plans(tmp_path / "store", capsule)
    assert [receipt["operator"] for receipt in receipts] == ["pkg.one", "pkg.two"]
    assert len(list_plans(tmp_path / "store")) == 2


def test_import_operator_plans_rejects_conflicting_checksums(tmp_path):
    from operon.assets.plan import import_operator_plans

    capsule = tmp_path / "capsule"
    first = capsule / "operators" / "pkg.one" / "asset-plan.json"
    first.parent.mkdir(parents=True)
    first.write_text(__import__("json").dumps(_author_plan("pkg.one", "weights-a")), encoding="utf-8")
    second = capsule / "operators" / "pkg.two" / "asset-plan.json"
    second.parent.mkdir(parents=True)
    second.write_text(
        __import__("json").dumps(_author_plan("pkg.two", "weights-a", digest=_sha("other"))),
        encoding="utf-8")

    with pytest.raises(AssetError) as caught:
        import_operator_plans(tmp_path / "store", capsule)
    assert caught.value.code == "asset_plan_conflict"


def test_publish_uses_readonly_mode_and_leaves_no_temporary(tmp_path):
    manifest, _ = _manifest(_entries())
    plan = build_plan_from_lock(_lock(manifest), manifest)

    path = publish_plan(tmp_path, plan)
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o444
    assert publish_plan(tmp_path, plan) == path
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o444
    assert not list(path.parent.glob(".plan-*.json"))


def test_plan_path_rejects_traversal_and_invalid_hex(tmp_path):
    with pytest.raises(AssetError) as caught:
        plan_path(tmp_path, "../../etc/passwd")
    assert caught.value.code == "asset_schema_invalid"
    with pytest.raises(AssetError):
        plan_path(tmp_path, "A" * 64)
    assert plan_path(tmp_path, "a" * 64).name == "a" * 64 + ".json"


def test_list_plans_ignores_non_plan_json_files(tmp_path):
    manifest, _ = _manifest(_entries())
    plan = build_plan_from_lock(_lock(manifest), manifest)
    path = publish_plan(tmp_path, plan)
    payload = path.read_text(encoding="utf-8")
    (path.parent / "copy.json").write_text(payload, encoding="utf-8")
    (path.parent / ".plan-00000000.json").write_text(payload, encoding="utf-8")
    assert [item["plan_id"] for item in list_plans(tmp_path)] == [plan["plan_id"]]


def test_prepare_requires_non_empty_entry_directories(tmp_path):
    from operon.assets.store import AssetStore

    manifest, _ = _manifest(_entries())
    plan = build_plan_from_lock(_lock(manifest), manifest)
    store = AssetStore(tmp_path)
    for entry in plan["entries"]:
        store.entry_path(entry).mkdir(parents=True, exist_ok=True)

    empty = prepare_plan(plan, manifest, store_root=tmp_path)
    assert empty["status"] == STATUS_MISSING
    assert set(empty["needs_assets"]) == {entry["id"] for entry in plan["entries"]}

    for entry in plan["entries"]:
        (store.entry_path(entry) / "payload.bin").write_bytes(b"x")
    assert prepare_plan(plan, manifest, store_root=tmp_path)["status"] == STATUS_READY


def test_prepare_stale_when_sequence_moves_backwards():
    manifest, _ = _manifest(_entries(), seq=9)
    plan = build_plan_from_lock(_lock(manifest), manifest)
    older, _ = _manifest(_entries(), seq=8)
    result = prepare_plan(plan, older)
    assert result["status"] == STATUS_STALE
    assert result["reason"] == "manifest sequence moved backwards"


def test_check_legacy_catalog_reads_environments():
    entries = _entries()
    manifest, _ = _manifest(entries)
    weights = next(entry for entry in entries if entry["id"] == "weights-a")
    url = weights["urls"][0]["url"]

    def environments(sha256=weights["sha256"], size=weights["size"]):
        return {"environments": {"core": {
            "resources": ["weights-a"],
            "weights": [{"path": "w/a.bin", "url": [url],
                         "sha256": sha256, "bytes": size}],
        }}}

    matched = check_legacy_catalog(manifest, None, environments())
    assert matched["ok"] is True
    assert matched["environments_checked"] == 1
    assert matched["undigested_downloads"] == 0

    digest_drift = check_legacy_catalog(manifest, None, environments(sha256="0" * 64))
    assert digest_drift["ok"] is False
    assert digest_drift["sha256_mismatches"]

    size_drift = check_legacy_catalog(
        manifest, None, environments(size=weights["size"] + 1))
    assert size_drift["ok"] is False
    assert size_drift["size_mismatches"][0]["manifest"] == weights["size"]


def test_check_legacy_catalog_flags_undigested_and_missing_in_environments():
    entries = _entries()
    manifest, _ = _manifest(entries)
    weights = next(entry for entry in entries if entry["id"] == "weights-a")
    document = {"environments": {"core": {
        "resources": ["ghost"],
        "weights": [{"path": "w/a.bin", "url": [weights["urls"][0]["url"]]}],
    }}}
    result = check_legacy_catalog(manifest, None, document)
    assert result["missing"] == ["ghost"]
    assert result["undigested_downloads"] == 1
    assert result["ok"] is False


def test_check_legacy_catalog_compares_declared_bytes():
    entries = _entries()
    manifest, _ = _manifest(entries)
    weights = next(entry for entry in entries if entry["id"] == "weights-a")
    catalog = {"resources": [{"id": "weights-a", "downloads": [
        {"path": "w/a.bin", "url": [weights["urls"][0]["url"]],
         "bytes": weights["size"] + 1}]}]}
    result = check_legacy_catalog(manifest, catalog)
    assert result["ok"] is False
    assert result["size_mismatches"][0]["declared"] == weights["size"] + 1
    assert result["undigested_downloads"] == 0


def test_check_legacy_catalog_accepts_platform_specific_entries():
    entries = [_entry("resource", "winpack", platform="win-x64")]
    manifest, _ = _manifest(entries)
    win = entries[0]
    catalog = {"resources": [{"id": "winpack", "downloads": [
        {"path": "w/x.zip", "sha256": win["sha256"], "bytes": win["size"]}]}]}
    result = check_legacy_catalog(manifest, catalog)
    assert result["ok"] is True
    assert result["missing"] == []

    named = {"resources": [{"id": "winpack", "platform": "win-x64", "downloads": []}]}
    assert check_legacy_catalog(manifest, named)["ok"] is True


def test_check_legacy_catalog_requires_a_document():
    manifest, _ = _manifest(_entries())
    with pytest.raises(AssetError):
        check_legacy_catalog(manifest)


def test_host_platform_returns_only_manifest_tags(monkeypatch):
    from operon.assets import plan as plan_module

    monkeypatch.setattr(plan_module.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(plan_module.sys, "platform", "win32")
    assert plan_module._host_platform() == "win-x64"

    monkeypatch.setattr(plan_module.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(plan_module.sys, "platform", "darwin")
    assert plan_module._host_platform() == "darwin-arm64"

    monkeypatch.setattr(plan_module.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(plan_module.sys, "platform", "linux")
    with pytest.raises(AssetError) as caught:
        plan_module._host_platform()
    assert caught.value.code == "asset_platform_unsupported"
    assert set(plan_module.MANIFEST_PLATFORMS) == {"win-x64", "linux-x64", "darwin-arm64"}


def test_verification_report_degrades_unregistered_hash():
    from operon.assets.plan import verification_report

    plan = _author_plan()  # single entry "weights-a", hash present
    plan["entries"][0]["sha256"] = "a" * 64
    unlisted = dict(plan["entries"][0])
    unlisted["id"] = "weights-b"
    unlisted.pop("sha256")
    plan["entries"].append(unlisted)

    report = verification_report(plan, registry={"weights-a": "b" * 64})
    states = {item["id"]: item["state"] for item in report["entries"]}
    assert states == {"weights-a": "unregistered", "weights-b": "unverified"}
    assert report["requires_confirmation"] is True


def test_verification_report_ready_when_registry_matches():
    from operon.assets.plan import verification_report

    digest = "c" * 64
    plan = _author_plan(digest=digest)
    report = verification_report(plan, registry={"weights-a": digest})
    assert report["status"] == "ready"
    assert report["requires_confirmation"] is False


def test_sources_read_legacy_type_alias_and_write_kind():
    from operon.assets.plan import build_operator_plan

    base = dict(_author_plan()["entries"][0])
    base["sources"] = [{"type": "http", "url": "https://example.invalid/a.zip", "sha256": "d" * 64}]
    plan = build_operator_plan("pkg.demo", [base])
    source = plan["entries"][0]["sources"][0]
    assert source["kind"] == "http"
    assert "type" not in source

    base = dict(_author_plan()["entries"][0])
    base["sources"] = [{"kind": "local", "path": "/data/weights.bin", "sha256": "d" * 64}]
    plan = build_operator_plan("pkg.demo", [base])
    source = plan["entries"][0]["sources"][0]
    assert source["kind"] == "local"
    assert source["mode"] == "link"


def test_sources_kind_and_type_must_agree_and_mode_is_checked():
    from operon.assets.plan import AssetError, build_operator_plan

    base = dict(_author_plan()["entries"][0])
    base["sources"] = [
        {"kind": "http", "type": "local", "url": "https://example.invalid/a.zip", "sha256": "d" * 64}
    ]
    with pytest.raises(AssetError) as conflict:
        build_operator_plan("pkg.demo", [base])
    assert conflict.value.code == "asset_schema_invalid"

    base = dict(_author_plan()["entries"][0])
    base["sources"] = [
        {"kind": "local", "path": "/data/weights.bin", "mode": "magic", "sha256": "d" * 64}
    ]
    with pytest.raises(AssetError) as bad_mode:
        build_operator_plan("pkg.demo", [base])
    assert bad_mode.value.code == "asset_schema_invalid"


def test_operator_plan_allows_unresolved_sha_and_size(tmp_path):
    from operon.assets.install import install_plan
    from operon.assets.plan import build_operator_plan, verification_report

    entry = {
        "id": "weights.demo", "version": "1", "kind": "resource",
        "platform": "linux-x64", "unpack": "none",
        "sources": [{"kind": "http", "url": "https://example.invalid/demo.zip"}],
    }
    first = build_operator_plan("pkg.demo", [entry], created_at="2026-12-11T00:00:00Z")
    second = build_operator_plan("pkg.demo", [entry], created_at="2026-12-11T00:00:00Z")
    assert first["plan_id"] == second["plan_id"]
    assert first["entries"][0]["sha256"] is None
    assert first["entries"][0]["size"] == 0
    assert first["bytes_total"] == 0

    report = verification_report(first)
    assert report["status"] == "unverified"
    assert report["requires_confirmation"] is True
    assert report["counts"]["unverified"] == 1

    dry = install_plan(first, tmp_path, dry_run=True)
    assert dry["network_downloads"] == 1
    assert dry["entries"][0]["action"] == "download"
    assert dry["entries"][0]["available"] is True
