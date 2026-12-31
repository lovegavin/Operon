"""Installed CSV supply through frozen execution per docs/protocol/{asset-library,capsule-run}.md."""

import csv
import io
import json
import shutil
from pathlib import Path

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.assets import blob_store
from operonsi.capsules import frozen, interpreter
from operonsi.libraries import (LibraryError, build_library_wheel, deploy_assets, fetch_library_assets,
                              fetch_status, install_library, show_operator,
                              verify_library_assets)
from library_fixtures import csv_writer, measure_reader, table_companions
from test_asset_install_cli import local_mirror
from test_library_acquisition import _sha
from test_library_supply_routes import _invoke
from test_selected_library_assets import _approved, _write
from test_table_regions import _failed
from runtime_assets import runtime_path
from scripts.build_operator_runtime import FILENAME, SIZE, SHA256, runtime_declaration


CODES = b"code,region\n002,Africa\n009,Oceania\n019,Americas\n142,Asia\n150,Europe\n"
SALES = b"store,turnover\nA,31\nB,45\n"
VERSION = "1.9.0"
TRUSTED = "1.4.2"
ARGS = ("--library", "tables", "--version", TRUSTED)


def _file(name, mount, data):
    return {"id": name, "mount": mount, "kind": "file", "required": True,
            "selector": {"sha256": _sha(data), "min_bytes": len(data), "max_bytes": len(data)}}


def _package(tmp_path, url, *, name="table", version=VERSION, sales=SALES):
    root = tmp_path / ("source-" + version)
    folder = root / "operators"
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text("", encoding="utf-8")
    declared, source = analysis._catalog()["tables", TRUSTED, "table.m49_region"]
    assert declared["assets"][1]["selector"]["sha256"] == _sha(CODES)
    (folder / "region.py").write_text(source, encoding="utf-8", newline="")
    library = {"name": name, "version": version}
    extra = {"id": "table.copies", "title": "Copies", "entry": "operators.copies:run",
             "inputs": {"form": "form"}, "outputs": {"csv": "text"}, "parameters": {},
             "environment": ["copy", "local", "report"],
             "assets": [_file("copy", "副本.csv", CODES), _file("local", "门店.csv", sales),
                        _file("report", "report.csv", sales)]}
    runtime = runtime_declaration()
    extra["python_runtime"] = runtime["python_runtime"]
    for key in ("environment", "assets"):
        extra[key][:0] = runtime[key]
    contract = {field: declared[field] for field in
                ("inputs", "outputs", "parameters", "environment", "assets", "python_runtime")}
    operators = [{**contract, "id": "table.m49_region", "title": "Lookup", "entry": "operators.region:run"}, extra]
    document = {"library": library, "operators": operators}
    (root / "library.json").write_text(json.dumps(document), encoding="utf-8")
    locations = {
        runtime["python_runtime"]["asset"]: {"kind": "local", "mode": "hardlink", "path": FILENAME},
        "copy": {"kind": "https", "url": url + "/backup/codes.csv"},
        "m49_regions": {"kind": "https", "url": url + "/codes.csv"},
        "local": {"kind": "local", "mode": "hardlink", "path": "已备/门店.csv"},
        "report": {"kind": "https", "url": url + "/sales.csv"},
    }
    region = (table_companions(root, "operators/region.py", "table.m49_region")
              if name == "tables" and version == TRUSTED
              else measure_reader(root, "operators/region.py", library, operators[0]))
    resources = {"副本.csv": CODES, "门店.csv": sales, "report.csv": sales}
    destinations = {"table.m49_region": region,
                    "table.copies": csv_writer(root, library, extra, resources=resources)}
    for operator in operators:
        entries = [{"id": item["id"], "version": version, "platform": "any", "kind": "resource",
                    "unpack": "none", "sha256": item["selector"]["sha256"],
                    "sources": [locations[item["id"]]]} for item in operator["assets"]]
        path = destinations[operator["id"]] / "asset-plan.json"
        _write(path, {"type": "operator", "operator": operator["id"]}, entries)
    return build_library_wheel(root)


