"""Historical records stay read only. See docs/protocol/capsule-run.md."""

import json

import httpx
import pytest

from operonsi.root_remote import RemoteAdapter
from test_analysis_http_mcp import gateway
from test_codex_mcp_live import _codex, _payload, native_client


def _seed(data, digit, actor):
    identifier = "run1_" + digit * 32
    path = data / "runs" / identifier / "run.json"
    path.parent.mkdir(parents=True)
    record = {
        "schema": "run/1", "run_id": identifier, "actor": actor, "status": "failed",
        "steps": [{"id": "total", "status": "failed"}],
        "error": {"code": "column_missing", "message": "旧表格缺列 " + digit},
    }
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    journal = data / "journal" / (identifier + ".jsonl")
    journal.parent.mkdir(exist_ok=True)
    events = [
        {"step": 0, "event": "start", "state": "running", "detail": {"id": "total"}},
        {"step": 0, "event": "fail", "state": "failed", "detail": record["error"]},
    ]
    journal.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    return identifier, record, events


def _snapshot(data):
    return {p.relative_to(data): (p.read_bytes(), p.stat().st_mtime_ns)
            for directory in ("runs", "journal") for p in (data / directory).rglob("*") if p.is_file()}


@native_client
@pytest.mark.parametrize("gateway", [("run.status,run.journal", False)], indirect=True)
def test_codex_reads_only_its_history_and_cannot_restart_or_cancel(gateway, tmp_path, tmp_path_factory, record_property):
    config, admin, cli, key_id = gateway
    data = tmp_path / "data"
    local_id = RemoteAdapter(tmp_path, data).local_root_id()
    own, record, events = _seed(data, "a", {"root_id": local_id, "account": "alice"})
    other, _, _ = _seed(data, "b", "owner")
    elsewhere, _, _ = _seed(data, "c", {"root_id": "root:elsewhere", "account": "alice"})
    missing = "run1_" + "d" * 32
    before = _snapshot(data)

    def fetch(web, verb, run):
        return web.post("/api/execute", json={"command": "run." + verb, "args": {"run": run}}).raise_for_status().json()

    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    with httpx.Client(base_url=admin.base_url, trust_env=False) as web, _codex(
        config, tmp_path_factory.mktemp("history"), family="run"
    ) as (tools, call):
        assert set(tools) == {"run__status", "run__journal"}
        login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
        for action in ("run", "cancel", "resume"):
            denied = call(action, **({"capsule": "retired"} if action == "run" else {"run": own}))
            assert denied["isError"] and json.loads(denied["content"][0]["text"])["error"]["code"] == "tool_unknown"
        for verb, field, value in (("status", "run", record), ("journal", "events", events)):
            actual = _payload(call(verb, run=own))
            assert actual == cli("run", verb, "--run", own)
            public = fetch(web, verb, own)
            assert public["ok"] and public["result"] == actual["receipt"]["detail"]
            assert public["result"][field] == value and not public["receipt_id"]
            errors = []
            for identifier in (other, elsewhere, missing):
                refused = call(verb, run=identifier)
                assert refused["isError"]
                error = json.loads(refused["content"][0]["text"])["error"]
                assert error["code"] == "run_not_found" and error == fetch(web, verb, identifier)["error"]
                errors.append(error)
            assert errors[0] == errors[1] == errors[2]
            assert fetch(admin, verb, other)["ok"]
            assert _payload(call(verb, run=own)) == actual
        cli("logout")
        cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
        cli("mcp-token", "revoke", key_id)
        with pytest.raises(RuntimeError, match="401|Unauthorized") as rejected:
            call("status", run=own)
        assert "旧表格" not in str(rejected.value)
        assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
        assert fetch(web, "status", own)["result"]["run"] == record
    assert _snapshot(data) == before
    assert not list((data / "analysis").glob("*/capsules/*/plan.json"))
    record_property("unchanged_files", len(before))
