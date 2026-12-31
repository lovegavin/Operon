"""An approved CLI removal interrupted by process exit, docs/protocol/asset-library.md."""

import json
import os
from pathlib import Path
import subprocess
import time

from test_asset_removal_atomic import CONTENT, DIGEST
from test_codex_asset_plan_live import _detail
from test_codex_mcp_live import _codex, native_client
from test_codex_receipt_visibility_live import _execute, _result_error, _visible
from test_codex_portable_peer_live import Initiator, _login


_HALT = """
import os, sys, time
from pathlib import Path
from operonsi import entry
signal, target, phase, *args = sys.argv[1:]
original = os.unlink

def pause():
    Path(signal).touch()
    time.sleep(120)

def unlink(path, *a, **kw):
    if Path(path) != Path(target):
        return original(path, *a, **kw)
    if phase == "before":
        pause()
    result = original(path, *a, **kw)
    pause()
    return result

os.unlink = unlink
sys.exit(entry.main(args))
"""


def _interrupt(app, target, phase):
    signal = app.root.parent / ("stopped-" + phase)
    base, args = app.host[:app.host.index("-m")], app.host[app.host.index("-m") + 2:]
    command = [*base, "-c", _HALT, str(signal), str(target), phase, *args,
               "--json", "asset", "remove", "--sha256", DIGEST]
    approval = app.call("elevated", "issue", "--purpose", "asset.remove",
                        "--password-stdin", stdin=app.owner + "\n")
    with subprocess.Popen(command, env={**app.env, "OPERONSI_TICKET": approval["token"]}, cwd=app.cwd,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        try:
            deadline = time.monotonic() + 30
            while not signal.exists():
                assert time.monotonic() < deadline and child.poll() is None
                time.sleep(.03)
        finally:
            if child.poll() is None:
                child.kill()
            assert child.wait(timeout=12) != 0


@native_client
def test_restart_reports_real_bytes_before_and_after_approved_removal(tmp_path, record_property):
    app = Initiator(tmp_path, record_property)
    data = app.root / "data"
    target = data / "assets/blobs" / DIGEST
    source = tmp_path / "独立 账目.csv"
    request = tmp_path / "添加.json"
    request.write_text(json.dumps({"file": str(source)}), encoding="utf-8")

    interrupted = {}

    def check_claims():
        running = app.call("mailbox", "ls", "--state", "running")["plans"]
        assert not [row for row in running if row["kind"] == "asset-remove"]
        done = app.call("mailbox", "ls", "--state", "done")["plans"]
        for plan_id, prior in interrupted.items():
            plan, = [row for row in done if row["plan_id"] == plan_id]
            receipt, = app.call("receipt", "ls", "--plan-id", plan_id)["receipts"]
            assert receipt["state"] == "interrupted" and receipt["error"]["code"] == "command_interrupted"
            assert receipt["plan_sha256"] == plan["payload_sha256"]
            assert receipt["actor"] == plan["actor"] and receipt["account_created_at"]
            assert receipt["command"] == plan["kind"] == "asset-remove"
            assert receipt["detail"]["status"] == "interrupted" and "removed" not in receipt["detail"]
            assert app.call("receipt", "wait", plan_id, "--timeout", "0") == receipt
            assert prior is None or prior == receipt
            interrupted[plan_id] = receipt

    def install():
        source.write_bytes(CONTENT)
        result = app.call("asset", "add", "--file", str(request))["receipt"]["detail"]
        assert result["sha256"] == DIGEST and result["size"] == len(CONTENT)
        assert not target.samefile(source)
        source.unlink()
        assert target.read_bytes() == CONTENT

    def remember_running():
        plans = app.call("mailbox", "ls", "--state", "running")["plans"]
        lost, = [item for item in plans if item["kind"] == "asset-remove"]
        assert lost["plan_id"] not in interrupted
        interrupted[lost["plan_id"]] = None

    def check_receipt_access(web):
        for account in ("owner", "alice"):
            issued = app.call("mcp-token", "issue", "--account", account, "--scope", "receipt.show,receipt.wait")
            key = issued["key_id"]
            try:
                web.post("/api/mcp-service", json={"key_id": key}).raise_for_status()
                config = issued["mcp_config"]["mcpServers"]["operonsi"]
                with _codex(config, tmp_path / ("历史-" + account), family="receipt") as (tools, call):
                    assert set(tools) == {"receipt__show", "receipt__wait"}
                    for plan_id, doc in interrupted.items():
                        if account == "owner":
                            assert _visible(call, doc) == doc
                            assert _execute(web, "receipt.wait", plan_id=plan_id, timeout=0)["result"] == doc
                            assert web.get("/api/receipts/" + doc["receipt_id"]).raise_for_status().json() == doc
                        else:
                            _result_error(call("show", id=doc["receipt_id"]), "receipt_unknown")
                            _result_error(call("wait", plan_id=plan_id, timeout=0), "receipt_timeout")
            finally:
                app.call("mcp-token", "revoke", key)
        record_property("interruption_access", json.dumps({"owner": 2, "alice": 0}))

    def observe(phase, expected):
        began = time.monotonic()
        with app.serve() as web:
            _login(web, "owner", app.owner)
            check_claims()
            if phase == "移除之后":
                check_receipt_access(web)
            actual = app.call("asset", "list")["receipt"]["detail"]["store"]
            assert len(actual) == int(expected)
            if expected:
                assert actual[0]["blob_present"] and actual[0]["ref_count"] == 0 and target.read_bytes() == CONTENT
            else:
                assert not target.exists()
            token = app.call("mcp-token", "issue", "--account", "alice", "--scope", "asset.list,asset.status")
            key = token["key_id"]
            try:
                selected = web.post("/api/mcp-service", json={"key_id": key}).raise_for_status().json()
                assert selected["capability"]["effective_key_id"] == key
                config = token["mcp_config"]["mcpServers"]["operonsi"]
                with _codex(config, tmp_path / phase, family="asset") as (tools, call):
                    assert set(tools) == {"asset__list", "asset__status"}
                    visible = _detail(call("list"), app.root)["store"]
                    status = _detail(call("status"), app.root)
                    assert len(visible) == status["blobs"] == status["store_assets"] == int(expected)
                    assert status["store_bytes"] == len(CONTENT) * int(expected)
                    if expected:
                        row, = visible
                        assert row["sha256"] == DIGEST and row["blob_present"] and "ref_count" not in row
                        assert "origin_note" not in row and source.name not in str(row)
            finally:
                app.call("mcp-token", "revoke", key)
                assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
                web.post("/api/auth/logout", json={}).raise_for_status()
        assert app.call("asset", "list")["receipt"]["detail"]["store"] == actual
        return {"phase": phase, "bytes": status["store_bytes"], "seconds": round(time.monotonic() - began, 3)}

    app.login("owner", app.owner)
    try:
        install()
        _interrupt(app, target, "before")
        remember_running()
        events = [observe("移除之前", True)]
        _interrupt(app, target, "after")
        remember_running()
        events.append(observe("移除之后", False))
        install()
        events.append(observe("再次安装", True))
        fresh = app.call("elevated", "issue", "--purpose", "asset.remove",
                         "--password-stdin", stdin=app.owner + "\n")
        done = app.call("asset", "remove", "--sha256", DIGEST, ticket=fresh["token"])["receipt"]["detail"]
        assert done["removed"] and done["removed_blob"] and not done["forced"] and not target.exists()
        events.append(observe("正常移除", False))
        assert len(interrupted) == 2
        record_property("interrupted_claims", json.dumps([
            {k: receipt[k] for k in ("receipt_id", "plan_id", "plan_sha256", "state", "seq", "sha256")}
            for receipt in interrupted.values()
        ]))
        record_property("removal_events", json.dumps(events, ensure_ascii=False))
    finally:
        app.call("logout")
