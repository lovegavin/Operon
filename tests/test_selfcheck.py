"""Self-check stays read-only, reports each subsystem and exits 2 on breakage."""

from __future__ import annotations

import hashlib
import json
import zipfile

import pytest

from operon import selfcheck
from operon.assets import plan as asset_plan
from operon.version import FROZEN_PROTOCOLS, PROTOCOL_REVISION


def _bundle(path, *, protocol_version=4, packages=None):
    payload = b"wheel"
    files = {"packages/example-1.0-py3-none-any.whl": hashlib.sha256(payload).hexdigest()}
    library = {
        "format": "operon.library",
        "version": "3.0.0",
        "protocol_version": protocol_version,
        "minimum_application": "6.0.0",
        "packages": packages if packages is not None else [{"name": "example"}],
        "files": files,
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("library.json", json.dumps(library))
        archive.writestr("packages/example-1.0-py3-none-any.whl", payload)
    return path


def _protocols(tmp_path, version=PROTOCOL_REVISION):
    directory = tmp_path / "protocols"
    directory.mkdir()
    (directory / "PROTOCOL-STATUS.md").write_text(
        f"# Protocol freeze status\n\nFreeze version: **{version}**\n", encoding="utf-8")
    for name in FROZEN_PROTOCOLS:
        (directory / name).write_text(
            f"# {name}\n\nStatus: frozen at {version}\n", encoding="utf-8")
    return directory


def _run(tmp_path, *, stable=None, assets=None, bundle=None, docs=None, installation=True):
    stable = tmp_path / "stable" if stable is None else stable
    stable.mkdir(parents=True, exist_ok=True)
    record = stable / "installation.json"
    if installation and not record.exists():
        record.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    return selfcheck.run(tmp_path, stable_root=stable,
                         assets_root=assets if assets is not None else tmp_path / "absent-assets",
                         bundle=bundle, docs_root=docs)


def test_healthy_installation_reports_ok(tmp_path):
    stable = tmp_path / "stable"
    stable.mkdir()
    (stable / "installation.json").write_text(
        json.dumps({"schema_version": 1, "root": str(tmp_path)}), encoding="utf-8")
    bundle = _bundle(tmp_path / "library.operon-library.zip")
    report = _run(tmp_path, stable=stable, bundle=bundle, docs=_protocols(tmp_path))
    assert report["status"] == "ok", report
    assert selfcheck.exit_code(report) == 0
    checks = {item["check"] for item in report["findings"]}
    assert {"installation", "library.bundle", "assets", "version", "protocol"} <= checks
    text = selfcheck.render(report)
    assert "Operon selfcheck: ok" in text
    assert "Result: ok (0 broken)" in text


def test_missing_installation_record_is_broken_and_exits_2(tmp_path):
    report = _run(tmp_path, installation=False,
                  bundle=_bundle(tmp_path / "library.operon-library.zip"),
                  docs=_protocols(tmp_path))
    assert report["status"] == "broken"
    assert selfcheck.exit_code(report) == 2
    finding = next(item for item in report["findings"] if item["check"] == "installation")
    assert finding["status"] == "broken"
    assert "installation.json" in finding["path"]


def test_corrupt_asset_index_and_plan_are_reported(tmp_path):
    assets = tmp_path / "assets"
    (assets / "plans").mkdir(parents=True)
    (assets / "index.json").write_text("{not json", encoding="utf-8")
    (assets / "plans" / "bad.json").write_text("{}", encoding="utf-8")
    report = _run(tmp_path, assets=assets,
                  bundle=_bundle(tmp_path / "library.operon-library.zip"),
                  docs=_protocols(tmp_path))
    assert report["status"] == "broken"
    checks = {item["check"]: item["status"] for item in report["findings"]}
    assert checks["assets.index"] == "broken"
    assert checks["assets.plans"] == "broken"


def test_valid_empty_library_plan_is_readable(tmp_path):
    assets = tmp_path / "assets"
    assets.mkdir()
    document = {
        "schema": "asset-plan/1",
        "created_at": "2026-01-01T00:00:00Z",
        "source": {"type": "library"},
        "manifest": None,
        "entries": [],
        "operators": {},
        "environments": {},
        "bytes_total": 0,
    }
    document["plan_id"] = asset_plan._digest(
        {key: value for key, value in document.items() if key not in ("plan_id", "created_at")})
    asset_plan.publish_plan(assets, document)
    report = _run(tmp_path, assets=assets,
                  bundle=_bundle(tmp_path / "library.operon-library.zip"),
                  docs=_protocols(tmp_path))
    assert report["status"] == "ok", json.dumps(report, indent=2)
    finding = next(item for item in report["findings"] if item["check"] == "assets.plans")
    assert finding["status"] == "ok"
    assert "1 plans" in finding["detail"]


def test_version_constant_mismatch_is_broken(tmp_path, monkeypatch):
    monkeypatch.setattr(selfcheck, "__version__", "5.0.0")
    report = _run(tmp_path, bundle=_bundle(tmp_path / "library.operon-library.zip"),
                  docs=_protocols(tmp_path))
    assert report["status"] == "broken"
    finding = next(item for item in report["findings"] if item["check"] == "version")
    assert finding["expected"] == "6.0.0"
    assert finding["actual"] == "5.0.0"


def test_protocol_mismatch_is_broken(tmp_path):
    report = _run(tmp_path, bundle=_bundle(tmp_path / "library.operon-library.zip"),
                  docs=_protocols(tmp_path, version="2.4"))
    assert report["status"] == "broken"
    finding = next(item for item in report["findings"] if item["check"] == "protocol")
    assert finding["expected"] == PROTOCOL_REVISION
    assert finding["actual"] == "2.4"


def test_corrupt_bundle_is_broken(tmp_path):
    bundle = tmp_path / "library.operon-library.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("library.json", json.dumps({"format": "not-a-library"}))
    report = _run(tmp_path, bundle=bundle, docs=_protocols(tmp_path))
    finding = next(item for item in report["findings"] if item["check"] == "library.bundle")
    assert finding["status"] == "broken"


def test_cli_prints_json_and_exits_2_on_breakage(tmp_path, capsys):
    assert selfcheck.cli(json_output=True, code_root=tmp_path) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "operon.selfcheck/1"
    assert payload["status"] == "broken"


def test_source_checkout_protocol_and_version_are_healthy():
    report = selfcheck.run(selfcheck.DEFAULT_ROOT, stable_root=None)
    statuses = {item["check"]: item["status"] for item in report["findings"]}
    assert statuses["protocol"] == "ok"
    assert statuses["version"] == "ok"
