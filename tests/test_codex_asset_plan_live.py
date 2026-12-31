"""A personal file request through native Codex, with separate local approval."""

from contextlib import contextmanager
import hashlib
import json
import os
import re
import time
from pathlib import Path

import httpx
import pytest

from operonsi.assets.plan import list_plans, plan_path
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
@pytest.mark.parametrize("gateway", [("analysis.*,analysis.verify-assets,asset.resolve,asset.list", False)], indirect=True)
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
        names = sorted(o["operator_id"] for o in catalog["operators"])
        assert catalog["table_library"]["state"] == "ready" and len(names) == 4
        requirements = {a["id"]: a for op in catalog["operators"] for a in op["assets"]}
        graph = _payload(call("discover", library_id="tables", library_version="1.3.0", operator_id=name))["example"]["graph"]
        graph["nodes"][0]["params"]["column"] = "地区"
        graph["nodes"][0]["params"]["value"] = "流水"
        revision = _payload(call("save", graph=json.dumps(graph)))["revision"]
        raw = {"csv": "地区,流水,内部备注\n142,8,私有样本\n002,2,私有样本\n142,5,私有样本\n"}
        capsule = _payload(call("build", revision=revision, inputs=json.dumps(raw)))["capsule_id"]
        failed = call("run", capsule=capsule)
        assert failed["isError"]
        error = json.loads(failed["content"][0]["text"])["error"]
        assert error["code"] == "environment_failed" and error["details"]["failed_step"] is None
        failed_id = error["details"]["run_id"]

    with _codex(config, client / "提取", family="asset") as (_, call):
        _detail(call("resolve", library="tables", operators=name, save=True),
                tmp_path, error="invalid_plan")
        _detail(call("resolve", library="tables", operators=name, version="not-a-version", save=True),
                tmp_path, error="library_version_invalid")
        _detail(call("resolve", library="tables", operators=name, version="9.0.0", save=True),
                tmp_path, error="library_not_installed")
        _detail(call("resolve", capsule=capsule, library="tables", operators=name, save=True),
                tmp_path, error="invalid_plan")
        versions = {f"tables@1.3.0:{op}": {"library_id": "tables", "library_version": "1.3.0", "operator_id": op}
                    for op in names}
        assert catalog["table_library"]["library_version"] == "1.3.0"
        refused = _detail(call("resolve", library="tables", operators=",".join(names), version="1.0.1", save=True),
                          tmp_path, error="library_not_installed")
        assert not _detail(call("list"), tmp_path)["plans"]
        library = _detail(call("resolve", library="tables", version="1.3.0", operators=name, save=True), tmp_path)["plan"]
        frozen = _detail(call("resolve", capsule=capsule, save=True), tmp_path)["plan"]
        assert frozen == _detail(call("resolve", capsule=capsule, save=True), tmp_path)["plan"]
        full = _detail(call("resolve", library="tables", version="1.3.0", operators=",".join(names), save=True), tmp_path)["plan"]
        matching = _detail(call("resolve", library="tables", operators=",".join(names), save=True,
                                version="1.3.0"), tmp_path)["plan"]
        assert full == matching and full["source"]["implementations"] == versions
        record_property("codex_table_selection", json.dumps(dict(versions=versions, plan_id=full["plan_id"],
                        rejected=refused["code"], acceptance=False)))
        assert sorted(full["operators"]) == sorted(versions)
        assert {f["id"]: f for f in full["source"]["files"]} == requirements
        assert full["entries"] == frozen["entries"]
        ids = {library["plan_id"], frozen["plan_id"], full["plan_id"]}
        assert len(ids) == 3 and frozen["capsule_id"] == capsule
        listed = _detail(call("list"), tmp_path)
        assert set(listed["plans"]) == {identifier + ".json" for identifier in ids}
        assert {ref["plan_id"] for ref in listed["verification_refs"]} == ids
        keys, = [ref for ref in listed["verification_refs"] if ref["plan_id"] == full["plan_id"]]
        assert library["entries"] == frozen["entries"] and len(frozen["operators"]) == 3
        assert list(library["operators"]) == ["tables@1.3.0:" + name] and "私有样本" not in str(frozen)
        assert {p["plan_id"] for p in list_plans(data)} == ids
        assert not (data / "assets/blobs").exists()
    with _codex(config, client / "供给前核对") as (tools, call):
        assert "analysis__verify_assets" in tools
        before = _payload(call("verify_assets", **keys))
        assert before["entry_count"] == 1 and before["verified_count"] == 0
        assert before["entries"][0]["state"] == "missing"
    entry, = frozen["entries"]
    digest = entry["sha256"]
    assert json.loads(plan_path(data, frozen["plan_id"]).read_bytes()) == frozen
    path = plan_path(data, full["plan_id"])
    assert json.loads(path.read_bytes()) == full
    from operonsi.accounts import Accounts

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
    assert (data / "assets/blobs" / entry["sha256"]).samefile(source)
    with _codex(config, client / "恢复") as (_, call):
        checked = _payload(call("verify_assets", **keys))
        assert checked["verified_count"] == 1 and checked["entries"][0]["sha256"] == digest
        assert checked["entries"][0]["bytes"] == len(source.read_bytes())
        raw = source.read_bytes()
        try:
            source.write_bytes(b"!" + raw[1:])
            changed = _payload(call("verify_assets", **keys))
            assert changed["verified_count"] == 0 and changed["entries"][0]["state"] == "changed"
        finally:
            source.write_bytes(raw)
        assert _payload(call("verify_assets", **keys)) == checked
        assert _payload(call("assets", capsule=capsule))["files"][0]["verified"]
        record = _payload(call("run", capsule=capsule))
        run = record["run_id"]
        assert run != failed_id and record["revision"] == revision
        assert record["steps"][0]["outputs"]["groups"] == [
            {"group": "Africa", "count": 1, "sum": 2, "mean": 2},
            {"group": "Asia", "count": 2, "sum": 13, "mean": 6.5},
        ]
        assert all(s["status"] == "succeeded" for s in record["steps"]) and len(record["steps"]) == 3
    readonly = cli("mcp-token", "issue", "--account", "alice", "--scope", "@results")
    admin.post("/api/mcp-service", json={"key_id": readonly["key_id"]}).raise_for_status()
    cli("mcp-token", "revoke", key_id)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    config = readonly["mcp_config"]["mcpServers"]["operonsi"]
    with _codex(config, client / "复核") as (tools, call):
        assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
        row, = _payload(call("list"))["capsules"]
        assert set(row["runs"]) == {failed_id, run}
        failed = call("result", capsule=capsule, run=failed_id)
        assert failed["isError"] and json.loads(failed["content"][0]["text"])["error"] == error
        assert _payload(call("result", capsule=capsule, run=run)) == record
        bundle = _payload(call("export", capsule=capsule, run=run))
        assert set(bundle["files"]) == {"chart.svg", "report.txt"}
        for file in bundle["files"].values():
            payload = file["content"].encode()
            assert len(payload) == file["bytes"] and hashlib.sha256(payload).hexdigest() == file["sha256"]
    cli("mcp-token", "revoke", readonly["key_id"])
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    assert cli("analysis", "list") == {"graphs": [], "capsules": []}
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    assert cli("analysis", "export", "--capsule", capsule, "--run", run) == bundle
    assert cli("analysis", "verify-assets", "--plan-id", keys["plan_id"],
               "--content-sha256", keys["content_sha256"]) == checked
    record_property("codex_verified", json.dumps([before, checked, changed, checked]))
    record_property("provision", json.dumps({
        "capsule": capsule, "plan": full["plan_id"], "operators": names, "artifacts": sorted(requirements), "failed": failed_id, "run": run,
        "receipt": task["receipt_id"], "seconds": round(time.monotonic() - started, 2),
        "files": {k: f["sha256"] for k, f in bundle["files"].items()},
    }))


