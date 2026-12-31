"""One distinguishable saved selection per entry, docs/protocol/asset-plan.md."""

import json
import os

import pytest

from operonsi import analysis, mcp_server, root_modules
from operonsi.accounts import Accounts
from operonsi.assets import plan, saved
from runtime_assets import select_links
from test_analysis_surfaces import analysts
from test_verify_saved_assets import ref


def selection(accounts, username, *names):
    data = accounts.data_root
    actor, = accounts.list(only=username)
    access = saved.PlanAccess(accounts, actor, saved.local_identity(data.parent, data))
    document = analysis.Workspace(data, actor).asset_plan(access.creator(), version="1.4.2", names=names)
    return saved.import_plan(data, document, access)


def listing(person, accounts, key):
    data = accounts.data_root
    headers = {"Authorization": "Bearer " + person.token}
    page = person.client.get("/api/asset-plans", headers=headers).raise_for_status().json()
    ctx = {"root": data.parent, "data": data, "account": "alice", "role": "agent"}
    inventory = root_modules.handle({"module": "asset", "kind": "list"}, ctx)
    status = root_modules.handle({"module": "asset", "kind": "status"}, ctx)
    result = mcp_server.dispatch_tool(data.parent, key, "asset.list", {})
    return page, inventory, status, result["receipt"]["detail"]


def check_listed(records, visible, partial):
    page, inventory, status, mcp = records
    assert all(doc.get("plans_incomplete", False) is partial for doc in records)
    assert [ref(item) for item in page["plans"]] == visible
    assert status["plans"] == len(visible)
    for report in (inventory, mcp):
        assert report["plans"] == [r["plan_id"] + ".json" for r in visible]
        assert report["verification_refs"] == visible


@pytest.mark.parametrize("problem", ["truncated", "invalid-encoding", "invalid-metadata",
                                     "duplicate", "wrong-name", "alias", "folder"])
def test_valid_selections_stay_usable_without_claiming_a_full_list(analysts, tmp_path, problem, record_property):
    alice, _ = analysts
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    key = accounts.issue_mcp_key("alice", scope="asset.list")["key"]
    good = selection(accounts, "alice", "table.m49_region")
    affected = selection(accounts, "alice", "table.group", "table.m49_region")
    invisible = selection(accounts, "bob", "table.m49_region")
    ordered = sorted([good, affected], key=lambda doc: (doc["created_at"], doc["plan_id"]))
    actual = listing(alice, accounts, key)
    check_listed(actual, list(map(ref, ordered)), False)
    assert invisible["plan_id"] not in str(actual)
    target = plan.plan_path(data, affected["plan_id"])
    original = target.read_bytes()
    target.chmod(0o600)
    if problem == "truncated":
        target.write_bytes(b'{"detail":"do-not-display-3262"')
    elif problem == "invalid-encoding":
        target.write_bytes(b"\x81")
    elif problem == "invalid-metadata":
        target.write_bytes(json.dumps({**affected, "created_at": "\ud800"}).encode())
    elif problem == "duplicate":
        other = data / plan.PLAN_DIR / target.name
        other.parent.mkdir(exist_ok=True)
        other.write_bytes(original)
    elif problem == "wrong-name":
        target.rename(target.with_name("f" * 64 + ".json"))
    elif problem == "alias":
        os.link(target, tmp_path / "other.json")
    else:
        target.rename(tmp_path / "original.json")
        target.mkdir()
    records = listing(alice, accounts, key)
    check_listed(records, [ref(good)], True)
    for excluded in (str(tmp_path), affected["plan_id"], invisible["plan_id"], "do-not-display-3262"):
        assert excluded not in str(records)
    assert alice.http("verify-assets", **ref(good))["entries"][0]["state"] == "missing"
    assert not (data / "assets/blobs").exists()
    record_property("partial_" + problem, json.dumps({"visible": ref(good), "incomplete": True}))


