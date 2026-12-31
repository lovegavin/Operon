"""Installed library selections under docs/protocol/{operator-library,asset-plan,asset-library}.md."""

from copy import deepcopy
import io
import json
from pathlib import Path

import pytest

from operonsi import analysis, analysis_catalog, root_modules
from operonsi.accounts import Accounts
from operonsi.assets import AssetError, blob_store, library_files, plan, saved
from operonsi.libraries import LibraryError, deploy_assets, install_library
from library_fixtures import legacy_wheel
from sales_library import (FILES, NAME, RUNTIME, RUNTIME_REF, VERSION, _install, _requirement,
                           _source, _write, asset_bytes)
from scripts.build_operator_runtime import FILENAME, SIZE
from test_asset_install_cli import local_mirror


def _label(operator, version=VERSION):
    return f"{NAME}@{version}:{operator}"


def _rebind(document, *, version=VERSION, renamed=None):
    """Make an internally consistent selection with a different declared origin."""
    source = document["source"]
    source["library_version"] = version
    references = source["implementations"]
    mapping = document["operators"]
    for key in list(references):
        ref = references.pop(key)
        identifier = ref["operator_id"]
        new_id = (renamed or {}).get(identifier, identifier)
        new_key = _label(new_id, version)
        references[new_key] = {**ref, "library_version": version, "operator_id": new_id}
        mapping[new_key] = mapping.pop(key)


def _select(folder, manifest, names, creator=None):
    return library_files.selection(folder, manifest, names, creator or {"username": "alice"})


@pytest.mark.parametrize("separate,union", [(True, False), (False, True), (True, True), (False, False)])
def test_selection_is_the_declared_union_for_specific_implementations(tmp_path, separate, union):
    folder = tmp_path / "build" / NAME
    manifest = _source(folder, "https://example.invalid", separate=separate, union=union)
    names = ["total", "count", "empty"]
    doc = _select(folder, manifest, names)
    assert doc == plan.validate_plan(doc)
    assert doc["source"]["library_id"] == NAME and doc["source"]["library_version"] == VERSION
    assert doc["source"]["packaged"] is True
    assert doc["source"]["implementations"] == {
        _label(op): {"library_id": NAME, "library_version": VERSION, "operator_id": op}
        for op in ("count", "empty", "total")}
    assert doc["source"]["files"] == [_requirement(name) for name in sorted([*FILES, RUNTIME])]
    assert set(doc["operators"]) == set(doc["source"]["implementations"])
    assert doc["operators"][_label("empty")] == [RUNTIME_REF]
    assert [entry["id"] for entry in doc["entries"]] == sorted([*FILES, RUNTIME])
    assert set(doc["operators"][_label("count")]) & set(doc["operators"][_label("total")]) == {
        RUNTIME_REF, "prices@any@" + _requirement("prices")["selector"]["sha256"]}
    assert doc["bytes_total"] == SIZE + sum(map(len, FILES.values()))
    entries = {entry["id"]: entry for entry in doc["entries"]}
    assert all("placement" not in entry for entry in entries.values())
    if separate or union:
        assert entries["prices"]["sources"] == [{"kind": "https", "url": "https://example.invalid/prices.csv"}]
        assert entries["regions"]["sources"] == [{"kind": "local", "mode": "hardlink", "path": "现有/regions.csv"}]
    else:
        assert all(entry["sources"] == [{"kind": "local", "mode": "hardlink", "path": _requirement(name)["mount"]}]
                   for name, entry in entries.items())
    assert doc["plan_id"] == _select(folder, manifest, list(reversed(names)))["plan_id"]
    newer = deepcopy(manifest)
    newer["library"]["version"] = "1.1.0"
    if not union:
        assert _select(folder, newer, names)["plan_id"] != doc["plan_id"]
    empty = _select(folder, manifest, ["empty"])
    assert [item["id"] for item in empty["entries"]] == [RUNTIME]
    assert empty["operators"] == {_label("empty"): [RUNTIME_REF]}
    small = _select(folder, manifest, ["count"])
    assert [e["id"] for e in small["entries"]] == ["prices", "regions", RUNTIME]
    assert set(small["operators"]) == {_label("count")}
    for wrong in (["foreign.count"], ["count", "missing"], [], ["count", "count"], [NAME + ".count"]):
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
        doc["source"]["library_id"] = "neighbor"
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


