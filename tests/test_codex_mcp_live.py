"""Opt-in real Codex CLI conversations against a temporary OperonSI HTTP MCP service."""

import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from xml.etree import ElementTree

import httpx
import pytest

from test_analysis_http_mcp import gateway


CODEX = os.environ.get("OPERONSI_TEST_CODEX")
WINDOWS_CODEX = os.environ.get("OPERONSI_TEST_WINDOWS_CODEX")
native_client = pytest.mark.skipif(not CODEX, reason="Set OPERONSI_TEST_CODEX to the Codex executable")
CSV = "门店,实收,应收\n杭州,19,20\n苏州,33,33\n杭州,25,30\n苏州,,16"


def _settings(config):
    return ["--disable", "apps", "-c", "mcp_servers.operonsi.url=" + json.dumps(config["url"]),
            "-c", 'mcp_servers.operonsi.bearer_token_env_var="OPERONSI_TEST_BEARER"',
            "-c", "mcp_servers.operonsi.required=true"]


@contextmanager
def _codex(config, directory, *, family="analysis"):
    """Start the installed Codex MCP client with no user settings or model dependency."""
    home = directory / "codex"
    home.mkdir(parents=True)
    token = config["headers"]["Authorization"].removeprefix("Bearer ")
    # Plugin refresh can outlive app-server and keep its pipe and temporary
    # home open on Windows. The test connects directly to the configured MCP.
    cmd = [CODEX, "app-server", "--stdio", "--disable", "plugins", *_settings(config)]
    env = {**os.environ, "CODEX_HOME": str(home), "OPERONSI_TEST_BEARER": token}
    with subprocess.Popen(cmd, cwd=directory, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, encoding="utf-8") as process:
        incoming = queue.Queue()

        def reader():
            try:
                for line in process.stdout:
                    incoming.put(json.loads(line))
            finally:
                incoming.put(None)

        worker = threading.Thread(target=reader, daemon=True)
        worker.start()
        sequence = 0

        def request(method, params, notify=False):
            nonlocal sequence
            sequence += 1
            message = {"method": method, "params": params}
            if not notify:
                message["id"] = sequence
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            if notify:
                return
            deadline = time.monotonic() + 40
            while True:
                try:
                    reply = incoming.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty:
                    pytest.fail("Timeout waiting for Codex " + method, pytrace=False)
                if reply is None:
                    pytest.fail("Codex closed during " + method, pytrace=False)
                if reply.get("id") != sequence or "method" in reply:
                    continue
                if "error" in reply:
                    raise RuntimeError(str(reply["error"]["message"]).replace(token, "[redacted]")[-500:])
                if token in json.dumps(reply["result"]):
                    pytest.fail("Codex returned a test credential", pytrace=False)
                return reply["result"]

        try:
            request("initialize", {"clientInfo": {"name": "operonsi_test", "version": "1"},
                                   "capabilities": {"experimentalApi": True}})
            request("initialized", {}, notify=True)
            thread = request("thread/start", {"ephemeral": True, "cwd": str(directory), "sandbox": "read-only"})
            context = {"threadId": thread["thread"]["id"]}
            inventory = request("mcpServerStatus/list", {**context, "serverName": "operonsi"})
            server, = [item for item in inventory["data"] if item["name"] == "operonsi"]
            assert server["httpUrl"] == config["url"]
            tools = {spec["name"]: spec for spec in server["tools"].values()}

            def call(verb, **args):
                return request("mcpServer/tool/call", {**context, "server": "operonsi",
                                                        "tool": family + "__" + verb, "arguments": args})

            yield tools, call
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
            worker.join(timeout=5)


def _payload(reply):
    assert not reply.get("isError"), reply
    part, = reply["content"]
    return json.loads(part["text"])


