"""Recheck downloaded files for a saved selection per docs/protocol/{asset-plan,asset-library}.md."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import socket
import ssl

import httpx
import pytest

from operonsi import mcp_server
from operonsi.accounts import Accounts, DEPLOY_ASSETS
from operonsi.assets import blob_store, plan, saved
from operonsi.assets.inspection import reference
from operonsi.libraries import LibraryError, deploy_assets, uninstall_library
from operonsi.receipts import ReceiptStore
from operonsi.serve import create_gateway
from sales_library import FILES, NAME, RUNTIME, VERSION, _install, asset_bytes
from scripts.build_operator_runtime import FILENAME, SIZE
from test_analysis_http_mcp import connect
from test_asset_install_cli import local_mirror
from test_deployment_requests import approve, lookup, submit
from test_library_supply_routes import _installed, _invoke
from test_selected_library_assets import _resolve
from test_studio_analysis_live import _serve_studio
from test_web_tasks import _wait
from test_workspace_materials import site


def _selected(root, accounts):
    accounts.create("reader", "agent")
    resolved = _resolve(root, user="reader", operators="count", version=VERSION)
    document = resolved["plan"]
    label = f"{NAME}@{VERSION}:count"
    assert set(document["operators"]) == {label}
    assert document["source"]["implementations"] == {
        label: {"library_id": NAME, "library_version": VERSION, "operator_id": "count"}}
    assert [entry["id"] for entry in document["entries"]] == ["prices", "regions", RUNTIME]
    return document, resolved["plan_path"]


@pytest.mark.parametrize("surface", ["cli", "http", "mcp"])
def test_prepared_subset_links_only_the_requested_files(tmp_path, local_mirror, surface, record_property):
    url, files, calls = local_mirror
    files["/prices.csv"] = FILES["prices"]
    root = tmp_path / "root"
    data = root / "data"
    accounts = Accounts(data, root / "secrets")
    accounts.create("owner", "owner")
    password = accounts.create("supplier", "admin")["password"]
    _install(root, url, union=True)
    document, material = _selected(root, accounts)
    workspace = Accounts.workspace_directory(data, "supplier")
    local = workspace / "现有/regions.csv"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(FILES["regions"])
    runtime = workspace / FILENAME
    runtime.write_bytes(asset_bytes(RUNTIME))
    key = accounts.issue_mcp_key("supplier")["key"]
    tls = tmp_path / "tls"
    verify = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"https://127.0.0.1:{sock.getsockname()[1]}"
        app = create_gateway(root, mcp_token=key)
        with _serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"), ssl_keyfile=str(tls / "server.key")), \
                httpx.Client(base_url=origin, verify=verify, timeout=30, trust_env=False) as client:
            login = client.post("/api/auth/login", json={"account": "supplier", "password": password})
            client.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
            if surface == "cli":
                assert _invoke(root, "login", "--user", "supplier", "--password-stdin",
                               stdin=password + "\n")["logged_in"]

            async def mcp(command, args):
                config = {"url": origin + "/mcp", "headers": {"Authorization": "Bearer " + key}}
                async with connect(config, verify) as (session, _):
                    reply = await session.call_tool(mcp_server.tool_name(command), args)
                    assert not reply.isError, command
                    return json.loads(reply.content[0].text)

            def execute(verb, args):
                command = "library-installer." + verb
                proof = {}
                if command == DEPLOY_ASSETS:
                    issued = client.post("/api/elevated", json={"purpose": command, "password": password})
                    proof["ticket"] = issued.raise_for_status().json()["ticket"]
                if surface == "mcp":
                    return asyncio.run(mcp(command, {**args, **proof}))
                if surface == "http":
                    payload = {"command": command, "args": args, **proof}
                    row = client.post("/api/execute", json=payload).raise_for_status().json()
                    assert row["ok"], (verb, row.get("error"))
                    return row["result"]
                flags = []
                for name, values in args.items():
                    for value in values if isinstance(values, list) else [values]:
                        flags.extend(["--" + name, value])
                row = _invoke(root, "library-installer", verb, *flags, **proof)
                assert row["exit"] == 0, (verb, row.get("code"))
                return row

            transfer = execute("fetch-assets", {"library": NAME, "version": VERSION, "only": ["prices"]})
            assert transfer["verified"] and transfer["fetched"] == 1 and calls == ["/prices.csv"]
            calls.clear()
            files.clear()
            dest = Path(transfer["dest"])
            assert dest.is_relative_to(workspace) and not (dest / "totals").exists()
            check = execute("verify-assets", {"plan": material, "dest": str(dest)})
            assert check["verified"] and check["digest_checked"] == 1 and check["link_files"] == 2
            assert not blob_store.list_assets(data)
            args = {"plan": material, "fetched-dir": str(dest)}
            result = execute("deploy-assets", args)
            assert result["network_downloads"] == 0 and not result["unverified"]
            assert not calls and len(blob_store.list_assets(data)) == 3
            assert reference(result) == reference(document)
            assert {row["id"]: row["mode"] for row in result["installed"]} == {
                "prices": "hardlink", "regions": "hardlink", RUNTIME: "hardlink"}
            for item, source in zip(document["entries"], (dest / "prices/prices.csv", local, runtime), strict=True):
                assert (data / "assets/blobs" / item["sha256"]).samefile(source)
                assert source.read_bytes() == asset_bytes(item["id"])
            assert plan.load_plan(material) == document
            receipt, = [r for r in ReceiptStore(data).list() if r["command"] == DEPLOY_ASSETS]
            assert receipt["state"] == "succeeded" and receipt["executor"]["account"] == "supplier"
            assert receipt["plan_id"] == document["plan_id"]
            assert receipt["plan_sha256"] == reference(document)["content_sha256"]
            assert {item["id"] for item in receipt["artifacts"]} == {"prices", "regions", RUNTIME}
            assert str(dest) not in json.dumps(receipt, ensure_ascii=False)
            reused = execute("deploy-assets", args)
            assert not calls and not reused["installed"] and len(reused["skipped"]) == 3
            record_property("offline_selection", json.dumps({
                "surface": surface, "reference": reference(document), "receipt": receipt["receipt_id"],
                "artifacts": receipt["artifacts"], "prefetched": transfer["fetched"],
                "verified_downloads": check["digest_checked"], "reused": len(reused["skipped"]),
                "requests_after_fetch": len(calls), "network_downloads": result["network_downloads"],
            }))


@pytest.mark.parametrize("change,code", [
    ("missing", "asset_source_missing"), ("different", "asset_mismatch"),
    ("missing-runtime", "asset_source_missing"), ("damaged-runtime", "asset_mismatch"),
    ("wrong-user", "asset_path_denied"), ("reader", "permission_denied"),
    ("retired", "asset_path_denied"), ("stale", "asset_plan_changed"),
    ("removed", "asset_plan_changed"), ("library", "library_not_installed"),
    ("budget", "asset_over_budget"), ("digest", "asset_plan_changed"),
    ("local-only", "invalid_argument"),
])
def test_subset_cannot_fall_back_or_register_part_of_the_selection(tmp_path, local_mirror, change, code):
    url, _, calls = local_mirror
    data, account, folder = _installed(tmp_path, url, layout="local" if change == "local-only" else "mixed")
    root = data.parent
    accounts = Accounts(data, root / "secrets")
    document, material = _selected(root, accounts)
    options = {"expected_plan": reference(document)}
    target = folder / "prices/prices.csv"
    if change == "missing":
        target.unlink()
    elif change == "different":
        target.write_bytes(b"!" * len(FILES["prices"]))
    elif change == "missing-runtime":
        (folder.parent / FILENAME).unlink()
    elif change == "damaged-runtime":
        with (folder.parent / FILENAME).open("r+b") as stream:
            stream.write(b"!")
    elif change == "wrong-user":
        account, = accounts.list(only="owner")
    elif change == "reader":
        account, = accounts.list(only="reader")
    elif change == "retired":
        account = {**account, "created_at": "older-account"}
    elif change in ("stale", "removed"):
        copy = folder / "selection.json"
        copy.write_bytes(Path(material).read_bytes())
        if change == "stale":
            edit = deepcopy(document)
            edit["entries"][1]["sources"][0]["path"] = "changed.csv"
            saved.edit_plan(data, Path(material), edit, document)
        else:
            assert plan.remove_plan(data, document["plan_id"])
        material = str(copy)
    elif change == "library":
        uninstall_library(data, NAME, VERSION)
    elif change == "budget":
        options["budget_bytes"] = SIZE + len(FILES["prices"]) + len(FILES["regions"]) - 1
    elif change == "digest":
        options["expected_plan"]["content_sha256"] = "0" * 64
    for dry in (True, False):
        with pytest.raises(LibraryError) as failure:
            deploy_assets(data, account=account, plan=material, fetched_dir=folder, dry_run=dry, **options)
        assert failure.value.code == code
        assert not calls and not blob_store.list_assets(data)
        assert not (data / "assets/blobs").exists()


@pytest.mark.parametrize("change", ["use", "swap", "omit", "generic"])
def test_offline_approval_binds_selection_and_directory(site, tmp_path, change, record_property):
    accounts, client, register = site
    actor, headers = register("supplier")
    _install(tmp_path, "https://example.invalid", union=True)
    original, published = _selected(tmp_path, accounts)
    data = accounts.data_root
    edit = deepcopy(original)
    edit["entries"][1]["sources"][0]["path"] = "现有/新版.csv"
    document = saved.edit_plan(data, Path(published), edit, original)
    assert document["content_sha256"] != document["plan_id"] == original["plan_id"]
    base = Accounts.workspace_directory(data, actor["username"])
    for path, name in (("预取/prices/prices.csv", "prices"), ("other/prices/prices.csv", "prices"),
                       ("现有/新版.csv", "regions"), (FILENAME, RUNTIME)):
        source = base / path
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(asset_bytes(name))
    material = client.post("/api/plans", headers=headers, json={"document": document}).raise_for_status().json()
    args = {"plan": material["path"], "fetched-dir": str(base / "预取")}
    body = {"command": DEPLOY_ASSETS, "args": args, "request_id": "a" * 32, "plan_ref": reference(document)}
    for folder in (None, "", 32, ".", str(tmp_path), str(base / ".." / "outside")):
        bad = {**body, "args": {**args, "fetched-dir": folder}}
        assert client.post("/api/tasks", headers=headers, json=bad).status_code == 400
    assert not lookup(client, headers)
    signed = approve(site, body, headers)
    if change == "swap":
        signed["args"]["fetched-dir"] = str(base / "other")
    elif change == "omit":
        del signed["args"]["fetched-dir"]
    elif change == "generic":
        signed["ticket"] = accounts.issue_elevated("supplier", DEPLOY_ASSETS)["token"]
    first = submit(client, headers, signed)
    final = _wait(client, headers, first["task_id"], timeout=20)
    if change != "use":
        assert final["state"] == "failed" and final["error"]["code"] == "ticket_binding_mismatch"
        assert not blob_store.list_assets(data) and not any(row["used_at"] for row in accounts.list_elevated("supplier"))
        return
    assert final["state"] == "succeeded" and final["result"]["network_downloads"] == 0
    assert len(final["result"]["installed"]) == 3 and final["plan_ref"] == reference(document)
    assert reference(final["result"]) == reference(document)
    assert (base / FILENAME).samefile(data / "assets/blobs" / document["entries"][2]["sha256"])
    assert (base / "现有/新版.csv").samefile(data / "assets/blobs" / document["entries"][1]["sha256"])
    assert (base / "预取/prices/prices.csv").samefile(data / "assets/blobs" / document["entries"][0]["sha256"])
    assert not (base / "other/prices/prices.csv").samefile(data / "assets/blobs" / document["entries"][0]["sha256"])
    assert submit(client, headers, signed) == final and lookup(client, headers) == [final]
    changed = {**signed, "args": {**args, "fetched-dir": str(base / "other")}}
    assert client.post("/api/tasks", headers=headers, json=changed).status_code == 409
    assert str(base / "预取") not in json.dumps(final, ensure_ascii=False)
    record_property("approved_offline_deployment", json.dumps({
        "request": final["request_sha256"], "task": final["task_id"], "receipt": final["receipt_id"],
        "selection": final["plan_ref"], "network_downloads": final["result"]["network_downloads"],
    }))


def test_selected_offline_deployment_still_requires_independent_approval(tmp_path):
    data, _, folder = _installed(tmp_path, "https://example.invalid")
    root = data.parent
    accounts = Accounts(data, root / "secrets")
    _, material = _selected(root, accounts)
    admin = accounts.issue_mcp_key("supplier")["key"]
    reader = accounts.issue_mcp_key("reader")["key"]
    args = {"plan": material, "fetched-dir": str(folder)}
    dispatch = mcp_server.dispatch_tool
    assert dispatch(root, reader, DEPLOY_ASSETS, args)["error"]["code"] == "permission_denied"
    assert dispatch(root, admin, DEPLOY_ASSETS, args)["error"]["code"] == "ticket_required"
    wrong = accounts.issue_elevated("owner", purpose=DEPLOY_ASSETS)["token"]
    failed = dispatch(root, admin, DEPLOY_ASSETS, {**args, "ticket": wrong})
    assert failed["error"]["code"] == "ticket_binding_mismatch"
    assert not blob_store.list_assets(data)
    approved = {**args, "ticket": accounts.issue_elevated("supplier", purpose=DEPLOY_ASSETS)["token"]}
    result = dispatch(root, admin, DEPLOY_ASSETS, approved)
    assert len(result["installed"]) == 3 and result["network_downloads"] == 0
    retry = dispatch(root, admin, DEPLOY_ASSETS, approved)
    assert mcp_server.payload_is_error(retry, command_id=DEPLOY_ASSETS)
    assert len(blob_store.list_assets(data)) == 3
