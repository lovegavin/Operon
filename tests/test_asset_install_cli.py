"""User entry points for installing asset plans (CLI and HTTP).

The tests cover the local link/hardlink/copy contract, the dry-run download
count, the explicit transport refusal for rsync/scp/git, the readiness cache
written by a successful install, and the write permission on the HTTP surface.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from operonsi.assets.install import install_plan, load_readiness
from operonsi.assets.plan import (
    ASSET_PLAN_DIR,
    SCHEMA_ID,
    AssetError,
    finalize_plan,
    prepare_store_plan,
    publish_plan,
)
from src.web.asset_plan_api import mount_asset_plans

REPO = Path(__file__).resolve().parents[1]
HEX = "a" * 64


def _run(*args, cwd=None, root=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO)
    argv = [sys.executable, "-m", "operonsi", "--json"]
    if root is not None:
        argv += ["--root", str(root)]
    return subprocess.run([*argv, *args], cwd=cwd or REPO,
                          env=env, capture_output=True, text=True, timeout=180)


def _plan(entries, operator="demo-op"):
    return finalize_plan({
        "schema": SCHEMA_ID,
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

    installed = _run("library-installer", "deploy-assets", "--plan", str(plan_file),
                     "--store", str(store), root=tmp_path / "root")
    assert installed.returncode == 0, installed.stderr
    receipt = json.loads(installed.stdout)
    assert receipt["installed"][0]["mode"] == "symlink"
    target = Path(receipt["installed"][0]["path"])
    assert target.is_symlink() and target.samefile(source)
    metadata = json.loads((store / "asset-plans" / "readiness" / f"{plan['plan_id']}.json")
                          .read_text(encoding="utf-8"))
    assert metadata["ready"] is True
    assert load_readiness(store, plan["plan_id"])["entries"][0]["mode"] == "symlink"

    body = prepare_store_plan(plan, store)
    assert body["status"] == "plan_ready"
    assert body["readiness"]["plan_id"] == plan["plan_id"]


def test_cli_install_http_source_dry_run_counts_without_writing(tmp_path):
    plan = _plan([_http_entry()])
    plan_file = _write_plan(tmp_path, plan)
    store = tmp_path / "store"

    result = _run("library-installer", "deploy-assets", "--plan", str(plan_file), "--store", str(store),
                  "--mode", "link", "--dry-run", root=tmp_path / "root")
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
    result = _run("library-installer", "deploy-assets", "--plan", str(plan_file), "--store", str(store),
                  root=tmp_path / "root")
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

    original_mode = source.stat().st_mode
    original_symlink = os.symlink
    os.symlink = lambda *args, **kwargs: (_ for _ in ()).throw(OSError("no symlink"))
    try:
        hard = install_plan(plan, tmp_path / "hard-store", base_dir=tmp_path)
        second = Path(hard["installed"][0]["path"])
    finally:
        os.symlink = original_symlink
    assert hard["installed"][0]["mode"] == "hardlink"
    assert second.samefile(source)
    assert source.stat().st_mode == original_mode

    copied = install_plan(plan, tmp_path / "copy-store", mode="copy", base_dir=tmp_path)
    third = Path(copied["installed"][0]["path"])
    assert copied["installed"][0]["mode"] == "copy"
    assert third.read_bytes() == source.read_bytes()
    assert not third.samefile(source)


def test_mode_link_refuses_to_copy_when_linking_is_impossible(tmp_path, monkeypatch):
    source = tmp_path / "payload.bin"
    source.write_bytes(b"payload-bytes")
    plan = _plan([_local_entry()])
    import operonsi.assets.install as install_module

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


def test_retired_http_install_preserves_live_status_of_registered_artifacts(tmp_path):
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
    before = published.read_bytes()
    for dry in (True, False):
        denied = client.post(f"{target}/install", json={"dry_run": dry, "mode": "link"})
        assert denied.status_code == 410 and denied.json()["error"]["code"] == "asset_plan_read_only"
    assert client.get(f"{target}/status").json()["status"] == "plan_missing"
    assert published.read_bytes() == before
    assert load_readiness(tmp_path, plan["plan_id"]) is None
    install_plan(plan, tmp_path, mode="link", base_dir=tmp_path)
    status = client.get(f"{target}/status").json()
    assert status["status"] == "plan_ready"
    assert status["readiness"]["plan_id"] == plan["plan_id"]

    (tmp_path / "payload.bin").write_bytes(b"payload-wrong")
    stale = client.get(f"{target}/status").json()
    assert stale["status"] == "plan_stale" and not stale["readiness"]["ready"]
    assert client.post(f"{target}/install", json={"mode": "link"}).status_code == 410
    assert client.post(f"{target}/verify").json() == stale
    (tmp_path / "payload.bin").write_bytes(b"payload-bytes")
    assert client.get(f"{target}/status").json()["status"] == "plan_ready"


@pytest.fixture
def local_mirror(tmp_path, monkeypatch):
    import ssl
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from operonsi.root_maintenance import tls_rotate

    tls_rotate(tmp_path)
    tls = tmp_path / "tls"
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tls / "server.pem", tls / "server.key")
    monkeypatch.setenv("OPERONSI_ASSET_CA_BUNDLE", str(tls / "ca.pem"))
    for key in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(key, "127.0.0.1")
    calls, content = [], {}

    class Mirror(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            raw = content[self.path]
            if callable(raw):
                return raw(self)
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Mirror) as server:
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"https://127.0.0.1:{server.server_port}", content, calls
        finally:
            server.shutdown()
            worker.join(timeout=10)


def test_cli_download_verify_refuse_damage_and_reinstall(tmp_path, local_mirror, record_property):
    from asset_payloads import payload
    from operonsi.assets.store import AssetStore

    mirror, content, calls = local_mirror
    entries = []
    for name, unpack in (("rows", "none"), ("bundle", "zip")):
        raw = content["/" + name] = b"group,sum\nA,4\n" if unpack == "none" else payload({"id": name})
        entries.append({
            "id": name, "version": "1", "platform": "any", "kind": "resource", "unpack": unpack,
            "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw),
            "sources": [{"kind": "https", "url": mirror + "/" + name}],
        })
    plan = _plan(entries)
    file = _write_plan(tmp_path, plan)
    root = tmp_path / "root"
    store = AssetStore(tmp_path / "store")
    args = ["library-installer", "deploy-assets", "--plan", str(file), "--store", str(store.root)]

    def deploy(*extra):
        res = _run(*args, *extra, root=root)
        assert res.returncode == 0, (res.stderr, res.stdout)
        return json.loads(res.stdout)

    first = deploy()
    assert first["network_downloads"] == 2 and len(first["installed"]) == 2
    assert set(calls) == {"/rows", "/bundle"}
    assert prepare_store_plan(plan, store.root)["status"] == "plan_ready"
    index = store.load_index()
    for entry in entries:
        record = index["entries"][f"resource:{entry['id']}:1:any"]
        assert record["sha256"] == entry["sha256"] and record["tree_sha256"]
        assert record["size"] == entry["size"]
    before = list(calls)
    again = deploy()
    assert again["network_downloads"] == 0 and len(again["skipped"]) == 2
    assert before == calls
    raw_file = store.entry_path(entries[0]) / "rows-1.bin"
    member = store.entry_path(entries[1]) / "payload.bin"
    for path in (raw_file, member):
        path.chmod(0o644)
        path.write_bytes(b"x" * path.stat().st_size)
    report = prepare_store_plan(plan, store.root)
    assert report["status"] == "plan_stale" and not report["readiness"]["ready"]
    assert report["needs_assets"] == ["rows", "bundle"]
    refused = _run(*args, root=root)
    assert refused.returncode != 0 and "asset_install_target_exists" in refused.stderr
    assert before == calls
    correct = content["/bundle"]
    content["/bundle"] = b"x" * len(correct)
    failed = _run(*args, "--force", root=root)
    assert failed.returncode != 0 and "asset_signature_invalid" in failed.stderr
    assert member.read_bytes() == b"x" * len(b"bundle")
    assert prepare_store_plan(plan, store.root)["needs_assets"] == ["bundle"], (failed.stderr, calls)
    content["/bundle"] = correct
    repaired = deploy("--force")
    assert repaired["network_downloads"] == 2
    assert prepare_store_plan(plan, store.root)["status"] == "plan_ready"
    assert member.read_bytes() == b"bundle" and raw_file.read_bytes() == content["/rows"]
    assert deploy()["network_downloads"] == 0
    record_property("https", json.dumps({"paths": calls, "pins": [e["sha256"] for e in entries],
                                         "damaged": report["needs_assets"]}))


def test_index_identity_and_file_set_must_match_real_contents(tmp_path):
    from operonsi.assets.store import AssetStore

    store = AssetStore(tmp_path / "store")
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_bytes(b"AA")
    b.write_bytes(b"BB")
    sources = [{"kind": "local", "path": str(path), "size": 2, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
               for path in (a, b)]
    plan = _plan([{**_local_entry(content=b"AABB"), "sources": sources}])
    install_plan(plan, store.root, file_set=True)
    assert prepare_store_plan(plan, store.root)["status"] == "plan_ready"
    before = store.load_index()
    key, = before["entries"]
    for field, invalid in (("sha256", ""), ("tree_sha256", None), ("platform", "linux-x64"),
                           ("id", "another"), ("size", 2), ("path", str(tmp_path))):
        index = store.load_index()
        index["entries"][key][field] = invalid
        store.save_index(index)
        check = prepare_store_plan(plan, store.root)
        assert check["status"] != "plan_ready" and not check["readiness"]["ready"], field
        with pytest.raises(AssetError, match="asset_install_target_exists"):
            install_plan(plan, store.root, file_set=True)
        store.save_index(before)
    assert prepare_store_plan(plan, store.root)["status"] == "plan_ready"
    b.write_bytes(b"CC")
    assert prepare_store_plan(plan, store.root)["status"] == "plan_stale"
    with pytest.raises(AssetError, match="asset_signature_invalid"):
        install_plan(plan, store.root, file_set=True, force=True)
    b.write_bytes(b"BB")
    assert len(install_plan(plan, store.root, file_set=True)["skipped"]) == 1


def test_platform_pins_can_coexist_and_unpinned_bytes_are_rechecked(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from operonsi.assets.store import AssetStore

    store = AssetStore(tmp_path / "store")
    plans = []
    for platform in ("linux-x64", "win-x64", "any"):
        payload = platform.encode()
        source = tmp_path / platform
        source.write_bytes(payload)
        plans.append(_plan([{**_local_entry(filename=str(source), content=payload), "platform": platform}]))
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda plan: install_plan(plan, store.root), plans))
    paths = [Path(r["installed"][0]["path"]) for r in results]
    assert len(set(paths)) == 3 and len(store.load_index()["entries"]) == 3
    for plan in plans:
        assert prepare_store_plan(plan, store.root)["status"] == "plan_ready"
    (tmp_path / "win-x64").write_bytes(b"changed")
    assert [prepare_store_plan(p, store.root)["status"] for p in plans] == [
        "plan_ready", "plan_stale", "plan_ready"]


def test_declared_size_source_digest_and_budget_cannot_be_ignored(tmp_path):
    source = tmp_path / "data.bin"
    source.write_bytes(b"12345")
    entry = _local_entry(filename=str(source), content=b"12345")
    store = tmp_path / "store"
    bad = _plan([{**entry, "size": 3}])
    with pytest.raises(AssetError, match="asset_signature_invalid"):
        install_plan(bad, store)
    other = _plan([{**entry, "sha256": "a" * 64,
                    "sources": [{**entry["sources"][0], "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}]}])
    with pytest.raises(AssetError, match="asset_signature_invalid"):
        install_plan(other, store)
    plan = _plan([entry])
    result = install_plan(plan, store, budget_bytes=4)
    assert result["skipped"][0]["code"] == "asset_over_budget"
    assert not load_readiness(store, plan["plan_id"])["ready"]
    assert prepare_store_plan(plan, store)["status"] == "plan_missing"