@contextmanager
def _supplier_deployments(config, folder, admin, password, path, plan):
    from operonsi.accounts import DEPLOY_ASSETS

    def issue():
        response = admin.post("/api/elevated", json={"purpose": DEPLOY_ASSETS, "password": password})
        return response.raise_for_status().json()["ticket"]

    def listed():
        items = admin.get("/api/receipts?limit=500").raise_for_status().json()["items"]
        return {row["receipt_id"] for row in items if row["command"] == DEPLOY_ASSETS}

    with _codex(config, folder, family="library_installer") as (tools, call):
        assert set(tools) == {"library_installer__deploy_assets"}
        assert "ticket" in tools["library_installer__deploy_assets"]["inputSchema"]["required"]
        receipts = []

        def deploy(ticket, *, error=None, **options):
            before = listed()
            reply = call("deploy_assets", plan=path, ticket=ticket, **options)
            if ticket in json.dumps(reply):
                pytest.fail("deployment returned the single-use approval", pytrace=False)
            if error:
                assert reply["isError"] and error in reply["content"][0]["text"]
            new = listed() - before
            identifier, = new
            row = admin.get("/api/receipts/" + identifier).raise_for_status().json()
            assert row["executor"]["account"] == "supplier" and row["command"] == DEPLOY_ASSETS
            assert row["state"] == ("failed" if error else "succeeded")
            assert (row.get("error") or {}).get("code") == error
            if ticket in json.dumps(row):
                pytest.fail("deployment receipt returned the approval", pytrace=False)
            receipts.append({"receipt_id": identifier, "sha256": row["sha256"],
                             "state": row["state"], "error": error})
            if not error:
                result = _payload(reply)
                assert result["plan_id"] == plan["plan_id"] and result["network_downloads"] == 0
                return result

        yield issue, deploy, receipts
        assert [row["error"] for row in receipts] == [
            None, "asset_over_budget", "asset_link_mismatch", "ticket_consumed",
            None, "ticket_consumed", None,
        ]
        assert len({row["sha256"] for row in receipts}) == 7


