"""A library deployment must supply the selected files per docs/protocol/asset-library.md."""

import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from types import SimpleNamespace

import httpx
import pytest

from operonsi.accounts import Accounts
from operonsi.assets import blob_store, plan
from operonsi.assets.install import load_readiness
from operonsi.assets.store import AssetStore
from operonsi.libraries import (LibraryError, deploy_assets, fetch_library_assets,
                              fetch_status, install_library, verify_library_assets)
from library_fixtures import legacy_wheel
from sales_library import RUNTIME, asset_bytes, measured_sales_wheel
from scripts.build_operator_runtime import FILENAME, SIZE
from src.web.v0 import create_app
from test_asset_install_cli import local_mirror
from test_selected_library_assets import FILES, NAME, VERSION, _approved, _source, _write
from test_studio_analysis_live import _serve_studio
from test_supplied_library_live import _execute, approved_supply


ASSET_COUNT = len(FILES) + 1
ASSET_BYTES = SIZE + sum(map(len, FILES.values()))
ALL = ["count", "empty", "total"]
LIBRARY = ("--library", NAME, "--version", VERSION)
ROOT = Path(__file__).resolve().parents[1]


def _package(tmp_path, url, layout):
    source = tmp_path / "source"
    _source(source, url, separate=layout in ("nested", "suffix"), union=layout in ("https", "mixed"))
    for path in list(source.rglob("*asset-plan.json")):
        doc = plan.load_plan(path)
        if layout in ("nested", "https", "suffix"):
            for entry in doc["entries"]:
                if entry["id"] == "regions":
                    entry["sources"] = [{"kind": "https", "url": url + "/regions.csv"}]
            if layout == "nested":
                path.unlink()
                path = path.parent / path.name.split(".")[0] / "asset-plan.json"
                path.parent.mkdir()
            _write(path, doc["source"], doc["entries"], **({"operators": doc["operators"]} if "operators" in doc else {}))
    return measured_sales_wheel(source) if layout == "nested" else legacy_wheel(source)


def _invoke(root, *args, stdin="", ticket=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_") or k == "OPERONSI_ASSET_CA_BUNDLE"}
    if ticket:
        env["OPERONSI_TICKET"] = ticket
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "operonsi.entry",
                           "--root", str(root), "--json", *args], cwd=ROOT, env=env,
                          input=stdin.encode(), capture_output=True, timeout=30)
    if proc.stdout.strip():
        return {"exit": proc.returncode, **json.loads(proc.stdout)}
    return {"exit": proc.returncode, "code": json.loads(proc.stderr)["error"]["code"]}


def _report(row):
    keys = ("exit", "code", "dry_run", "network_downloads", "link_files", "fetched", "files_total",
            "verified", "bytes_installed", "bytes_skipped", "done")
    result = {key: row[key] for key in keys if key in row}
    for key in ("installed", "skipped", "entries"):
        values = row.get(key)
        if isinstance(values, list):
            result[key] = {e["id"]: e.get("code") or e.get("mode") or e.get("action") for e in values}
    return result