_COUNT = (NAME, VERSION, "count")
_TOTAL = (NAME, VERSION, "total")


def _snapshot(data, keys, sources, *, building=True):
    return analysis_catalog.select(data, {}, requested=set(keys), building=building, sources=sources)


@pytest.mark.parametrize("separate,union", [(True, False), (False, True), (True, True), (False, False)])
def test_capsule_sources_use_the_same_verified_wheel_as_the_code(
        tmp_path, monkeypatch, record_property, separate, union):
    from operonsi.libraries.installer import library_path
    from operonsi.libraries.package import WHEEL_DIST

    data = tmp_path / "data"
    _install(tmp_path, "https://example.invalid", separate=separate, union=union)
    installed = library_path(data, NAME, VERSION) / WHEEL_DIST / NAME
    original = analysis_catalog._snapshot
    reads = []

    def replace_after_read(*args):
        result = original(*args)
        reads.append(args[1:])
        for path in installed.rglob("*asset-plan.json"):
            path.write_bytes(b"changed after verification")
        return result

    monkeypatch.setattr(analysis_catalog, "_snapshot", replace_after_read)
    monkeypatch.setattr(plan, "load_plan", lambda *_: pytest.fail("reopened a wheel plan"))
    monkeypatch.setattr(plan, "_host_platform", lambda: pytest.fail("selected by build platform"))
    sources = {}
    selected, titles, ambiguous = _snapshot(data, [_COUNT], sources)
    assert list(selected) == [_COUNT] and list(titles) == [_COUNT] and not ambiguous
    assert reads == [(NAME, VERSION)]
    expected = {
        RUNTIME: {"size": SIZE, "sources": [{"kind": "local", "mode": "hardlink", "path": FILENAME}]},
        "prices": {"size": len(FILES["prices"]), "sources": [
            {"kind": "https", "url": "https://example.invalid/prices.csv"}]},
        "regions": {"size": len(FILES["regions"]), "sources": [
            {"kind": "local", "mode": "hardlink", "path": "现有/regions.csv"}]},
    }
    assert sources == (expected if separate or union else {})
    assert not plan._plan_files(data)
    record_property("wheel_projection", json.dumps({"selected": sorted(selected), "reads": reads,
                                                     "separate": separate, "union": union, "sources": sources}))


def test_capsule_mirror_priority_across_selected_versions_and_shared_files(tmp_path, monkeypatch):
    data = tmp_path / "data"
    newer = (NAME, "2.0.0", "count")
    for release, host in [(newer[1], "a"), (VERSION, "z")]:
        folder = tmp_path / release
        _source(folder, "https://common.invalid", version=release, union=True)
        path = folder / "operators/count.asset-plan.json"
        document = plan.load_plan(path)
        first = document["entries"][0]
        first["sources"].insert(0, {"kind": "https", "url": f"https://{host}.invalid/prices.csv"})
        document["entries"].append({**first, "platform": "linux-x64",
                                    "sources": [{"kind": "local", "path": "linux-only.csv"}]})
        document.pop("bytes_total")
        path.write_text(json.dumps(plan.finalize_plan(document)), encoding="utf-8")
        install_library(data, legacy_wheel(folder))
    monkeypatch.setattr(plan, "_host_platform", lambda: pytest.fail("selected by build platform"))
    for keys, hosts in [([newer], ["a", "common"]), ([_COUNT], ["z", "common"]),
                        ([_TOTAL, newer, _COUNT], ["z", "common", "a"])]:
        sources = {}
        selected, _, ambiguous = _snapshot(data, keys, sources)
        assert set(selected) == set(keys) and not ambiguous
        assert [s["url"] for s in sources["prices"]["sources"]] == [
            f"https://{host}.invalid/prices.csv" for host in hosts]
        assert len(sources["regions"]["sources"]) == 1
        assert ("totals" in sources) == (_TOTAL in keys)


