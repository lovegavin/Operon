"""Installed library selections under docs/protocol/{operator-library,asset-plan,asset-library}.md."""

from copy import deepcopy
import io
import json
from pathlib import Path

import pytest

from operon import root_modules
from operon.accounts import Accounts
from operon.assets import AssetError, blob_store, plan, saved
from operon.libraries import LibraryError, deploy_assets
from sales_library import FILES, NAME, VERSION, _install, _requirement, _source, _write
from test_asset_install_cli import local_mirror


def _select(folder, manifest, names, creator=None):
    from operon.assets import library_files
    return library_files.selection(folder, manifest, names, creator or {"username": "alice"})


@pytest.mark.parametrize("separate,union", [(True, False), (False, True), (True, True), (False, False)])
def test_selection_is_the_declared_union_for_specific_implementations(tmp_path, separate, union):
    folder = tmp_path / "build" / NAME
    manifest = _source(folder, "https://example.invalid", separate=separate, union=union)
    names = ["total", NAME + ".count", "empty"]
    doc = _select(folder, manifest, names)
    assert doc == plan.validate_plan(doc)
    assert doc["source"]["name"] == NAME and doc["source"]["library_version"] == VERSION
    assert doc["source"]["implementations"] == {NAME + "." + op: "1.2.0" for op in ("count", "empty", "total")}
    assert doc["source"]["files"] == [_requirement(name) for name in sorted(FILES)]
    assert set(doc["operators"]) == set(doc["source"]["implementations"])
    assert doc["operators"][NAME + ".empty"] == []
    assert [entry["id"] for entry in doc["entries"]] == sorted(FILES)
    assert len(set(doc["operators"][NAME + ".count"]) & set(doc["operators"][NAME + ".total"])) == 1
    assert doc["bytes_total"] == sum(map(len, FILES.values()))
    entries = {entry["id"]: entry for entry in doc["entries"]}
    assert all(entry["placement"] == "assets/blobs/" + entry["sha256"] for entry in entries.values())
    if separate or union:
        assert entries["prices"]["sources"] == [{"kind": "https", "url": "https://example.invalid/prices.csv"}]
        assert entries["regions"]["sources"] == [{"kind": "local", "mode": "hardlink", "path": "现有/regions.csv"}]
    else:
        assert all(entry["sources"] == [{"kind": "local", "mode": "hardlink", "path": name + ".csv"}]
                   for name, entry in entries.items())
    assert doc["plan_id"] == _select(folder, manifest, list(reversed(names)))["plan_id"]
    newer = deepcopy(manifest)
    newer["library"]["version"] = "1.1.0"
    if not union:
        assert _select(folder, newer, names)["plan_id"] != doc["plan_id"]
    empty = _select(folder, manifest, ["empty"])
    assert empty["entries"] == [] and empty["operators"] == {NAME + ".empty": []}
    small = _select(folder, manifest, ["count"])
    assert [e["id"] for e in small["entries"]] == ["prices", "regions"]
    assert set(small["operators"]) == {NAME + ".count"}
    for wrong in (["foreign.count"], ["count", "missing"], [], ["count", NAME + ".count"]):
        with pytest.raises(AssetError):
            _select(folder, manifest, wrong)


@pytest.mark.parametrize("defect", ["wrong-digest", "wrong-size", "wrong-platform", "unrelated-entry", "bad-path",
                                    "wrong-library", "wrong-version", "missing-reference", "non-https", "duplicate"])
def test_reject_unrelated_or_conflicting_source_declarations(tmp_path, defect):
    folder = tmp_path / NAME
    manifest = _source(folder, "https://example.invalid", union=True)
    path = folder / "asset-plan.json"
    doc = plan.load_plan(path)
    first, second, *_ = doc["entries"]
    if defect == "wrong-digest":
        first["sha256"] = "f" * 64
    elif defect == "wrong-size":
        first["sources"][0]["size"] = first["size"] + 1
    elif defect == "wrong-platform":
        first["platform"] = "win-x64" if plan._host_platform() != "win-x64" else "linux-x64"
        for refs in doc["operators"].values():
            if "prices@any@1" in refs:
                refs[refs.index("prices@any@1")] = f"prices@{first['platform']}@1"
    elif defect == "unrelated-entry":
        doc["operators"]["count"].append("totals@any@1")
    elif defect == "bad-path":
        second["sources"][0]["path"] = "../regions.csv"
    elif defect == "wrong-library":
        doc["source"]["name"] = "neighbor"
    elif defect == "wrong-version":
        doc["source"]["library_version"] = "2.0.0"
    elif defect == "missing-reference":
        doc["operators"]["count"].remove("regions@any@1")
    elif defect == "non-https":
        first["sources"] = [{"kind": "http", "url": "http://example.invalid/any.csv"}]
    elif defect == "duplicate":
        doc["operators"][NAME + ".count"] = doc["operators"]["count"]
    path.write_text(json.dumps(plan.finalize_plan(doc)), encoding="utf-8")
    with pytest.raises(AssetError):
        _select(folder, manifest, ["count"])