@pytest.fixture
def route(tmp_path, local_mirror, request, record_property):
    layout = request.param
    url, files, calls = local_mirror
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items()})
    root = tmp_path / "root"
    data = root / "data"
    password = "Synthetic-Supplier-1234"
    accounts = Accounts(data, root / "secrets")
    accounts.create("owner", "owner")
    accounts.create("supplier", "admin", password=password)
    stages = []
    record_property("layout", layout)

    def cli(*args, **kwargs):
        return _invoke(root, *args, **kwargs)

    def run(verb, *args):
        ticket = None
        if verb in ("install", "deploy-assets"):
            proof = cli("elevated", "issue", "--purpose", "library-installer." + verb,
                        "--password-stdin", stdin=password + "\n")
            ticket = proof["token"]
        row = cli("library-installer", verb, *args, ticket=ticket)
        return row

    assert cli("login", "--user", "supplier", "--password-stdin", stdin=password + "\n")["logged_in"]
    package = _package(tmp_path, url, layout)
    assert run("install", "--file", package)["version"] == VERSION
    selection = cli("asset", "resolve", *LIBRARY, "--operators", ",".join(ALL), "--save")
    document = selection["receipt"]["detail"]["plan"]
    ref = _approved(document)
    assert sorted(document["operators"]) == [f"{NAME}@{VERSION}:{op}" for op in ALL]
    assert len(document["entries"]) == ASSET_COUNT
    saved = plan.plan_path(data, ref["plan_id"])
    assert plan.load_plan(saved) == document
    workspace = Accounts.workspace_directory(data, "supplier")
    source_paths = []
    for entry in document["entries"]:
        for source in entry["sources"]:
            if source["kind"] == "local":
                path = workspace / source["path"]
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(asset_bytes(entry["id"]))
                source_paths.append(path)
    assert not calls

    def observe(action, reply):
        verify = cli("analysis", "verify-assets", "--plan-id", ref["plan_id"], "--content-sha256", ref["content_sha256"])
        provided = {}
        for item in document["source"]["files"]:
            output = io.BytesIO()
            try:
                blob_store.supply(data, item["selector"], output)
            except blob_store.BlobStoreError as exc:
                provided[item["id"]] = exc.code
            else:
                assert output.getvalue() == asset_bytes(item["id"])
                provided[item["id"]] = "verified"
        count = verify["verified_count"]
        assert count == list(provided.values()).count("verified")
        resources = list(AssetStore(data / "assets").load_index()["entries"].values())
        cache = load_readiness(data / "assets", reply["plan_id"]) if reply.get("plan_id") else None
        stages.append({"action": action, "response": _report(reply), "calls": sorted(calls),
                       "supplied": provided, "verified": count, "cache_ready": (cache or {}).get("ready"),
                       "resources": sorted(item["id"] for item in resources)})
        calls.clear()
        return count

    def approve():
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
            with _serve_studio(create_app(root), sock), httpx.Client(base_url=origin, trust_env=False, timeout=30) as admin:
                auth = admin.post("/api/auth/login", json={"account": "supplier", "password": password})
                admin.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]
                material = admin.post("/api/plans", json={"document": document}).raise_for_status().json()
                task = approved_supply(admin, material["path"], document, password)
                assert task["state"] == "succeeded", (task.get("error") or {}).get("code")
                assert _execute(admin, "analysis.verify-assets", **ref)["verified_count"] == ASSET_COUNT
                return task["result"]

    try:
        yield SimpleNamespace(run=run, observe=observe, approve=approve, sources=source_paths, calls=calls,
                              layout=layout, saved=str(saved), stages=stages, data=data, document=document,
                              destination=workspace / "预下载 文件", workspace=workspace, files=files)
    finally:
        record_property("supply_stages", json.dumps(stages))
        cli("logout")


def _check_result(row, route):
    assert row["exit"] == 0 and row["store_kind"] == "root_files"
    assert row["library"] == NAME and row["library_version"] == VERSION
    assert row["store"] == str(route.data / "assets") and row["plan_path"] is None
    assert not row["unverified"]
    assert not (route.data / "assets/index.json").exists()


@pytest.mark.parametrize("route", ["https", "mixed", "nested", "suffix", "local"], indirect=True)
def test_direct_library_needs_approval_only_for_network_and_reuses_installed_files(route):
    preview = route.run("deploy-assets", *LIBRARY, "--dry-run")
    assert route.observe("preview", preview) == 0
    _check_result(preview, route)
    assert preview["network_downloads"] == ASSET_COUNT - len(route.sources)
    assert {row["id"]: row["sha256"] for row in preview["entries"]} == {
        row["id"]: row["sha256"] for row in route.document["entries"]}
    first = route.run("deploy-assets", *LIBRARY)
    count = route.observe("deploy", first)
    if route.layout == "local":
        _check_result(first, route)
        assert count == ASSET_COUNT and first["network_downloads"] == 0
        assert len(first["installed"]) == ASSET_COUNT
        for item in route.document["entries"]:
            assert (route.data / "assets/blobs" / item["sha256"]).samefile(route.workspace / item["sources"][0]["path"])
    else:
        assert count == 0 and first["code"] == "permission_denied"
        assert not (route.data / "assets/store.json").exists()
    assert all(not stage["calls"] and not stage["resources"] for stage in route.stages)
    approved = route.approve()
    assert route.observe("approval", approved) == ASSET_COUNT
    assert approved["network_downloads"] == ASSET_COUNT - len(route.sources)
    for source in route.sources:
        source.unlink()
    again = route.run("deploy-assets", *LIBRARY, "--budget-bytes", "0")
    assert route.observe("repeat", again) == ASSET_COUNT
    _check_result(again, route)
    assert not again["installed"] and len(again["skipped"]) == ASSET_COUNT
    assert not route.stages[-1]["calls"] and again["plan_id"] == preview["plan_id"]