def test_exact_implementation_cannot_silently_choose_between_releases(tmp_path):
    data = tmp_path / "data"
    for release in ("1.0.0", "2.0.0"):
        _install(tmp_path, "https://one.invalid", version=release)
    sources = {}
    assert not _snapshot(data, [_COUNT], sources)[2] and sources
    _install(tmp_path, "https://two.invalid", version="3.0.0")
    sources = {}
    assert not _snapshot(data, [_COUNT], sources, building=False)[2] and not sources
    for release, host in [(VERSION, "one"), ("2.0.0", "one"), ("3.0.0", "two")]:
        key = (NAME, release, "count")
        sources = {}
        selected, _, ambiguous = _snapshot(data, [key], sources)
        assert set(selected) == {key} and not ambiguous
        assert sources["prices"]["sources"] == [{"kind": "https", "url": f"https://{host}.invalid/prices.csv"}]
    sources = {}
    assert not _snapshot(data, [(NAME, "9.0.0", "count")], sources)[0] and not sources
    assert not _snapshot(data, [(NAME, VERSION, "empty")], sources)[2] and set(sources) == {RUNTIME}


@pytest.mark.parametrize("defect", ["query", "control", "credentials", "fragment", "http", "empty",
                                    "duplicate", "duplicate-urls", "path", "platform", "digest", "malformed"])
def test_capsule_rejects_invalid_selected_sources_even_with_a_second_installation(tmp_path, defect):
    data = tmp_path / "data"
    folder = tmp_path / NAME
    _source(folder, "https://example.invalid")
    path = folder / "operators/count.asset-plan.json"
    doc = plan.load_plan(path)
    first, second, runtime = doc["entries"]
    assert runtime["id"] == RUNTIME
    urls = {"query": "https://example.invalid/prices?token=private", "control": "https://example.invalid/\x01",
            "credentials": "https://user:private@example.invalid/prices",
            "fragment": "https://example.invalid/prices#", "http": "http://example.invalid/prices"}
    if defect in urls:
        first["sources"][0]["url"] = urls[defect]
    elif defect == "empty":
        del first["sources"]
    elif defect == "duplicate":
        first["sources"] *= 2
    elif defect == "duplicate-urls":
        first["urls"] = [{"url": first.pop("sources")[0]["url"]}] * 2
    elif defect == "path":
        second["sources"][0]["path"] = "../private.csv"
    elif defect == "platform":
        first["platform"] = plan._host_platform()
    elif defect == "digest":
        first["sha256"] = "b" * 64
    path.write_bytes(b"{" if defect == "malformed" else json.dumps(plan.finalize_plan(doc)).encode())
    install_library(data, legacy_wheel(folder))
    _install(tmp_path, "https://example.invalid", version="2.0.0")
    sources = {}
    with pytest.raises(analysis.AnalysisError) as failed:
        _snapshot(data, [_COUNT], sources)
    assert failed.value.code == "build_failed" and not sources
    assert all(value not in str(failed.value) for value in ("private", "example.invalid", str(tmp_path)))
    if defect != "malformed":
        assert not _snapshot(data, [_TOTAL], sources)[2] and "regions" not in sources


