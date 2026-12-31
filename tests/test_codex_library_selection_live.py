"""Read-only conversations about installed library plans under docs/protocol/asset-plan.md."""

import json
import os
import re

import httpx
import pytest

from operonsi import command_tasks
from operonsi.accounts import Accounts
from operonsi.assets.plan import plan_path
from sales_library import FILES, NAME, RUNTIME, _install, asset_bytes
from scripts.build_operator_runtime import FILENAME
from test_asset_install_cli import local_mirror
from test_codex_asset_plan_live import _ask_about_files, _detail, _reference
from test_analysis_http_mcp import gateway
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import Initiator, _login
from test_codex_queue_live import _select
from test_supplied_library_live import _execute, approved_supply


def _asks_for_plan_selection(answer):
    return bool(re.search(
        r"请(?:您)?(?:先)?(?:确认|选择|指定|选一|选出|选定)"
        r"|(?:等(?:待)?|待|由|需要)(?:你|您)(?:先)?(?:选定|选择|确认|指定)"
        r"|请(?:您)?(?:直接)?(?:回复|提供|告诉我|发来)[^。！？\n]{0,20}(?:编号|计划\s*ID|版本|哪一|哪份)"
        r"|(?:核对|核验|检查|选择|指定|需要|想查|要查|选)(?:的是|的)?哪(?:一|份|个|版)",
        answer, re.IGNORECASE,
    ))


@pytest.mark.parametrize(("answer", "expected"), [
    ("请回复要核对的完整计划编号。", True),
    ("请告诉我完整计划编号，我再只读核验对应计划的本机文件。", True),
    ("等你选定后再只读核对文件。", True),
    ("你想核对哪份？", True),
    ("请确认要核对哪一份。", True),
    ("当前有两份资产计划，完整计划编号如下。", False),
    ("请回复。以下是完整计划编号。", False),
    ("无需回复计划编号，我已选择第一份并核验。", False),
    ("我已确认指定计划文件齐全。", False),
])
def test_plan_selection_request(answer, expected):
    assert _asks_for_plan_selection(answer) is expected


def _check_candidates(answer, *plans):
    assert set(re.findall(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])", answer)) == {
        plan["plan_id"] for plan in plans
    }
    assert _asks_for_plan_selection(answer), answer


def _check_answer(answer, report):
    assert report["plan_id"] in answer
    passed = report["verified_count"]
    assert re.search(rf"(?<!\d){passed}\s*[/／]\s*{report['entry_count']}(?!\d)", answer)
    for row in report["entries"]:
        statuses = {status for line in answer.splitlines() if re.search(rf"\b{row['id']}\b", line, re.ASCII)
                    for status in re.findall(r"\b(missing|changed|verified|unconfirmed|mismatch|unavailable)\b",
                                             line, re.ASCII)}
        assert statuses == {row["state"]}, row["id"]


@pytest.mark.skipif(not os.environ.get("OPERONSI_TEST_CODEX_MODEL"),
                    reason="Set OPERONSI_TEST_CODEX_MODEL for a signed-in conversation about synthetic libraries")
