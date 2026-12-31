"""Library selections on asset.list, docs/protocol/{asset-plan,operator-library}.md."""

import asyncio
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from operonsi import entry, mcp_server, root_modules
from operonsi.accounts import Accounts
from operonsi.assets import plan, saved
from sales_library import NAME, RUNTIME, VERSION, _install, _source
from test_analysis_surfaces import analysts
from test_selected_library_assets import _label as _operator_label, _rebind, _resolve, accounts
from test_verify_saved_assets import ref


URL = "https://source.invalid/private-sales"


def _list(root, username="alice", role="agent"):
    ctx = {"root": root, "data": root / "data", "account": username, "role": role}
    result = root_modules.handle({"module": "asset", "kind": "list"}, ctx)
    assert result["status"] == "succeeded"
    return result


def _label(doc):
    source = doc["source"]
    return {"plan_id": doc["plan_id"], "library": NAME, "library_version": source["library_version"],
            "operators": sorted(ref["operator_id"] for ref in source["implementations"].values())}


def _reports(alice, accounts):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = entry.main(["--root", str(alice.root), "--json", "--token", alice.token, "asset", "list", "--plans"])
    assert code == 0
    headers = {"Authorization": "Bearer " + alice.token}
    reply = alice.client.post("/api/execute", headers=headers, json={"command": "asset.list", "args": {}})
    assert reply.status_code == 200 and reply.json()["ok"]
    key = accounts.issue_mcp_key("alice", scope="asset.list,analysis.verify-assets")["key"]

    async def read():
        server = mcp_server.build_server(alice.root, key)
        async with create_connected_server_and_client_session(server) as session:
            tools = {t.name for t in (await session.list_tools()).tools}
            assert tools == {"asset__list", "analysis__verify_assets"}
            result = await session.call_tool("asset__list", {})
            assert not result.isError
            return json.loads(result.content[0].text)

    return [json.loads(out.getvalue())["receipt"]["detail"], reply.json()["result"],
            asyncio.run(read())["receipt"]["detail"]]


def test_exact_library_release_and_operator_ids_on_all_surfaces(analysts, tmp_path, record_property):
    alice, _ = analysts
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    versions = ["1.9.0", "1.10.0"]
    for version in versions:
        _install(tmp_path, URL, version=version, union=True)
    first, second = [_resolve(tmp_path, version=v, operators="count")["plan"] for v in versions]
    assert first["entries"] == second["entries"] and first["plan_id"] != second["plan_id"]
    empty = _resolve(tmp_path, version=versions[0], operators="empty")["plan"]
    assert [e["id"] for e in empty["entries"]] == [RUNTIME]
    hidden = _resolve(tmp_path, user="bob", version=versions[1], operators="total")["plan"]
    actor, = accounts.list(only="alice")
    access = saved.PlanAccess(accounts, actor, saved.local_identity(tmp_path, accounts.data_root))
    edited = deepcopy(first)
    edited["entries"][1]["sources"][0]["path"] = "修订/地区.csv"
    current = saved.save_plan(accounts.data_root, edited, access)
    assert current["plan_id"] == first["plan_id"] != current["content_sha256"]
    expected = sorted([current, second, empty], key=lambda doc: (doc["created_at"], doc["plan_id"]))
    records = _reports(alice, accounts)
    for item in records:
        assert item["library_plans"] == [_label(doc) for doc in expected]
        assert item["verification_refs"] == [ref(doc) for doc in expected]
        assert not item.get("plans_incomplete")
        assert all(s not in str(item["library_plans"]) for s in (
            "alice", "bob", hidden["plan_id"], str(tmp_path), "修订", URL, "regions.csv", "prices.csv"))
    matching, = [row for row in records[-1]["library_plans"]
                 if row["library"] == NAME and row["library_version"] == "1.9.0"
                 and row["operators"] == ["count"]]
    pair, = [r for r in records[-1]["verification_refs"] if r["plan_id"] == matching["plan_id"]]
    assert pair == ref(current)
    report = alice.mcp("verify_assets", **pair)
    assert report == alice.http("verify-assets", **pair) == alice.cli("verify-assets", **pair)
    assert report["entry_count"] == 3 and {e["state"] for e in report["entries"]} == {"missing"}
    alice.mcp("verify_assets", error="asset_plan_changed", **ref(first))
    assert _list(tmp_path, "bob")["library_plans"] == [_label(hidden)]
    assert not (accounts.data_root / "assets" / "blobs").exists()
    record_property("visible", json.dumps({"library_plans": records[-1]["library_plans"], "selected": pair}))