def test_entry_sources_can_change_only_within_declaration(tmp_path):
    folder = tmp_path / NAME
    manifest = _source(folder, "https://example.invalid")
    doc = _select(folder, manifest, ["count", "total"])
    mutable = deepcopy(doc)
    mutable["entries"][1]["sources"][0]["path"] = "updated/region.csv"
    current = plan.finalize_plan_edit(mutable, doc)
    assert current["plan_id"] == doc["plan_id"] and current["content_sha256"] != doc["plan_id"]
    for change in (lambda p: p["source"].update(library_version="1.1.0"),
                   lambda p: p["entries"][0]["sources"][0].update(url="https://example.invalid/other.csv"),
                   lambda p: p["entries"][1]["sources"][0].update(mode="copy"),
                   lambda p: p["entries"][1]["sources"][0].update(path="../regions.csv"),
                   lambda p: p["entries"][1].update(sha256="b" * 64),
                   lambda p: p["entries"][1].update(sources=[{"kind": "https", "url": "https://example.invalid"}])):
        edited = deepcopy(doc)
        change(edited)
        with pytest.raises(AssetError):
            plan.finalize_plan_edit(edited, doc)


def _resolve(root, *, user="alice", **params):
    ctx = {"root": root, "data": root / "data", "account": user, "role": "agent"}
    return root_modules.handle({"module": "asset", "kind": "resolve", "library": NAME, "save": True,
                                "operators": "count,sample-sales.empty,total", **params}, ctx)


@pytest.fixture
def accounts(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    for username, role in (("owner", "owner"), ("admin", "admin"), ("alice", "agent"), ("bob", "agent")):
        accounts.create(username, role)
    return accounts


@pytest.mark.parametrize("separate,union", [(True, False), (False, True), (True, True), (False, False)])
def test_real_install_extracts_selected_versions_and_reloads_the_saved_source(
        tmp_path, accounts, separate, union):
    for version in ("1.9.0", "1.10.0"):
        _install(tmp_path, "https://example.invalid", version=version, separate=separate, union=union)
    data = tmp_path / "data"
    for bad in ({"operators": "foreign.count"}, {"operators": ["count", "oops"]}, {"operators": []},
                {"operators": ["count", NAME + ".count"]}, {"version": 1}, {"version": "1.8.0"},
                {"version": ""}, {"save": "false"}):
        assert _resolve(tmp_path, **bad)["status"] == "failed"
        assert not plan._plan_files(data)
    preview = _resolve(tmp_path, save=False)
    assert not plan._plan_files(data) and "plan_path" not in preview
    assert preview["plan"]["source"]["library_version"] == "1.10.0"
    latest = _resolve(tmp_path)["plan"]
    old = _resolve(tmp_path, version="1.9.0")["plan"]
    assert latest["plan_id"] != old["plan_id"] and latest["entries"] == old["entries"]
    assert latest["origin"]["name"] == NAME and latest["origin"]["publisher"] == "alice"
    assert latest["origin"]["library_version"] == "1.10.0"
    assert plan.load_plan(plan.plan_path(data, latest["plan_id"])) == latest
    actor, = accounts.list(only="alice")
    access = saved.PlanAccess(accounts, actor, saved.local_identity(tmp_path, data))
    assert latest["created_by"] == access.creator()
    mutable = deepcopy(latest)
    mutable["entries"][1]["sources"][0]["path"] = "更新/regions.csv"
    updated = saved.save_plan(data, mutable, access)
    assert _resolve(tmp_path)["plan"] == updated and len(plan._plan_files(data)) == 2
    another = _resolve(tmp_path, user="bob")["plan"]
    assert another["plan_id"] != updated["plan_id"] and not access.allows(another)
    assert "更新" not in str(another)
    empty = _resolve(tmp_path, operators=["empty"])["plan"]
    assert empty["entries"] == [] and empty["operators"] == {NAME + ".empty": []}
    assert _resolve(tmp_path, operators=[NAME + ".empty"])["plan"] == empty


def _approved(document):
    return {"plan_id": document["plan_id"], "content_sha256": document.get("content_sha256", document["plan_id"])}


def _prepare(tmp_path, accounts, local_mirror):
    url, files, calls = local_mirror
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items()})
    _install(tmp_path, url, union=True)
    selected = _resolve(tmp_path)
    doc, path = selected["plan"], Path(selected["plan_path"])
    data = tmp_path / "data"
    user, = accounts.list(only="alice")
    admin, = accounts.list(only="admin")
    local = data / "workspaces" / "admin" / "现有" / "regions.csv"
    local.parent.mkdir(exist_ok=True, parents=True)
    local.write_bytes(FILES["regions"])
    return data, doc, path, user, admin, local