@pytest.mark.parametrize("route", ["https", "mixed", "nested", "suffix"], indirect=True)
def test_library_prefetch_verify_and_link_without_redownload(route):
    args = (*LIBRARY, "--dest", route.destination)
    count = ASSET_COUNT - len(route.sources)
    status = route.run("fetch-status", *args)
    assert status["files_expected"] == count and status["files_done"] == 0
    before = route.run("verify-assets", *args)
    assert before["exit"] == 4 and before["counts"]["missing"] == count
    preview = route.run("fetch-assets", *args, "--dry-run")
    assert route.observe("fetch-preview", preview) == 0 and not route.stages[-1]["calls"]
    assert preview["files_pending"] == count and not route.destination.exists()
    fetch = route.run("fetch-assets", *args)
    assert route.observe("fetch", fetch) == 0
    assert fetch["exit"] == 0 and fetch["fetched"] == count and fetch["verified"]
    assert len(route.stages[-1]["calls"]) == count
    checked = route.run("verify-assets", *args)
    assert route.observe("verify-fetched", checked) == 0
    assert checked["exit"] == 0 and checked["verified"] and checked["digest_checked"] == count
    status = route.run("fetch-status", *args)
    assert status["files_done"] == status["files_verified"] == count
    flags = (*LIBRARY, "--fetched-dir", route.destination, "--mode", "link")
    preview = route.run("deploy-assets", *flags, "--dry-run")
    assert route.observe("preview", preview) == 0 and preview["network_downloads"] == 0
    first = route.run("deploy-assets", *flags, "--budget-bytes", str(ASSET_BYTES))
    assert route.observe("deploy", first) == ASSET_COUNT
    _check_result(first, route)
    assert first["plan_id"] == preview["plan_id"] == checked["plan_id"] == fetch["plan_id"] == status["plan_id"]
    assert first["network_downloads"] == 0 and first["bytes_installed"] == ASSET_BYTES
    assert len(first["installed"]) == ASSET_COUNT and all(row["mode"] == "hardlink" for row in first["installed"])
    for entry in route.document["entries"]:
        name = FILENAME if entry["id"] == RUNTIME else entry["id"] + ".csv"
        path = next((source for source in route.sources if source.name == name),
                    route.destination / entry["id"] / name)
        assert (route.data / "assets/blobs" / entry["sha256"]).samefile(path)
        path.unlink()
    again = route.run("deploy-assets", *flags, "--budget-bytes", "0")
    assert route.observe("repeat", again) == ASSET_COUNT and len(again["skipped"]) == ASSET_COUNT
    approved = route.approve()
    assert route.observe("approval", approved) == ASSET_COUNT
    assert not approved["installed"] and approved["network_downloads"] == 0
    assert len(approved["skipped"]) == ASSET_COUNT
    assert all(not stage["resources"] and (stage["action"] == "fetch" or not stage["calls"])
               for stage in route.stages)


