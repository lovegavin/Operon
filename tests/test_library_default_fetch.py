"""Account-local downloads and deployment per docs/protocol/asset-library.md."""

from contextlib import ExitStack
from pathlib import Path
import socket
import ssl

import httpx
import pytest

from operonsi import mcp_server
from operonsi.accounts import Accounts
from operonsi.assets import blob_store
from src.web.v0 import create_app
from sales_library import RUNTIME, asset_bytes
from scripts.build_operator_runtime import FILENAME
from test_asset_install_cli import local_mirror
from test_library_acquisition import _entry, _save
from test_library_supply_routes import _installed, _invoke
from test_selected_library_assets import FILES, NAME, VERSION
from test_studio_analysis_live import _serve_studio


PREFIX = "library-installer."
DEPLOY = PREFIX + "deploy-assets"
ARGS = {"library": NAME, "version": VERSION}


@pytest.mark.parametrize("surface", ["cli", "http", "mcp"])
def test_default_download_preview_verify_status_then_offline_deploy(
        tmp_path, local_mirror, surface, record_property):
    base, files, calls = local_mirror
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items()})
    data, _, _ = _installed(tmp_path, base)
    root = data.parent
    accounts = Accounts(data, root / "secrets")
    user = "second"
    created = accounts.create(user, "admin")
    password = created["password"]
    workspace = Accounts.workspace_directory(data, user, created_at=created["account"]["created_at"])
    base_dir = workspace / "asset-files"
    local = workspace / "现有/regions.csv"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(FILES["regions"])
    (workspace / FILENAME).write_bytes(asset_bytes(RUNTIME))

    with ExitStack() as stack:
        if surface == "cli":
            assert _invoke(root, "login", "--user", user, "--password-stdin", stdin=password + "\n")["logged_in"]

            def execute(verb, **extra):
                args = []
                for key, value in {**ARGS, **extra}.items():
                    args.append("--" + key)
                    if value is not True:
                        args.append(str(value))
                ticket = None
                if verb == "deploy-assets":
                    ticket = _invoke(root, "elevated", "issue", "--purpose", DEPLOY, "--password-stdin",
                                     stdin=password + "\n")["token"]
                row = _invoke(root, "library-installer", verb, *args, ticket=ticket)
                assert row["exit"] == 0, (verb, row.get("code"))
                return row

        elif surface == "http":
            tls = tmp_path / "tls"
            sock = stack.enter_context(socket.socket())
            sock.bind(("127.0.0.1", 0))
            origin = f"https://127.0.0.1:{sock.getsockname()[1]}"
            stack.enter_context(_serve_studio(create_app(root), sock, ssl_certfile=str(tls / "server.pem"),
                                              ssl_keyfile=str(tls / "server.key")))
            ctx = ssl.create_default_context(cafile=str(tls / "ca.pem"))
            client = stack.enter_context(httpx.Client(base_url=origin, verify=ctx, timeout=30, trust_env=False))
            auth = client.post("/api/auth/login", json={"account": user, "password": password})
            client.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]

            def execute(verb, **extra):
                payload = {"command": PREFIX + verb, "args": {**ARGS, **extra}}
                if verb == "deploy-assets":
                    issued = client.post("/api/elevated", json={"purpose": DEPLOY, "password": password})
                    payload["ticket"] = issued.raise_for_status().json()["ticket"]
                row = client.post("/api/execute", json=payload).raise_for_status().json()
                assert row["ok"], (verb, (row.get("error") or {}).get("code"))
                return row["result"]

        else:
            key = accounts.issue_mcp_key(user)["key"]

            def execute(verb, **extra):
                payload = {**ARGS, **extra}
                if verb == "deploy-assets":
                    payload["ticket"] = accounts.issue_elevated(user, purpose=DEPLOY)["token"]
                row = mcp_server.dispatch_tool(root, key, PREFIX + verb, payload)
                assert not row.get("error"), (verb, (row.get("error") or {}).get("code"))
                return row

        preview = execute("fetch-assets", **{"dry-run": True})
        expected = base_dir / preview["plan_id"]
        assert preview["dry_run"] and Path(preview["dest"]) == expected
        assert not calls and not base_dir.exists() and not (data / "asset-files").exists()
        result = execute("fetch-assets")
        assert result["verified"] and Path(result["dest"]) == expected
        assert sorted(calls) == ["/prices.csv", "/totals.csv"]
        calls.clear()
        files.clear()
        checked = execute("verify-assets")
        status = execute("fetch-status")
        assert checked["verified"] and status["files_verified"] == 2
        assert checked["dest"] == status["dest"] == result["dest"]
        linked = execute("deploy-assets", **{"fetched-dir": result["dest"]})
        assert linked["network_downloads"] == 0 and len(linked["installed"]) == len(FILES) + 1 and not calls
        assert len(blob_store.list_assets(data)) == len(FILES) + 1
        record_property("verified_files", status["files_verified"])
        record_property("offline_installed", len(linked["installed"]))
        record_property("offline_calls", len(calls))


