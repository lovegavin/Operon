"""Real Codex clients submitting to the local worker in docs/protocol/capsule-run.md."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest

from operonsi.accounts import Accounts
from operonsi.analysis import _worker_lease
from test_analysis_http_mcp import gateway
from test_codex_lost_response_live import _DISCONNECTS, _drop_first_reply
from test_codex_mcp_live import CSV, _codex, _failed, _payload, _read_groups, native_client


SOURCE = Path(__file__).resolve().parents[1]
QUEUE = ("submit", "jobs", "status", "cancel")


def _select(cli, owner, scope, account="alice"):
    issued = cli("mcp-token", "issue", "--account", account, "--scope", scope)
    key = issued["key_id"]
    selection = owner.post("/api/mcp-service", json={"key_id": key}).raise_for_status().json()
    assert selection["capability"]["effective_key_id"] == key
    return issued["mcp_config"]["mcpServers"]["operonsi"], key


def _denied(call, verb, **args):
    try:
        reply = call(verb, **args)
    except RuntimeError as exc:
        assert "analysis__" + verb in str(exc) and "tool" in str(exc).lower()
    else:
        assert reply["isError"]


@native_client
@pytest.mark.parametrize("gateway", [("@analysis", False)], indirect=True)
def test_codex_queue_scopes_are_explicit(gateway, tmp_path):
    config, owner, cli, key = gateway
    names = {"analysis__" + verb for verb in QUEUE}
    for index, scope in enumerate(("@analysis", "@results", "analysis.*", "analysis.status", "*")):
        if index:
            config, key = _select(cli, owner, scope)
        with _codex(config, tmp_path / f"权限-{index}") as (tools, call):
            if not index:
                ids = _read_groups(_payload(call("group", csv=CSV, group="门店", value="实收")))
            if scope == "*":
                assert names <= tools.keys()
                assert _payload(call("jobs")) == {"jobs": []}
            else:
                if scope == "analysis.status":
                    assert set(tools) == {"analysis__status"}
                    # An immediate run does not become a background job.
                    reply = call("status", run=ids["run"])
                    assert reply["isError"] and "not_found" in reply["content"][0]["text"]
                else:
                    assert not names.intersection(tools)
                    _denied(call, "status", run=ids["run"])
                _denied(call, "submit", capsule=ids["capsule"], request_id="denied")
                _denied(call, "jobs")
                _denied(call, "cancel", run=ids["run"])
        cli("mcp-token", "revoke", key)


@contextmanager
def _host(base, env, port):
    command = [*base, "host", "serve", "--port", str(port)]
    with subprocess.Popen(command, env=env, cwd=SOURCE) as server:
        try:
            origin = f"http://127.0.0.1:{port}"
            with httpx.Client(base_url=origin, trust_env=False, timeout=10) as owner:
                deadline = time.monotonic() + 30
                while True:
                    assert server.poll() is None and time.monotonic() < deadline
                    try:
                        auth = owner.post("/api/auth/login", json={"account": "owner", "password": "Owner-Test-12345"})
                        break
                    except httpx.ConnectError:
                        time.sleep(.05)
                owner.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]
                yield owner
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
                pytest.fail("Local queue gateway did not stop")


def _finished(call, job, expected="succeeded"):
    deadline = time.monotonic() + 30
    while True:
        status = _payload(call("status", run=job["run_id"]))
        if status["state"] not in ("queued", "started"):
            assert status == {**job, "state": expected}
            return status
        assert time.monotonic() < deadline, status
        time.sleep(.05)


@native_client
def test_codex_queue_disconnection_restart_and_retry(tmp_path, record_property):
    root = tmp_path / "本地 工作区"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="Owner-Test-12345")
    accounts.create("alice", "agent", password="Alice-Test-12345")
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    base = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root)]

    def cli(*args, stdin=""):
        proc = subprocess.run([*base, "--json", *args], cwd=SOURCE, env=env,
                              input=stdin, capture_output=True, encoding="utf-8", timeout=30)
        if proc.returncode:
            pytest.fail(f"{args[:2]} failed with code {proc.returncode}", pytrace=False)
        return json.loads(proc.stdout)

    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    graph = cli("analysis", "discover")["example"]["graph"]
    node, = [item for item in graph["nodes"] if item["operator"]["operator_id"] == "table.group"]
    node["params"] = {"group": "门店", "value": "实收"}
    revision = cli("analysis", "save", "--graph", json.dumps(graph))["revision"]

    def build(csv):
        return cli("analysis", "build", "--revision", revision, "--csv-stdin", stdin=csv)["capsule_id"]

    capsule = build(CSV)
    invalid = build(CSV.replace("19", "非数字"))
    submit = ("analysis", "submit", "--capsule", capsule, "--request-id")
    queued = cli(*submit, "offline")
    run = queued["run_id"]
    assert queued == {"capsule_id": capsule, "run_id": run, "state": "queued"}
    assert cli("analysis", "status", "--run", run) == cli(*submit, "offline") == queued
    cancelled = cli("analysis", "cancel", "--run", run)
    assert cancelled == {**queued, "state": "cancelled"}
    pending = cli(*submit, "resume")
    assert pending["state"] == "queued"
    assert cli("analysis", "jobs") == {"jobs": [cancelled, pending]}
    cli("logout")
    cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    verbs = (*QUEUE, "list", "result", "export")
    scope = ",".join("analysis." + verb for verb in verbs)
    args = dict(capsule=capsule, request_id="submit-1")
    with ExitStack() as host:
        # Represent an occupied worker before the server starts. Release its actual
        # lease only once the submitting clients have disconnected.
        directory = root / "data/analysis-queue"
        directory.mkdir(exist_ok=True)
        with _worker_lease(directory) as held:
            assert held
            owner = host.enter_context(_host(base, env, port))
            config, key = _select(cli, owner, scope)
            with _codex(config, tmp_path / "排队") as (tools, call):
                assert set(tools) == {"analysis__" + verb for verb in verbs}
                assert set(tools["analysis__submit"]["inputSchema"]["required"]) == {"capsule", "request_id"}
                assert call("submit", capsule=capsule)["isError"]
                assert _payload(call("submit", capsule=capsule, request_id="offline")) == cancelled
                assert _payload(call("jobs")) == {"jobs": [cancelled, pending]}
                stop = _payload(call("submit", capsule=capsule, request_id="stop"))
                assert stop["state"] == "queued"
                stopped = _payload(call("cancel", run=stop["run_id"]))
                assert stopped == {**stop, "state": "cancelled"}
                assert _payload(call("status", run=stop["run_id"])) == stopped
                failed = _payload(call("submit", capsule=invalid, request_id="bad-data"))
                assert failed["state"] == "queued"

            with _drop_first_reply(config, root, "body", "submit") as (endpoint, calls, _):
                with _codex(endpoint, tmp_path / "提交后断开") as (_, call):
                    with pytest.raises(RuntimeError, match="(?i)" + "|".join(_DISCONNECTS)):
                        call("submit", **args)
            assert len(calls) == 1
            assert cli("analysis", "jobs") == {"jobs": []}
            with httpx.Client(base_url=owner.base_url, trust_env=False, timeout=10) as alice:
                auth = alice.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
                alice.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]

                def api(verb, **fields):
                    response = alice.post("/api/execute", json={"command": "analysis." + verb, "args": fields})
                    return response.raise_for_status().json()["result"]

                rows = api("jobs")["jobs"]
                assert rows[:-1] == [cancelled, pending, stopped, failed]
                job = rows[-1]
                assert job == {"capsule_id": capsule, "run_id": job["run_id"], "state": "queued"}
                assert api("submit", **args) == api("status", run=job["run_id"]) == job
                assert api("cancel", run=stop["run_id"]) == stopped
                assert api("jobs")["jobs"] == rows
                record_property("jobs_before_disconnect_retry", len(rows))
        ids = {"capsule": capsule, "run": job["run_id"]}
        started = time.monotonic()
        with _codex(config, tmp_path / "重新连接") as (_, call):
            completed = _finished(call, pending)
            failure = _finished(call, failed, "failed")
            _failed(call("result", capsule=invalid, run=failure["run_id"]))
            success = _finished(call, job)
            record = _payload(call("result", **ids))
            assert _read_groups(record) == ids
            exported = _payload(call("export", **ids))
            assert exported["result_sha256"] == record["result_sha256"]
            assert record["steps"][0]["outputs"]["groups"] == [
                {"group": "杭州", "count": 2, "sum": 44, "mean": 22},
                {"group": "苏州", "count": 1, "sum": 33, "mean": 33},
            ]
            assert set(exported["files"]) == {"chart.svg", "report.txt"}
            assert "groups.json" not in exported["files"]
            record_property("reconnect_and_read_seconds", round(time.monotonic() - started, 2))

    with _host(base, env, port) as owner:
        started = time.monotonic()
        with _codex(config, tmp_path / "服务重启") as (_, call):
            jobs = [cancelled, completed, stopped, failure, success]
            assert _payload(call("jobs")) == {"jobs": jobs}
            assert _payload(call("submit", **args)) == success
            conflict = call("submit", capsule=invalid, request_id=args["request_id"])
            assert conflict["isError"] and "request_conflict" in conflict["content"][0]["text"]
            assert _payload(call("cancel", run=job["run_id"])) == success
            assert _payload(call("result", **ids)) == record
            assert _payload(call("export", **ids)) == exported
            assert _payload(call("jobs")) == {"jobs": jobs}
            record_property("jobs_after_retry", len(jobs))
            record_property("restart_readback_seconds", round(time.monotonic() - started, 2))
            again = _payload(call("submit", capsule=capsule, request_id="submit-2"))
            assert again["run_id"] not in {row["run_id"] for row in jobs}
            latest = _finished(call, again)
            assert _payload(call("result", capsule=capsule, run=latest["run_id"])) == {
                **record, "run_id": latest["run_id"]}
            assert _payload(call("jobs")) == {"jobs": jobs + [latest]}
            record_property("jobs_after_resubmission", len(jobs) + 1)
            cli("mcp-token", "revoke", key)
            with pytest.raises(RuntimeError, match="401|Unauthorized"):
                call("jobs")

        other, other_key = _select(cli, owner, scope, account="owner")
        with _codex(other, tmp_path / "其他账户") as (_, call):
            assert _payload(call("jobs")) == {"jobs": []}
            for verb in ("status", "cancel"):
                denied = call(verb, run=job["run_id"])
                assert denied["isError"] and "not_found" in denied["content"][0]["text"]
                assert capsule not in denied["content"][0]["text"]
        cli("mcp-token", "revoke", other_key)

    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    assert cli(*submit, args["request_id"]) == success
    assert cli("analysis", "jobs") == {"jobs": jobs + [latest]}
    assert cli("analysis", "export", "--capsule", capsule, "--run", job["run_id"]) == exported