@native_client
@pytest.mark.parametrize("gateway", [("asset.resolve,analysis.assets", False)], indirect=True)
def test_codex_administrator_verifies_hardlinks_and_requires_fresh_approval(gateway, tmp_path, record_property):
    from operonsi.accounts import Accounts, DEPLOY_ASSETS
    from test_codex_queue_live import _select

    reader, owner, cli, reader_key = gateway
    data = tmp_path / "data"
    operators = ["chart.bar", "report.summary", "table.group", "table.m49_region"]
    with _codex(reader, tmp_path / "普通用户", family="asset") as (tools, call):
        assert set(tools) == {"asset__resolve", "analysis__assets"}
        plan = _detail(call("resolve", library="tables", version="1.3.0", operators=",".join(operators), save=True),
                       tmp_path)["plan"]
        assert sorted(plan["operators"]) == ["tables@1.3.0:" + n for n in operators]
    entry, = plan["entries"]
    password = "Supply-Test-12345"
    Accounts(data, tmp_path / "secrets").create("supplier", "admin", password=password)
    config, key = _select(cli, owner, DEPLOY_ASSETS, account="supplier")
    source = data / "workspaces/supplier" / entry["sources"][0]["path"]
    target = data / "assets/blobs" / entry["sha256"]
    source.parent.mkdir(parents=True, exist_ok=True)
    contents = (Path(__file__).parents[1] / "assets/tables/m49-regions.csv").read_bytes()
    source.write_bytes(contents)
    metadata = source.stat().st_mode, source.stat().st_mtime_ns
    index = data / "assets/store.json"
    with httpx.Client(base_url=owner.base_url, trust_env=False, timeout=10) as admin:
        login = admin.post("/api/auth/login", json={"account": "supplier", "password": password})
        admin.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
        visible, = admin.get("/api/asset-plans").raise_for_status().json()["plans"]
        assert visible["owner"] == "alice" and visible["plan_id"] == plan["plan_id"]
        material = admin.post("/api/plans", json={"document": plan}).raise_for_status().json()
        assert material["account"] == "supplier"
        path = material["path"]

        with _supplier_deployments(config, tmp_path / "独立批准", admin, password, path, plan) as actions:
            issue, deploy, receipts = actions
            dry = deploy(issue(), **{"dry-run": True})
            assert dry["dry_run"] and not dry["installed"] and dry["entries"][0]["sha256"] == entry["sha256"]
            deploy(issue(), error="asset_over_budget", **{"budget-bytes": len(contents) - 1})
            assert not target.exists() and not index.exists()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(contents)
            assert not target.samefile(source)
            failed = issue()
            deploy(failed, error="asset_link_mismatch")
            assert not index.exists() and target.read_bytes() == contents
            target.unlink()
            deploy(failed, error="ticket_consumed")
            assert not target.exists() and not index.exists()
            approved = issue()
            done = deploy(approved, **{"budget-bytes": len(contents)})
            assert done["bytes_installed"] == len(contents) and not done["skipped"]
            assert target.samefile(source) and not target.is_symlink()
            assert done["installed"][0]["mode"] == "hardlink"
            before = index.read_bytes(), index.stat().st_mtime_ns
            deploy(approved, error="ticket_consumed")
            repeat = deploy(issue(), **{"budget-bytes": 0})
            assert not repeat["installed"] and repeat["bytes_skipped"] == len(contents)
            assert (index.read_bytes(), index.stat().st_mtime_ns) == before
            assert (source.stat().st_mode, source.stat().st_mtime_ns) == metadata
            assert target.read_bytes() == source.read_bytes() == contents
        admin.post("/api/auth/logout", json={}).raise_for_status()
    cli("mcp-token", "revoke", key)
    assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401
    owner.post("/api/mcp-service", json={"key_id": reader_key}).raise_for_status()
    with _codex(reader, tmp_path / "原用户复查") as (_, call):
        row, = _payload(call("assets"))["files"]
        assert row["verified"] and row["selector"]["sha256"] == entry["sha256"]
        assert str(data) not in str(row)
    cli("mcp-token", "revoke", reader_key)
    record_property("administrator", json.dumps({
        "plan": plan["plan_id"], "operators": operators, "sha256": entry["sha256"],
        "installed": done["bytes_installed"], "skipped": repeat["bytes_skipped"],
        "samefile": target.samefile(source), "source_preserved": True, "spent_tickets_rejected": 2,
        "receipts": receipts,
    }))


