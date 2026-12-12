"""User entry points for installing asset plans (CLI and HTTP).

The tests cover the local link/hardlink/copy contract, the dry-run download
count, the explicit transport refusal for rsync/scp/git, the readiness cache
written by a successful install, and the write permission on the HTTP surface.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from operon.assets.install import install_plan, load_readiness
from operon.assets.plan import (
    ASSET_PLAN_DIR,
    AssetError,
    finalize_plan,
    publish_plan,
)
from src.web.asset_plan_api import mount_asset_plans

REPO = Path(__file__).resolve().parents[1]
HEX = "a" * 64


def _run(*args, cwd=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO)
    return subprocess.run([sys.executable, "-m", "operon", *args], cwd=cwd or REPO,
                          env=env, capture_output=True, text=True, timeout=180)


def _plan(entries, operator="demo-op"):
    return finalize_plan({
        "schema": "asset-plan/1",
        "source": {"type": "operator", "operator": operator},
        "manifest": None,
        "platform": "any",
        "entries": entries,
    }, require_complete=False)


def _local_entry(asset_id="payload", filename="payload.bin", content=b"payload-bytes"):
    return {
        "id": asset_id,
        "version": "1.0.0",
        "kind": "resource",
        "platform": "any",
        "unpack": "none",
        "sources": [{"kind": "local", "path": filename}],
        "size": len(content),
    }


def _http_entry(asset_id="remote"):
    return {
        "id": asset_id,
        "version": "1.0.0",
        "kind": "resource",
        "platform": "any",
        "unpack": "none",
        "size": 4,
        "sha256": HEX,
        "sources": [{"kind": "http", "url": f"https://example.invalid/{asset_id}.bin",
                     "sha256": HEX, "size": 4}],
    }


def _transport_entry(asset_id="sync"):
    return {
        "id": asset_id,
        "version": "1.0.0",
        "kind": "resource",
        "platform": "any",
        "unpack": "none",
        "sources": [{"kind": "rsync", "url": "rsync://example.invalid/sync.bin"}],
    }


def _write_plan(tmp_path: Path, plan) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# CLI: install local, dry-run http, transport refusal, readiness/status
# ---------------------------------------------------------------------------
def test_cli_install_local_source_links_and_records_readiness(tmp_path):
    source = tmp_path / "payload.bin"
    source.write_bytes(b"payload-bytes")
    plan = _plan([_local_entry()])
    plan_file = _write_plan(tmp_path, plan)
    store = tmp_path / "store"

    installed = _run("assets", "install", "--plan-file", str(plan_file),
                     "--store", str(store))
    assert installed.returncode == 0, installed.stderr
    receipt = json.loads(installed.stdout)
    assert receipt["installed"][0]["mode"] == "symlink"
    target = Path(receipt["installed"][0]["path"])
    assert target.is_symlink() and target.samefile(source)
    metadata = json.loads((store / "asset-plans" / "readiness" / f"{plan['plan_id']}.json")
                          .read_text(encoding="utf-8"))
    assert metadata["ready"] is True
    assert load_readiness(store, plan["plan_id"])["entries"][0]["mode"] == "symlink"

    status = _run("assets", "status", plan["plan_id"], "--store", str(store))
    assert status.returncode == 0, status.stderr
    body = json.loads(status.stdout)
    assert body["status"] == "plan_ready"
    assert body["readiness"]["plan_id"] == plan["plan_id"]

    prepared = _run("assets", "prepare", plan["plan_id"], "--check", "--store", str(store))
    assert prepared.returncode == 0, prepared.stderr
    checked = json.loads(prepared.stdout)
    assert checked["status"] == "plan_ready"
    assert checked["readiness"]["plan_id"] == plan["plan_id"]


def test_cli_install_http_source_dry_run_counts_without_writing(tmp_path):
    plan = _plan([_http_entry()])
    plan_file = _write_plan(tmp_path, plan)
    store = tmp_path / "store"

    result = _run("assets", "install", "--plan-file", str(plan_file), "--store", str(store),
                  "--mode", "link", "--dry-run")
    assert result.returncode == 0, result.stderr
    receipt = json.loads(result.stdout)
    assert receipt["dry_run"] is True
    assert receipt["network_downloads"] == 1
    assert receipt["installed"] == []
    assert not (store / "asset-plans" / "readiness").exists()
    assert not (store / "resources").exists()


def test_cli_install_rsync_source_reports_transport_unavailable(tmp_path):
    plan_file = _write_plan(tmp_path, _plan([_transport_entry()]))
    store = tmp_path / "store"
    result = _run("assets", "install", "--plan-file", str(plan_file), "--store", str(store))
    assert result.returncode != 0
    assert "transport_unavailable" in result.stderr


# ---------------------------------------------------------------------------
# Local attach modes: symlink, hardlink (symlinks unavailable), copy
# ---------------------------------------------------------------------------
def test_local_modes_symlink_hardlink_copy(tmp_path):
    source = tmp_path / "payload.bin"
    source.write_bytes(b"payload-bytes")
    plan = _plan([_local_entry()])

    linked = install_plan(plan, tmp_path / "link-store", mode="link", base_dir=tmp_path)
    first = Path(linked["installed"][0]["path"])
    assert linked["installed"][0]["mode"] == "symlink"
    assert first.samefile(source)

    original_symlink = os.symlink
    os.symlink = lambda *args, **kwargs: (_ for _ in ()).throw(OSError("no symlink"))
    try:
        hard = install_plan(plan, tmp_path / "hard-store", base_dir=tmp_path)
        second = Path(hard["installed"][0]["path"])
    finally:
        os.symlink = original_symlink
    assert hard["installed"][0]["mode"] == "hardlink"
    assert second.samefile(source)

    copied = install_plan(plan, tmp_path / "copy-store", mode="copy", base_dir=tmp_path)
    third = Path(copied["installed"][0]["path"])
    assert copied["installed"][0]["mode"] == "copy"
    assert third.read_bytes() == source.read_bytes()
    assert not third.samefile(source)


def test_mode_link_refuses_to_copy_when_linking_is_impossible(tmp_path, monkeypatch):
    source = tmp_path / "payload.bin"
    source.write_bytes(b"payload-bytes")
    plan = _plan([_local_entry()])
    import operon.assets.install as install_module

    monkeypatch.setattr(install_module.os, "symlink",
                        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("no symlink")))
    monkeypatch.setattr(install_module.os, "link",
                        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("no hardlink")))
    with pytest.raises(AssetError) as raised:
        install_plan(plan, tmp_path / "store", mode="link", base_dir=tmp_path)
    assert raised.value.code == "asset_link_unavailable"


# ---------------------------------------------------------------------------
# HTTP: install/status + write permission
# ---------------------------------------------------------------------------
def _app(tmp_path) -> FastAPI:
    app = FastAPI()
    app.state.token = "studio-token"
    app.state.bridge = None
    mount_asset_plans(app, SimpleNamespace(plugins=SimpleNamespace(directory=str(tmp_path))))
    return app


def test_http_install_requires_write_permission_and_reports_status(tmp_path):
    plan = _plan([_local_entry()])
    (tmp_path / "payload.bin").write_bytes(b"payload-bytes")
    published = publish_plan(tmp_path, plan)
    assert published.parent.name == ASSET_PLAN_DIR
    client = TestClient(_app(tmp_path))
    target = f"/api/v1/assets/plans/{plan['plan_id']}"

    forbidden = client.post(f"{target}/install", json={"dry_run": True})
    assert forbidden.status_code == 403
    assert client.get(f"{target}/status").status_code == 200

    client.headers["X-Studio-Token"] = "studio-token"
    dry = client.post(f"{target}/install", json={"dry_run": True, "mode": "link"})
    assert dry.status_code == 200, dry.text
    assert dry.json()["network_downloads"] == 0
    installed = client.post(f"{target}/install", json={"mode": "link"})
    assert installed.status_code == 200, installed.text
    assert installed.json()["installed"][0]["mode"] == "symlink"
    status = client.get(f"{target}/status").json()
    assert status["status"] == "plan_ready"
    assert status["readiness"]["plan_id"] == plan["plan_id"]