def test_default_directory_follows_administrator_identity_and_recreation(tmp_path, local_mirror):
    base, files, calls = local_mirror
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items()})
    data, first, _ = _installed(tmp_path, base)
    root = data.parent
    accounts = Accounts(data, root / "secrets")
    second = accounts.create("second", "admin")["account"]

    def fetch(actor):
        user = actor["username"]
        key = accounts.issue_mcp_key(user)["key"]
        workspace = Accounts.workspace_directory(data, user, created_at=actor["created_at"])
        before = mcp_server.dispatch_tool(root, key, PREFIX + "fetch-status", {})
        expected = workspace / "asset-files" / before["plan_id"]
        assert before["files_done"] == 0 and Path(before["dest"]) == expected and not expected.exists()
        calls.clear()
        row = mcp_server.dispatch_tool(root, key, PREFIX + "fetch-assets", {})
        assert row["verified"] and Path(row["dest"]) == expected and len(calls) == 2
        return expected, key

    supplier, _ = fetch(first)
    other, key = fetch(second)
    assert supplier != other
    calls.clear()
    request = {**ARGS, "fetched-dir": str(supplier), "ticket": accounts.issue_elevated("second", DEPLOY)["token"]}
    assert mcp_server.dispatch_tool(root, key, DEPLOY, request)["error"]["code"] == "asset_path_denied"
    assert not (data / "assets/store.json").exists() and not calls
    accounts.delete("second")
    replacement = accounts.create("second", "admin")["account"]
    new, _ = fetch(replacement)
    assert new not in (other, supplier) and replacement["created_at"] != second["created_at"]
    assert all((directory / "prices/prices.csv").read_bytes() == FILES["prices"]
               for directory in (new, supplier, other))


@pytest.mark.parametrize("linked", ["base", "selection"])
def test_default_directory_rejects_links_and_preserves_explicit_and_plan_destinations(
        tmp_path, local_mirror, linked):
    base, files, calls = local_mirror
    data, _, _ = _installed(tmp_path, base)
    root = data.parent
    accounts = Accounts(data, root / "secrets")
    key = accounts.issue_mcp_key("supplier")["key"]
    folder = Accounts.workspace_directory(data, "supplier") / "asset-files"
    if linked == "selection":
        before = mcp_server.dispatch_tool(root, key, PREFIX + "fetch-status", ARGS)
        folder.mkdir()
        folder = folder / before["plan_id"]
    external = tmp_path / "outside"
    external.mkdir()
    try:
        folder.symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable")
    for verb in ("fetch-assets", "verify-assets", "fetch-status"):
        row = mcp_server.dispatch_tool(root, key, PREFIX + verb, ARGS)
        assert row["error"]["code"] == "asset_path_denied"
    assert not calls and not list(external.iterdir())
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items()})
    explicit = {**ARGS, "dest": str(tmp_path / "explicit")}
    path, _ = _save(tmp_path, _entry("rates", ("/prices.csv", FILES["prices"]), base=base))
    for options, destination in ((explicit, explicit["dest"]), ({"plan": str(path)}, str(data / "asset-files"))):
        for verb in ("fetch-assets", "verify-assets", "fetch-status"):
            row = mcp_server.dispatch_tool(root, key, PREFIX + verb, options)
            assert row["dest"] == destination and row.get("verified", True)
    assert not list(external.iterdir())