@pytest.mark.parametrize("action", ["save", "delete", "upload"])
def test_ambiguous_plans_are_not_editable_by_guessing(analysts, tmp_path, action):
    alice, _ = analysts
    headers = {"Authorization": "Bearer " + alice.token}
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    document = selection(accounts, "alice", "table.m49_region")
    target = plan.plan_path(data, document["plan_id"])
    backup = data / plan.PLAN_DIR / target.name
    backup.parent.mkdir(exist_ok=True)
    original = target.read_bytes()
    backup.write_bytes(original)
    payload = document
    if action == "delete":
        route = "/api/asset-plans/delete"
        body = {"plan_id": document["plan_id"]}
    else:
        route = "/api/asset-plans/save"
        if action == "save":
            payload = select_links(document)
            payload["entries"][1]["sources"][0]["path"] = "choice.csv"
        body = {"plan": payload, "upload": action == "upload"}
    response = alice.client.post(route, headers=headers, json=body)
    assert response.status_code in (409, 422)
    assert response.json()["error"]["code"] == "asset_plan_invalid"
    assert target.read_bytes() == backup.read_bytes() == original


def test_cli_and_studio_agree_after_one_selection_becomes_ambiguous(analysts, tmp_path, record_property):
    from contextlib import redirect_stderr, redirect_stdout
    from io import StringIO

    from operonsi import entry

    alice, _ = analysts
    headers = {"Authorization": "Bearer " + alice.token}
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    good = selection(accounts, "alice", "table.m49_region")
    bad = selection(accounts, "alice", "table.group")
    other = selection(accounts, "bob", "table.m49_region")
    original = plan.plan_path(data, bad["plan_id"])
    copy = data / plan.PLAN_DIR / ("legacy-" + bad["plan_id"][:12] + ".json")
    copy.parent.mkdir(exist_ok=True)
    raw = original.read_bytes()
    copy.write_bytes(raw)

    def read(expected, partial):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = entry.main(["--root", str(tmp_path), "--json", "--token", alice.token, "asset", "list", "--plans"])
        assert code == 0, err.getvalue()
        cli = json.loads(out.getvalue())["receipt"]["detail"]
        studio = alice.client.get("/api/asset-plans", headers=headers).raise_for_status().json()
        assert cli.get("plans_incomplete", False) == studio.get("plans_incomplete", False) == partial
        assert sorted(doc["plan_id"] for doc in studio["plans"]) == sorted(expected)
        assert sorted(doc["plan_id"] for doc in cli["verification_refs"]) == sorted(expected)
        assert other["plan_id"] not in str([cli, studio])

    def rejected(action, **body):
        denied = alice.client.post("/api/asset-plans/" + action, headers=headers, json=body)
        assert denied.is_client_error and denied.json()["error"]["code"] == "asset_plan_invalid"

    read([good["plan_id"]], True)
    rejected("delete", plan_id=bad["plan_id"])
    rejected("save", plan=bad)
    assert original.read_bytes() == copy.read_bytes() == raw
    copy.write_bytes(b"{")
    read([good["plan_id"]], True)
    rejected("delete", plan_id=bad["plan_id"])
    assert original.read_bytes() == raw
    copy.unlink()
    read([good["plan_id"], bad["plan_id"]], False)
    record_property("plan_restore", json.dumps({"intact": good["plan_id"], "restored": bad["plan_id"]}))


@pytest.mark.parametrize("problem", ["broken-directory", "link-directory", "damaged-copy", "duplicate-on-edit"])
def test_exclusive_saved_plan_update_rechecks_candidates(analysts, tmp_path, problem, monkeypatch):
    from contextlib import contextmanager
    from test_analysis_sync_recovery import directory_link

    alice, _ = analysts
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    document = selection(accounts, "alice", "table.m49_region")
    target = plan.plan_path(data, document["plan_id"])
    raw = target.read_bytes()
    also = data / plan.PLAN_DIR / target.name
    if problem == "broken-directory":
        also.parent.write_bytes(b"not a directory")
    elif problem == "link-directory":
        folder = tmp_path / "unrelated"
        folder.mkdir()
        directory_link(also.parent, folder)
    elif problem == "damaged-copy":
        also.parent.mkdir()
        also.write_bytes(b"{}")
    else:
        exclusive = plan._exclusive

        @contextmanager
        def add_copy_before_lock(root):
            with exclusive(root):
                also.parent.mkdir(exist_ok=True)
                also.write_bytes(raw)
                yield

        monkeypatch.setattr(plan, "_exclusive", add_copy_before_lock)
    changed = select_links(document)
    changed["entries"][1]["sources"][0]["path"] = "second.csv"
    reply = alice.client.post("/api/asset-plans/save", headers={"Authorization": "Bearer " + alice.token},
                              json={"plan": changed})
    assert reply.status_code == 422 and reply.json()["error"]["code"] == "asset_plan_invalid"
    assert target.read_bytes() == raw
    check_listed(listing(alice, accounts, accounts.issue_mcp_key("alice", scope="asset.list")["key"]), [], True)