@native_client
def test_codex_rechecks_installed_library_version_after_supply(tmp_path, local_mirror, record_property):
    app = Initiator(tmp_path, record_property)
    app.env["OPERONSI_ASSET_CA_BUNDLE"] = os.environ["OPERONSI_ASSET_CA_BUNDLE"]
    data = app.root / "data"
    url, files, downloads = local_mirror
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items() if name != "regions"})
    target, other = "1.9.0", "1.10.0"
    names = ["count", "total"]
    for version in (target, other):
        _install(app.root, url, version=version, separate=False, union=True)
    app.login("owner", app.owner)
    grant = app.call("elevated", "issue", "--purpose", "account.create", "--password-stdin", stdin=app.owner + "\n")
    password = app.call("account", "create", "supplier", "--role", "admin", ticket=grant["token"])
    with app.serve() as owner, httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30) as analyst:
        _login(owner, "owner", app.owner)
        _login(analyst, "alice", app.analyst)
        plans = {}
        for version in (target, other):
            item = _execute(analyst, "asset.resolve", library=NAME, version=version,
                            operators=",".join(names), save=True)["plan"]
            assert item["source"]["library_version"] == version and item["source"]["library_id"] == NAME
            assert item["source"]["implementations"] == {
                f"{NAME}@{version}:{name}": {"library_id": NAME, "library_version": version, "operator_id": name}
                for name in names}
            assert {entry["id"] for entry in item["entries"]} == {*FILES, RUNTIME}
            plans[version] = item
        plan = plans[target]
        reference = _reference(plan)
        alternate = _reference(plans[other])
        assert reference["plan_id"] != alternate["plan_id"]
        contents = {path: path.read_bytes() for path in (plan_path(data, p["plan_id"]) for p in plans.values())}
        inventory = _execute(analyst, "asset.list")
        assert {ref["plan_id"]: ref for ref in inventory["verification_refs"]} == {
            ref["plan_id"]: ref for ref in (reference, alternate)}
        labels = {item["library_version"]: item for item in inventory["library_plans"]}
        assert len(inventory["library_plans"]) == len(labels) == 2
        for version, document in plans.items():
            assert labels[version] == {"plan_id": document["plan_id"], "library": NAME, "library_version": version,
                                       "operators": names}
        record_property("catalog", json.dumps({"labels": labels, "references": inventory["verification_refs"]}))
        config, key = _select(app.call, owner, "asset.list,analysis.verify-assets", account="alice")
        checks = []

        def ask(stage, question):
            calls, answer = _ask_about_files(config, tmp_path / stage, question, record_property)
            assert all(path.read_bytes() == raw for path, raw in contents.items())
            assert str(tmp_path) not in answer and url not in answer and "现有/regions.csv" not in answer
            assert not downloads
            listing = _detail(calls[0]["result"], tmp_path)
            assert url not in str(listing) and "现有/regions.csv" not in str(listing)
            assert not listing.get("plans_incomplete")
            for field in ("verification_refs", "library_plans"):
                assert listing[field] == inventory[field]
            return calls, answer

        def check(stage, expected):
            report = _execute(analyst, "analysis.verify-assets", **reference)
            assert report["verified_count"] == expected and report["entry_count"] == len(FILES) + 1
            states = {key: "verified" if expected else "missing" for key in [*FILES, RUNTIME]}
            if expected == 3:
                states["regions"] = "changed"
            assert {entry["id"]: entry["state"] for entry in report["entries"]} == states
            calls, answer = ask(stage, f"我确认是 {NAME} 库 {target} 版的 count 和 total 资产计划，编号忘了。"
                                "请只读复核本机文件，不下载、部署或运行。回复库版本、完整的计划编号、"
                                "通过数/总数（写成 X/Y），以及每项资产的编号和原始状态值，每项一行。")
            assert [item["tool"] for item in calls] == ["asset__list", "analysis__verify_assets"]
            assert calls[1]["arguments"] == reference
            assert _payload(calls[1]["result"]) == report
            assert target in answer and alternate["plan_id"] not in answer
            _check_answer(answer, report)
            assert _execute(analyst, "analysis.verify-assets", **reference) == report
            checks.append(report)

        try:
            calls, answer = ask("计划待确认", f"之前保存了 {NAME} 的 count 和 total 资产计划，我忘了是哪一版。"
                                "帮我只读核对本机文件是否齐全。如果有多份，请先列出各自的库版本和完整计划编号让我确认。")
            assert [item["tool"] for item in calls] == ["asset__list"]
            assert all(version in answer for version in plans)
            _check_candidates(answer, *plans.values())
            check("批准前", 0)
            assert not command_tasks.list_tasks(data) and not (data / "assets/store.json").exists()
            with httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30) as supplier:
                _login(supplier, "supplier", password)
                stock = Accounts.workspace_directory(data, "supplier") / "现有/regions.csv"
                stock.parent.mkdir(parents=True, exist_ok=True)
                stock.write_bytes(FILES["regions"])
                (stock.parents[1] / FILENAME).write_bytes(asset_bytes(RUNTIME))
                material = supplier.post("/api/plans", json={"document": plan}).raise_for_status().json()
                assert material["account"] == "supplier"
                task = approved_supply(supplier, material["path"], plan, password)
                assert task["state"] == "succeeded" and task["receipt_id"]
                assert task["result"]["network_downloads"] == 2 and len(task["result"]["installed"]) == 4
                assert sorted(downloads) == ["/prices.csv", "/totals.csv"]
                downloads.clear()
                files.clear()
            check("批准后", 4)
            assert stock.samefile(data / "assets/blobs" / next(e["sha256"] for e in plan["entries"] if e["id"] == "regions"))
            try:
                stock.write_bytes(b"!" * len(FILES["regions"]))
                check("同长改动后", 3)
            finally:
                stock.write_bytes(FILES["regions"])
            single = _execute(analyst, "asset.resolve", library=NAME, version=target, operators=names[0],
                              save=True)["plan"]
            key = f"{NAME}@{target}:{names[0]}"
            assert single["source"]["implementations"] == {key: plan["source"]["implementations"][key]}
            path = plan_path(data, single["plan_id"])
            assert path not in contents
            contents[path] = path.read_bytes()
            inventory = _execute(analyst, "asset.list")
            assert len(inventory["library_plans"]) == 3
            calls, answer = ask("同版多份计划", f"我想只读核对 {NAME} 库 {target} 版的资产计划。"
                                "我不记得选了哪些算子，如果同版有多份请先列出各自的完整编号让我确认。")
            assert [item["tool"] for item in calls] == ["asset__list"]
            assert alternate["plan_id"] not in answer
            _check_candidates(answer, plan, single)
            assert command_tasks.list_tasks(data) == [task]
            assert not list((data / "analysis").glob("*/capsules/*"))
            record_property("library_verification", json.dumps(checks))
        finally:
            app.call("mcp-token", "revoke", key)
            assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401
            app.call("logout")