def _users(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner")
    supplier = accounts.create("supplier", "admin")
    reader = accounts.create("reader", "agent")
    return supplier["account"], supplier["password"], reader


def _local(data, raw=SALES):
    local = Accounts.workspace_directory(data, "supplier") / "已备/门店.csv"
    local.parent.mkdir(exist_ok=True, parents=True)
    local.write_bytes(raw)
    binary = local.parent.parent / FILENAME
    if not binary.exists():
        shutil.copyfile(runtime_path(), binary)
    assert _sha(binary.read_bytes()) == SHA256
    return local


def test_matching_source_in_another_library_is_not_the_approved_operator(tmp_path):
    data = tmp_path / "data"
    _, _, reader = _users(tmp_path)
    install_library(data, _package(tmp_path, "https://mirror.invalid"))
    key = ("table", VERSION, "table.m49_region")
    ref = {"library_id": "table", "library_version": VERSION, "operator_id": "table.m49_region"}
    report = analysis.discover(data=data, **ref)
    assert report["unsupported_operators"] == [ref] and report["example"] is None
    assert not interpreter.has_approved_identity(key)
    graph = analysis.discover(library_id="tables", library_version=TRUSTED, operator_id=key[2])["example"]["graph"]
    graph["nodes"][0]["operator"] = ref
    ws = analysis.Workspace(data, reader["account"])
    saved = ws.save(json.dumps(graph))
    capsule = ws.build(saved["revision"], json.dumps({"csv": "region,value\n002,1\n"}))["capsule_id"]
    operators = frozen.verify(json.loads((ws.capsules / capsule / "plan.json").read_bytes()))[2]
    assert key in operators and ("tables", TRUSTED, key[2]) not in operators
    assert operators[key][1] == analysis._catalog()["tables", TRUSTED, key[2]][1]
    assert ws.preview(capsule)["unsupported_operators"] == [ref]
    with pytest.raises(analysis.AnalysisError) as rejected:
        ws.run(capsule)
    assert rejected.value.code == "invalid_plan"
    assert not (ws.capsules / capsule / "runs").exists()


def test_installed_mixed_library_offline_deployment_then_real_frozen_lookup(
        tmp_path, local_mirror, monkeypatch, record_property):
    import test_library_supply_routes as routes

    base, files, calls = local_mirror
    files.update({"/backup/codes.csv": CODES.replace(b"Asia", b"XXXX"), "/codes.csv": CODES,
                  "/sales.csv": SALES})
    root = tmp_path / "root"
    data = root / "data"
    _, password, reader = _users(root)
    package = _package(tmp_path, base, name="tables", version=TRUSTED)
    # Use a client with only the three basic operators. M49 must come from this wheel.
    app = tmp_path / "app"
    for folder in ("operonsi", "operonsi_sdk", "src"):
        shutil.copytree(routes.ROOT / folder, app / folder, ignore=shutil.ignore_patterns("__pycache__", "*.md"))
    shutil.copytree(analysis.TABLES, app / "library/tables", ignore=shutil.ignore_patterns("table.m49_region"))
    monkeypatch.setattr(routes, "ROOT", app)

    def login(user, secret):
        assert _invoke(root, "login", "--user", user, "--password-stdin", stdin=secret + "\n")["logged_in"]

    def command(verb, *args):
        ticket = None
        if verb in ("install", "deploy-assets", "uninstall"):
            proof = _invoke(root, "elevated", "issue", "--purpose", "library-installer." + verb,
                            "--password-stdin", stdin=password + "\n")
            ticket = proof["token"]
        return _invoke(root, "library-installer", verb, *args, ticket=ticket)

    def lookup():
        return _invoke(root, "analysis", "discover", "--library-id", "tables",
                       "--operator-id", "table.m49_region", "--library-version", TRUSTED)

    login("supplier", password)
    assert not lookup()["operators"]
    assert command("install", "--file", package)["version"] == TRUSTED
    assert _invoke(root, "logout")["exit"] == 0
    login("reader", reader["password"])
    region = show_operator(data, "tables", "table.m49_region", library_version=TRUSTED)["declaration"]
    report = lookup()
    assert report["operators"] == [region]
    assert set(report["table_library"]["operators"]) == {"table.group", "chart.bar", "report.summary"}
    mixed = _invoke(root, "asset", "resolve", *ARGS, "--operators", "table.group,table.m49_region", "--save")
    combined = mixed["receipt"]["detail"]["plan"]
    assert combined["source"]["packaged"] is True
    assert combined["source"]["implementations"] == {
        f"tables@{TRUSTED}:{op}": {"library_id": "tables", "library_version": TRUSTED, "operator_id": op}
        for op in ("table.m49_region", "table.group")}
    runtime, entry = combined["entries"]
    assert runtime["sha256"] == SHA256
    assert entry["id"] == "m49_regions" and entry["sources"][0]["url"] == base + "/codes.csv"
    listed = _invoke(root, "asset", "list")["receipt"]["detail"]
    assert not listed.get("plans_incomplete")
    assert {"plan_id": combined["plan_id"], "library": "tables", "library_version": TRUSTED,
            "operators": ["table.group", "table.m49_region"]} in listed["library_plans"]
    selection = _invoke(root, "asset", "resolve", *ARGS, "--operators", "table.m49_region,table.copies", "--save")
    document = selection["receipt"]["detail"]["plan"]
    assert document["source"]["implementations"] == {
        f"tables@{TRUSTED}:{op}": {"library_id": "tables", "library_version": TRUSTED, "operator_id": op}
        for op in ("table.m49_region", "table.copies")}
    assert document["source"]["packaged"] is True and len(document["entries"]) == 5
    ref = _approved(document)
    verified = []

    def check_selection(expected):
        check = _invoke(root, "analysis", "verify-assets", "--plan-id", ref["plan_id"],
                        "--content-sha256", ref["content_sha256"])
        assert check["verified_count"] == expected
        verified.append(check["verified_count"])

    check_selection(0)
    example = report["example"]
    saved = _invoke(root, "analysis", "save", "--graph-stdin", stdin=json.dumps(example["graph"]))
    csv_text = "region,value\n142,4\n002,9\n142,3\n"
    built = _invoke(root, "analysis", "build", "--revision", saved["revision"], "--csv-stdin", stdin=csv_text)
    capsule = built["capsule_id"]
    workspace = analysis.Workspace(data, reader["account"])
    plan = workspace.capsules / capsule / "plan.json"
    frozen = plan.read_bytes()
    _, inputs, operators = workspace._verified(capsule)
    assert inputs == {"csv": csv_text} and len(operators) == 3
    assert operators["tables", TRUSTED, "table.m49_region"][0] == region
    assert ("tables", TRUSTED, "table.copies") not in operators

    def run(key):
        return _invoke(root, "analysis", "run", "--capsule", capsule, "--request-id", key)

    failure = run("before")
    assert failure["code"] == "environment_failed"
    first_path, = (plan.parent / "runs").glob("*.json")
    before = json.loads(first_path.read_bytes())["record"]
    assert before["steps"] == [] and before["status"] == "failed" and "result" not in before
    assert _invoke(root, "logout")["exit"] == 0
    login("supplier", password)
    fetched = command("fetch-assets", *ARGS)
    folder = Path(fetched["dest"])
    assert folder == Accounts.workspace_directory(data, "supplier") / "asset-files" / fetched["plan_id"]
    assert fetched["verified"] and fetched["fetched"] == 2 and fetched["linked"] == 1
    assert fetched["files_total"] == 3 and fetched["link_files"] == 2
    assert sorted(calls) == ["/backup/codes.csv", "/codes.csv", "/sales.csv"]
    assert not (data / "assets/store.json").exists()
    addresses = sorted(calls)
    calls.clear()
    files.clear()
    assert command("verify-assets", *ARGS)["verified"]
    assert command("fetch-status", *ARGS)["files_verified"] == 3
    flags = (*ARGS, "--fetched-dir", folder, "--mode", "link")
    missing = command("deploy-assets", *flags)
    assert missing.get("code") == "asset_source_missing" and not (data / "assets/store.json").exists()
    local = _local(data)
    linked = command("deploy-assets", *flags, "--budget-bytes", str(len(CODES) + len(SALES) + SIZE))
    assert linked["exit"] == 0 and linked["network_downloads"] == 0 and len(linked["installed"]) == 3
    assert len(linked["skipped"]) == 2 and len(blob_store.list_assets(data)) == 3
    assert all(row["mode"] == "hardlink" for row in linked["installed"])
    blob = data / "assets/blobs" / _sha(CODES)
    codes = (folder / "copy/codes.csv", folder / "m49_regions/codes.csv")
    assert any(path.samefile(blob) for path in codes)
    assert local.samefile(data / "assets/blobs" / _sha(SALES))
    reused = command("deploy-assets", *flags, "--budget-bytes", "0")
    assert reused["exit"] == 0 and reused["network_downloads"] == reused["bytes_installed"] == 0
    assert not reused["installed"] and len(reused["skipped"]) == 5
    assert all(row["mode"] == "existing" for row in reused["skipped"])
    assert all(path.read_bytes() == CODES for path in codes)
    report_csv = folder / "report/sales.csv"
    assert local.read_bytes() == report_csv.read_bytes() == SALES
    for path in (*codes, report_csv):
        path.unlink()
    local.unlink()
    assert command("uninstall", "tables", TRUSTED)["exit"] == 0
    assert _invoke(root, "logout")["exit"] == 0
    login("reader", reader["password"])
    assert not lookup()["operators"]
    check_selection(5)
    assert run("before") == failure
    result = run("after")
    assert result["status"] == "succeeded" and result["revision"] == saved["revision"]
    assert [step["id"] for step in result["steps"]] == ["regions", "chart", "summary"]
    observed = result["steps"][0]["outputs"]["groups"]
    assert observed == [dict(group="Africa", sum=9, count=1, mean=9), dict(group="Asia", sum=7, count=2, mean=3.5)]
    assert set(result["result"]) == {"chart", "report"}
    assert run("after") == result
    exported = _invoke(root, "analysis", "export", "--capsule", capsule, "--run", result["run_id"])["files"]
    assert set(exported) == {"report.txt", "chart.svg"}
    assert all(_sha(row["content"].encode()) == row["sha256"] for row in exported.values())
    replay = run("rerun")
    assert replay["run_id"] != result["run_id"] and replay["result_sha256"] == result["result_sha256"]
    assert _invoke(root, "analysis", "export", "--capsule", capsule, "--run", replay["run_id"])["files"] == exported
    blob.write_bytes(CODES.replace(b"Asia", b"XXXX"))
    check_selection(3)
    failed_again = _failed(workspace, capsule, "environment_failed")
    assert failed_again["steps"] == []
    assert len(list((plan.parent / "runs").glob("*.json"))) == 4
    assert workspace.result(capsule, result["run_id"]) == {k: v for k, v in result.items() if k != "exit"}
    assert not calls and plan.read_bytes() == frozen and not list((workspace.base / "cache").iterdir())
    assert workspace._verified(capsule)[1] == {"csv": csv_text}
    record_property("offline_run", json.dumps({
        "library_version": TRUSTED, "revision": saved["revision"], "capsule": capsule, "frozen_sha256": _sha(frozen),
        "reader_plan": ref, "verified": verified, "rerun": replay["run_id"], "damaged_run": failed_again["run_id"],
        "asset_plan": fetched["plan_id"], "calls": addresses, "attempts": fetched["transfers"],
        "downloads": fetched["fetched"], "linked": fetched["linked"], "asset_sha256": _sha(CODES),
        "installed": len(linked["installed"]), "reused": len(linked["skipped"]), "failed_run": before["run_id"],
        "run": result["run_id"], "steps": [step["operator"] for step in result["steps"]], "rows": observed,
        "files": {name: row["sha256"] for name, row in exported.items()}, "offline_network_calls": calls,
        "hardlinks": sorted(row["sha256"] for row in linked["installed"]),
        "existing_on_redeploy": len(reused["skipped"]), "redeploy_downloads": reused["network_downloads"],
        "unchanged_sources": True, "input_sha256": _sha(csv_text.encode()), "unchanged_capsule": True}))


def test_fetch_does_not_report_a_replaced_file_as_verified(tmp_path, local_mirror):
    base, files, calls = local_mirror
    files.update({"/backup/codes.csv": CODES, "/codes.csv": CODES, "/sales.csv": SALES})
    data = tmp_path / "data"
    install_library(data, _package(tmp_path, base))
    destination = tmp_path / "downloads"
    options = {"library": "table", "version": VERSION, "dest": destination}
    changed = []

    def replace_first(event):
        if event.get("event") == "done" and not changed:
            path = Path(event["target"])
            changed.append(path)
            replacement = path.with_suffix(".new")
            replacement.write_bytes(b"!" * path.stat().st_size)
            replacement.replace(path)

    result = fetch_library_assets(data, **options, concurrency=1, on_progress=replace_first)
    assert len(changed) == 1
    observed = verify_library_assets(data, **options)
    status = fetch_status(data, **options)
    assert observed["counts"]["digest_mismatch"] == status["files_failed"] == 1
    assert result["verified"] == observed["verified"] is False
    assert not result["done"] and result["failed"] == 1
    assert result["fetched"] + result["failed"] + result["linked"] == result["files_total"]
    assert fetch_library_assets(data, **options)["verified"] and verify_library_assets(data, **options)["verified"]


def test_same_paths_and_lengths_across_two_library_versions_keep_frozen_bytes(tmp_path, local_mirror, record_property):
    base, files, calls = local_mirror
    files.update({"/backup/codes.csv": CODES, "/codes.csv": CODES, "/sales.csv": SALES})
    next_version = "1.10.0"
    revised = SALES.replace(b"31", b"93")
    root = tmp_path / "root"
    data = root / "data"
    supplier, _, _ = _users(root)
    destination = Accounts.workspace_directory(data, "supplier") / "asset-files"
    options = {"library": "table", "dest": destination}
    deployment = {"library": "table", "account": supplier, "fetched_dir": destination}
    install_library(data, _package(tmp_path, base))
    old = show_operator(data, "table", "table.copies", library_version=VERSION)["declaration"]
    local = _local(data)
    first = fetch_library_assets(data, version=VERSION, **options)
    assert first["verified"] and first["library_version"] == VERSION
    assert len(deploy_assets(data, version=VERSION, **deployment)["installed"]) == 3
    old_blob = data / "assets/blobs" / _sha(SALES)
    assert old_blob.samefile(local)
    initial = (data / "assets/store.json").read_bytes()
    install_library(data, _package(tmp_path, base, version=next_version, sales=revised))
    current = show_operator(data, "table", "table.copies", library_version=next_version)["declaration"]
    assert old["library_version"] == VERSION and current["library_version"] == next_version
    calls.clear()
    checked = verify_library_assets(data, **options)
    assert checked["library_version"] == next_version and checked["counts"]["digest_mismatch"] == 1
    assert not fetch_status(data, **options)["files_verified"]
    for preview in (True, False):
        with pytest.raises(LibraryError) as stale:
            deploy_assets(data, dry_run=preview, **deployment)
        assert stale.value.code == "asset_mismatch"
        assert (data / "assets/store.json").read_bytes() == initial
    assert not calls
    next_local = local.with_name("new.csv")
    next_local.write_bytes(revised)
    next_local.replace(local)
    with pytest.raises(LibraryError) as stale_download:
        deploy_assets(data, **deployment)
    assert stale_download.value.code == "asset_mismatch"
    assert old_blob.read_bytes() == SALES and (data / "assets/store.json").read_bytes() == initial
    files["/sales.csv"] = revised
    second = fetch_library_assets(data, **options)
    assert second["verified"] and second["library_version"] == next_version
    assert first["plan_id"] != second["plan_id"]
    assert not verify_library_assets(data, version=VERSION, **options)["verified"]
    calls.clear()
    files.clear()
    result = deploy_assets(data, **deployment)
    assert result["network_downloads"] == 0 and result["bytes_installed"] == len(revised)
    assert not deploy_assets(data, version=VERSION, **deployment)["installed"]
    assert len(blob_store.list_assets(data)) == 4
    for path in destination.glob("*/*.csv"):
        path.unlink()
    local.unlink()
    for declaration, raw in ((old, SALES), (current, revised)):
        cache = tmp_path / declaration["library_version"]
        interpreter._prepare(cache, declaration, data)
        assert {p.name: p.read_bytes() for p in cache.iterdir()} == {
            FILENAME: runtime_path().read_bytes(), "副本.csv": CODES, "门店.csv": raw, "report.csv": raw}
    assert not calls and old_blob.read_bytes() == SALES
    record_property("versioned_supply", json.dumps({VERSION: _sha(SALES), next_version: _sha(revised),
                    "retained_digests": 4, "offline_network_calls": len(calls)}))


def test_default_fetch_preserves_offline_files_for_two_installed_versions(tmp_path, local_mirror, record_property):
    from operonsi import mcp_server

    base, files, calls = local_mirror
    files.update({"/backup/codes.csv": CODES, "/codes.csv": CODES, "/sales.csv": SALES})
    next_version = "1.10.0"
    revised = SALES.replace(b"31", b"93")
    root = tmp_path / "root"
    data = root / "data"
    supplier, _, _ = _users(root)
    key = Accounts(data, root / "secrets").issue_mcp_key("supplier")["key"]

    def call(verb, version):
        return mcp_server.dispatch_tool(root, key, "library-installer." + verb,
                                        {"library": "table", "version": version})

    install_library(data, _package(tmp_path, base))
    first = call("fetch-assets", VERSION)
    assert first["verified"]
    previous = Path(first["dest"])
    install_library(data, _package(tmp_path, base, version=next_version, sales=revised))
    files["/sales.csv"] = revised
    second = call("fetch-assets", next_version)
    assert second["verified"]
    current = Path(second["dest"])
    calls.clear()
    files.clear()
    record_property("separate_directories", previous != current)
    record_property("previous_csv_retained", (previous / "report/sales.csv").read_bytes() == SALES)
    assert (previous / "report/sales.csv").read_bytes() == SALES
    assert (current / "report/sales.csv").read_bytes() == revised
    assert current != previous
    for version, directory, payload in ((VERSION, previous, SALES), (next_version, current, revised)):
        assert call("verify-assets", version)["verified"]
        assert call("fetch-status", version)["files_verified"] == 3
        local = _local(data, payload)
        outcome = deploy_assets(data, library="table", version=version, fetched_dir=directory, account=supplier)
        local.unlink()
        assert outcome["network_downloads"] == 0
        blob = data / "assets/blobs" / _sha(payload)
        assert blob.read_bytes() == payload
    assert not calls and len(blob_store.list_assets(data)) == 4