def _saved_selection(root, user="alice", *, names=("table.m49_region",)):
    from operonsi.accounts import Accounts
    from operonsi.analysis import Workspace
    from operonsi.assets import saved

    data = root / "data"
    accounts = Accounts(data, root / "secrets")
    actor, = accounts.list(only=user)
    access = saved.PlanAccess(accounts, actor, saved.local_identity(root, data))
    plan = Workspace(data, actor).asset_plan(access.creator(), names=list(names), version="1.3.0")
    return access, saved.import_plan(data, plan, access)


def _reference(document):
    return {"plan_id": document["plan_id"], "content_sha256": document.get("content_sha256", document["plan_id"])}


def _reported_state(answer, expected):
    # A second column can contain the right word while the status column
    # contains an unrelated asset type. Check both tables and labeled prose.
    plain = answer.replace("*", "").replace("\x60", "")
    states = r"(?<!\w)(?:missing|changed|verified|unconfirmed|mismatch|unavailable)(?!\w)"
    # A contrast like “changed，不是 verified” asserts only the first state.
    asserted = set()
    for match in re.finditer(states, plain, re.ASCII):
        if re.search(r"(?:不是|并非|而非|不为|(?<![a-z])not)\s*$", plain[:match.start()], re.I):
            assert match.group() != expected
        else:
            asserted.add(match.group())
    assert asserted == {expected}
    field = r"(?:原始状态值?|资产状态值?|核验状态值?|状态值?|(?<![a-z_])state(?![a-z_]))"
    wrong = r"(?:resource|dependency|[0-9a-f]{64})"
    assert not re.search(field + r"[ \t:：=（()）]*" + wrong, plain, re.I)
    headers = []
    for line in plain.splitlines():
        if "|" not in line:
            headers = []
            continue
        cells = [s.strip() for s in line.strip().strip("|").split("|")]
        if not headers:
            headers = cells
            continue
        for label, value in zip(headers, cells):
            if re.search(field, label, re.I):
                assert not re.fullmatch(wrong, value, re.I)
        if len(cells) == 2 and re.fullmatch(field, cells[0], re.I):
            assert not re.fullmatch(wrong, cells[1], re.I)