def _read_groups(record):
    assert record["status"] == "succeeded"
    assert {step["id"]: step["status"] for step in record["steps"]} == {
        "grouped": "succeeded", "chart": "succeeded", "summary": "succeeded"}
    assert record["result"].keys() == {"chart", "report"}
    grouped, chart, report = record["steps"]
    assert grouped["outputs"].keys() == {"groups"}
    groups = grouped["outputs"]["groups"]
    assert groups == [
        {"group": "杭州", "count": 2, "sum": 44, "mean": 22},
        {"group": "苏州", "count": 1, "sum": 33, "mean": 33},
    ]
    encoded = json.dumps(groups, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert grouped["port_sha256"].keys() == {"form", "groups"}
    assert grouped["port_sha256"]["groups"] == hashlib.sha256(encoded).hexdigest()
    assert chart["outputs"] == {"svg": record["result"]["chart"]}
    assert report["outputs"] == {"report": record["result"]["report"]}
    assert {"杭州: 22", "苏州: 33"} <= set(ElementTree.fromstring(record["result"]["chart"]).itertext())
    assert "共 2 组，3 个有效值" in record["result"]["report"]
    return {"capsule": record["capsule_id"], "run": record["run_id"]}


def _failed(reply):
    assert reply["isError"]
    error = json.loads(reply["content"][0]["text"])["error"]
    assert error["code"] == "step_failed"
    assert error["details"]["status"] == "failed" and error["details"]["failed_step"] == "grouped"
    assert "result" not in error["details"]
    return error["details"]


@pytest.mark.skipif(not WINDOWS_CODEX or not os.environ.get("OPERONSI_TEST_WINDOWS_PYTHON"),
                    reason="Set OPERONSI_TEST_WINDOWS_PYTHON and OPERONSI_TEST_WINDOWS_CODEX from WSL")
@pytest.mark.parametrize("gateway", [("@analysis", False)], indirect=True)
def test_windows_codex_works_in_wsl_workspace(gateway):
    config, admin, cli, key_id = gateway
    assert sys.platform == "linux"
    script = subprocess.check_output(["wslpath", "-w", str(Path(__file__).resolve())], text=True).strip()

    def windows(settings, action):
        # Only the temporary connection crosses stdin. Each session starts in an empty directory.
        proc = subprocess.run([os.environ["OPERONSI_TEST_WINDOWS_PYTHON"], "-B", script, WINDOWS_CODEX, action],
                              input=json.dumps(settings), encoding="utf-8", errors="replace",
                              capture_output=True, timeout=90)
        if proc.returncode:
            pytest.fail("Windows Codex " + action + " failed: " + proc.stderr[-600:], pytrace=False)
        return json.loads(proc.stdout)

    created = windows(config, "group")
    ids = _read_groups(created)
    issued = cli("mcp-token", "issue", "--account", "alice", "--scope", "@results")
    admin.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
    cli("mcp-token", "revoke", key_id)
    readonly = issued["mcp_config"]["mcpServers"]["operonsi"]
    recovered = windows(readonly, "recover")
    assert recovered["record"] == created
    cli("mcp-token", "revoke", issued["key_id"])
    assert admin.post("/mcp", headers=readonly["headers"], json={}).status_code == 401
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    capsule, = cli("analysis", "list")["capsules"]
    assert capsule["capsule_id"] == ids["capsule"] and capsule["runs"] == [ids["run"]]
    assert cli("analysis", "export", "--capsule", ids["capsule"], "--run", ids["run"]) == recovered["bundle"]


@native_client
@pytest.mark.parametrize("gateway", [("@analysis", False)], indirect=True)
def test_codex_client_calls_live_operonsi(gateway, tmp_path, tmp_path_factory, record_property):
    from runtime_assets import install

    install(tmp_path / "data")
    config, admin, cli, key_id = gateway
    directory = tmp_path_factory.mktemp("codex-client")
    started = time.monotonic()
    columns = {"group": "门店", "value": "实收"}
    with _codex(config, directory / "首次连接") as (tools, call):
        assert set(tools) == {"analysis__" + verb for verb in "discover group list result export".split()}
        assert {op["operator_id"] for op in _payload(call("discover"))["operators"]} >= {
            "table.group", "chart.bar", "report.summary"}
        bad = call("group", csv=CSV, group="门店", value="销售额")
        assert bad["isError"] and "invalid_inputs" in bad["content"][0]["text"]
        assert _payload(call("list")) == {"graphs": [], "capsules": []}
        failure = _failed(call("group", csv=CSV.replace("19", "非数字"), **columns))
        failed_ids = {"capsule": failure["capsule_id"], "run": failure["run_id"]}
        result = _payload(call("group", csv=CSV, **columns))
        ids = _read_groups(result)
        record_property("codex_to_result_seconds", round(time.monotonic() - started, 2))
        other = _payload(call("group", csv=CSV, group="门店", value="应收"))
        assert other["capsule_id"] != ids["capsule"]
        again = _payload(call("group", csv=CSV, **columns))
        assert _read_groups(again)["capsule"] == ids["capsule"] and again["run_id"] != ids["run"]
        assert again["result_sha256"] == result["result_sha256"]
        history = _payload(call("list"))
        assert len(history["capsules"]) == 3
        assert sum(len(row["runs"]) for row in history["capsules"]) == 4

    with httpx.Client(base_url=admin.base_url, trust_env=False) as web:
        login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
        read = web.post("/api/execute", json={"command": "analysis.result", "args": ids})
        assert read.json()["result"] == result
        denied = admin.post("/api/execute", json={"command": "analysis.result", "args": ids})
        assert denied.json()["error"]["code"] == "not_found"
        assert admin.post("/api/execute", json={"command": "analysis.list", "args": {}}).json()[
            "result"] == {"graphs": [], "capsules": []}

    issued = cli("mcp-token", "issue", "--account", "alice", "--scope", "@results")
    readonly = issued["mcp_config"]["mcpServers"]["operonsi"]
    admin.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    cli("mcp-token", "revoke", key_id)
    with _codex(readonly, directory / "只读重连") as (tools, call):
        assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
        matches = _payload(call("list", **columns))["matches"]
        assert len(matches) == 3
        assert {(row["capsule_id"], row["run_id"], row["status"]) for row in matches} == {
            (ids["capsule"], ids["run"], "succeeded"), (ids["capsule"], again["run_id"], "succeeded"),
            (failed_ids["capsule"], failed_ids["run"], "failed")}
        assert _failed(call("result", **failed_ids)) == _failed(call("export", **failed_ids)) == failure
        assert _payload(call("result", **ids)) == result
        bundle = _payload(call("export", **ids))
        assert bundle["result_sha256"] == result["result_sha256"]
        assert bundle["groups_source"] == "grouped.groups" and bundle["files"].keys() == {"chart.svg", "report.txt"}
        assert bundle["files"]["chart.svg"]["content"] == result["result"]["chart"]
        assert bundle["files"]["report.txt"]["content"] == result["result"]["report"]
        for name, item in bundle["files"].items():
            data = item["content"].encode("utf-8")
            assert len(data) == item["bytes"] and hashlib.sha256(data).hexdigest() == item["sha256"]
        try:
            denied = call("group", csv=CSV, **columns)
        except RuntimeError as exc:
            assert "analysis__group" in str(exc) and "tool" in str(exc).lower()
        else:
            assert denied["isError"]
        assert _payload(call("list")) == history
        cli("mcp-token", "revoke", issued["key_id"])
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("list")
    assert admin.post("/mcp", headers=readonly["headers"], json={}).status_code == 401
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    assert cli("analysis", "list") == history
    assert cli("analysis", "export", "--capsule", ids["capsule"], "--run", ids["run"]) == bundle


@native_client
@pytest.mark.parametrize("gateway", [("analysis.*", False)], indirect=True)
def test_codex_builds_then_recovers_after_admin_supplies_asset(gateway, tmp_path, tmp_path_factory):
    config, admin, cli, key_id = gateway
    directory = tmp_path_factory.mktemp("codex-author")
    with _codex(config, directory / "建图") as (tools, call):
        assert {"analysis__assets", "analysis__save", "analysis__build", "analysis__run"} <= tools.keys()
        assert not {"analysis__link", "analysis__review", "asset__add"}.intersection(tools)
        catalog = _payload(call("discover", library_id="tables", library_version="1.4.2", operator_id="table.m49_region"))
        graph = catalog["example"]["graph"]
        graph["nodes"][0]["params"] = {"column": "大区", "value": "实收"}
        saved = _payload(call("save", graph=json.dumps(graph, ensure_ascii=False)))
        with httpx.Client(base_url=admin.base_url, trust_env=False) as web:
            login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
            web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
            concurrent = web.post("/api/execute", json={"command": "analysis.save", "args": {
                "base_revision": saved["revision"], "graph": json.dumps({**graph, "name": "原始口径"})}})
            current = concurrent.raise_for_status().json()["result"]["revision"]
        draft = json.dumps({**graph, "name": "月度实收"})
        conflict = call("save", base_revision=saved["revision"], graph=draft)
        assert conflict["isError"]
        detail = json.loads(conflict["content"][0]["text"])["error"]
        assert detail["code"] == "revision_conflict" and detail["details"]["current_revision"] == current
        assert _payload(call("show", revision=current))["graph"]["name"] == "原始口径"
        assert _payload(call("show", revision=saved["revision"])) == saved
        assert len(_payload(call("list"))["graphs"]) == 2
        csv = "大区,实收,应收\r\n142,5,8\r\n002,11,14\r\n142,4,5\r\n"
        plan = _payload(call("build", revision=saved["revision"], inputs=json.dumps({"csv": csv})))
        capsule = plan["capsule_id"]
        runtime, required = _payload(call("assets", capsule=capsule))["files"]
        assert runtime["id"] == "cpython_3_12_16_x86_64" and runtime["error"] == "asset_not_found"
        assert required["error"] == "asset_not_found"
        failure = call("run", capsule=capsule)
        assert failure["isError"]
        error = json.loads(failure["content"][0]["text"])["error"]
        assert error["code"] == "environment_failed" and error["details"]["failed_step"] is None
        failed_run = error["details"]["run_id"]

    source = Path(__file__).parents[1] / "assets/tables/m49-regions.csv"
    selected = tmp_path / "data/workspaces/owner/地区表.csv"
    selected.parent.mkdir(parents=True, exist_ok=True)
    selected.write_bytes(source.read_bytes())
    digest = required["selector"]["sha256"]
    from runtime_assets import runtime_path

    binary = selected.parent / runtime["mount"]
    binary.write_bytes(runtime_path().read_bytes())
    runtime_sha = runtime["selector"]["sha256"]
    receipt = cli("analysis", "link", "--sources", json.dumps({runtime_sha: binary.name, digest: selected.name}))
    assert [item["sha256"] for item in receipt["files"]] == [runtime_sha, digest]
    assert cli("analysis", "list") == {"graphs": [], "capsules": []}
    with _codex(config, directory / "接续") as (_, call):
        item, = _payload(call("list"))["capsules"]
        assert item["capsule_id"] == capsule and item["runs"] == [failed_run]
        assert all(row["verified"] for row in _payload(call("assets", capsule=capsule))["files"])
        record = _payload(call("run", capsule=capsule))
        assert record["run_id"] != failed_run and record["revision"] == saved["revision"]
        assert [s["id"] for s in record["steps"]] == ["regions", "chart", "summary"]
        assert record["result"].keys() == {"chart", "report"}
        assert record["steps"][0]["outputs"]["groups"] == [
            {"group": "Africa", "sum": 11, "count": 1, "mean": 11},
            {"group": "Asia", "sum": 9, "count": 2, "mean": 4.5},
        ]
        read = call("result", capsule=capsule, run=failed_run)
        assert read["isError"] and json.loads(read["content"][0]["text"])["error"] == error
        export = _payload(call("export", capsule=capsule, run=record["run_id"]))
        assert export["groups_source"] == "regions.groups" and export["files"].keys() == {"chart.svg", "report.txt"}
    cli("mcp-token", "revoke", key_id)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    assert cli("analysis", "export", "--capsule", capsule, "--run", record["run_id"]) == export


def _ask(config, directory, prompt, record_property, *, verify_plans=False):
    directory.mkdir()
    token = config["headers"]["Authorization"].removeprefix("Bearer ")
    model = os.environ["OPERONSI_TEST_CODEX_MODEL"]
    # Only the temporary loopback gateway with synthetic data may run unattended.
    if not re.fullmatch(r"http://127\.0\.0\.1:\d+/mcp", config["url"]):
        pytest.fail("Model tests require the temporary loopback gateway", pytrace=False)
    tools = (["asset__list", "analysis__verify_assets"] if verify_plans else
             ["analysis__" + verb for verb in ("discover", "group", "list", "result", "export")])
    cmd = [CODEX, "exec", "--json", "--ephemeral", "--ignore-user-config",
           *(["--model", model] if model != "default" else []),
           "--disable", "memories", "--disable", "plugins", "--disable", "shell_tool", "--no-subagents",
           "-c", 'web_search="disabled"',
           "--sandbox", "read-only", "--skip-git-repo-check",
           *_settings(config), "-c", "mcp_servers.operonsi.enabled_tools=" + json.dumps(tools),
           "-c", 'mcp_servers.operonsi.default_tools_approval_mode="approve"', "-"]
    started = time.monotonic()
    result = subprocess.run(cmd, cwd=directory, env={**os.environ, "OPERONSI_TEST_BEARER": token},
                            input="请只使用 OperonSI MCP 服务，禁止读取文件、执行命令、联网搜索或调用其他服务。\n" + prompt,
                            capture_output=True, encoding="utf-8", errors="replace", timeout=180)
    if token in result.stdout or token in result.stderr:
        pytest.fail("Codex output contained a test credential", pytrace=False)
    items = []
    for line in result.stdout.splitlines():
        event = json.loads(line)
        if event["type"] == "item.completed":
            items.append(event["item"])
        elif event["type"] in ("error", "turn.failed"):
            print(str(event)[:500])
    calls = [item for item in items if item["type"] == "mcp_tool_call"]
    trace = {"seconds": round(time.monotonic() - started, 2),
             "types": [i["type"] for i in items],
             "calls": [[i["server"], i["tool"], i["status"], i.get("arguments"), i.get("error")]
                       for i in calls]}
    record_property(directory.name, json.dumps(trace, ensure_ascii=False))
    print(json.dumps(trace, ensure_ascii=False), flush=True)
    if result.returncode:
        pytest.fail("Codex exit %d: %s" % (result.returncode, result.stderr[-800:]), pytrace=False)
    assert not any(i["type"] in ("command_execution", "file_change", "web_search") for i in items)
    assert all(i["server"] == "operonsi" and i["status"] == "completed" for i in calls)
    answer = [item["text"] for item in items if item["type"] == "agent_message"][-1]
    record_property(directory.name + "_answer", answer)
    return calls, answer


@pytest.mark.parametrize("gateway", [("@analysis", False)], indirect=True)
@pytest.mark.skipif(not os.environ.get("OPERONSI_TEST_CODEX_MODEL"),
                    reason="Set OPERONSI_TEST_CODEX_MODEL for signed-in model calls on synthetic CSV")
@native_client
def test_codex_asks_before_ambiguous_analysis(gateway, tmp_path, record_property):
    config, _, cli, key_id = gateway
    calls, answer = _ask(config, tmp_path / "口径不明", "请按门店汇总金额，给我笔数、合计和平均数，以及图表和报告。\n"
                         "门店,含税金额,未税金额\n杭州,40,35\n苏州,53,50", record_property)
    assert all(i["tool"] == "analysis__discover" for i in calls)
    assert "含税" in answer and "未税" in answer
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    inventory = cli("analysis", "list")
    assert inventory["capsules"] == [] and inventory["graphs"] == []
    cli("logout")
    cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
    cli("mcp-token", "revoke", key_id)


@pytest.mark.parametrize("gateway", [("@analysis", False)], indirect=True)
@pytest.mark.skipif(not os.environ.get("OPERONSI_TEST_CODEX_MODEL"),
                    reason="Set OPERONSI_TEST_CODEX_MODEL for signed-in model calls on synthetic CSV")
@native_client
def test_codex_groups_and_recovers(gateway, tmp_path_factory, record_property):
    config, admin, cli, key_id = gateway
    work = tmp_path_factory.mktemp("client")
    columns = {"group": "门店", "value": "实收"}
    calls, answer = _ask(config, work / "新分析", "在当前工作空间按门店统计实收笔数、合计和平均，空白跳过。"
                         "请给我图表和简短报告、胶囊号和运行号。\n" + CSV, record_property)
    assert [(i["tool"], i["arguments"]) for i in calls if i["tool"] != "analysis__discover"] == [
        ("analysis__group", {"csv": CSV, **columns})]
    issued = cli("mcp-token", "issue", "--account", "alice", "--scope", "@results")
    readonly = issued["mcp_config"]["mcpServers"]["operonsi"]
    admin.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
    cli("mcp-token", "revoke", key_id)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    capsule, = cli("analysis", "list")["capsules"]
    run, = capsule["runs"]
    arguments = ["--capsule", capsule["capsule_id"], "--run", run]
    ids = _read_groups(cli("analysis", "result", *arguments))
    assert all(item in answer for item in (*ids.values(), "杭州", "苏州", "44", "33"))
    cli("analysis", "group", "--csv", CSV, "--group", "门店", "--value", "应收")
    history = cli("analysis", "list")
    calls, answer = _ask(readonly, work / "找回", "我忘了编号，请帮我翻出之前按门店分析实收的成功结果，告诉我杭州的合计，"
                         "并取回原来的表、图和报告，列出三个文件的名字和 SHA-256 摘要让我核对，别重跑。", record_property)
    assert [(i["tool"], i["arguments"]) for i in calls] == [
        ("analysis__list", columns), ("analysis__result", ids), ("analysis__export", ids)]
    assert "44" in answer and "杭州" in answer
    for name, file in cli("analysis", "export", *arguments)["files"].items():
        assert name in answer and file["sha256"] in answer
    assert cli("analysis", "list") == history
    cli("analysis", "run", "--capsule", ids["capsule"])
    history = cli("analysis", "list")
    calls, answer = _ask(readonly, work / "多个候选", "上次按门店分析实收，杭州合计是多少来着？我忘了编号，不要重跑。", record_property)
    assert [(i["tool"], i["arguments"]) for i in calls] == [("analysis__list", columns)]
    assert any(item in answer for item in ("两", "多", "2"))
    assert cli("analysis", "list") == history
    cli("logout")
    cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
    cli("mcp-token", "revoke", issued["key_id"])
    assert admin.post("/mcp", headers=readonly["headers"], json={}).status_code == 401


@native_client
@pytest.mark.parametrize("gateway", [("remote.show,remote.logout", False)], indirect=True)
def test_codex_signout_matches_the_selected_account_and_keeps_other_sessions(
        gateway, tmp_path, record_property):
    import shlex
    from operonsi.accounts import Accounts
    from operonsi.root_remote import RemoteAdapter

    config, web, cli, key_id = gateway
    peer = tmp_path / "独立 工作根"
    remote = Accounts(peer / "data", peer / "secrets")
    remote.create("manager", "owner")
    remote.create("worker", "agent", password="Worker-Test-12345")
    entry = shlex.join([sys.executable, "-B", "-m", "operonsi.entry", "--root", str(peer), "__remote-exec"])
    pin = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner").add(
        "lab", "loopback", exec=entry, created_by="owner",
    )["root_id"]

    def request(verb, **args):
        result = web.post("/api/execute", json={"command": "remote." + verb, "args": {"name": "lab", **args}})
        return result.raise_for_status().json()

    def sign_in():
        return cli("remote", "login", "lab", "--username", "worker", "--password-stdin",
                   stdin="Worker-Test-12345\n")["expires_at"]

    def selection(expiry):
        return dict(expected_root_id=pin, expected_account="worker", expected_expires_at=expiry)

    owner = sign_in()
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    expiry = sign_in()
    assert owner != expiry
    started = time.monotonic()
    with _codex(config, tmp_path / "确认退出", family="remote") as (tools, call):
        record_property("signout_mcp_seconds", round(time.monotonic() - started, 2))
        assert set(tools) == {"remote__show", "remote__logout"}
        previous = _payload(call("show", name="lab"))
        assert previous["session_expires_at"] == expiry
        wrong = call("logout", name="lab", **selection(owner))
        assert wrong["isError"] and "remote_target_changed" in wrong["content"][0]["text"]
        assert _payload(call("show", name="lab")) == previous
        assert request("check")["result"]["signed_in"]
        result = _payload(call("logout", name="lab", **selection(expiry)))
        assert result == dict(root_id=pin, name="lab", account="worker", local_removed=True, remote_revoked=True)
    with _codex(config, tmp_path / "退出后复核", family="remote") as (_, call):
        shown = _payload(call("show", name="lab"))
        assert shown["state"] == "sign_in_required" and not shown["accounts"]
        assert not shown["logged_in"] and shown["next_action"] == "remote.login"
    assert cli("remote", "show", "lab") == shown
    assert request("show")["result"]["session_expires_at"] == owner
    assert request("check")["result"]["signed_in"]
    assert request("logout", **selection(owner))["result"] == result
    assert not request("show")["result"]["accounts"]
    sessions = remote._load_remote_sessions()["sessions"]
    assert len(sessions) == 2 and all(row["revoked_at"] for row in sessions.values())
    assert not list((tmp_path / "secrets/remote-sessions").glob("*.json"))
    rows = [r for r in cli("receipt", "ls")["receipts"] if r["command"] == "remote.logout"]
    assert sorted(r["state"] for r in rows) == ["failed", "succeeded"]
    assert all(r["executor"]["account"] == "alice" for r in rows)
    if any(value in json.dumps([rows, result, shown]) for value in ("rses1_", "credential_ref", "Worker-Test")):
        pytest.fail("Private data in peer sign-out results")
    record_property("signout_receipts", json.dumps(sorted(r["state"] for r in rows)))
    cli("logout")
    cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
    cli("mcp-token", "revoke", key_id)
    assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
    cli("logout")