def test_conflicting_shared_links_fail_before_returning_partial_sources(tmp_path):
    folder = tmp_path / NAME
    _source(folder, "https://example.invalid")
    for name in ("count", "total"):
        path = folder / f"operators/{name}.asset-plan.json"
        doc = plan.load_plan(path)
        prices = next(row for row in doc["entries"] if row["id"] == "prices")
        prices["sources"] = [{"kind": "local", "path": f"{name}.csv"}]
        path.write_text(json.dumps(plan.finalize_plan(doc)), encoding="utf-8")
    data = tmp_path / "data"
    install_library(data, legacy_wheel(folder))
    sources = {}
    with pytest.raises(analysis.AnalysisError) as failure:
        _snapshot(data, [_TOTAL, _COUNT], sources)
    assert failure.value.code == "build_failed" and not sources
    assert not _snapshot(data, [_TOTAL], sources)[2]
    assert sources["prices"]["sources"] == [{"kind": "local", "mode": "hardlink", "path": "total.csv"}]


def test_frozen_validation_does_not_relax_local_path_and_size_types(tmp_path):
    folder = tmp_path / NAME
    manifest = _source(folder, "https://example.invalid")
    selected = _select(folder, manifest, ["count"])
    requirement = selected["source"]["files"][1]
    entry = selected["entries"][1]
    library_files.validate_sources(requirement, entry, frozen=True)
    for invalid in ({"sources": [{"kind": "local", "path": 7, "mode": "hardlink"}]},
                    {"sources": []}, {"size": True}, {"size": None}):
        with pytest.raises(AssetError):
            library_files.validate_sources(requirement, {**entry, **invalid}, frozen=True)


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
                                "version": VERSION, "operators": "count,empty,total", **params}, ctx)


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
                {"operators": ["count", "count"]}, {"operators": [NAME + ".count"]},
                {"version": 1}, {"version": "1.8.0"}, {"version": None}, {"version": ""}, {"save": "false"}):
        assert _resolve(tmp_path, **{"version": "1.10.0", **bad})["status"] == "failed"
        assert not plan._plan_files(data)
    preview = _resolve(tmp_path, version="1.10.0", save=False)
    assert not plan._plan_files(data) and "plan_path" not in preview
    assert preview["plan"]["source"]["library_version"] == "1.10.0"
    latest = _resolve(tmp_path, version="1.10.0")["plan"]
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
    assert _resolve(tmp_path, version="1.10.0")["plan"] == updated and len(plan._plan_files(data)) == 2
    another = _resolve(tmp_path, version="1.10.0", user="bob")["plan"]
    assert another["plan_id"] != updated["plan_id"] and not access.allows(another)
    assert "更新" not in str(another)
    empty = _resolve(tmp_path, version="1.10.0", operators=["empty"])["plan"]
    assert [item["id"] for item in empty["entries"]] == [RUNTIME]
    assert empty["operators"] == {_label("empty", "1.10.0"): [RUNTIME_REF]}
    assert _resolve(tmp_path, version="1.10.0", operators="empty")["plan"] == empty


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
    (local.parents[1] / FILENAME).write_bytes(asset_bytes(RUNTIME))
    return data, doc, path, user, admin, local