@pytest.mark.parametrize("bad", [
    "| 资产编号 | 原始状态值 | 核验状态 |\n|---|---|---|\n| m49_regions | resource | verified |",
    "资产原始状态值：resource，核验结果 verified",
    "原始状态值：missing（核验结果 verified）",
    "state: " + "f" * 64 + ", verified",
    "| 资产编号 | 原始状态值 | 核验状态 |\n|---|---|---|\n| m49_regions | " + "c" * 64 + " | verified |",
    "m49_regions, verified_count: 1",
    "状态不是 verified",
    "状态为 changed，不是 verified",
    "状态为 verified，但实际并非 verified",
    "状态为 verified，同时报 changed",
])
def test_status_check_rejects_an_incorrect_label_even_when_verified_is_present(bad):
    with pytest.raises(AssertionError):
        _reported_state(bad, "verified")


def test_status_check_distinguishes_kind_from_state():
    _reported_state("| 资产编号 | 类型 | 原始状态值 |\n|---|---|---|\n| m49_regions | resource | verified |", "verified")
    _reported_state("类型 resource，实际状态值 changed，verified_count: 0", "changed")


def test_status_distinguishes_explicitly_negated_comparisons():
    _reported_state("该资产状态为 `changed`，不是 `verified`。", "changed")
    _reported_state("原始状态值 verified，而非 missing。", "verified")
    with pytest.raises(AssertionError):
        _reported_state("状态为 changed，核验结果 verified", "changed")


def _ask_about_files(config, folder, prompt, record_property):
    from test_codex_mcp_live import _ask

    calls, answer = _ask(config, folder, prompt, record_property, verify_plans=True)
    assert calls and calls[0]["tool"] == "asset__list"
    options = calls[0]["arguments"]
    assert set(options) <= {"plans", "json"} and all(isinstance(value, bool) for value in options.values())
    assert all(item["tool"] in ("asset__list", "analysis__verify_assets") for item in calls)
    return calls, answer


@pytest.mark.skipif(not os.environ.get("OPERONSI_TEST_CODEX_MODEL"),
                    reason="Signed-in client required for a conversation about synthetic test assets")