def test_missing_files_require_bound_approval_and_complete_byte_checks(
        tmp_path, accounts, local_mirror, record_property, monkeypatch):
    import mimetypes

    from operon.libraries import fetch_library_assets

    monkeypatch.setattr(mimetypes, "guess_type", lambda name: ("application/vnd.ms-excel", None))
    data, doc, path, user, admin, local = _prepare(tmp_path, accounts, local_mirror)
    _, content, calls = local_mirror
    options = {"plan": str(path), "account": admin, "expected_plan": _approved(doc)}
    total = sum(map(len, FILES.values()))
    assert not calls and not (data / "assets/store.json").exists()
    for extra in ({"account": user}, {"account": {**admin, "locked": True}}, {"expected_plan": None},
                  {"expected_plan": {**_approved(doc), "content_sha256": "5" * 64}}, {"mode": "copy"},
                  {"budget_bytes": total - 1}, {"max_bytes": len(FILES["prices"]) - 1},
                  {"fetched_dir": tmp_path}):
        with pytest.raises(LibraryError):
            deploy_assets(data, **{**options, **extra})
        assert not calls and not (data / "assets/store.json").exists()
    with pytest.raises(LibraryError) as error:
        fetch_library_assets(data, plan=str(path))
    assert error.value.code == "permission_denied" and not calls
    preview = fetch_library_assets(data, plan=str(path), dry_run=True)
    assert preview["files_total"] == 2 and preview["link_files"] == 1
    dry = deploy_assets(data, **options, dry_run=True)
    assert dry["network_downloads"] == 2 and not dry["installed"] and not calls
    local.write_bytes(b"!" * len(FILES["regions"]))
    with pytest.raises(LibraryError) as changed:
        deploy_assets(data, **options)
    assert changed.value.code == "asset_mismatch" and not calls
    local.write_bytes(FILES["regions"])
    content["/totals.csv"] = b"!" * len(FILES["totals"])
    with pytest.raises(LibraryError) as corrupt:
        deploy_assets(data, **options)
    assert corrupt.value.code == "asset_signature_invalid" and "/totals.csv" in calls
    assert not (data / "assets/store.json").exists() and not (data / "assets/blobs").exists()
    calls.clear()
    content["/totals.csv"] = FILES["totals"]
    result = deploy_assets(data, **options, budget_bytes=total)
    assert sorted(calls) == ["/prices.csv", "/totals.csv"]
    assert result["bytes_installed"] == total and result["network_downloads"] == 2
    assert {row["id"]: row["mode"] for row in result["installed"]} == {
        "prices": "download", "regions": "hardlink", "totals": "download"}
    assert (data / doc["entries"][1]["placement"]).samefile(local)
    assert plan.prepare_store_plan(doc, data / "assets")["status"] == "plan_ready"
    for requirement in doc["source"]["files"]:
        stream = io.BytesIO()
        blob_store.supply(data, requirement["selector"], stream)
        assert stream.getvalue() == FILES[requirement["id"]]
    calls.clear()
    local.unlink()
    content.clear()
    repeat = deploy_assets(data, **options, budget_bytes=0)
    assert not calls and repeat["bytes_skipped"] == total and repeat["network_downloads"] == 0
    assert len(repeat["skipped"]) == 3 and not repeat["installed"]
    assert len(blob_store.list_assets(data)) == 3
    target = data / doc["entries"][0]["placement"]
    target.write_bytes(b"!" * target.stat().st_size)
    assert plan.prepare_store_plan(doc, data / "assets")["status"] != "plan_ready"
    with pytest.raises(LibraryError) as damaged:
        deploy_assets(data, **options)
    assert damaged.value.code == "asset_store_corrupt" and not calls
    record_property("supply", json.dumps({"bytes": total, "network": 2, "hardlinks": 1, "reused": len(repeat["skipped"]),
                                          "damaged": damaged.value.code}))