def test_tool_describes_matching_without_guessing():
    tools = {item.name: item for item in mcp_server.tool_definitions(account={"role": "agent"})}
    listing = tools["asset__list"]
    assert "plans_incomplete" in tools["analysis__verify_assets"].description
    for term in ("library_plans", "library_version", "operators", "verification_refs", "plan_id",
                 "content_sha256", "plans_incomplete", "explicit plan ID"):
        assert term in listing.description


@pytest.mark.parametrize("change", ["operator", "version", "location", "empty", "references"])
def test_fabricated_origin_never_becomes_a_library_match(tmp_path, accounts, change):
    _install(tmp_path, URL)
    data = accounts.data_root
    good = _resolve(tmp_path, operators="total")["plan"]
    fake = _resolve(tmp_path, operators="count,total", save=False)["plan"]
    count, total = _operator_label("count"), _operator_label("total")
    if change == "operator":
        _rebind(fake, renamed={"count": "different"})
    elif change == "version":
        _rebind(fake, version="9.8.7")
    elif change == "location":
        fake["entries"][0]["sources"][0]["url"] = "https://unapproved.invalid/secret"
    elif change == "empty":
        fake.update(entries=[], bytes_total=0, operators={count: [], total: []})
        fake["source"]["files"] = []
    else:
        refs = fake["operators"]
        refs[count], refs[total] = refs[total], refs[count]
    # A well-formed upload passes the plan's own digest and shape checks.
    actor, = accounts.list(only="alice")
    access = saved.PlanAccess(accounts, actor, saved.local_identity(tmp_path, data))
    imported = saved.import_plan(data, plan.finalize_plan(fake), access)
    result = _list(tmp_path)
    assert result["library_plans"] == [_label(good)] and result["plans_incomplete"] is True
    assert ref(imported) in result["verification_refs"] and ref(good) in result["verification_refs"]
    assert "unapproved" not in str(result) and "9.8.7" not in str(result)
    # An invisible plan cannot make a different account's inventory look partial.
    hidden = _list(tmp_path, "bob")
    assert hidden["library_plans"] == hidden["verification_refs"] == []
    assert not hidden.get("plans_incomplete")


@pytest.mark.parametrize("problem", ["removed", "corrupted", "unreadable"])
def test_unavailable_library_keeps_the_explicit_reference(analysts, tmp_path, problem, monkeypatch):
    from operonsi.assets import library_files
    from operonsi.libraries import uninstall_library
    from operonsi.libraries.installer import library_path
    from operonsi.libraries.package import WHEEL_DIST

    alice, _ = analysts
    data = tmp_path / "data"
    _install(tmp_path, URL)
    doc = _resolve(tmp_path, operators="count")["plan"]
    assert _list(tmp_path)["library_plans"] == [_label(doc)]
    if problem == "removed":
        uninstall_library(data, NAME, VERSION)
    elif problem == "corrupted":
        path = library_path(data, NAME, VERSION) / WHEEL_DIST / NAME / "operators" / "count.asset-plan.json"
        path.write_bytes(path.read_bytes() + b" ")
    else:
        def unreadable(*args):
            raise OSError("private-path-do-not-display")

        monkeypatch.setattr(library_files, "check_provenance", unreadable)
    result = _list(tmp_path)
    assert result["library_plans"] == [] and result["plans_incomplete"] is True
    assert result["verification_refs"] == [ref(doc)]
    assert "private-path" not in str(result) and str(tmp_path) not in str(result)
    pair, = result["verification_refs"]
    assert alice.mcp("verify_assets", **pair)["entry_count"] == 3


@pytest.mark.parametrize("problem", ["truncated", "malformed", "duplicate", "unreadable"])
def test_damaged_record_cannot_hide_other_labels(tmp_path, accounts, problem):
    data = accounts.data_root
    _install(tmp_path, URL)
    good = _resolve(tmp_path, operators="count,total")["plan"]
    affected = _resolve(tmp_path, operators="count")["plan"]
    path = plan.plan_path(data, affected["plan_id"])
    path.chmod(0o600)
    if problem == "truncated":
        path.write_bytes(b'{"private":"hidden-value"')
    elif problem == "malformed":
        affected["source"]["implementations"] = ["hidden-value"]
        path.write_text(json.dumps(affected), encoding="utf-8")
    elif problem == "duplicate":
        other = data / plan.PLAN_DIR / path.name
        other.parent.mkdir(exist_ok=True)
        other.write_bytes(path.read_bytes())
    else:
        path.rename(tmp_path / "intact")
        path.mkdir()
    result = _list(tmp_path)
    assert result["plans_incomplete"] is True and result["library_plans"] == [_label(good)]
    assert result["verification_refs"] == [ref(good)]
    assert affected["plan_id"] not in str(result) and "hidden-value" not in str(result)


