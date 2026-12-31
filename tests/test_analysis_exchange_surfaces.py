"""CLI, HTTPS and MCP exchange under docs/protocol/{capsule,capsule-run}.md."""

import asyncio
from codecs import BOM_UTF8 as BOM
import hashlib
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys

import pytest

from operonsi import mcp_server
from operonsi.accounts import Accounts
from operonsi.capsules import exchange as archive
from test_analysis_http_mcp import _group_graph, _stage, connect, gateway
from test_analysis_surfaces import _group as _run_group, analysts, provisioned


EXPORT = "analysis.export-capsule"
INSPECT = "analysis.inspect-capsule"
IMPORT = "analysis.import-capsule"
COMPARE = "analysis.compare"
RESULT = "analysis.result"
FIELDS = {EXPORT: {"capsule", "run", "format", "compression_level"}, INSPECT: {"source_path"},
          IMPORT: {"source_path", "capsule"}, COMPARE: {"capsule", "run", "source_path"}}
SCOPE = ",".join((*FIELDS, RESULT))
MARK = "exchange-private-input-only-7042"
CSV = f"team,amount,note\r\n北店,7,{MARK}\r\n"


def _group(call):
    return _run_group(call, csv=CSV, group="team", value="amount")


def _url_cli(client, ca_file, session, *args, reject=False, stdin=b""):
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    env["NO_PROXY"] = "127.0.0.1"
    command = [sys.executable, "-B", "-X", "utf8", "-m", "operonsi", "--url", str(client.base_url),
               "--ca-file", str(ca_file), "--session-stdin", *args]
    proc = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], env=env,
                          input=(session + "\n").encode() + stdin, capture_output=True, timeout=60)
    if reject:
        if session.encode() in proc.stderr:
            pytest.fail("The URL CLI echoed its credential")
        assert proc.returncode and not proc.stdout
        return proc.stderr
    assert proc.returncode == 0, proc.stderr
    reply = json.loads(proc.stdout)
    return reply.get("result", reply)


