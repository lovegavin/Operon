"""A personal file request through native Codex, with separate local approval."""

import hashlib
import json
import time
from pathlib import Path

import httpx
import pytest

from operon.assets.plan import list_plans, plan_path
from test_analysis_http_mcp import gateway
from test_codex_mcp_live import _codex, _payload, native_client


def _detail(reply, root, *, error=None):
    assert bool(reply.get("isError")) == bool(error)
    payload = json.loads(reply["content"][0]["text"])
    assert str(root) not in str(payload) and "mailbox" not in payload
    receipt = payload["receipt"]
    assert receipt["id"] and receipt["status"] == ("failed" if error else "ok")
    detail = receipt["detail"]
    assert "console_path" not in detail and "plan_path" not in detail
    if error:
        assert detail["code"] == error
    return detail


def _approved_task(admin, path, password="Owner-Test-12345"):
    command = "library-installer.deploy-assets"
    request = {"command": command, "args": {"plan": str(path)}}
    rejected = admin.post("/api/tasks", json=request).raise_for_status().json()
    assert rejected["error"]["code"] == "ticket_required" and not rejected["task"]
    response = admin.post("/api/elevated", json={"purpose": command, "password": password})
    ticket = response.raise_for_status().json()["ticket"]
    task = admin.post("/api/tasks", json={**request, "ticket": ticket}).raise_for_status().json()["task"]
    deadline = time.monotonic() + 20
    while task["state"] in {"queued", "running"}:
        assert time.monotonic() < deadline
        time.sleep(.05)
        task = admin.get("/api/tasks/" + task["task_id"]).raise_for_status().json()["task"]
    assert task["state"] == "succeeded" and task["receipt_id"]
    result = task["result"]
    assert result["network_downloads"] == 0 and result["mode"] == "hardlink"
    assert ticket not in str(task)
    return task