def test_manual_metadata_and_older_sources_do_not_claim_a_match(tmp_path, accounts):
    from test_asset_resolver_plan_v0 import _resolved_plan

    data = accounts.data_root
    _install(tmp_path, URL)
    expected = _resolve(tmp_path, operators="empty")["plan"]
    legacy = plan.finalize_plan({
        "schema": plan.SCHEMA_ID, "created_by": expected["created_by"], "entries": expected["entries"],
        "source": {name: value for name, value in expected["source"].items() if name != "files"},
        "operators": expected["operators"],
    })
    plan.publish_plan(data, legacy, origin=expected["origin"])
    earlier, _ = _resolved_plan(tmp_path)
    older = data / plan.PLAN_DIR / (earlier["plan_id"] + ".json")
    older.chmod(0o600)
    older.write_text(json.dumps({**earlier, "source": expected["source"], "operators": expected["operators"]}),
                     encoding="utf-8")
    table = root_modules.handle({"module": "asset", "kind": "resolve", "save": True, "library": "tables",
                                 "operators": "table.group", "version": "1.4.2"},
                                {"root": tmp_path, "data": data, "account": "alice", "role": "agent"})["plan"]
    result = _list(tmp_path)
    table_label = dict(plan_id=table["plan_id"], library="tables", library_version="1.4.2", operators=["table.group"])
    assert sorted(result["library_plans"], key=lambda item: item["library"]) == [_label(expected), table_label]
    assert not result.get("plans_incomplete")
    assert {row["plan_id"] for row in result["verification_refs"]} == {
        doc["plan_id"] for doc in (expected, legacy, table)}
    assert earlier["plan_id"] + ".json" in result["plans"]


def test_account_reuse_and_overlapping_visible_choices(tmp_path, accounts):
    data = accounts.data_root
    _install(tmp_path, URL)
    doc = _resolve(tmp_path, operators="count")["plan"]
    second = deepcopy(doc)
    second["entries"][1]["sources"][0]["path"] = "different.csv"
    actor, = accounts.list(only="alice")
    access = saved.PlanAccess(accounts, actor, saved.local_identity(tmp_path, data))
    imported = saved.import_plan(data, plan.finalize_plan(second), access)
    result = _list(tmp_path)
    expected = sorted([doc, imported], key=lambda d: (d["created_at"], d["plan_id"]))
    assert result["library_plans"] == [_label(item) for item in expected]
    assert len({item["plan_id"] for item in result["library_plans"]}) == 2
    accounts.delete("alice")
    accounts.create("alice", "agent")
    assert _list(tmp_path)["library_plans"] == []
    assert _list(tmp_path, "admin", "admin")["library_plans"] == result["library_plans"]


def test_operator_versions_are_rejected_and_labels_use_the_library_release(tmp_path, accounts):
    from operonsi.libraries import LibraryError, build_library_wheel, install_library
    from library_fixtures import legacy_wheel

    folder = tmp_path / "distribution"
    manifest = _source(folder, URL)
    manifest["operators"][1]["version"] = "3.2.1"
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(LibraryError) as error:
        build_library_wheel(folder)
    assert error.value.code == "library_manifest_invalid"
    del manifest["operators"][1]["version"]
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    install_library(accounts.data_root, legacy_wheel(folder))
    doc = _resolve(tmp_path, operators="total,count")["plan"]
    assert _list(tmp_path)["library_plans"] == [{
        "plan_id": doc["plan_id"], "library": NAME, "library_version": VERSION,
        "operators": ["count", "total"],
    }]


def test_partial_list_never_promotes_a_single_remaining_match(analysts, tmp_path, monkeypatch):
    from operonsi.assets import library_files

    alice, _ = analysts
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    _install(tmp_path, URL)
    older = _resolve(tmp_path, version=VERSION, operators="count")["plan"]
    _install(tmp_path, URL, version="2.0.0")
    newer = _resolve(tmp_path, version="2.0.0", operators="count")["plan"]
    private = _resolve(tmp_path, user="bob", operators="total")["plan"]
    path = plan.plan_path(data, older["plan_id"])
    path.chmod(0o600)
    path.write_bytes(b'{"private":"do-not-display"')
    checked = library_files.check_provenance

    def ensure_visible(root, doc):
        assert doc["plan_id"] == newer["plan_id"]
        return checked(root, doc)

    monkeypatch.setattr(library_files, "check_provenance", ensure_visible)
    for result in _reports(alice, accounts):
        assert result["plans_incomplete"] is True
        assert result["library_plans"] == [_label(newer)]
        assert result["verification_refs"] == [ref(newer)]
        assert all(term not in str(result) for term in ("do-not-display", private["plan_id"], older["plan_id"]))
    assert alice.mcp("verify_assets", **ref(newer))["entry_count"] == 3