def test_missing_files_require_bound_approval_and_complete_byte_checks(
        tmp_path, accounts, local_mirror, record_property, monkeypatch):
    import mimetypes

    from operonsi.libraries import fetch_library_assets

    monkeypatch.setattr(mimetypes, "guess_type", lambda name: ("application/vnd.ms-excel", None))
    data, doc, path, user, admin, local = _prepare(tmp_path, accounts, local_mirror)
    _, content, calls = local_mirror
    options = {"plan": str(path), "account": admin, "expected_plan": _approved(doc)}
    total = SIZE + sum(map(len, FILES.values()))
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
    assert preview["files_total"] == 2 and preview["link_files"] == 2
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
        "prices": "download", "regions": "hardlink", "totals": "download", RUNTIME: "hardlink"}
    assert (data / "assets/blobs" / doc["entries"][1]["sha256"]).samefile(local)
    assert plan.prepare_store_plan(doc, data / "assets")["status"] == "plan_ready"
    for requirement in doc["source"]["files"]:
        stream = io.BytesIO()
        blob_store.supply(data, requirement["selector"], stream)
        assert stream.getvalue() == asset_bytes(requirement["id"])
    calls.clear()
    local.unlink()
    content.clear()
    repeat = deploy_assets(data, **options, budget_bytes=0)
    assert not calls and repeat["bytes_skipped"] == total and repeat["network_downloads"] == 0
    assert len(repeat["skipped"]) == 4 and not repeat["installed"]
    assert len(blob_store.list_assets(data)) == 4
    target = data / "assets/blobs" / doc["entries"][0]["sha256"]
    target.write_bytes(b"!" * target.stat().st_size)
    assert plan.prepare_store_plan(doc, data / "assets")["status"] != "plan_ready"
    with pytest.raises(LibraryError) as damaged:
        deploy_assets(data, **options)
    assert damaged.value.code == "asset_store_corrupt" and not calls
    record_property("supply", json.dumps({"bytes": total, "network": 2, "hardlinks": 2, "reused": len(repeat["skipped"]),
                                          "damaged": damaged.value.code}))


@pytest.mark.parametrize("defect", ["redirect", "edited-url", "missing-library", "tampered-package", "foreign-library"])
def test_no_unapproved_network_acquisition(tmp_path, accounts, local_mirror, defect):
    from operonsi.libraries import uninstall_library
    from operonsi.libraries.installer import library_path
    from operonsi.libraries.package import WHEEL_DIST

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
            _rebind(doc, version="2.0.0")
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
    assert len(result["installed"]) == 3 and len(result["skipped"]) == 1
    assert result["network_downloads"] == 1 and calls == ["/prices.csv"]
    assert len(blob_store.list_assets(data)) == 3
    content.clear()
    calls.clear()
    repeat = deploy_assets(data, plan=str(path), account=admin, expected_plan=_approved(doc))
    assert not repeat["installed"] and len(repeat["skipped"]) == 4 and not calls
    for source in ({"kind": "https", "url": url + "/prices.csv"},
                   {"kind": "local", "mode": "hardlink", "path": "other.csv"}):
        edited = deepcopy(doc)
        next(item for item in edited["entries"] if item["id"] == "totals")["sources"] = [source]
        other = plan.finalize_plan(edited)
        other_path = tmp_path / "new-plan.json"
        other_path.write_text(json.dumps(other), encoding="utf-8")
        with pytest.raises(LibraryError) as denied:
            deploy_assets(data, plan=str(other_path), account=admin, expected_plan=_approved(other))
        assert denied.value.code == "asset_plan_conflict"
        assert not calls and len(blob_store.list_assets(data)) == 3


def test_selected_host_only_and_real_mirror_fallback(tmp_path, accounts, local_mirror):
    from operonsi.libraries import fetch_library_assets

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
    install_library(data, legacy_wheel(folder))
    result = _resolve(tmp_path, operators="count")
    selected, material = result["plan"], result["plan_path"]
    assert "unrelated.csv" not in str(selected) and "/prices.csv" not in str(selected)
    preview = fetch_library_assets(data, plan=material, dry_run=True)
    assert preview["files_total"] == 1 and preview["link_files"] == 2
    admin, = accounts.list(only="admin")
    local = data / "workspaces" / "admin" / "现有/regions.csv"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(FILES["regions"])
    (local.parents[1] / FILENAME).write_bytes(asset_bytes(RUNTIME))
    content["/first.csv"] = b"!" * len(FILES["prices"])
    content["/mirror.csv"] = FILES["prices"]
    provision = deploy_assets(data, plan=material, account=admin, expected_plan=_approved(selected))
    assert calls == ["/first.csv", "/mirror.csv"] and provision["network_downloads"] == 1
    assert len(provision["installed"]) == 3 and len(blob_store.list_assets(data)) == 3