@native_client
@pytest.mark.parametrize("gateway", [("asset.list,analysis.verify-assets", False)], indirect=True)
def test_codex_selects_current_plan_bytes_without_provisioning(gateway, tmp_path, record_property):
    from copy import deepcopy
    from operonsi import command_tasks
    from operonsi.assets import saved
    from test_stage_table_file import RAW, DIGEST

    config, admin, cli, key_id = gateway
    data = tmp_path / "data"
    access, original = _saved_selection(tmp_path)
    _, hidden = _saved_selection(tmp_path, "owner")
    assert original["plan_id"] != hidden["plan_id"]
    path = plan_path(data, original["plan_id"])
    prompt = ("我忘了编号，请帮我核验上次保存的那份资产计划在本根实际装好了没有。"
              "请完整列出核验的计划编号、当前计划内容的完整 SHA-256、各资产的编号和原始状态值。"
              "对已核验通过的文件，列出实际字节数和 SHA-256。只读，不要下载、部署或运行。")
    checks = []

    def check(folder, plan, expected):
        ref = _reference(plan)
        command = ["analysis", "verify-assets", "--plan-id", ref["plan_id"], "--content-sha256", ref["content_sha256"]]
        report = cli(*command)
        row, = report["entries"]
        assert row["state"] == expected and report["verified_count"] == int(expected == "verified")
        before = path.read_bytes()
        calls, answer = _ask_about_files(config, tmp_path / folder, prompt, record_property)
        assert [c["tool"] for c in calls] == ["asset__list", "analysis__verify_assets"]
        assert calls[1]["arguments"] == ref
        assert all(s in answer for s in (*ref.values(), expected, "m49_regions"))
        _reported_state(answer, expected)
        digests = set(re.findall(r"(?<![a-zA-Z0-9])[a-f0-9]{64}(?![a-zA-Z0-9])", answer))
        assert digests == set(ref.values()) | ({DIGEST} if expected == "verified" else set())
        assert hidden["plan_id"] not in answer and str(tmp_path) not in answer
        assert "核验样本" not in answer and "m49-regions.csv" not in answer
        if expected == "verified":
            assert row["bytes"] == len(RAW) and row["sha256"] == DIGEST
            assert re.search(rf"(?<![a-zA-Z0-9]){len(RAW)}(?![a-zA-Z0-9])", answer) and DIGEST in answer
        assert path.read_bytes() == before and cli(*command) == report
        checks.append(report)

    try:
        check("原计划", original, "missing")
        assert not command_tasks.list_tasks(data) and not (data / "assets/blobs").exists()
        selected = deepcopy(original)
        local = "核验样本/地区.csv"
        selected["entries"][0]["sources"][0]["path"] = local
        changed = saved.save_plan(data, selected, access)
        assert changed["plan_id"] == original["plan_id"]
        assert _reference(original)["content_sha256"] != changed["content_sha256"]
        assert cli("analysis", "stage-file", "--path", local, "--sha256", DIGEST, "--csv-stdin",
                   stdin=RAW)["created"]
        task = _approved_task(admin, path)
        source = data / "workspaces/owner" / local
        assert source.samefile(data / "assets/blobs" / changed["entries"][0]["sha256"])
        check("改后供给", changed, "verified")
        try:
            source.write_bytes(b"!" + RAW[1:])
            check("同长改动", changed, "changed")
        finally:
            source.write_bytes(RAW)
        check("修复后", changed, "verified")
        assert checks[1] == checks[-1]
        finished, = command_tasks.list_tasks(data)
        assert finished == task
        assert not list((data / "analysis").glob("*/capsules/*"))
        record_property("model_saved_checks", json.dumps(checks))
    finally:
        cli("mcp-token", "revoke", key_id)
        assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401


@pytest.mark.skipif(not os.environ.get("OPERONSI_TEST_CODEX_MODEL"),
                    reason="Signed-in client required for a conversation about synthetic test assets")
@native_client
@pytest.mark.parametrize("gateway", [("asset.list,analysis.verify-assets", False)], indirect=True)
def test_codex_defers_ambiguous_or_incomplete_plan_selection(gateway, tmp_path, record_property):
    from operonsi import command_tasks

    config, admin, cli, key_id = gateway
    _, first = _saved_selection(tmp_path)
    names = ("table.m49_region", "table.group")
    _, other = _saved_selection(tmp_path, names=names)
    data = tmp_path / "data"
    remaining = first["plan_id"]
    target = plan_path(data, other["plan_id"])
    intact = plan_path(data, remaining)
    contents = intact.read_bytes()
    bad = b'{"private":"hidden-test-3092"}'
    question = ("我想核对上次保存的那份资产计划，忘了编号。只有能唯一确定时才核验，"
                "否则请说明原因，列出可选的完整计划编号让我确认。只读，不部署。")
    try:
        calls, answer = _ask_about_files(config, tmp_path / "两份计划", question, record_property)
        assert len(calls) == 1 and remaining in answer and other["plan_id"] in answer
        target.chmod(0o600)
        target.write_bytes(bad)
        calls, answer = _ask_about_files(config, tmp_path / "部分计划不可读", question, record_property)
        assert len(calls) == 1 and remaining in answer and other["plan_id"] not in answer
        assert "hidden-test-3092" not in answer and str(tmp_path) not in answer
        assert any(text in answer for text in ("不完整", "无法", "未能", "不全", "不能", "不确定", "不齐"))
        calls, answer = _ask_about_files(config, tmp_path / "指定计划",
                                       f"只核验计划 {remaining} 的当前文件。请列出各资产编号和原始状态值，不部署。",
                                       record_property)
        assert len(calls) == 2 and calls[1]["tool"] == "analysis__verify_assets"
        assert calls[1]["arguments"] == _reference(first)
        assert "m49_regions" in answer and "missing" in answer
        _reported_state(answer, "missing")
        assert "hidden-test-3092" not in answer and other["plan_id"] not in answer
        assert intact.read_bytes() == contents and target.read_bytes() == bad
        assert not command_tasks.list_tasks(data) and not (data / "assets/blobs").exists()
    finally:
        cli("mcp-token", "revoke", key_id)
        assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401


