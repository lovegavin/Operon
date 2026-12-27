"""CLI, HTTPS and MCP exchange under docs/protocol/{capsule,capsule-run}.md."""

import asyncio
import hashlib
import io
import json
import ssl

import pytest

from operon import mcp_server, root_cli
from operon.accounts import Accounts
from operon.capsules import exchange as archive
from test_analysis_http_mcp import connect, gateway
from test_analysis_json_stdin import BOM, _pipe
from test_analysis_stdio_live import live_root
from test_analysis_surfaces import analysts, provisioned


EXPORT = "analysis.export-capsule"
INSPECT = "analysis.inspect-capsule"
IMPORT = "analysis.import-capsule"
COMPARE = "analysis.compare"
RESULT = "analysis.result"
FIELDS = {EXPORT: {"capsule", "run", "format"}, INSPECT: {"plan"}, IMPORT: {"plan", "capsule"},
          COMPARE: {"capsule", "run", "reference"}}
SCOPE = ",".join((*FIELDS, RESULT))
MARK = "exchange-private-input-only-7042"
CSV = f"team,amount,note\r\n北店,7,{MARK}\r\n"


@pytest.mark.parametrize("scope,visible", [
    ("*", set()), ("@analysis", set()), ("@results", set()), ("analysis.*", set()),
    ("analysis.i*,analysis.ex*,analysis.c*", set()), ("analysis.export", set()),
    (EXPORT, {EXPORT}), (INSPECT, {INSPECT}), (IMPORT, {IMPORT}), (COMPARE, set()),
    (f"*,{INSPECT}", {INSPECT}), (f"{COMPARE},{RESULT}", {COMPARE}), (SCOPE, set(FIELDS)),
])
def test_exchange_scopes_apply_to_listing_and_calls(tmp_path, scope, visible):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("alice", "agent", password="Alice-Test-12345")
    key = accounts.issue_mcp_key("alice", scope=scope)["key"]
    tools = {t.command.id: t for t in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
    assert tools.keys() & FIELDS.keys() == visible
    for name in FIELDS.keys() - visible:
        denied = mcp_server.dispatch_tool(tmp_path, key, name, {})
        assert denied["error"]["code"] == "scope_denied"
    for name in visible:
        spec = tools[name]
        command = spec.command
        assert set(command.roles) == {"owner", "admin", "agent"}
        assert command.mutates == command.requires_receipt == (name == IMPORT)
        expected = FIELDS[name] - ({"run"} if name == EXPORT and RESULT not in tools else set())
        assert spec.input_schema["properties"].keys() == expected
        assert set(spec.input_schema["required"]) == ({"capsule"} if name == EXPORT else expected)
        assert all(arg["type"] == "string" for arg in spec.input_schema["properties"].values())
    if scope == EXPORT:
        denied = mcp_server.dispatch_tool(tmp_path, key, EXPORT, {"capsule": "cap_" + "a" * 64,
                                                                 "run": "run_" + "b" * 32})
        assert denied["error"]["code"] == "scope_denied"
        assert RESULT in denied["error"]["message"]
    assert not (tmp_path / "data/analysis").exists()


@pytest.mark.parametrize("gateway", [(SCOPE, True)], indirect=True, ids=["exchange"])
@pytest.mark.usefixtures('provisioned')
def test_exchange_across_accounts_cli_https_and_mcp(gateway, tmp_path, record_property):
    config, web, cli, _ = gateway
    verify = ssl.create_default_context(cafile=str(tmp_path / "data/tls/ca.pem"))

    def execute(command, **args):
        response = web.post("/api/execute", json={"command": command, "args": args})
        body = response.raise_for_status().json()
        assert body["ok"] and body["exit_code"] == 0, body.get("error")
        assert bool(body["receipt_id"]) == (command == IMPORT)
        if command == EXPORT:
            assert body["console"] == {"stdout": "", "stderr": ""}
        else:
            assert MARK not in str(body)
        return body["result"]

    original = cli("analysis", "group", "--csv-stdin", "--group", "team", "--value", "amount", stdin=CSV)
    capsule = original["capsule_id"]
    location = ("--capsule", capsule)
    preview = cli("analysis", "preview", *location, "--expanded")
    export = cli("analysis", "export-capsule", *location, "--run", original["run_id"])
    assert execute(EXPORT, capsule=capsule, run=original["run_id"]) == export
    files = export["files"]
    plan, reference = (files[name]["content"] for name in ("plan.json", "record.json"))
    assert MARK in plan and MARK not in reference and MARK not in str(preview)
    record = json.loads(reference)["record"]
    assert record == original and record["result"].keys() == {"chart", "report"}
    grouped = record["steps"][0]
    assert grouped["outputs"] == {"groups": [{"group": "北店", "count": 1, "sum": 7, "mean": 7}]}
    assert grouped["port_sha256"].keys() == {"groups", "form"}
    for item in files.values():
        content = item["content"].encode()
        assert item["bytes"] == len(content) and item["sha256"] == hashlib.sha256(content).hexdigest()
    plan_only = execute(EXPORT, capsule=capsule)
    assert plan_only["files"] == {"plan.json": files["plan.json"]} and "run_id" not in plan_only
    packed = execute(EXPORT, capsule=capsule, format="operon", run=original["run_id"])
    assert packed == cli("analysis", "export-capsule", *location, "--format", "operon", "--run", original["run_id"])
    attachment = packed["files"][archive.NAME]
    assert packed["files"]["record.json"] == files["record.json"]
    binary = archive.decode(attachment["content"])
    assert archive.unpack(binary) == plan.encode() and attachment["bytes"] == len(binary)
    assert attachment["sha256"] == hashlib.sha256(binary).hexdigest()
    uri = archive.PREFIX + attachment["content"]

    assert cli("logout")["logged_out"]
    assert cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")["logged_in"]
    login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
    web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
    assert cli("analysis", "inspect-capsule", "--plan-stdin", stdin=plan) == execute(INSPECT, plan=plan) == preview
    assert cli("analysis", "inspect-capsule", "--plan-stdin", stdin=uri) == execute(INSPECT, plan=uri) == preview

    async def exchange():
        async with connect(config, verify) as (session, call):
            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert tools == {mcp_server.tool_name(name) for name in (*FIELDS, RESULT)}
            denied = await session.call_tool("analysis__export_capsule", {"capsule": capsule})
            assert denied.isError and "not_found" in denied.content[0].text and MARK not in denied.content[0].text
            assert await call("inspect_capsule", plan=plan) == preview
            assert await call("inspect_capsule", plan=uri) == preview
            wrong = await session.call_tool("analysis__import_capsule", {"plan": plan, "capsule": "cap_" + "0" * 64})
            assert wrong.isError and "capsule_changed" in wrong.content[0].text and MARK not in wrong.content[0].text
            assert cli("analysis", "list") == {"graphs": [], "capsules": []}
            saved = execute(IMPORT, plan=uri, capsule=capsule)
            assert saved == {"capsule_id": capsule, "revision": original["revision"]}
            assert await call("import_capsule", plan=uri, capsule=capsule) == saved
            assert await call("import_capsule", plan=plan, capsule=capsule) == saved
            assert cli("analysis", "import-capsule", *location, "--plan-stdin", stdin=plan) == saved
            assert cli("analysis", "list") == {"graphs": [], "capsules": [dict(saved, runs=[])]}
            assert await call("export_capsule", capsule=capsule) == plan_only
            assert (await call("export_capsule", capsule=capsule, format="operon"))["files"] == {archive.NAME: attachment}

        run = cli("analysis", "run", *location)["run_id"]
        assert run != original["run_id"]
        lookup = {"capsule": capsule, "run": run}
        async with connect(config, verify) as (_, call):
            local = cli("analysis", "export-capsule", *location, "--run", run)
            assert await call("export_capsule", **lookup) == execute(EXPORT, **lookup) == local
            report = cli("analysis", "compare", *location, "--run", run, "--reference-stdin", stdin=reference)
            assert await call("compare", **lookup, reference=reference) == report
            assert execute(COMPARE, **lookup, reference=reference) == report
            assert report["reference_run_id"] == original["run_id"] and report["run_id"] == run
            assert report["reference_authenticated"] is False
            assert report["match"] and report["result_match"] and all(step["match"] for step in report["steps"])
            assert report["port_differences"] == []
            assert cli("analysis", "list") == {"graphs": [], "capsules": [dict(saved, runs=[run])]}
            return report

    report = asyncio.run(asyncio.wait_for(exchange(), timeout=60))
    for path in (tmp_path / "data").rglob("*"):
        if path.is_file() and path.name != "plan.json":
            assert MARK.encode() not in path.read_bytes(), path.name
    record_property("exchange", json.dumps({
        "surfaces": ["cli", "https", "mcp"], "capsule_id": capsule, "run_id": report["run_id"],
        "reference_run_id": report["reference_run_id"], "match": report["match"],
        "reference_authenticated": report["reference_authenticated"], "steps": len(report["steps"]),
        "files": {name: info["sha256"] for name, info in files.items()},
    }))


@pytest.mark.usefixtures('provisioned')
def test_exchange_stdin_sources_and_exact_byte_bounds(live_root, record_property):
    accounts, base, cli, api = live_root
    first = api("group", csv=CSV, group="team", value="amount")
    capsule = first["capsule_id"]
    files = cli("export-capsule", capsule=capsule, run=first["run_id"])["files"]
    run = api("run", capsule=capsule)["run_id"]
    before = api("list")

    def reject(*args, stream):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--root", str(accounts.data_root.parent), "--json", "analysis", *args]
        assert root_cli.main(argv, stdin=stream, stdout=out, stderr=err) != 0
        assert not out.getvalue() and MARK not in err.getvalue()
        return err.getvalue()

    for field, command, name, limit in [
        ("plan", ("inspect-capsule",), "plan.json", 8 * 1024 * 1024),
        ("reference", ("compare", "--capsule", capsule, "--run", run), "record.json", 32 * 1024 * 1024),
    ]:
        raw = BOM + files[name]["content"].encode("utf-8")
        flag = "--" + field
        source = (*command, flag + "-stdin")
        for args in (command, (*source, flag, "{}")):
            assert "usage:" in reject(*args, stream=io.BytesIO(raw))
        for value in (b"", b"\xff", BOM + raw, raw + MARK.encode()):
            err = reject(*source, stream=io.BytesIO(value))
            assert json.loads(err)["error"]["code"] == "invalid_" + field
        stream = io.BytesIO(raw.ljust(limit + 10))
        err = reject(*source, stream=stream)
        assert stream.tell() == limit + 1 and json.loads(err)["error"]["code"] == "invalid_" + field
        stream.close()
        valid = _pipe(base, *source, data=raw.ljust(limit))
        assert valid.returncode == 0 and not valid.stderr
        result = json.loads(valid.stdout)
        assert result["capsule_id"] == capsule
        if field == "reference":
            assert result["match"] and result["reference_run_id"] == first["run_id"]
        else:
            assert result == api("preview", capsule=capsule, expanded=True)
        record_property("stdin_" + field + "_bytes", limit)
    assert api("list") == before


@pytest.mark.usefixtures('provisioned')
def test_http_and_mcp_require_literal_text_and_do_not_log_documents(analysts, tmp_path):
    alice, _ = analysts
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    first = alice.http("group", csv=CSV, group="team", value="amount")
    capsule = first["capsule_id"]
    lookup = dict(capsule=capsule, run=first["run_id"])
    limited = accounts.issue_mcp_key("alice", scope=EXPORT)["key"]
    plan_only = mcp_server.dispatch_tool(tmp_path, limited, EXPORT, {"capsule": capsule})
    assert plan_only == alice.cli("export-capsule", capsule=capsule)
    assert set(plan_only["files"]) == {"plan.json"}
    assert mcp_server.dispatch_tool(tmp_path, limited, EXPORT, lookup)["error"]["code"] == "scope_denied"
    assert mcp_server.dispatch_tool(tmp_path, limited, EXPORT, dict(lookup, format="operon"))["error"]["code"] == "scope_denied"
    key = accounts.issue_mcp_key("alice", scope=SCOPE)["key"]
    headers = {"Authorization": "Bearer " + alice.token}
    before = alice.cli("list")
    private = "untrusted-exchange-text-5924"

    def request(command, args):
        return alice.client.post("/api/execute", headers=headers,
                                 json={"command": command, "args": args, "stdin": private})

    for name, args in [(EXPORT, dict(capsule=capsule, output_dir=private)), (INSPECT, dict(capsule_file=private)),
                       (IMPORT, dict(capsule=capsule, capsule_file=private))]:
        web = request(name, args)
        assert web.status_code == 400 and web.json()["error"]["code"] == "invalid_argument"
        mcp = mcp_server.dispatch_tool(tmp_path, key, name, args)
        assert mcp["error"]["code"] == "invalid_arguments"
        assert private not in web.text and private not in str(mcp)
    for name, field, args in [(INSPECT, "plan", {}), (IMPORT, "plan", {"capsule": capsule}),
                              (COMPARE, "reference", lookup)]:
        for bad in ({field: {private: 2}}, {field + "_stdin": True}, {field: None}):
            payload = {**args, **bad}
            web = request(name, payload)
            assert web.status_code == 400 and web.json()["error"]["code"] == "invalid_argument"
            mcp = mcp_server.dispatch_tool(tmp_path, key, name, payload)
            assert mcp["error"]["code"] == "invalid_arguments"
            assert private not in web.text and private not in str(mcp)
        for text in ("--" + field + "-stdin", '{"a":1,"a":"' + private + '"}'):
            payload = {**args, field: text}
            body = request(name, payload).raise_for_status().json()
            mcp = mcp_server.dispatch_tool(tmp_path, key, name, payload)
            assert not body["ok"] and body["error"]["code"] == mcp["error"]["code"] == "invalid_" + field
            assert private not in str(body) and private not in str(mcp)
    assert alice.cli("list") == before
    for path in accounts.data_root.rglob("*"):
        if path.is_file():
            assert private.encode() not in path.read_bytes(), path.name
