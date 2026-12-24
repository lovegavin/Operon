"""An approved CLI removal interrupted by process exit, docs/protocol/asset-library.md."""

import json
import os
from pathlib import Path
import subprocess
import time

from test_asset_removal_atomic import CONTENT, DIGEST
from test_codex_asset_plan_live import _detail
from test_codex_mcp_live import _codex, native_client
from test_codex_portable_peer_live import Initiator, _login


_HALT = """
import os, sys, time
from pathlib import Path
from operon import entry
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
    with subprocess.Popen(command, env={**app.env, "OPERON_TICKET": approval["token"]}, cwd=app.cwd,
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

    def install():
        source.write_bytes(CONTENT)
        result = app.call("asset", "add", "--file", str(request))["receipt"]["detail"]
        assert result["sha256"] == DIGEST and result["size"] == len(CONTENT)
        assert not target.samefile(source)
        source.unlink()
        assert target.read_bytes() == CONTENT

    def observe(phase, expected):
        actual = app.call("asset", "list")["receipt"]["detail"]["store"]
        assert len(actual) == int(expected)
        if expected:
            assert actual[0]["blob_present"] and actual[0]["ref_count"] == 0 and target.read_bytes() == CONTENT
        else:
            assert not target.exists()
        began = time.monotonic()
        with app.serve() as web:
            _login(web, "owner", app.owner)
            token = app.call("mcp-token", "issue", "--account", "alice", "--scope", "asset.list,asset.status")
            key = token["key_id"]
            try:
                selected = web.post("/api/mcp-service", json={"key_id": key}).raise_for_status().json()
                assert selected["capability"]["effective_key_id"] == key
                config = token["mcp_config"]["mcpServers"]["operon"]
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
        events = [observe("移除之前", True)]
        _interrupt(app, target, "after")
        events.append(observe("移除之后", False))
        install()
        events.append(observe("再次安装", True))
        fresh = app.call("elevated", "issue", "--purpose", "asset.remove",
                         "--password-stdin", stdin=app.owner + "\n")
        done = app.call("asset", "remove", "--sha256", DIGEST, ticket=fresh["token"])["receipt"]["detail"]
        assert done["removed"] and done["removed_blob"] and not done["forced"] and not target.exists()
        events.append(observe("正常移除", False))
        record_property("removal_events", json.dumps(events, ensure_ascii=False))
    finally:
        app.call("logout")