@pytest.mark.parametrize("route", ["local", "mixed"], indirect=True)
def test_budget_cannot_turn_missing_files_into_success(route):
    flags = list(LIBRARY)
    if route.layout == "mixed":
        fetch = route.run("fetch-assets", *LIBRARY, "--dest", route.destination)
        assert route.observe("fetch", fetch) == 0 and fetch["verified"]
        flags += ["--fetched-dir", route.destination]
    for limit in (("--budget-bytes", "0"), ("--budget-bytes", "16"), ("--max-bytes", "1")):
        result = route.run("deploy-assets", *flags, *limit)
        assert route.observe("limited", result) == 0
        assert result["exit"] != 0 and result["code"] == "asset_over_budget"
        assert not route.stages[-1]["resources"] and not route.stages[-1]["calls"]
        assert not (route.data / "assets/store.json").exists()


@pytest.mark.parametrize("route", ["https", "mixed", "nested", "suffix", "local"], indirect=True)
def test_saved_full_selection_with_bound_approval_is_readable_and_reusable(route):
    preview = route.run("deploy-assets", "--plan", route.saved, "--dry-run")
    assert route.observe("saved-preview", preview) == 0
    assert preview["exit"] == 0 and preview["network_downloads"] == ASSET_COUNT - len(route.sources)
    direct = route.run("deploy-assets", "--plan", route.saved)
    verified = route.observe("saved-cli", direct)
    assert verified == (ASSET_COUNT if route.layout == "local" else 0)
    if route.layout != "local":
        assert direct.get("code") == "permission_denied" and not route.stages[-1]["calls"]
    supplied = route.approve()
    assert route.observe("saved-approved", supplied) == ASSET_COUNT
    assert supplied["network_downloads"] == ASSET_COUNT - len(route.sources)
    for path in route.sources:
        path.unlink()
    replay = route.run("deploy-assets", "--plan", route.saved, "--budget-bytes", "0")
    assert route.observe("saved-existing", replay) == ASSET_COUNT
    assert replay["exit"] == 0 and not replay["installed"] and not route.stages[-1]["calls"]


def _installed(tmp_path, url, *, layout="mixed", change=None):
    data = tmp_path / "root/data"
    accounts = Accounts(data, tmp_path / "root/secrets")
    accounts.create("owner", "owner")
    account = accounts.create("supplier", "admin")["account"]
    if change is None:
        wheel = _package(tmp_path, url, layout)
    else:
        folder = tmp_path / "source"
        _source(folder, url, separate=False, union=True)
        path = folder / "asset-plan.json"
        document = plan.load_plan(path)
        change(document)
        _write(path, document["source"], document["entries"], operators=document["operators"])
        wheel = legacy_wheel(folder)
    install_library(data, wheel)
    workspace = Accounts.workspace_directory(data, "supplier")
    local = workspace / "现有/regions.csv"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(FILES["regions"])
    (workspace / FILENAME).write_bytes(asset_bytes(RUNTIME))
    directory = workspace / "verified"
    for name in ("prices", "totals"):
        target = directory / name / (name + ".csv")
        target.parent.mkdir(parents=True)
        target.write_bytes(FILES[name])
    return data, account, directory


@pytest.mark.parametrize("defect,reason", [
    ("missing", "asset_source_missing"), ("corrupt", "asset_mismatch"), ("wrong-type", "asset_mismatch"),
    ("other-user", "asset_path_denied"), ("outside", "asset_path_denied"), ("alias", "asset_path_denied"),
    ("linked-file", "asset_path_denied"), ("not-admin", "permission_denied"),
    ("other-account", "asset_path_denied"), ("retired", "asset_path_denied"),
    ("copy", "invalid_argument"), ("override-store", "invalid_argument"), ("force", "invalid_argument"),
    ("bound", "asset_plan_changed"), ("local-only", "invalid_argument")])