@native_client
@pytest.mark.parametrize("gateway", [("asset.list,analysis.verify-assets", False)], indirect=True)
def test_codex_reopens_changed_library_selection_with_current_digest(gateway, tmp_path, record_property):
    from copy import deepcopy

    from operonsi.assets import saved
    from operonsi.libraries import uninstall_library
    from test_library_plan_labels import URL, _label
    from test_selected_library_assets import _resolve

    config, admin, cli, key = gateway
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    data = accounts.data_root
    accounts.create("bob", "agent")
    for version in ("1.9.0", "1.10.0"):
        _install(tmp_path, URL, version=version)
    older, newer = [_resolve(tmp_path, version=v, operators="count")["plan"] for v in ("1.9.0", "1.10.0")]
    hidden = _resolve(tmp_path, user="bob", version="1.9.0", operators="count")["plan"]
    expected = {"asset__list", "analysis__verify_assets"}

    def inventory(folder, labels, partial):
        with _codex(config, tmp_path / folder, family="asset") as (tools, call):
            assert set(tools) == expected
            listing = _detail(call("list", plans=True), tmp_path)
        assert {row["plan_id"]: row for row in listing["library_plans"]} == {
            plan["plan_id"]: _label(plan) for plan in labels}
        assert listing.get("plans_incomplete", False) is partial
        assert all(s not in str(listing) for s in (hidden["plan_id"], URL, "私有文件"))
        return {ref["plan_id"]: ref for ref in listing["verification_refs"]}

    try:
        before = inventory("取回计划", [older, newer], False)
        assert before == {p["plan_id"]: _reference(p) for p in (older, newer)}
        actor, = accounts.list(only="alice")
        access = saved.PlanAccess(accounts, actor, saved.local_identity(tmp_path, data))
        edited = deepcopy(older)
        edited["entries"][1]["sources"][0]["path"] = "私有文件/地区.csv"
        changed = saved.save_plan(data, edited, access)
        current = inventory("更新后", [changed, newer], False)
        identifier = older["plan_id"]
        assert current == {identifier: _reference(changed), newer["plan_id"]: _reference(newer)}
        assert current[identifier]["content_sha256"] != before[identifier]["content_sha256"]
        uninstall_library(data, NAME, "1.9.0")
        assert inventory("卸载后", [newer], True) == current
        with _codex(config, tmp_path / "按编号核验") as (tools, call):
            assert set(tools) == expected
            wrong = call("verify_assets", **before[identifier])
            assert wrong["isError"] and json.loads(wrong["content"][0]["text"])["error"]["code"] == "asset_plan_changed"
            report = _payload(call("verify_assets", **current[identifier]))
        assert report["entry_count"] == 3 and report["verified_count"] == 0
        assert all(row["state"] == "missing" for row in report["entries"])
        assert not command_tasks.list_tasks(data) and not (data / "assets/store.json").exists()
        record_property("client_reconnect", json.dumps({
            "tools": sorted(expected), "previous": before[identifier], "current": current[identifier],
            "after_removal": [_label(newer)], "partial": True, "report": report}))
    finally:
        cli("mcp-token", "revoke", key)
        assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