def _save_download(command, output, capsule, run=None, *, compression=6):
    output.mkdir()
    saved = {}
    for name, remote, operation, fields in [
        (archive.NAME, "~/capsules/" + archive.NAME, ("workspace", "save-capsule"),
         {"capsule": capsule, "compression_level": compression}),
        ("record.json", "~/data/record.json", ("capsule", "save-record"), {"capsule": capsule, "run": run}),
    ]:
        if name == "record.json" and run is None:
            continue
        saved[name] = command(*operation, "--args", json.dumps(dict(fields, path=remote)))
        downloaded = command("download", "--from", remote, "--to", str(output / name))
        content = (output / name).read_bytes()
        assert saved[name] == {"path": remote, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        assert (downloaded["bytes"], downloaded["sha256"]) == (len(content), saved[name]["sha256"])
    return saved


def _upload(analyst, name, content, *, directory="~/capsules/", denied=False):
    response = analyst.client.post("/api/workspace/upload", headers={"Authorization": "Bearer " + analyst.api_key},
                                   params={"directory": directory, "name": name}, content=content)
    if denied:
        assert response.status_code == 403 and response.json()["error"]["code"] == "permission_denied"
        return
    assert response.status_code == 201, response.text
    assert response.json() == {"path": directory + name, "name": name, "bytes": len(content),
                               "sha256": hashlib.sha256(content).hexdigest()}
    return response.json()["path"]


@pytest.mark.parametrize("scope,visible", [
    ("*", set()), ("@analysis", set()), ("@results", set()), ("analysis.*", set()),
    ("analysis.i*,analysis.ex*,analysis.c*", set()), ("analysis.export", set()),
    (EXPORT, {EXPORT}), (INSPECT, {INSPECT}), (IMPORT, {IMPORT}), (COMPARE, set()),
    (f"*,{INSPECT}", {INSPECT}), (f"{COMPARE},{RESULT}", {COMPARE}), (SCOPE, set(FIELDS)),
])
def test_exchange_scopes_apply_to_listing_and_calls(tmp_path, scope, visible):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("alice", password="Alice-Test-12345")
    key = accounts.issue_mcp_key("alice", scope=scope)["key"]
    tools = {t.command.id: t for t in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
    assert tools.keys() & FIELDS.keys() == visible
    for name in FIELDS.keys() - visible:
        denied = mcp_server.dispatch_tool(tmp_path, key, name, {})
        assert denied["error"]["code"] == "scope_denied"
    for name in visible:
        spec = tools[name]
        command = spec.command
        assert set(command.roles) == {"admin", "user"}
        assert command.mutates == command.requires_receipt == (name == IMPORT)
        expected = FIELDS[name] - ({"run"} if name == EXPORT and RESULT not in tools else set())
        assert spec.input_schema["properties"].keys() == expected
        assert set(spec.input_schema["required"]) == ({"capsule"} if name == EXPORT else expected)
        for field, arg in spec.input_schema["properties"].items():
            if field == "compression_level":
                assert (arg["type"], arg["minimum"], arg["maximum"]) == ("integer", 0, 9)
            else:
                assert arg["type"] == "string"
    if scope == EXPORT:
        denied = mcp_server.dispatch_tool(tmp_path, key, EXPORT, {"capsule": "cap_" + "a" * 64,
                                                                 "run": "run_" + "b" * 32})
        assert denied["error"]["code"] == "scope_denied"
        assert denied["error"]["message"] == "Insufficient account or credential permissions"
    assert not (tmp_path / "data/analysis").exists()


@pytest.mark.parametrize("gateway", [(SCOPE, True)], indirect=True, ids=["exchange"])
@pytest.mark.usefixtures('provisioned')
def test_exchange_across_accounts_cli_https_and_mcp(gateway, tmp_path, record_property):
    config, web, cli, _ = gateway
    verify = ssl.create_default_context(cafile=str(tmp_path / "data/tls/ca.pem"))

    def command(*args):
        token = web.headers["Authorization"].removeprefix("Bearer ")
        return _url_cli(web, tmp_path / "data/tls/ca.pem", token, *args)

    def execute(command, *, source_path=None, **args):
        payload = {"command": command, "args": args}
        if source_path is not None:
            payload["source_path"] = source_path
        response = web.post("/api/execute", json=payload)
        body = response.raise_for_status().json()
        assert body["ok"] and body["exit_code"] == 0, body.get("error")
        assert bool(body["receipt_id"]) == (command == IMPORT)
        if command == EXPORT:
            assert body["console"] == {"stdout": "", "stderr": ""}
        else:
            assert MARK not in str(body)
        return body["result"]

    assert cli("logout")["ok"]
    assert cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")["account"]["is_owner"]
    login = web.post("/api/auth/login", json={"account": "owner", "password": "Owner-Test-12345"})
    web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
    graph = _group_graph(cli("analysis", "discover"), "team", "amount")
    saved = cli("analysis", "save", graph=graph, create_only=True)
    built = cli("analysis", "build-files", revision=saved["revision"], files={"csv": _stage(web, CSV)})
    original = cli("analysis", "run", "--capsule", built["capsule_id"])
    capsule = original["capsule_id"]
    location = ("--capsule", capsule)
    preview = cli("analysis", "preview", *location, "--expanded")
    export = cli("analysis", "export-capsule", *location, "--run", original["run_id"])
    assert execute(EXPORT, capsule=capsule, run=original["run_id"]) == export
    files = export["files"]
    plan = archive.unpack(archive.decode(files[archive.NAME]["content"])).decode()
    reference = files["record.json"]["content"]
    assert MARK in plan and MARK not in reference and MARK not in str(preview)
    record = json.loads(reference)["record"]
    assert record == original and record["result"].keys() == {"chart", "report"}
    grouped = record["steps"][0]
    assert grouped["outputs"] == {"groups": [{"group": "北店", "count": 1, "sum": 7, "mean": 7}]}
    assert grouped["port_sha256"].keys() == {"groups", "form"}
    for name, item in files.items():
        content = archive.decode(item["content"]) if name == archive.NAME else item["content"].encode()
        assert item["bytes"] == len(content) and item["sha256"] == hashlib.sha256(content).hexdigest()
    plan_only = execute(EXPORT, capsule=capsule)
    assert plan_only["files"] == {archive.NAME: files[archive.NAME]} and "run_id" not in plan_only
    packed = execute(EXPORT, capsule=capsule, format="operonsi", run=original["run_id"])
    assert packed == cli("analysis", "export-capsule", *location, "--format", "operonsi", "--run", original["run_id"])
    attachment = packed["files"][archive.NAME]
    assert packed["files"]["record.json"] == files["record.json"]
    binary = archive.decode(attachment["content"])
    assert archive.unpack(binary) == plan.encode() and attachment["bytes"] == len(binary)
    assert attachment["sha256"] == hashlib.sha256(binary).hexdigest()
    outgoing = tmp_path / "outgoing"
    _save_download(command, outgoing, capsule, original["run_id"])
    assert (outgoing / archive.NAME).read_bytes() == binary
    assert (outgoing / "record.json").read_bytes() == reference.encode()

    assert cli("logout")["ok"]
    assert cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")["account"]["username"] == "alice"
    login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
    web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
    source = command("upload", "--from", str(outgoing / archive.NAME), "--to", "~/capsules/")["path"]
    ref = command("upload", "--from", str(outgoing / "record.json"), "--to", "~/data/")["path"]
    assert source == "~/capsules/" + archive.NAME and ref == "~/data/record.json"
    assert command("analysis", "inspect-capsule", "--source-path", source) == preview
    for name, args in [(INSPECT, {}), (IMPORT, {"capsule": capsule})]:
        for inline in (plan, archive.PREFIX + attachment["content"]):
            response = web.post("/api/execute", json={"command": name, "args": dict(args, plan=inline)})
            assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_argument"
            assert MARK not in response.text
    assert execute(INSPECT, source_path=source) == preview

    async def exchange():
        async with connect(config, verify) as (session, call):
            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert tools == {mcp_server.tool_name(name) for name in (*FIELDS, RESULT)}
            denied = await session.call_tool("analysis__export_capsule", {"capsule": capsule})
            assert denied.isError and "not_found" in denied.content[0].text and MARK not in denied.content[0].text
            for name, args in [("inspect_capsule", {}), ("import_capsule", {"capsule": capsule})]:
                refused = await session.call_tool("analysis__" + name, dict(args, plan=plan))
                assert refused.isError and "invalid_arguments" in refused.content[0].text
                assert MARK not in refused.content[0].text
            assert await call("inspect_capsule", source_path=source) == preview
            wrong = await session.call_tool("analysis__import_capsule", {"source_path": source, "capsule": "cap_" + "0" * 64})
            assert wrong.isError and "capsule_changed" in wrong.content[0].text and MARK not in wrong.content[0].text
            assert cli("analysis", "list") == {"graphs": [], "capsules": []}
            saved = execute(IMPORT, source_path=source, capsule=capsule)
            assert saved == {"capsule_id": capsule, "revision": original["revision"]}
            assert await call("import_capsule", source_path=source, capsule=capsule) == saved
            assert command("analysis", "import-capsule", "--source-path", source, "--args", json.dumps({"capsule": capsule})) == saved
            assert cli("analysis", "list") == {"graphs": [], "capsules": [dict(saved, runs=[])]}
            assert await call("export_capsule", capsule=capsule) == plan_only
            assert (await call("export_capsule", capsule=capsule, format="operonsi"))["files"] == {archive.NAME: attachment}

        run = cli("analysis", "run", *location)["run_id"]
        assert run != original["run_id"]
        lookup = {"capsule": capsule, "run": run}
        async with connect(config, verify) as (_, call):
            local = cli("analysis", "export-capsule", *location, "--run", run)
            assert await call("export_capsule", **lookup) == execute(EXPORT, **lookup) == local
            report = command("analysis", "compare", "--source-path", ref, "--args", json.dumps(lookup))
            assert await call("compare", **lookup, source_path=ref) == report
            assert execute(COMPARE, **lookup, source_path=ref) == report
            assert report["reference_run_id"] == original["run_id"] and report["run_id"] == run
            assert report["reference_authenticated"] is False
            assert report["match"] and report["result_match"] and all(step["match"] for step in report["steps"])
            assert report["port_differences"] == []
            assert cli("analysis", "list") == {"graphs": [], "capsules": [dict(saved, runs=[run])]}
            return report

    report = asyncio.run(asyncio.wait_for(exchange(), timeout=60))
    data = tmp_path / "data"
    uploads = {Accounts.workspace_directory(data, "owner") / "data/sample.csv"}
    for username in ("owner", "alice"):
        uploads.add(Accounts.workspace_directory(data, username) / "capsules" / archive.NAME)
    marker = MARK.encode()
    for path in data.rglob("*"):
        # Windows holds a mandatory byte-range lock on the running service's empty lease file.
        if not path.is_file() or path.stat().st_size < len(marker):
            continue
        if path not in uploads and not (path.parent.name == capsule and path.name in ("plan.json", "exchange")):
            assert marker not in path.read_bytes(), path.relative_to(data)
    record_property("exchange", json.dumps({
        "surfaces": ["cli", "https", "mcp"], "capsule_id": capsule, "run_id": report["run_id"],
        "reference_run_id": report["reference_run_id"], "match": report["match"],
        "reference_authenticated": report["reference_authenticated"], "steps": len(report["steps"]),
        "files": {name: info["sha256"] for name, info in files.items()},
    }))


@pytest.mark.usefixtures('provisioned')
def test_exchange_stdin_archive_only_and_reference_byte_bounds(analysts, record_property):
    alice, _ = analysts
    first = _group(alice.http)
    capsule = first["capsule_id"]
    files = alice.cli("export-capsule", capsule=capsule, run=first["run_id"])["files"]
    run = alice.http("run", capsule=capsule)["run_id"]
    before = alice.http("list")
    plan = archive.unpack(archive.decode(files[archive.NAME]["content"]))
    binary = archive.pack((BOM + plan).ljust((9 << 20) + 10), 0)
    reference = BOM + files["record.json"]["content"].encode("utf-8")
    lookup = {"capsule": capsule, "run": run}
    for field, verb, args, data in (("plan", "inspect-capsule", {}, binary),
                                    ("reference", "compare", lookup, reference)):
        for extra in ((), ("--" + field, "{}")):
            err = _url_cli(alice.client, alice.ca_file, alice.token, "analysis", verb, "--args", json.dumps(args),
                           "--" + field + "-stdin", *extra, reject=True, stdin=data)
            assert b"usage:" in err and MARK.encode() not in err
        alice.cli(verb, **args, error="invalid_argument")
    for index, value in enumerate((b"", b"\xff", BOM + binary, binary + MARK.encode(),
                                   plan, BOM + plan, plan.ljust((8 << 20) + 1))):
        _upload(alice, f"bad-{index}.opcapsule", value, denied=True)
    source = _upload(alice, "large.opcapsule", binary)
    assert alice.cli("inspect-capsule", source_path=source) == alice.http("preview", capsule=capsule, expanded=True)
    record_property("workspace_plan_bytes", len(binary))
    for index, value in enumerate((b"", b"\xff", BOM + reference, reference + MARK.encode())):
        source = _upload(alice, f"bad-{index}.json", value, directory="~/data/")
        alice.cli("compare", **lookup, source_path=source,
                  error="invalid_argument" if index < 2 else "invalid_reference")
    limit = 32 << 20
    source = _upload(alice, "oversized.json", reference.ljust(limit + 1), directory="~/data/")
    alice.cli("compare", **lookup, source_path=source, error="request_too_large")
    source = _upload(alice, "limit.json", reference.ljust(limit), directory="~/data/")
    result = alice.cli("compare", **lookup, source_path=source)
    assert result["capsule_id"] == capsule and result["match"] and result["reference_run_id"] == first["run_id"]
    record_property("workspace_reference_bytes", limit)
    assert alice.http("list") == before


@pytest.mark.usefixtures('provisioned')
def test_http_and_mcp_reject_inline_documents_and_do_not_log_them(analysts, tmp_path):
    alice, _ = analysts
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    first = _group(alice.http)
    capsule = first["capsule_id"]
    lookup = dict(capsule=capsule, run=first["run_id"])
    limited = accounts.issue_mcp_key("alice", scope=EXPORT)["key"]
    plan_only = mcp_server.dispatch_tool(tmp_path, limited, EXPORT, {"capsule": capsule})
    assert plan_only == alice.cli("export-capsule", capsule=capsule)
    assert set(plan_only["files"]) == {archive.NAME}
    assert mcp_server.dispatch_tool(tmp_path, limited, EXPORT, lookup)["error"]["code"] == "scope_denied"
    assert mcp_server.dispatch_tool(tmp_path, limited, EXPORT, dict(lookup, format="operonsi"))["error"]["code"] == "scope_denied"
    assert mcp_server.dispatch_tool(tmp_path, limited, EXPORT, {"capsule": capsule, "format": "operonsi"}) == plan_only
    key = accounts.issue_mcp_key("alice", scope=SCOPE)["key"]
    headers = {"Authorization": "Bearer " + alice.token}
    before = alice.cli("list")
    private = "untrusted-exchange-text-5924"

    def request(command, args):
        return alice.client.post("/api/execute", headers=headers,
                                 json={"command": command, "args": args})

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
            web = request(name, payload)
            mcp = mcp_server.dispatch_tool(tmp_path, key, name, payload)
            assert web.status_code == 400 and web.json()["error"]["code"] == "invalid_argument"
            assert mcp["error"]["code"] == "invalid_arguments"
            assert private not in web.text and private not in str(mcp)
        web = alice.client.post("/api/execute", headers=headers, json={"command": name, "args": args, "stdin": private})
        assert web.status_code == 400 and web.json()["error"]["code"] == "invalid_argument"
        assert private not in web.text
    assert alice.cli("list") == before
    for path in accounts.data_root.rglob("*"):
        if path.is_file():
            assert private.encode() not in path.read_bytes(), path.name