def test_prefetched_batch_revalidates_ownership_bytes_type_and_options(tmp_path, defect, reason):
    def change(document):
        document["entries"][0]["sources"][0]["url"] = "https://example.invalid/prices.txt"

    data, account, directory = _installed(tmp_path, "https://example.invalid",
        layout="local" if defect == "local-only" else "mixed", change=change if defect == "wrong-type" else None)
    extra = {}
    target = directory / "prices/prices.csv"
    if defect == "missing":
        target.unlink()
    elif defect == "corrupt":
        target.write_bytes(b"?" * len(FILES["prices"]))
    elif defect == "wrong-type":
        target.rename(target.with_suffix(".txt"))
    elif defect in ("outside", "other-user"):
        base = tmp_path if defect == "outside" else Accounts.workspace_directory(data, "owner")
        base.mkdir(exist_ok=True, parents=True)
        directory = directory.rename(base / "files")
    elif defect in ("alias", "linked-file"):
        path = directory if defect == "alias" else target
        original = path.rename(path.with_name("original"))
        try:
            path.symlink_to(original, target_is_directory=defect == "alias")
        except OSError:
            pytest.skip("Workspace links unavailable on this platform")
    elif defect == "not-admin":
        account = {**account, "role": "agent"}
    elif defect == "other-account":
        accounts = Accounts(data, data.parent / "secrets")
        account = accounts.create("admin2", "admin")["account"]
    elif defect == "retired":
        account = {**account, "created_at": "previous-generation"}
    elif defect == "copy":
        extra = {"mode": "copy"}
    elif defect == "override-store":
        extra = {"store": tmp_path / "other"}
    elif defect == "force":
        extra = {"force": True}
    elif defect == "bound":
        extra = {"expected_plan": {"plan_id": "0" * 64, "content_sha256": "0" * 64}}
    for dry in (True, False):
        with pytest.raises(LibraryError) as denied:
            deploy_assets(data, library=NAME, account=account, fetched_dir=directory, dry_run=dry, **extra)
        assert denied.value.code == reason
        assert not (data / "assets/store.json").exists() and not (data / "assets/index.json").exists()
        assert not (data / "assets/blobs").exists()
    assert not plan._plan_files(data)


def test_same_digest_rechecks_each_prefetched_name_and_counts_bytes_once(tmp_path, monkeypatch):
    monkeypatch.setitem(FILES, "totals", FILES["prices"])
    data, account, directory = _installed(tmp_path, "https://example.invalid")
    options = {"account": account, "library": NAME, "fetched_dir": directory,
               "budget_bytes": SIZE + len(FILES["prices"]) + len(FILES["regions"])}
    duplicate = directory / "totals/totals.csv"
    duplicate.write_bytes(b"!" * len(FILES["totals"]))
    with pytest.raises(LibraryError) as damaged:
        deploy_assets(data, **options)
    assert damaged.value.code == "asset_mismatch" and not (data / "assets/store.json").exists()
    duplicate.write_bytes(FILES["totals"])
    result = deploy_assets(data, **options)
    assert result["bytes_installed"] == options["budget_bytes"]
    assert len(result["installed"]) == 3 and len(result["skipped"]) == 1
    assert len(blob_store.list_assets(data)) == 3 and not plan._plan_files(data)


def test_prefetch_only_follows_installed_sources_and_verifies_complete_downloads(tmp_path, local_mirror):
    url, files, calls = local_mirror
    data, account, _ = _installed(tmp_path, url)
    directory = Accounts.workspace_directory(data, "supplier") / "mirror"
    args = {"library": NAME, "version": VERSION, "dest": directory}

    def redirect(server):
        server.send_response(302)
        server.send_header("Location", url + "/other.csv")
        server.end_headers()

    files.update({"/prices.csv": redirect, "/other.csv": FILES["prices"], "/totals.csv": FILES["totals"]})
    denied = fetch_library_assets(data, **args, only=["prices"])
    assert calls == ["/prices.csv"] and not denied["done"] and denied["failed"] == 1
    assert not (directory / "prices/prices.csv").exists()
    files["/prices.csv"] = b"?" * len(FILES["prices"])
    calls.clear()
    failed = fetch_library_assets(data, **args)
    assert sorted(calls) == ["/prices.csv", "/totals.csv"] and failed["failed"] == failed["fetched"] == 1
    assert not failed["verified"] and not verify_library_assets(data, **args)["verified"]
    assert not (data / "assets/store.json").exists()
    files["/prices.csv"] = FILES["prices"]
    calls.clear()
    success = fetch_library_assets(data, **args)
    assert calls == ["/prices.csv"] and success["verified"] and success["fetched"] == 1
    assert fetch_status(data, **args)["files_verified"] == 2
    assert verify_library_assets(data, **args)["verified"]
    assert not (data / "assets/store.json").exists() and not plan._plan_files(data)
    calls.clear()
    linked = deploy_assets(data, library=NAME, account=account, fetched_dir=directory)
    assert linked["network_downloads"] == 0 and len(linked["installed"]) == ASSET_COUNT and not calls