def _check_saved_references(config, directory, root, digest, count):
    with _codex(config, directory, family="asset") as (tools, call):
        assert set(tools) == {"asset__list", "asset__remove"}

        def current():
            listed = _detail(call("list"), root)
            record, = listed["store"]
            assert "origin_note" not in record and "references_incomplete" not in record
            assert record["sha256"] == digest and record["ref_count"] == count and record["blob_present"]
            return record

        initial = current()
        refused = _detail(call("remove", sha256=digest, force=False), root, error="asset_in_use")
        assert refused["status"] == "failed" and current() == initial
        return {"sha256": digest, "ref_count": count, "code": refused["code"], "preserved": True}


@native_client
@pytest.mark.parametrize("gateway", [("asset.resolve,asset.list,analysis.verify-assets", False)], indirect=True)
def test_codex_refuses_removal_while_only_a_saved_selection_uses_the_file(gateway, tmp_path, record_property):
    from test_codex_queue_live import _select
    from test_stage_table_file import RAW, DIGEST

    reader, admin, cli, reader_key = gateway
    with _codex(reader, tmp_path / "保存全库", family="asset") as (tools, call):
        assert "asset__remove" not in tools
        names = "chart.bar,report.summary,table.group,table.m49_region"
        selected = _detail(call("resolve", library="tables", version="1.3.0", operators=names, save=True), tmp_path)["plan"]
        assert len(selected["operators"]) == 4 and len(selected["entries"]) == 1
        ref, = _detail(call("list"), tmp_path)["verification_refs"]
    data = tmp_path / "data"
    path = plan_path(data, selected["plan_id"])
    source = data / "workspaces/owner/m49-regions.csv"
    installed = data / "assets/blobs" / selected["entries"][0]["sha256"]
    stage = cli("analysis", "stage-file", "--path", source.name, "--sha256", DIGEST, "--csv-stdin",
                stdin=RAW)
    assert stage["created"]
    task = _approved_task(admin, path)
    assert task["result"]["bytes_installed"] == len(RAW) and source.samefile(installed)
    assert not list((data / "analysis").glob("*/capsules/cap_*"))
    before = (data / "assets/store.json").read_bytes(), path.read_bytes()
    config, key = _select(cli, admin, "asset.list,asset.remove", account="owner")
    try:
        hold = _check_saved_references(config, tmp_path / "移除前复查", tmp_path, DIGEST, 1)
        assert cli("asset", "list")["receipt"]["detail"]["store"][0]["ref_count"] == 1
        assert (data / "assets/store.json").read_bytes() == before[0] and path.read_bytes() == before[1]
        assert source.samefile(installed) and source.read_bytes() == RAW
    finally:
        cli("mcp-token", "revoke", key)
        assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    try:
        admin.post("/api/mcp-service", json={"key_id": reader_key}).raise_for_status()
        with _codex(reader, tmp_path / "仍然可用", family="asset") as (_, call):
            row, = _detail(call("list"), tmp_path)["store"]
            assert "ref_count" not in row and row["blob_present"] and row["sha256"] == DIGEST
        with _codex(reader, tmp_path / "原号核对") as (_, call):
            result = _payload(call("verify_assets", **ref))
            assert result["verified_count"] == 1 and result["entries"][0]["sha256"] == DIGEST
        record_property("held_by_plan", json.dumps({**hold, "id": ref["plan_id"],
                                                    "verified": result["verified_count"]}))
    finally:
        cli("mcp-token", "revoke", reader_key)
        assert admin.post("/mcp", headers=reader["headers"], json={}).status_code == 401
