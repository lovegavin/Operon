"""CLI submissions, real stdio MCP recovery and HTTP queue ownership."""

import asyncio
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from operonsi import analysis
from operonsi.capsules import interpreter
from src.web.v0 import create_app
from test_analysis_stdio_live import CSV, live_root, stdio
from test_analysis_surfaces import provisioned


def _build(api):
    graph = api("discover")["example"]["graph"]
    for node in graph["nodes"]:
        if node["operator"]["operator_id"] == "table.group":
            node["params"] = {"group": "门店", "value": "收入"}
    saved = api("save", graph=json.dumps(graph))
    return api("build", revision=saved["revision"], inputs=json.dumps({"csv": CSV}))["capsule_id"]


@pytest.mark.usefixtures("provisioned")
def test_cli_enqueue_stdio_cancel_disconnect_http_finish_and_export(live_root, monkeypatch):
    accounts, base, cli, api = live_root
    capsule = _build(api)
    scope = "analysis.*,analysis.jobs,analysis.status,analysis.cancel,analysis.submit"
    key = accounts.issue_mcp_key("agent1", scope=scope)["key"]
    directory = accounts.data_root / "analysis-queue"
    directory.mkdir(exist_ok=True)
    monkeypatch.setattr(analysis, "TABLES", accounts.data_root / "no-operators")

    async def journey():
        with analysis._worker_lease(directory) as acquired:
            assert acquired
            submitted = cli("submit", capsule=capsule, **{"request-id": "ordered-1"})
            assert submitted["state"] == "queued"
            async with stdio(base, key) as (session, call):
                tools = {t.name: t for t in (await session.list_tools()).tools}
                assert set(tools["analysis__submit"].inputSchema["required"]) == {"capsule", "request_id"}
                assert await call("submit", capsule=capsule, request_id="ordered-1") == submitted
                assert await call("jobs") == {"jobs": [submitted]}
                cancelled = await call("cancel", run=submitted["run_id"])
                assert cancelled == {**submitted, "state": "cancelled"}
                pending = await call("submit", capsule=capsule, request_id="ordered-2")
                assert pending["state"] == "queued"
                assert api("jobs") == {"jobs": [cancelled, pending]}
        run = pending["run_id"]
        deadline = time.monotonic() + 20
        while (status := api("status", run=run))["state"] in ("queued", "started"):
            assert time.monotonic() < deadline
            await asyncio.sleep(.1)
        assert status == {**pending, "state": "succeeded"}
        assert cli("jobs") == {"jobs": [cancelled, status]}
        assert cli("list")["capsules"][0]["runs"] == sorted((run, cancelled["run_id"]))
        async with stdio(base, key) as (_, call):
            assert await call("submit", capsule=capsule, request_id="ordered-2") == status
            ids = dict(capsule=capsule, run=run)
            result = await call("result", **ids)
            assert result == cli("result", **ids) == api("result", **ids)
            assert result["result"].keys() == {"chart", "report"}
            assert result["steps"][0]["outputs"]["groups"][0]["sum"] == 10
            exported = await call("export", **ids)
            assert exported == api("export", **ids) == cli("export", **ids)
            assert exported["groups_source"] == "grouped.groups"
            assert set(exported["files"]) == {"chart.svg", "report.txt"}
            assert await call("cancel", run=run) == status

    asyncio.run(asyncio.wait_for(journey(), timeout=90))


@pytest.mark.usefixtures("provisioned")
def test_http_cancel_between_two_real_steps_and_do_not_borrow_another_account(live_root, monkeypatch):
    accounts, _, cli, api = live_root
    capsule = _build(api)
    reached, release = threading.Event(), threading.Event()
    original = interpreter._run
    outputs = []

    def interrupted(*args):
        result = original(*args)
        outputs.append(result)
        reached.set()
        assert release.wait(30)
        return result

    monkeypatch.setattr(interpreter, "_run", interrupted)
    try:
        item = api("submit", capsule=capsule, request_id="partway")
        run = item["run_id"]
        assert reached.wait(15)
        assert api("status", run=run)["state"] == "started"
        assert cli("status", run=run)["state"] == "started"
        owner = accounts.issue_local_session("owner", source="local", channel="cli")
        with TestClient(create_app(accounts.data_root.parent)) as other:
            other.headers["Authorization"] = "Bearer " + owner["token"]
            for verb in ("status", "cancel"):
                response = other.post("/api/execute", json={"command": "analysis." + verb, "args": {"run": run}})
                assert response.json()["error"]["code"] == "not_found"
                assert capsule not in response.text
            assert other.post("/api/execute", json={"command": "analysis.jobs"}).json()["result"] == {"jobs": []}
        assert api("status", run=run)["state"] == "started"
        assert api("cancel", run=run)["state"] == "cancel_requested"
    finally:
        release.set()
    deadline = time.monotonic() + 15
    while api("status", run=run)["state"] != "cancelled":
        assert time.monotonic() < deadline
        time.sleep(.1)
    assert len(outputs) == 1
    assert cli("cancel", run=run) == {**item, "state": "cancelled"}
    path, = (accounts.data_root / "analysis").glob(f"*/capsules/{capsule}/runs/{run}.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "failed" and record["error"]["code"] == "cancelled"
    step, = record["steps"]
    assert step["outputs"] == outputs[0] and "result" not in record
    assert not list((path.parents[3] / "cache").iterdir())