def test_malformed_library_or_changed_download_declaration_never_fetches(tmp_path, local_mirror):
    from operonsi.assets import AssetError, library_files
    from operonsi.assets.fetch import fetch_assets
    from operonsi.libraries.installer import library_path
    from operonsi.libraries.package import WHEEL_DIST

    url, _, calls = local_mirror
    data, account, directory = _installed(tmp_path, url)
    original = library_files.installed_selection(data, NAME, VERSION, None, None)
    edited = json.loads(json.dumps(original))
    edited["entries"][0]["sources"][0]["url"] = url + "/changed.csv"
    edited = plan.finalize_plan(edited)
    for document in (edited, library_files.installed_selection(data, NAME, VERSION, ["count"], None)):
        with pytest.raises(AssetError) as refused:
            fetch_assets(document, directory, installed_data=data)
        assert refused.value.code == "asset_plan_changed"
    with pytest.raises(AssetError) as missing_approval:
        fetch_assets(original, directory)
    assert missing_approval.value.code == "permission_denied"
    packaged = library_path(data, NAME, VERSION) / WHEEL_DIST / NAME / "asset-plan.json"
    packaged.write_bytes(packaged.read_bytes() + b" ")
    for operation in (fetch_library_assets, verify_library_assets, fetch_status, deploy_assets):
        extra = {"account": account, "fetched_dir": directory} if operation is deploy_assets else {"dest": directory}
        with pytest.raises(LibraryError) as denied:
            operation(data, library=NAME, version=VERSION, **extra)
        assert denied.value.code == "library_not_installed"
    assert not calls and not (data / "assets/store.json").exists()


@pytest.mark.parametrize("limit,valid", [
    ({"max_bytes": len(FILES["prices"]) - 1}, False),
    ({"min_bytes": len(FILES["prices"]) + 1}, False),
    ({"min_bytes": len(FILES["prices"]) - 1, "max_bytes": len(FILES["prices"]) + 1}, True)])