@pytest.mark.parametrize("problem", ["duplicate", "folder-link", "older-copy", "edited-after-import"])
def test_extract_again_never_guesses_or_creates_a_second_selection(analysts, tmp_path, problem):
    from test_analysis_sync_recovery import directory_link

    alice, _ = analysts
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    original = selection(accounts, "alice", "table.m49_region")
    target = plan.plan_path(data, original["plan_id"])
    old = data / plan.PLAN_DIR / target.name
    if problem == "duplicate":
        old.parent.mkdir(exist_ok=True)
        old.write_bytes(target.read_bytes())
    elif problem == "folder-link":
        target.parent.rename(tmp_path / "unrelated")
        directory_link(target.parent, tmp_path / "unrelated")
    elif problem == "older-copy":
        old.parent.mkdir(exist_ok=True)
        target.rename(old)
        target = old
    else:
        changed = select_links(original)
        changed["entries"][1]["sources"][0]["path"] = "revised.csv"
        doc = alice.client.post("/api/asset-plans/save", headers={"Authorization": "Bearer " + alice.token},
                                json={"plan": changed}).raise_for_status().json()["plan"]
        assert doc["content_sha256"] != original["plan_id"]
    content = target.read_bytes()
    context = {"root": tmp_path, "data": data, "account": "alice", "role": "agent"}
    result = root_modules.handle({"module": "asset", "kind": "resolve", "library": "tables", "save": True,
                                  "operators": "table.m49_region", "version": "1.4.2"}, context)
    assert target.read_bytes() == content
    if problem in ("duplicate", "folder-link"):
        assert result.get("code") == "asset_plan_invalid" and "plan" not in result
    else:
        assert result["plan"] == json.loads(content) and plan._plan_files(data) == [target]


def test_store_id_selection_cannot_show_or_remove_a_duplicate(analysts, tmp_path):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    document = selection(accounts, "alice", "table.m49_region")
    key = document["plan_id"]
    first = plan.plan_path(data, key)
    other = data / plan.PLAN_DIR / first.name
    other.parent.mkdir(exist_ok=True)
    content = first.read_bytes()
    other.write_bytes(content)
    for action in (plan.resolve_plan, plan.plan_path, plan.remove_plan):
        with pytest.raises(plan.AssetError) as conflict:
            action(data, key)
        assert conflict.value.code == "asset_plan_invalid"
        assert first.read_bytes() == content and other.read_bytes() == content


@pytest.mark.parametrize("problem", ["duplicate", "only-in-other-folder", "unreadable", "linked-directory"])
def test_read_only_resolution_checks_both_folders(tmp_path, problem):
    from operonsi.assets import inspection
    from test_asset_resolver_plan_v0 import _resolved_plan
    from test_analysis_sync_recovery import directory_link

    document, _ = _resolved_plan(tmp_path)
    data = tmp_path / "data"
    original = data / plan.PLAN_DIR / (document["plan_id"] + ".json")
    second = data / plan.ASSET_PLAN_DIR / original.name
    raw = original.read_bytes()
    if problem == "linked-directory":
        (tmp_path / "elsewhere").mkdir()
        directory_link(second.parent, tmp_path / "elsewhere")
    else:
        second.parent.mkdir()
        if problem == "only-in-other-folder":
            original.rename(second)
            assert inspection.saved_match(data, document["plan_id"]) == (second, document)
            assert not original.exists() and second.read_bytes() == raw
            return
        second.write_bytes(b"{" if problem == "unreadable" else raw)
    with pytest.raises(plan.AssetError) as error:
        inspection.saved_match(data, document["plan_id"])
    assert error.value.code == "asset_plan_invalid" and original.read_bytes() == raw


