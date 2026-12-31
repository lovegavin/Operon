"""Legacy CLI and HTTP access only historical metadata, per docs/protocol/README.md."""

import argparse
import hashlib
import json
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from operonsi.capsule import cli
from operonsi.capsule.errors import CapsuleError
from operonsi.capsule.identity import make_identity, write_identity
from operonsi.remote.runtime import RemoteJobLedger
from src.web.capsule_api import mount_capsules
from src.web.remote_capsule_api import mount_remote_capsules


CAP = "cap1_" + "a" * 64
HEADERS = {"x-studio-token": "test"}
BASE = "/api/v1"
LOCAL = BASE + "/capsules"
REMOTE = BASE + "/remote/capsules"


def _snapshot(root):
    return {path.relative_to(root): (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in root.rglob("*")}


@pytest.fixture
def history(tmp_path):
    store = tmp_path / "capsules"
    identity = make_identity(CAP, "a" * 64, created_at="2026-12-10", created_by="sensitive")
    write_identity(store, identity)
    plan = store / CAP / "plan"
    plan.mkdir()
    (plan / "manifest.json").write_text(json.dumps({"steps": [{"operator": "test"}],
                                                   "required_slots": ["sensitive"]}), encoding="utf-8")
    (plan / "asset-plan.json").write_text('{"file": "sensitive"}', encoding="utf-8")
    ledger = RemoteJobLedger(tmp_path / "jobs.json")
    ledger.upsert(connection="one", job_id="job-1", capsule_id=CAP, status="pulled", payload="sensitive")
    ledger.upsert(connection="two", job_id="job-1", capsule_id="other", status="failed", note="sensitive")
    return store, ledger


@pytest.fixture
def http(tmp_path):
    def actor(request, scope):
        assert scope == "context"
        if request.headers.get("x-studio-token") != "test":
            raise HTTPException(403)
        return "user"

    def no_contact(*args, **kwargs):
        pytest.fail("Unexpected dispatch or network call")

    manager = SimpleNamespace(state={"profiles": {"one": {"password": "sensitive"}}}, connections={},
                              connect=no_contact, call=no_contact, status=no_contact)
    plugins = SimpleNamespace(state=lambda: {"descriptors": [{"id": "test"}]})
    service = SimpleNamespace(root=tmp_path, directory=tmp_path, remotes=manager, plugins=plugins)
    application = SimpleNamespace(service=service, instructions=SimpleNamespace(issue=no_contact))
    app = FastAPI()
    app.state.remote_job_history = tmp_path / "jobs.json"
    bridge = SimpleNamespace(actor=actor)
    mount_capsules(app, application, bridge)
    mount_remote_capsules(app, application, bridge)
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("action", [
    "pack", "build", "run", "repack", "export", "import", "accept", "reject", "remove",
])
def test_cli_discards_retired_commands_before_constructing_any_service(tmp_path, action):
    parser = argparse.ArgumentParser()
    cli.capsule_parser(parser.add_subparsers())
    with pytest.raises(SystemExit):
        parser.parse_args(["capsule", action, "source", "--slot-version", "1"])
    for remote in (True, False):
        with pytest.raises(SystemExit, match="read-only"):
            cli.execute_capsule(SimpleNamespace(capsule_action=action, store=tmp_path / "missing",
                                                capsule_id=CAP, execute=True, remote=remote, slot_version="1"))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("url", [
    LOCAL, LOCAL + "/import", LOCAL + "/" + CAP + "/run", LOCAL + "/" + CAP + "/repack",
    LOCAL + "/" + CAP + "/accept", LOCAL + "/" + CAP + "/reject", LOCAL + "/" + CAP + "/export",
    REMOTE, REMOTE + "/" + CAP + "/fetch", BASE + "/remote/plans", BASE + "/remote/plans/id/download",
    BASE + "/connections/one/reconnect", BASE + "/connections/one/connect",
])
def test_removed_writes_do_not_prepare_a_plan_or_contact_a_peer(tmp_path, http, history, url):
    before = _snapshot(tmp_path)
    for data in ({}, {"source": "sensitive", "slot_version": "1", "execute": False},
                 {"source": CAP, "mode": "remote", "target": "peer", "connection": "one",
                  "execute": True, "plan_id": "old", "plan": {"slots": []}}):
        reply = http.post(url, headers=HEADERS, json=data)
        assert reply.status_code in (404, 405)
        assert "sensitive" not in reply.text
    assert _snapshot(tmp_path) == before


def test_authorized_history_never_exports_imports_deletes_or_discloses_files(tmp_path, history, http):
    store, ledger = history
    archive = store / "sample.capsule"
    archive.write_text("sensitive", encoding="utf-8")
    before = _snapshot(tmp_path)

    def read(url):
        assert http.get(url).status_code == 403
        reply = http.get(url, headers=HEADERS)
        assert reply.status_code == 200
        assert not any(word in reply.text for word in ("sensitive", "slot", "schema", "password", "path"))
        return reply.json()

    def execute(action, capsule=CAP):
        return cli.execute_capsule(SimpleNamespace(capsule_action=action, store=store, capsule_id=capsule))

    assert read(LOCAL)["capsules"] == execute("list")
    url = LOCAL + "/" + CAP
    item = read(url)
    assert item["capsule_id"] == CAP and item["runnable"] is False
    assert item == read(url + "/open") == read(url + "/identity") == execute("open") == execute("show")
    assert read(url + "/library")["result"]["ok"]
    plan = (store / CAP / "plan/asset-plan.json").read_bytes()
    assert read(url + "/asset-plan") == execute("asset-plan") == {
        "capsule_id": CAP, "bytes": len(plan), "sha256": hashlib.sha256(plan).hexdigest()}
    with pytest.raises(CapsuleError):
        execute("open", str(archive))
    assert http.get(LOCAL + "/sample.capsule/open", headers=HEADERS).status_code == 422
    assert http.get(url + "/archive", headers=HEADERS).status_code == 404
    assert http.delete(url, headers=HEADERS).status_code == 405
    assert read(BASE + "/connections") == [{"profile": {"id": "one"}, "connected": False}]
    for suffix in ("", "/receipt"):
        path = REMOTE + "/job-1" + suffix
        assert read(path + "?connection=one")["capsule_id"] == CAP
        assert read(path + "?connection=two")["status"] == "failed"
        assert http.get(path + "?connection=one&connection=two", headers=HEADERS).status_code == 400
        for query in ("", "?connection=missing"):
            assert http.get(path + query, headers=HEADERS).status_code == 404
    assert _snapshot(tmp_path) == before


def test_reads_do_not_create_a_store_or_quarantine_broken_history(tmp_path, http):
    (tmp_path / "jobs.json").write_text("invalid", encoding="utf-8")
    before = _snapshot(tmp_path)
    assert http.get(LOCAL, headers=HEADERS).json() == {"capsules": []}
    assert http.get(LOCAL + "/" + CAP, headers=HEADERS).status_code == 404
    assert http.get(REMOTE + "/job-1?connection=one", headers=HEADERS).status_code == 404
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("filename", ["identity.json", "plan/asset-plan.json", "jobs.json"])
def test_linked_history_never_returns_other_file_contents(history, http, tmp_path, filename):
    store, ledger = history
    target = ledger.path if filename == "jobs.json" else store / CAP / filename
    (tmp_path / "private").hardlink_to(target)
    before = _snapshot(tmp_path)
    url = REMOTE + "/job-1?connection=one" if target == ledger.path else LOCAL + "/" + CAP + "/asset-plan"
    reply = http.get(url, headers=HEADERS)
    assert reply.status_code == 404 and "sensitive" not in reply.text
    assert _snapshot(tmp_path) == before