def test_table_selection_requires_the_same_implementations_when_saving(tmp_path, accounts, monkeypatch, record_property):
    import shutil

    from operonsi import root_cli

    user = accounts.create("selector", "agent")
    token = accounts.login("selector", user["password"], "test", "cli")["token"]
    data = tmp_path / "data"
    ws = analysis.Workspace(data, user["account"])
    example = analysis.discover(library_id="tables", library_version="1.4.2", operator_id="table.m49_region")["example"]
    saved_graph = ws.save(json.dumps(example["graph"]))
    capsule = ws.build(saved_graph["revision"], json.dumps(example["inputs"]))["capsule_id"]
    _install(tmp_path, "https://example.invalid")
    selection = ("--library", "tables", "--operators", "table.m49_region,table.group")
    references = {f"tables@1.4.2:{op}": {"library_id": "tables", "library_version": "1.4.2", "operator_id": op}
                  for op in ("table.group", "table.m49_region")}
    rejected = {}

    def snapshot():
        return {p: p.read_bytes() for p in plan._plan_files(data)}

    def resolve(*args, case=None, error=None):
        before = snapshot()
        out, err = io.StringIO(), io.StringIO()
        command = ["--root", str(tmp_path), "--json", "--token", token, "asset", "resolve", *args, "--save"]
        code = root_cli.main(command, stdout=out, stderr=err)
        assert out.getvalue(), err.getvalue()
        detail = json.loads(out.getvalue())["receipt"]["detail"]
        if error:
            assert code and detail["status"] == "failed" and detail["code"] == error
            assert "plan_path" not in detail and "plan" not in detail and snapshot() == before
            rejected[case] = detail["code"]
        else:
            assert code == 0 and detail["status"] == "succeeded"
            assert plan.load_plan(Path(detail["plan_path"])) == detail["plan"]
            return detail["plan"]

    ctx = {"root": tmp_path, "data": data, "account": "selector", "role": "agent"}
    legacy = {"module": "asset", "kind": "resolve", "library": "tables", "operators": "table.group",
              "version": "1.4.2", "expected_implementations": {"table.group": "1.0.1"}, "save": True}
    assert root_modules.handle(legacy, ctx)["code"] == "invalid_plan"
    resolve(*selection, case="missing-version", error="invalid_plan")
    resolve(*selection, "--version", "1.0.0", case="wrong-version", error="library_not_installed")
    resolve("--library", NAME, "--version", VERSION, "--operators", "table.group",
            case="other", error="operator_not_found")
    resolve("--capsule", capsule, "--version", "1.4.2", case="capsule", error="invalid_plan")
    resolve("--library", "tables", "--version", "1.4.2", "--operators", "table.group,table.group",
            case="duplicate", error="invalid_argument")
    assert not snapshot()
    current = resolve(*selection, "--version", "1.4.2")
    assert current["source"]["implementations"] == references
    changed = tmp_path / "changed-tables"
    shutil.copytree(analysis.TABLES, changed)
    metadata = changed / "table.group" / "operator.json"
    metadata.write_text(json.dumps({**json.loads(metadata.read_bytes()), "library_version": "1.0.1"}),
                        encoding="utf-8")
    monkeypatch.setattr(analysis, "TABLES", changed)
    resolve(*selection, "--version", "1.4.2", case="changed", error="library_invalid")
    frozen = resolve("--capsule", capsule)
    assert {item["operator_id"] for item in frozen["source"]["implementations"].values()} == {
        "table.m49_region", "chart.bar", "report.summary"}
    assert frozen["source"]["implementations"]["tables@1.4.2:table.m49_region"] == references["tables@1.4.2:table.m49_region"]
    assert frozen["entries"] == current["entries"] and frozen["plan_id"] != current["plan_id"]
    assert len(snapshot()) == 2
    record_property("pinned_table_selection", json.dumps(dict(current=current, frozen=frozen, rejected=rejected,
                                                              acceptance=False)))