def test_store_cli_hides_damaged_selection_and_discloses_partial_listing(analysts, tmp_path, capsys):
    from argparse import Namespace

    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    document = selection(accounts, "alice", "table.group")
    good = selection(accounts, "alice", "table.m49_region")
    path = plan.plan_path(data, document["plan_id"])
    path.chmod(0o600)
    path.write_bytes(b"invalid")
    plan.execute_assets(Namespace(assets_action="plan", plan_action="list", store=data))
    inventory = json.loads(capsys.readouterr().out)
    assert inventory["plans_incomplete"] is True and inventory["count"] == 1
    assert inventory["plans"][0]["plan_id"] == good["plan_id"] and document["plan_id"] not in str(inventory)
    assert plan.list_plans(data) == [good]


def test_a_short_name_collision_does_not_replace_an_existing_selection(analysts, tmp_path):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    actor, = accounts.list(only="alice")
    access = saved.PlanAccess(accounts, actor, saved.local_identity(tmp_path, data))
    doc = analysis.Workspace(data, actor).asset_plan(access.creator(), version="1.4.2", names=["table.group"])
    fresh = plan.finalize_plan(doc)
    taken = data / plan.ASSET_PLAN_DIR / plan._published_name(fresh, plan.plan_origin(fresh))
    taken.parent.mkdir()
    other = {**fresh, "content_sha256": fresh["plan_id"], "plan_id": fresh["plan_id"][:16] + "a" * 48}
    raw = json.dumps(plan.validate_plan(other)).encode()
    taken.write_bytes(raw)
    with pytest.raises(plan.AssetError) as conflict:
        plan.publish_plan(data, fresh)
    assert conflict.value.code == "asset_plan_exists" and taken.read_bytes() == raw


@pytest.mark.parametrize("success", [True, False])
def test_local_deployment_material_cannot_change_saved_inventory(tmp_path, success):
    from fastapi.testclient import TestClient
    from operonsi.libraries import LibraryError, deploy_assets
    from src.web.v0 import create_app
    from test_asset_resolver_plan_v0 import _accounts, _headers, _resolved_plan, _resource_plan

    accounts = _accounts(tmp_path)
    historical, _ = _resolved_plan(tmp_path)
    data = accounts.data_root
    source = data / "workspaces/owner/rows.csv"
    source.parent.mkdir(exist_ok=True)
    source.write_bytes(b"a,b\n1,2\n")
    doc = _resource_plan(source)
    with TestClient(create_app(tmp_path)) as client:
        owner = _headers(client, "owner", "owner-pass-1")
        alice = _headers(client, "alice", "alice-pass-1")

        def listing(headers):
            return client.get("/api/asset-plans", headers=headers).raise_for_status().json()["plans"]

        before = listing(alice)
        assert [item["plan_id"] for item in before] == [historical["plan_id"]]
        assert not listing(owner)
        files = plan._plan_files(data)
        staged = client.post("/api/plans", headers=owner, json={"document": doc}).raise_for_status().json()
        admin, = accounts.list(only="owner")
        args = dict(plan=staged["path"], account=admin, mode="copy")
        if success:
            result = deploy_assets(data, **args)
            assert result["plan_id"] == doc["plan_id"] and [row["id"] for row in result["installed"]] == ["rows"]
        else:
            source.unlink()
            with pytest.raises(LibraryError):
                deploy_assets(data, **args)
        assert listing(alice) == before and not listing(owner)
    assert plan._plan_files(data) == files
    folder = data / plan.ASSET_PLAN_DIR
    assert not folder.exists() or not [p for p in folder.iterdir() if p.is_file()]


def test_injecting_a_declared_selection_cannot_choose_one_copy(analysts, tmp_path):
    from operonsi.assets.inject import inject_from_capsule

    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    document = selection(accounts, "alice", "table.m49_region")
    path = plan.plan_path(data, document["plan_id"])
    raw = path.read_bytes()
    other = data / plan.PLAN_DIR / ("import-" + document["plan_id"][:16] + ".json")
    other.parent.mkdir()
    other.write_bytes(raw)
    package = tmp_path / "staged"
    package.mkdir()
    (package / "asset-plan.json").write_bytes(raw)
    with pytest.raises(plan.AssetError) as error:
        inject_from_capsule(data, package)
    assert error.value.code == "asset_plan_invalid" and path.read_bytes() == other.read_bytes() == raw