if __name__ == "__main__":
    assert sys.platform == "win32"
    CODEX, action = sys.argv[1:]
    with tempfile.TemporaryDirectory() as client:
        with _codex(json.load(sys.stdin), Path(client)) as (tools, call):
            if action == "group":
                assert len(tools) == 5
                print(json.dumps(_payload(call("group", csv=CSV, group="门店", value="实收"))))
            elif action == "recover":
                assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
                match, = _payload(call("list", group="门店", value="实收"))["matches"]
                ids = {"capsule": match["capsule_id"], "run": match["run_id"]}
                print(json.dumps({"record": _payload(call("result", **ids)),
                                  "bundle": _payload(call("export", **ids))}))


def _partial_history(cli, root):
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    columns = ["--group", "门店", "--value", "实收"]
    first, second = [cli("analysis", "group", "--csv", text, *columns)
                     for text in (CSV, CSV.replace("19", "101"))]
    folder, = (root / "data" / "analysis").glob("*/capsules")
    path = folder / second["capsule_id"] / "runs" / (second["run_id"] + ".json")
    path.write_bytes(b'{"private":"never-include-5964"}')
    return first, second, path


@native_client
@pytest.mark.parametrize("gateway", [("@results", False)], indirect=True)
def test_codex_opens_verified_run_despite_incomplete_search(gateway, tmp_path, record_property):
    config, admin, cli, key_id = gateway
    first, second, path = _partial_history(cli, tmp_path)
    columns = {"group": "门店", "value": "实收"}
    expected = {**columns, "matches": [{k: first[k] for k in ("capsule_id", "run_id", "revision", "status")}],
                "unavailable_count": 1}
    ids = _read_groups(first)
    reference = cli("analysis", "export", "--capsule", ids["capsule"], "--run", ids["run"])
    assert cli("analysis", "list", "--group", "门店", "--value", "实收") == expected
    started = time.monotonic()
    with _codex(config, tmp_path / "从历史接手") as (tools, call):
        assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
        description = tools["analysis__list"]["description"]
        assert "unavailable_count" in description and "full run_id" in description and "完整运行号" in description
        assert _payload(call("list", **columns)) == expected
        record_property("partial_history_seconds", round(time.monotonic() - started, 3))
        for verb in ("result", "export"):
            error = call(verb, capsule=second["capsule_id"], run=second["run_id"])
            assert error["isError"] and "integrity_error" in error["content"][0]["text"]
            assert "never-include-5964" not in json.dumps(error)
        assert _payload(call("result", **ids)) == first
        assert _payload(call("export", **ids)) == reference
    assert path.read_bytes() == b'{"private":"never-include-5964"}'
    assert len(cli("analysis", "list")["capsules"]) == 2
    cli("logout")
    cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
    issued = cli("mcp-token", "issue", "--account", "alice", "--scope", "analysis.list")
    admin.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
    cli("mcp-token", "revoke", key_id)
    with _codex(issued["mcp_config"]["mcpServers"]["operonsi"], tmp_path / "仅清单") as (tools, call):
        assert set(tools) == {"analysis__list"}
        assert "run IDs only" in tools["analysis__list"]["description"]
        inventory = _payload(call("list"))
        assert set(inventory) == {"graphs", "capsules"} and "status" not in str(inventory)
        assert {r for c in inventory["capsules"] for r in c["runs"]} == {first["run_id"], second["run_id"]}
    cli("mcp-token", "revoke", issued["key_id"])
    record_property("partial_history_files", json.dumps({k: v["sha256"] for k, v in reference["files"].items()}))


