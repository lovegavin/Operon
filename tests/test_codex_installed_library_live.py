"""Installed selections through a native MCP client, CLI and HTTP per docs/protocol/asset-plan.md."""

import json
import os

import httpx
import pytest

from operonsi import command_tasks
from operonsi.accounts import Accounts
from sales_library import RUNTIME, RUNTIME_REF, asset_bytes
from scripts.build_operator_runtime import FILENAME
from test_asset_install_cli import local_mirror
from test_codex_asset_plan_live import _detail
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import Initiator, _login
from test_codex_queue_live import _select
from test_selected_library_assets import FILES, NAME, VERSION, _approved, _install
from test_supplied_library_live import _execute, approved_supply


@native_client
def test_codex_pinned_library_scope_and_reuse_across_accounts(tmp_path, local_mirror, record_property):
    app = Initiator(tmp_path, record_property)
    cli = app.call
    app.env["OPERONSI_ASSET_CA_BUNDLE"] = os.environ["OPERONSI_ASSET_CA_BUNDLE"]
    data = app.root / "data"
    url, files, calls = local_mirror
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items() if name != "regions"})
    installed = _install(app.root, url, union=True)
    _install(app.root, url, version="1.1.0", separate=False)
    names = ["count", "empty", "total"]
    selection = {"library": NAME, "version": VERSION, "operators": ",".join(names), "save": True}

    def create(account, role):
        grant = cli("elevated", "issue", "--purpose", "account.create", "--password-stdin", stdin=app.owner + "\n")
        return cli("account", "create", account, "--role", role, ticket=grant["token"])

    def submit(admin, plan, password):
        material = admin.post("/api/plans", json={"document": plan}).raise_for_status().json()
        assert material["account"] == "supplier"
        task = approved_supply(admin, material["path"], plan, password)
        assert task["state"] == "succeeded", task.get("error", {}).get("code")
        return task

    app.login("owner", app.owner)
    password, bob = create("supplier", "admin"), create("bob", "agent")
    with app.serve() as owner:
        _login(owner, "owner", app.owner)
        config, key = _select(cli, owner, "asset.resolve,asset.list")
        with _codex(config, tmp_path / "指定库版", family="asset") as (tools, call):
            assert set(tools) == {"asset__resolve", "asset__list"}
            _detail(call("resolve", **{**selection, "version": "9.0.0"}), app.root,
                    error="library_version_unavailable")
            assert not _detail(call("list"), app.root)["verification_refs"]
            first = _detail(call("resolve", **selection), app.root)["plan"]
            assert first["source"]["library_version"] == VERSION
            assert sorted(first["operators"]) == [f"{NAME}@{VERSION}:{name}" for name in names]
            assert first["operators"][f"{NAME}@{VERSION}:empty"] == [RUNTIME_REF]
            assert [e["id"] for e in first["entries"]] == sorted([*FILES, RUNTIME])
            alice_ref, = _detail(call("list"), app.root)["verification_refs"]
            assert alice_ref == _approved(first)
            cli("mcp-token", "revoke", key)
            with pytest.raises(RuntimeError, match="401|Unauthorized"):
                call("resolve", **selection)
        assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401

        cli("logout")
        app.login("bob", bob)
        assert not cli("asset", "list")["receipt"]["detail"]["verification_refs"]
        other = cli("asset", "resolve", "--library", NAME, "--version", VERSION,
                    "--operators", ",".join(reversed(names)), "--save")["receipt"]["detail"]["plan"]
        bob_ref, = cli("asset", "list")["receipt"]["detail"]["verification_refs"]
        assert bob_ref == _approved(other) and bob_ref["plan_id"] != alice_ref["plan_id"]
        for field in ("operators", "source", "entries"):
            assert other[field] == first[field]
        cli("logout")
        app.login("owner", app.owner)

        config, key = _select(cli, owner, "analysis.verify-assets")
        with _codex(config, tmp_path / "只读核验") as (tools, call):
            assert set(tools) == {"analysis__verify_assets"}
            denied = call("verify_assets", **bob_ref)
            assert denied["isError"] and "asset_plan_not_found" in denied["content"][0]["text"]
            before = _payload(call("verify_assets", **alice_ref))
            assert before["verified_count"] == 0 and before["entry_count"] == len(FILES) + 1
            with httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30) as user:
                _login(user, "alice", app.analyst)
                assert _execute(user, "analysis.verify-assets", **alice_ref) == before
                command = {"command": "library-installer.deploy-assets", "args": {"plan": first["plan_id"]}}
                assert user.post("/api/tasks", json=command).status_code == 403
                assert not calls and not command_tasks.list_tasks(data) and not (data / "assets/store.json").exists()
                user.post("/api/auth/logout", json={}).raise_for_status()
                _login(user, "supplier", password)
                source = Accounts.workspace_directory(data, "supplier") / "现有/regions.csv"
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_bytes(FILES["regions"])
                runtime = source.parents[1] / FILENAME
                runtime.write_bytes(asset_bytes(RUNTIME))
                task = submit(user, first, password)
                assert task["result"]["network_downloads"] == 2 and len(task["result"]["installed"]) == 4
                assert sorted(calls) == ["/prices.csv", "/totals.csv"]
                assert command_tasks.list_tasks(data) == [task]
                assert source.samefile(data / "assets/blobs" / first["entries"][1]["sha256"])
                assert runtime.samefile(data / "assets/blobs" / first["entries"][2]["sha256"])
                source.unlink()
                runtime.unlink()
                files.clear()
                calls.clear()
            checked = _payload(call("verify_assets", **alice_ref))
            assert checked["verified_count"] == len(FILES) + 1
            assert str(app.root) not in str(checked) and url not in str(checked)
            cli("mcp-token", "revoke", key)
            with pytest.raises(RuntimeError, match="401|Unauthorized"):
                call("verify_assets", **alice_ref)

    with app.serve() as owner:
        _login(owner, "owner", app.owner)
        query = {"request_id": task["correlation"]}
        assert not owner.get("/api/tasks", params=query).raise_for_status().json()["tasks"]
        config, key = _select(cli, owner, "analysis.verify-assets", account="bob")
        with _codex(config, tmp_path / "重启后复用") as (tools, call):
            assert set(tools) == {"analysis__verify_assets"}
            reviewed = _payload(call("verify_assets", **bob_ref))
            assert reviewed["entries"] == checked["entries"] and reviewed["verified_count"] == len(FILES) + 1
            with httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30) as admin:
                _login(admin, "supplier", password)
                recovered, = admin.get("/api/tasks", params=query).raise_for_status().json()["tasks"]
                assert recovered == task and recovered["receipt_id"]
                repeat = submit(admin, other, password)
            assert repeat["receipt_id"] != task["receipt_id"] and repeat["result"]["network_downloads"] == 0
            assert not repeat["result"]["installed"] and len(repeat["result"]["skipped"]) == len(FILES) + 1
            assert _payload(call("verify_assets", **bob_ref)) == reviewed
            assert {t["task_id"] for t in command_tasks.list_tasks(data)} == {task["task_id"], repeat["task_id"]}
            assert task["correlation"] != repeat["correlation"]
            cli("mcp-token", "revoke", key)
        cli("logout")
        app.login("bob", bob)
        assert cli("analysis", "verify-assets", "--plan-id", bob_ref["plan_id"],
                   "--content-sha256", bob_ref["content_sha256"]) == reviewed
        cli("logout")
    assert not calls and not source.exists()
    record_property("codex_installed", json.dumps({
        "library": NAME, "version": VERSION, "package_sha256": installed["package_sha256"],
        "operators": names, "plans": [alice_ref, bob_ref],
        "verified": [row["verified_count"] for row in (before, checked, reviewed)],
        "tasks": [task["task_id"], repeat["task_id"]], "recovered_receipt": recovered["receipt_id"],
        "downloads": [t["result"]["network_downloads"] for t in (task, repeat)],
        "reused": len(repeat["result"]["skipped"]), "revoked_sessions": 2, "restart": True,
    }))
