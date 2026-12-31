"""A real Codex write loses its reply after the temporary gateway commits the run."""

from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time

import httpx
import pytest

from test_analysis_http_mcp import gateway
from test_codex_mcp_live import CSV, _codex, _payload, _read_groups, native_client


_DISCONNECTS = ("http 502", "http request failed", "transport closed", "connection closed", "unexpected eof")


@contextmanager
def _drop_first_reply(config, root, phase, verb="group", *, family="analysis"):
    """Forward test MCP requests, losing only the first successful reply for this tool."""
    assert config["url"].startswith("http://127.0.0.1:")
    assert phase in ("headers", "body") and family in ("analysis", "workspace")
    calls = []
    committed = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def forward(self):
            if self.path != "/mcp":
                self.send_error(404)
                return
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            request = json.loads(body) if body else {}
            targeted = (request.get("method") == "tools/call"
                        and request["params"]["name"] == family + "__" + verb)
            first = False
            if targeted:
                calls.append(request["id"])
                first = len(calls) == 1
            headers = {name: self.headers[name] for name in (
                "Authorization", "Content-Type", "Accept", "Mcp-Session-Id", "Mcp-Protocol-Version",
                "Last-Event-ID") if name in self.headers}
            reply = httpx.request(self.command, config["url"], headers=headers, content=body,
                                  trust_env=False, timeout=30)
            drop = first and reply.status_code == 200
            if drop:
                # Observe the actual durable records while the response is still withheld.
                if family == "workspace":
                    from operonsi.receipts import ReceiptStore

                    committed.extend(row for row in ReceiptStore(root / "data").list("workspace")
                                     if row["command"] == "workspace." + verb and row["state"] == "succeeded")
                else:
                    files = list((root / "data/analysis").glob("*/capsules/*/runs/*.json"))
                    committed.extend(json.loads(path.read_bytes())["record"] for path in files)
                if phase == "headers":
                    return
            self.send_response(reply.status_code)
            for name in ("Content-Type", "Mcp-Session-Id", "Mcp-Protocol-Version"):
                if name in reply.headers:
                    self.send_header(name, reply.headers[name])
            self.send_header("Content-Length", str(len(reply.content)))
            self.end_headers()
            self.wfile.write(reply.content[:3] if drop else reply.content)

        do_POST = do_GET = do_DELETE = forward

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as proxy:
        worker = threading.Thread(target=proxy.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{proxy.server_port}/mcp"
            yield {**config, "url": url}, calls, committed
        finally:
            proxy.shutdown()
            worker.join(timeout=5)


@native_client
@pytest.mark.parametrize("gateway", [("@analysis", False)], indirect=True)
@pytest.mark.parametrize("phase", ["headers", "body"])
def test_codex_recovers_persisted_run_after_lost_reply(gateway, phase, tmp_path, tmp_path_factory, record_property):
    config, admin, cli, key_id = gateway
    work = tmp_path_factory.mktemp("codex-recovery")
    columns = {"group": "门店", "value": "实收"}
    with _drop_first_reply(config, tmp_path, phase) as (endpoint, calls, committed):
        with _codex(endpoint, work / "发送") as (tools, call):
            assert "analysis__group" in tools
            assert _payload(call("list")) == {"graphs": [], "capsules": []}
            started = time.monotonic()
            failure = ""
            try:
                call("group", csv=CSV, **columns)
            except RuntimeError as exc:
                failure = str(exc)
            record_property("lost_reply_seconds", round(time.monotonic() - started, 2))
        record_property("group_post_count", len(calls))
        record_property("committed_before_drop", len(committed))
        record_property("run_count_after_disconnect",
                        len(list((tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json"))))
    assert len(calls) == 1
    reason = next((label for label in _DISCONNECTS if label in failure.lower()), None)
    assert reason
    record_property("client_failure", reason)
    stored, = committed
    _read_groups(stored)

    def select(scope):
        issued = cli("mcp-token", "issue", "--account", "alice", "--scope", scope)
        admin.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
        return issued["mcp_config"]["mcpServers"]["operonsi"], issued["key_id"]

    list_only, list_key = select("analysis.list")
    cli("mcp-token", "revoke", key_id)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    with _codex(list_only, work / "仅历史编号") as (tools, call):
        assert set(tools) == {"analysis__list"}
        assert not tools["analysis__list"]["inputSchema"]["properties"]
        history = _payload(call("list"))
        capsule, = history["capsules"]
        assert len(capsule["runs"]) == 1
        denied = call("list", **columns)
        assert denied["isError"]
        message = denied["content"][0]["text"]
        assert "Additional properties are not allowed" in message or "scope_denied" in message
        assert all(value not in message for value in (stored["run_id"], "杭州", "苏州"))

    readonly, read_key = select("@results")
    cli("mcp-token", "revoke", list_key)
    started = time.monotonic()
    with _codex(readonly, work / "只读找回") as (tools, call):
        assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
        assert _payload(call("list")) == history
        assert _payload(call("list", group="门店", value="应收"))["matches"] == []
        match, = _payload(call("list", **columns))["matches"]
        assert match["status"] == "succeeded"
        ids = {"capsule": match["capsule_id"], "run": match["run_id"]}
        record = _payload(call("result", **ids))
        assert record == stored
        bundle = _payload(call("export", **ids))
        record_property("recover_seconds", round(time.monotonic() - started, 2))
        assert bundle["result_sha256"] == record["result_sha256"]
        assert set(bundle["files"]) == {"chart.svg", "report.txt"}
        assert "groups.json" not in bundle["files"]
        for item in bundle["files"].values():
            content = item["content"].encode()
            assert len(content) == item["bytes"] and hashlib.sha256(content).hexdigest() == item["sha256"]
        assert _payload(call("list")) == history
        cli("mcp-token", "revoke", read_key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("list")

    command = {"command": "analysis.result", "args": ids}
    assert admin.post("/api/execute", json=command).json()["error"]["code"] == "not_found"
    with httpx.Client(base_url=admin.base_url, trust_env=False, timeout=10) as alice:
        auth = alice.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        alice.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]
        assert alice.post("/api/execute", json=command).json()["result"] == record

    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    flags = ("--capsule", ids["capsule"], "--run", ids["run"])
    assert cli("analysis", "result", *flags) == record
    assert cli("analysis", "export", *flags) == bundle
    assert cli("analysis", "list") == history
    capsule, = history["capsules"]
    assert capsule["runs"] == [ids["run"]]

    # A deliberate resubmission is a distinct run, not an idempotency check.
    repeat = cli("analysis", "group", "--csv", CSV, "--group", "门店", "--value", "实收")
    assert repeat["capsule_id"] == ids["capsule"] and repeat["run_id"] != ids["run"]
    assert repeat["result"] == record["result"]
    assert cli("analysis", "result", *flags) == record
    after = cli("analysis", "list", "--group", "门店", "--value", "实收")["matches"]
    assert len(after) == 2 and {row["run_id"] for row in after} == {ids["run"], repeat["run_id"]}


@native_client
@pytest.mark.parametrize("gateway,verb,phase", [
    (("@analysis", False), "group", "headers"),
    (("analysis.*", False), "run", "body"),
], indirect=["gateway"], ids=["group", "run"])
def test_codex_request_id_survives_lost_reply(gateway, verb, phase, tmp_path, tmp_path_factory, record_property):
    config, admin, cli, key_id = gateway
    work = tmp_path_factory.mktemp("codex-request-id")
    request_id = "store_2026-" + "9" * 53
    assert len(request_id) == 64
    columns = {"group": "门店", "value": "实收"}
    changed = CSV.replace("19", "21")

    def runs():
        return {path.stem: path.read_bytes()
                for path in (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")}

    with _drop_first_reply(config, tmp_path, phase, verb) as (endpoint, calls, committed):
        with _codex(endpoint, work / "首次提交") as (tools, call):
            schema = tools["analysis__" + verb]["inputSchema"]
            field = schema["properties"]["request_id"]
            assert field["type"] == "string" and "request_id" not in schema["required"]
            description = field["description"].lower()
            assert "retry" in description and "rerun" in description and "1-64" in description
            if verb == "group":
                args = dict(csv=CSV, **columns)
                alternate = dict(csv=changed, **columns)
                flags = ("--csv", CSV, "--group", "门店", "--value", "实收")
            else:
                graph = _payload(call("discover"))["example"]["graph"]
                node, = [item for item in graph["nodes"] if item["operator"]["operator_id"] == "table.group"]
                node["params"] = columns
                saved = _payload(call("save", graph=json.dumps(graph)))

                def build(csv):
                    plan = _payload(call("build", revision=saved["revision"], inputs=json.dumps({"csv": csv})))
                    return {"capsule": plan["capsule_id"]}

                args, alternate = build(CSV), build(changed)
                assert alternate != args and not runs()
                flags = ("--capsule", args["capsule"])
            with pytest.raises(RuntimeError, match="(?i)" + "|".join(_DISCONNECTS)):
                call(verb, request_id=request_id, **args)
        record_property("first_post_count", len(calls))
        record_property("committed_before_drop", len(committed))
    assert len(calls) == 1
    stored, = committed
    ids = _read_groups(stored)
    original = runs()
    assert set(original) == {ids["run"]}

    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    started = time.monotonic()
    with _codex(config, work / "同号重试") as (_, call):
        assert _payload(call(verb, request_id=request_id, **args)) == stored
        record_property("same_request_seconds", round(time.monotonic() - started, 2))
        assert cli("analysis", verb, *flags, "--request-id", request_id) == stored
        assert _payload(call("result", **ids)) == stored
        assert runs() == original
        before = _payload(call("list"))
        for invalid in ("", "_first", "-first", "a b", "重复", request_id + "0"):
            rejected = call(verb, request_id=invalid, **args)
            assert rejected["isError"], invalid
            error = json.loads(rejected["content"][0]["text"])["error"]
            assert error["code"] == "invalid_argument"
            assert all(term in error["message"].lower() for term in ("request_id", "1-64", "letter or digit"))
        conflict = call(verb, request_id=request_id, **alternate)
        assert conflict["isError"]
        error = json.loads(conflict["content"][0]["text"])["error"]
        assert error["code"] == "request_conflict"
        assert "request" in error["message"].lower() and not any(
            text in error["message"] for text in ("杭州", "苏州", str(tmp_path)))
        assert _payload(call("list")) == before and runs() == original
        assert _payload(call(verb, request_id=request_id, **args)) == stored
        assert runs() == original
        record_property("runs_after_retries", len(runs()))

        repeat = _payload(call(verb, request_id="R", **args))
        assert repeat["capsule_id"] == ids["capsule"] and repeat["run_id"] != ids["run"]
        assert repeat["result"] == stored["result"]
        assert cli("analysis", verb, *flags, "--request-id", "R") == repeat
        assert cli("analysis", verb, *flags, "--request-id", request_id) == stored
        matches = _payload(call("list", **columns))["matches"]
        assert len(matches) == 2 and {row["run_id"] for row in matches} == {ids["run"], repeat["run_id"]}
    assert set(runs()) == {ids["run"], repeat["run_id"]}
    record_property("runs_after_new_id", len(runs()))
    cli("logout")
    cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
    cli("mcp-token", "revoke", key_id)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