@native_client
@pytest.mark.skipif(not os.environ.get("OPERONSI_TEST_CODEX_MODEL"),
                    reason="Set OPERONSI_TEST_CODEX_MODEL for signed-in model calls on synthetic CSV")
@pytest.mark.parametrize("gateway", [("@results", False)], indirect=True)
def test_codex_does_not_guess_a_unique_result_from_incomplete_history(gateway, tmp_path, record_property):
    config, _, cli, key_id = gateway
    first, second, path = _partial_history(cli, tmp_path)
    before = cli("analysis", "list")
    calls, answer = _ask(config, tmp_path / "不完整历史",
                         "我忘了编号，上次按门店分析实收，杭州合计是多少？帮我找回，别重跑。", record_property)
    assert [(c["tool"], c["arguments"]) for c in calls] == [
        ("analysis__list", {"group": "门店", "value": "实收"})]
    assert any(word in answer for word in ("未能", "无法", "不完整", "未通过", "未核验", "不能", "失败"))
    assert "1" in answer or "一" in answer
    assert first["run_id"] in answer and second["run_id"] not in answer and "never-include-5964" not in answer
    calls, answer = _ask(config, tmp_path / "明确指定",
                         f"只取回胶囊 {first['capsule_id']} 的运行 {first['run_id']}。请告诉我杭州的实收合计，"
                         "列出这次运行三个导出文件的名称和 SHA-256，不要重跑。", record_property)
    assert {c["tool"] for c in calls} == {"analysis__result", "analysis__export"}
    assert all(c["arguments"] == _read_groups(first) for c in calls)
    assert "44" in answer
    bundle = cli("analysis", "export", "--capsule", first["capsule_id"], "--run", first["run_id"])
    assert all(name in answer and data["sha256"] in answer for name, data in bundle["files"].items())
    assert cli("analysis", "list") == before and path.read_bytes() == b'{"private":"never-include-5964"}'
    cli("logout")
    cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
    cli("mcp-token", "revoke", key_id)