@pytest.mark.parametrize("defect", ["redirect", "edited-url", "missing-library", "tampered-package", "foreign-library"])
def test_no_unapproved_network_acquisition(tmp_path, accounts, local_mirror, defect):
    from operon.libraries import uninstall_library
    from operon.libraries.installer import library_path
    from operon.libraries.package import WHEEL_DIST

    data, doc, path, _, admin, _ = _prepare(tmp_path, accounts, local_mirror)
    url, content, calls = local_mirror
    if defect == "redirect":
        def redirect(server):
            server.send_response(302)
            server.send_header("Location", url + "/unapproved.csv")
            server.end_headers()
        content["/prices.csv"] = redirect
    elif defect == "missing-library":
        uninstall_library(data, NAME, VERSION)
    elif defect == "tampered-package":
        source = library_path(data, NAME, VERSION) / WHEEL_DIST / NAME / "operators" / "count.asset-plan.json"
        source.write_bytes(source.read_bytes() + b" ")
    else:
        if defect == "edited-url":
            doc["entries"][0]["sources"][0]["url"] = url + "/unapproved.csv"
        else:
            doc["source"]["library_version"] = "2.0.0"
        doc = plan.finalize_plan(doc)
        path = tmp_path / "reuploaded.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(LibraryError):
        deploy_assets(data, plan=str(path), account=admin, expected_plan=_approved(doc))
    assert calls == (["/prices.csv"] if defect == "redirect" else [])
    assert not (data / "assets/store.json").exists() and not (data / "assets/blobs").exists()


@pytest.mark.parametrize("shared", ["prices", "regions"])
def test_shared_bytes_cannot_hide_a_changed_source_even_on_complete_reuse(
        tmp_path, accounts, local_mirror, monkeypatch, shared):
    monkeypatch.setitem(FILES, "totals", FILES[shared])
    data, doc, path, _, admin, _ = _prepare(tmp_path, accounts, local_mirror)
    url, content, calls = local_mirror
    result = deploy_assets(data, plan=str(path), account=admin, expected_plan=_approved(doc))
    assert len(result["installed"]) == 2 and len(result["skipped"]) == 1
    assert result["network_downloads"] == 1 and calls == ["/prices.csv"]
    assert len(blob_store.list_assets(data)) == 2
    content.clear()
    calls.clear()
    repeat = deploy_assets(data, plan=str(path), account=admin, expected_plan=_approved(doc))
    assert not repeat["installed"] and len(repeat["skipped"]) == 3 and not calls
    for source in ({"kind": "https", "url": url + "/prices.csv"},
                   {"kind": "local", "mode": "hardlink", "path": "other.csv"}):
        edited = deepcopy(doc)
        edited["entries"][2]["sources"] = [source]
        other = plan.finalize_plan(edited)
        other_path = tmp_path / "new-plan.json"
        other_path.write_text(json.dumps(other), encoding="utf-8")
        with pytest.raises(LibraryError) as denied:
            deploy_assets(data, plan=str(other_path), account=admin, expected_plan=_approved(other))
        assert denied.value.code == "asset_plan_conflict"
        assert not calls and len(blob_store.list_assets(data)) == 2


def test_selected_host_only_and_real_mirror_fallback(tmp_path, accounts, local_mirror):
    from operon.libraries import build_library_wheel, fetch_library_assets, install_library

    url, content, calls = local_mirror
    folder = tmp_path / "source"
    _source(folder, url)
    path = folder / "operators/count.asset-plan.json"
    doc = plan.load_plan(path)
    first = doc["entries"][0]
    actual = plan._host_platform()
    foreign = "win-x64" if actual != "win-x64" else "linux-x64"
    doc["entries"].extend([
        {**first, "platform": foreign, "sources": [{"kind": "local", "path": "unrelated.csv"}]},
        {**first, "platform": actual, "sources": [{"kind": "https", "url": url + "/first.csv"},
                                                   {"kind": "https", "url": url + "/mirror.csv"}]},
    ])
    doc.pop("bytes_total")
    path.write_text(json.dumps(plan.finalize_plan(doc)), encoding="utf-8")
    data = tmp_path / "data"
    install_library(data, build_library_wheel(folder))
    result = _resolve(tmp_path, operators="count")
    selected, material = result["plan"], result["plan_path"]
    assert "unrelated.csv" not in str(selected) and "/prices.csv" not in str(selected)
    preview = fetch_library_assets(data, plan=material, dry_run=True)
    assert preview["files_total"] == preview["link_files"] == 1
    admin, = accounts.list(only="admin")
    local = data / "workspaces" / "admin" / "现有/regions.csv"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(FILES["regions"])
    content["/first.csv"] = b"!" * len(FILES["prices"])
    content["/mirror.csv"] = FILES["prices"]
    provision = deploy_assets(data, plan=material, account=admin, expected_plan=_approved(selected))
    assert calls == ["/first.csv", "/mirror.csv"] and provision["network_downloads"] == 1
    assert len(provision["installed"]) == 2 and len(blob_store.list_assets(data)) == 2
