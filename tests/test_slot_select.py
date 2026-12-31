"""No selectable interpreter or legacy routing dependency. See docs/protocol/README.md."""

from importlib.util import find_spec
import json
import sys

import pytest

from operonsi import analysis, analysis_files, analysis_queue, mcp_server, workspace_actions
from operonsi.accounts import Accounts
from test_analysis_surfaces import analysts


@pytest.mark.parametrize("module", ["operonsi.slot_select", "operonsi.gateway_transport"])
def test_routing_modules_are_absent(module):
    assert find_spec(module) is None


def test_current_analysis_and_workspace_execution_do_not_import_retired_routing(analysts, tmp_path, monkeypatch):
    class Blocked:
        def find_spec(self, name, *args):
            if name in ("operonsi.slot_select", "operonsi.gateway_transport"):
                pytest.fail("A current analysis attempted to import an obsolete router")

    monkeypatch.setattr(sys, "meta_path", [Blocked(), *sys.meta_path])
    alice, _ = analysts
    result = alice.mcp("group", csv="city,cost\nEast,4\nEast,8\n", group="city", value="cost")
    assert result["steps"][0]["outputs"]["groups"] == [{"group": "East", "count": 2, "sum": 12, "mean": 6}]
    assert result["result"].keys() == {"chart", "report"}
    keys = {"capsule": result["capsule_id"], "run": result["run_id"]}
    assert alice.http("result", **keys) == result
    assert alice.cli("export", **keys)["result_sha256"] == result["result_sha256"]

    # No host worker on this independent destination. Run its actual queue once.
    root = tmp_path / "destination"
    accounts = Accounts(root / "data", root / "secrets")
    workspace = analysis.Workspace(accounts.data_root, accounts.create("dest")["account"])
    source = analysis_files.directory(workspace) / "items.csv"
    source.parent.mkdir(parents=True)
    source.write_text("city,cost\nWest,12\n", encoding="utf-8")

    def perform(action, **args):
        return workspace_actions.perform(accounts, "dest", action, args)

    graph = analysis._group_graph("city", "cost")
    revision = perform("save", graph=json.dumps(graph))["revision"]
    files = {"csv": perform("inspect", path=source.name)}
    capsule = perform("build", revision=revision, files=files)["capsule_id"]
    run = perform("submit", capsule=capsule, request_id="execute")["run_id"]
    assert analysis_queue.work_once(accounts)
    output = perform("export", capsule=capsule, run=run)
    record = workspace.result(capsule, run)
    assert record["steps"][0]["outputs"]["groups"] == [
        {"group": "West", "count": 1, "sum": 12, "mean": 12}]
    assert set(output["files"]) == {"chart.svg", "report.txt"}


def test_no_current_catalog_exposes_historical_commands(analysts, tmp_path):
    alice, _ = analysts
    for command in ("capsule.pack", "capsule.run", "pool.instruction_issue", "remote.capsule_submit"):
        assert mcp_server.dispatch_tool(tmp_path, None, command, {})["error"]["code"] == "tool_unknown"
        reply = alice.client.post("/api/execute", headers={"Authorization": "Bearer " + alice.token},
                                  json={"command": command, "args": {}})
        assert reply.status_code == 404 and reply.json()["error"]["code"] == "unknown_command"
