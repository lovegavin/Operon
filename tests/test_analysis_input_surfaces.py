"""Prepare private workspace files and freeze inspected bytes under docs/protocol/capsule.md."""

import hashlib
import json

import pytest

from operon import mcp_server
from operon.accounts import Accounts
from test_analysis_json_stdin import _dual_graph, _json, _pipe
from test_analysis_stdio_live import live_root
from test_analysis_surfaces import analysts


MARK = "keep-row-in-this-workspace-6809"
SALES = f"\ufeff门店,金额,备注\r\n杭州,12,{MARK}\r\n杭州,-3,\r\n"
PATH = "12 月/销售.CSV"
TOOLS = {"analysis." + verb for verb in ("import-csv", "inspect", "files", "build-files")}


def test_cli_stdin_http_upload_and_inspected_two_input_build(live_root):
    accounts, base, cli, api = live_root
    raw = SALES.encode()
    command = ("import-csv", "--path", PATH, "--csv-stdin")
    for value in [b"", b"\xff", b"0" * (1024 * 1024 + 1)]:
        refused = _pipe(base, *command, data=value)
        assert refused.returncode and json.loads(refused.stderr)["error"]["code"] == "invalid_inputs"
    assert api("files") == {"files": [], "directories": []}
    created = _pipe(base, *command, data=raw)
    assert created.returncode == 0 and not created.stderr
    income = {"path": PATH, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    assert json.loads(created.stdout) == api("inspect", path=PATH) == income
    assert api("import-csv", path=PATH, csv=SALES) == income
    assert cli("files", path="12 月") == {"directories": [], "files": [{"path": PATH, "bytes": len(raw)}]}
    other = "门店,金额\n杭州,2\n苏州,3\n"
    expense = api("import-csv", path="支出.csv", csv=other)
    assert cli("inspect", path="支出.csv") == expense
    files = {"income": income, "expense": expense}
    revision = api("save", graph=_json(_dual_graph()))["revision"]
    plan = cli("build-files", revision=revision, files=_json(files))
    assert plan == api("build-files", revision=revision, files=files)
    assert plan == api("build", revision=revision, inputs=_json({"income": SALES, "expense": other}))
    record = cli("run", capsule=plan["capsule_id"])
    assert record["result"]["inflows"] == [{"group": "杭州", "count": 2, "sum": 9, "mean": 4.5}]
    assert sum(row["sum"] for row in record["result"]["outflows"]) == 5
    assert MARK not in str(record)
    for path in accounts.data_root.rglob("*"):
        if path.is_file() and path.name not in ("plan.json", "销售.CSV"):
            assert MARK.encode() not in path.read_bytes(), path.name


def test_file_commands_bind_account_content_and_all_selected_inputs(analysts):
    alice, bob = analysts
    item = alice.mcp("import_csv", path=PATH, csv=SALES)
    assert alice.cli("inspect", path=PATH) == item
    assert alice.mcp("files") == {"directories": ["12 月"], "files": []}
    assert bob.http("files") == {"directories": [], "files": []}
    bob.mcp("inspect", path=PATH, error="not_found")
    assert bob.http("import-csv", path=PATH, csv=SALES.replace("12", "52")) != item
    for invoke in (alice.http, alice.cli):
        failure = invoke("import-csv", path=PATH, csv=SALES.replace("12", "57"), error="input_conflict")
        assert MARK not in str(failure)
        invoke("import-csv", path="../a.csv", csv=SALES, error="invalid_argument")
        assert invoke("inspect", path=PATH) == item
    graph = alice.http("discover")["example"]["graph"]
    revision = alice.http("save", graph=_json(graph))["revision"]
    assert bob.cli("save", graph=_json(graph))["revision"] == revision
    bob.http("build-files", revision=revision, files={"csv": item}, error="input_changed")
    alice.mcp("build_files", revision=revision, files={"csv": {**item, "bytes": item["bytes"] + 1}},
              error="input_changed")
    for files in ({}, {"csv": {**item, "csv": SALES}}, {"csv": {**item, "bytes": True}}, {"csv": item, "x": item}):
        error = alice.http("build-files", revision=revision, files=files, error="invalid_inputs")
        assert MARK not in str(error)
    alice.cli("build-files", revision=revision, files='{"csv": {}, "csv": {}}', error="invalid_inputs")
    assert alice.http("list")["capsules"] == bob.cli("list")["capsules"] == []
    assert alice.mcp("build_files", revision=revision, files={"csv": item}) == alice.http(
        "build", revision=revision, inputs=_json({"csv": SALES}))


@pytest.mark.parametrize("scope", ["@analysis", "@results", "analysis.*", "analysis.i*", "workspace.*",
                                   "analysis.inspect", "analysis.import-csv,analysis.files", "*"])
def test_new_file_tools_require_exact_mcp_grants(tmp_path, scope):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("alice", "agent", password="Alice-Test-12345")
    key = accounts.issue_mcp_key("alice", scope=scope)["key"]
    specs = mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))
    visible = {spec.command.id for spec in specs} & TOOLS
    assert visible == (TOOLS if scope == "*" else TOOLS.intersection(scope.split(",")))
    for command in TOOLS - visible:
        error = mcp_server.dispatch_tool(tmp_path, key, command, {})
        assert error["error"]["code"] == "scope_denied"
    assert not (tmp_path / "data/analysis").exists()