@native_client
@pytest.mark.parametrize("gateway", [("analysis.*,asset.resolve,asset.list", False)], indirect=True)
def test_codex_extracts_provisions_and_reconnects_readonly(gateway, tmp_path, tmp_path_factory, record_property):
    config, admin, cli, key_id = gateway
    started = time.monotonic()
    client = tmp_path_factory.mktemp("codex-asset")
    data = tmp_path / "data"
    name = "table.m49_region"
    with _codex(config, client / "准备") as (tools, call):
        assert {"asset__resolve", "asset__list", "analysis__build"} <= tools.keys()
        assert not {"asset__add", "analysis__link", "library_installer__deploy_assets"}.intersection(tools)
        catalog = _payload(call("discover"))
        names = sorted(o["name"] for o in catalog["operators"])
        assert catalog["table_library"]["state"] == "ready" and len(names) == 4
        requirements = {a["id"]: a for op in catalog["operators"] for a in op["assets"]}
        graph = _payload(call("discover", name=name, version="1.0.0"))["example"]["graph"]
        graph["nodes"][0]["params"]["column"] = "地区"
        graph["nodes"][1]["params"] = {"group": "地区", "value": "流水"}
        revision = _payload(call("save", graph=json.dumps(graph)))["revision"]
        raw = {"csv": "地区,流水,内部备注\n142,8,私有样本\n002,2,私有样本\n142,5,私有样本\n"}
        capsule = _payload(call("build", revision=revision, inputs=json.dumps(raw)))["capsule_id"]
        failed = call("run", capsule=capsule)
        assert failed["isError"]
        error = json.loads(failed["content"][0]["text"])["error"]
        assert error["code"] == "environment_failed" and error["details"]["failed_step"] is None
        failed_id = error["details"]["run_id"]

    with _codex(config, client / "提取", family="asset") as (_, call):
        _detail(call("resolve", library="tables", operators=name, version="9", save=True),
                tmp_path, error="operator_not_found")
        _detail(call("resolve", capsule=capsule, library="tables", operators=name, save=True),
                tmp_path, error="invalid_plan")
        assert not _detail(call("list"), tmp_path)["plans"]
        library = _detail(call("resolve", library="tables", operators=name, save=True), tmp_path)["plan"]
        frozen = _detail(call("resolve", capsule=capsule, save=True), tmp_path)["plan"]
        assert frozen == _detail(call("resolve", capsule=capsule, save=True), tmp_path)["plan"]
        full = _detail(call("resolve", library="tables", operators=",".join(names), save=True), tmp_path)["plan"]
        assert sorted(full["operators"]) == names
        assert {f["id"]: f for f in full["source"]["files"]} == requirements
        assert full["entries"] == frozen["entries"]
        ids = {library["plan_id"], frozen["plan_id"], full["plan_id"]}
        assert len(ids) == 3 and frozen["capsule_id"] == capsule
        assert set(_detail(call("list"), tmp_path)["plans"]) == {identifier + ".json" for identifier in ids}
        assert library["entries"] == frozen["entries"] and len(frozen["operators"]) == 4
        assert list(library["operators"]) == [name] and "私有样本" not in str(frozen)
        assert {p["plan_id"] for p in list_plans(data)} == ids
        assert not (data / "assets/blobs").exists()
    entry, = frozen["entries"]
    digest = entry["sha256"]
    assert json.loads(plan_path(data, frozen["plan_id"]).read_bytes()) == frozen
    path = plan_path(data, full["plan_id"])
    assert json.loads(path.read_bytes()) == full
    from operon.accounts import Accounts

    password = "Supplier-Test-12345"
    Accounts(data, tmp_path / "secrets").create("supplier", "admin", password=password)
    source = data / "workspaces/supplier" / entry["sources"][0]["path"]
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes((Path(__file__).parents[1] / "assets/tables/m49-regions.csv").read_bytes())
    with httpx.Client(base_url=admin.base_url, trust_env=False, timeout=10) as supplier:
        login = supplier.post("/api/auth/login", json={"account": "supplier", "password": password})
        supplier.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
        task = _approved_task(supplier, path, password)
        repeat = _approved_task(supplier, path, password)
        assert repeat["receipt_id"] != task["receipt_id"]
        assert not repeat["result"]["installed"]
        assert [row["sha256"] for row in repeat["result"]["skipped"]] == [digest]
    assert {r["id"] for r in task["result"]["installed"]} == set(requirements)
    assert not task["result"]["skipped"] and not task["result"]["unverified"]
    assert task["result"]["installed"][0]["sha256"] == digest
    assert (data / entry["placement"]).samefile(source)
    with _codex(config, client / "恢复") as (_, call):
        assert _payload(call("assets", capsule=capsule))["files"][0]["verified"]
        record = _payload(call("run", capsule=capsule))
        run = record["run_id"]
        assert run != failed_id and record["revision"] == revision
        assert record["result"]["groups"] == [
            {"group": "Africa", "count": 1, "sum": 2, "mean": 2},
            {"group": "Asia", "count": 2, "sum": 13, "mean": 6.5},
        ]
        assert all(s["status"] == "succeeded" for s in record["steps"]) and len(record["steps"]) == 4
    readonly = cli("mcp-token", "issue", "--account", "alice", "--scope", "@results")
    admin.post("/api/mcp-service", json={"key_id": readonly["key_id"]}).raise_for_status()
    cli("mcp-token", "revoke", key_id)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    config = readonly["mcp_config"]["mcpServers"]["operon"]
    with _codex(config, client / "复核") as (tools, call):
        assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
        row, = _payload(call("list"))["capsules"]
        assert set(row["runs"]) == {failed_id, run}
        failed = call("result", capsule=capsule, run=failed_id)
        assert failed["isError"] and json.loads(failed["content"][0]["text"])["error"] == error
        assert _payload(call("result", capsule=capsule, run=run)) == record
        bundle = _payload(call("export", capsule=capsule, run=run))
        assert set(bundle["files"]) == {"groups.json", "chart.svg", "report.txt"}
        for file in bundle["files"].values():
            payload = file["content"].encode()
            assert len(payload) == file["bytes"] and hashlib.sha256(payload).hexdigest() == file["sha256"]
    cli("mcp-token", "revoke", readonly["key_id"])
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    assert cli("analysis", "list") == {"graphs": [], "capsules": []}
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    assert cli("analysis", "export", "--capsule", capsule, "--run", run) == bundle
    record_property("provision", json.dumps({
        "capsule": capsule, "plan": full["plan_id"], "operators": names, "artifacts": sorted(requirements), "failed": failed_id, "run": run,
        "receipt": task["receipt_id"], "seconds": round(time.monotonic() - started, 2),
        "files": {k: f["sha256"] for k, f in bundle["files"].items()},
    }))