def test_library_prefetch_and_verification_honor_size_ranges(tmp_path, local_mirror, limit, valid):
    url, files, calls = local_mirror
    raw = files["/prices.csv"] = FILES["prices"]
    source = tmp_path / "source"
    manifest = _source(source, url, separate=False, union=True)
    for operator in manifest["operators"]:
        for asset in operator["assets"]:
            if asset["id"] == "prices":
                selector = asset["selector"]
                selector.pop("min_bytes")
                selector.pop("max_bytes")
                selector.update(limit)
    (source / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    path = source / "asset-plan.json"
    document = plan.load_plan(path)
    for entry in document["entries"]:
        if entry["id"] == "prices":
            entry.pop("size")
    _write(path, document["source"], document["entries"], operators=document["operators"])
    data = tmp_path / "data"
    install_library(data, legacy_wheel(source))
    destination = tmp_path / "downloads"
    target = destination / "prices/prices.csv"
    kwargs = {"library": NAME, "dest": destination}
    result = fetch_library_assets(data, **kwargs, only=["prices"])
    assert calls == ["/prices.csv"] and result["verified"] is valid and target.exists() is valid
    if not valid:
        assert result["transfers"][0]["attempts"][0]["code"] == "asset_size_mismatch"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    checked = verify_library_assets(data, **kwargs)
    row = next(item for item in checked["results"] if item["id"] == "prices")
    assert row["status"] == ("ok" if valid else "size_mismatch")
    status = fetch_status(data, **kwargs)
    assert status["files_verified"] == int(valid) and status["files_failed"] == int(not valid)


def test_only_library_defaults_to_highest_installed_semantic_version(tmp_path):
    from test_selected_library_assets import _install

    for version in ("1.10.0", "1.9.0"):
        _install(tmp_path, "https://example.invalid", version=version)
    data = tmp_path / "data"
    assert fetch_status(data)["library_version"] == "1.10.0"
    assert fetch_status(data, version="1.9.0")["library_version"] == "1.9.0"
    for operation in (fetch_library_assets, verify_library_assets, fetch_status, deploy_assets):
        with pytest.raises(LibraryError) as ambiguous:
            operation(data, library=NAME, plan=tmp_path / "unused")
        assert ambiguous.value.code == "invalid_argument"


def test_mcp_prefetch_is_admin_only_records_identity_and_does_not_grant_deployment(
        tmp_path, local_mirror, record_property):
    from operonsi import mcp_server
    from operonsi.receipts import ReceiptStore

    url, files, calls = local_mirror
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items()})
    data, account, directory = _installed(tmp_path, url)
    root = data.parent
    accounts = Accounts(data, root / "secrets")
    accounts.create("reader", "agent")
    admin = accounts.issue_mcp_key("supplier")["key"]
    reader = accounts.issue_mcp_key("reader")["key"]
    fetch = "library-installer.fetch-assets"
    deploy = "library-installer.deploy-assets"
    args = {"library": NAME, "version": VERSION}
    destination = str(directory.with_name("mcp"))
    selected = {**args, "dest": destination}
    assert mcp_server.dispatch_tool(root, reader, fetch, selected)["error"]["code"] == "permission_denied"
    assert not calls and not Path(destination).exists()
    result = mcp_server.dispatch_tool(root, admin, fetch, selected)
    assert result["verified"] and result["fetched"] == 2 and sorted(calls) == ["/prices.csv", "/totals.csv"]
    assert not (data / "assets/store.json").exists()
    calls.clear()
    receipts = ReceiptStore(data)
    receipt, = [r for r in receipts.list() if r["command"] == fetch and r["state"] == "succeeded"]
    assert receipt["executor"]["account"] == account["username"]
    assert receipt["account_created_at"] == account["created_at"]
    use = {**args, "fetched-dir": destination, "mode": "link"}
    assert mcp_server.dispatch_tool(root, admin, deploy, use)["error"]["code"] == "ticket_required"
    assert mcp_server.dispatch_tool(root, reader, deploy, use)["error"]["code"] == "permission_denied"
    blocked = {**args, "ticket": accounts.issue_elevated("supplier", purpose=deploy)["token"]}
    assert mcp_server.dispatch_tool(root, admin, deploy, blocked)["error"]["code"] == "permission_denied"
    assert not calls and not (data / "assets/store.json").exists()
    approved = {**use, "ticket": accounts.issue_elevated("supplier", purpose=deploy)["token"]}
    result = mcp_server.dispatch_tool(root, admin, deploy, approved)
    assert result["network_downloads"] == 0 and len(result["installed"]) == ASSET_COUNT
    repeated = mcp_server.dispatch_tool(root, admin, deploy, approved)
    assert mcp_server.payload_is_error(repeated, command_id=deploy) and not calls
    records = [r for r in receipts.list() if r["command"] == deploy and r["state"] == "succeeded"]
    assert len(records) == 1 and records[0]["executor"]["account"] == account["username"]
    assert records[0]["account_created_at"] == account["created_at"]
    assert all(key not in str(receipts.list()) for key in [admin, reader, approved["ticket"], blocked["ticket"]])
    for item in result["installed"]:
        output = io.BytesIO()
        blob_store.supply(data, {"sha256": item["sha256"]}, output)
        assert output.getvalue() == asset_bytes(item["id"])
    record_property("mcp_supply", json.dumps({"downloaded": 2, "linked": len(result["installed"]),
                                              "verified_receipts": 2, "replay_rejected": True}))
