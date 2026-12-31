"""Ownership boundaries for graphs and capsules through the root module catalog."""

from __future__ import annotations

import json

from operonsi import root_modules
from operonsi.accounts import Accounts
from operonsi.capsules import build as capsule_build
from legacy_graph_fixture import seed_graph
from test_capsules_v0 import graph_document, resolver


def _graph(graph_id="demo"):
    return graph_document(graph_id=graph_id, name="Demo graph " + graph_id)


def _history(data, graph_id, actor):
    seed_graph(data, _graph(graph_id), created_by=actor)
    return capsule_build.build_capsule(data, graph_id, created_by=actor, resolver=resolver)["capsule_id"]


def _accounts(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("boss", "owner", password="boss-pass-1")
    accounts.create("ada", "admin", password="ada-pass-1")
    accounts.create("alice", "agent", password="alice-pass-1")
    accounts.create("bob", "agent", password="bob-pass-1")
    return accounts


def _ctx(root, account, role="agent"):
    return {
        "root": str(root),
        "data": str(root / "data"),
        "account": account,
        "role": role,
    }


def _call_ctx(ctx, module, kind, **fields):
    return root_modules.handle({"module": module, "kind": kind, **fields}, ctx)


def test_agent_graph_boundaries_and_admin_visibility(tmp_path):
    _accounts(tmp_path)
    alice = _ctx(tmp_path, "alice")
    bob = _ctx(tmp_path, "bob")
    admin = _ctx(tmp_path, "ada", "admin")

    seed_graph(tmp_path / "data", _graph("owned"), created_by="alice")
    assert _call_ctx(bob, "graph", "list")["graphs"] == []
    assert _call_ctx(bob, "graph", "show", graph_id="owned")["code"] == "graph_not_found"
    changed = _graph("owned")
    changed["name"] = "stolen"
    assert _call_ctx(bob, "graph", "save", graph=changed)["code"] == "history_read_only"
    assert _call_ctx(bob, "graph", "delete", graph_id="owned")["code"] == "history_read_only"

    own = _call_ctx(alice, "graph", "list")
    assert own["count"] == 1
    assert own["graphs"][0]["created_by"] == "alice"
    assert _call_ctx(alice, "graph", "show", graph_id="owned")["created_by"] == "alice"

    visible = _call_ctx(admin, "graph", "list")
    assert [row["graph_id"] for row in visible["graphs"]] == ["owned"]
    assert visible["graphs"][0]["created_by"] == "alice"
    assert _call_ctx(admin, "graph", "show", graph_id="owned")["status"] == "succeeded"
    removed = _call_ctx(admin, "graph", "delete", graph_id="owned")
    assert removed["code"] == "history_read_only"
    assert _call_ctx(alice, "graph", "list")["count"] == 1


def test_unowned_legacy_graph_belongs_to_the_owner_and_is_visible_to_admins(tmp_path):
    _accounts(tmp_path)
    seed_graph(tmp_path / "data", _graph("legacy"), created_by="")
    alice = _ctx(tmp_path, "alice")
    boss = _ctx(tmp_path, "boss", "owner")
    admin = _ctx(tmp_path, "ada", "admin")

    assert _call_ctx(alice, "graph", "list")["graphs"] == []
    assert _call_ctx(alice, "graph", "show", graph_id="legacy")["code"] == "graph_not_found"
    assert _call_ctx(alice, "graph", "delete", graph_id="legacy")["code"] == "history_read_only"
    assert _call_ctx(alice, "graph", "save", graph=_graph("legacy"))["code"] == "history_read_only"

    owned = _call_ctx(boss, "graph", "list")
    assert owned["count"] == 1
    assert owned["graphs"][0]["created_by"] == "boss"
    shown = _call_ctx(boss, "graph", "show", graph_id="legacy")
    assert shown["status"] == "succeeded", shown
    assert shown["created_by"] == "boss"

    visible = _call_ctx(admin, "graph", "list")
    assert visible["count"] == 1 and visible["graphs"][0]["created_by"] == "boss"
    assert _call_ctx(admin, "graph", "delete", graph_id="legacy")["code"] == "history_read_only"


def test_recreated_username_cannot_inherit_historical_graphs(tmp_path):
    accounts = _accounts(tmp_path)
    seed_graph(tmp_path / "data", _graph("owned"), created_by="alice")
    alice = _ctx(tmp_path, "alice")
    assert _call_ctx(alice, "graph", "list")["count"] == 1
    accounts.delete("alice")
    accounts.create("alice", "agent", password="second-alice-1")
    assert _call_ctx(alice, "graph", "list")["graphs"] == []
    denied = _call_ctx(alice, "graph", "show", graph_id="owned")
    assert denied == _call_ctx(alice, "graph", "show", graph_id="missing")
    assert denied["code"] == "graph_not_found"
    admin = _ctx(tmp_path, "ada", "admin")
    assert _call_ctx(admin, "graph", "show", graph_id="owned")["created_by"] == "alice"


def test_agent_capsule_boundaries_and_admin_visibility(tmp_path):
    _accounts(tmp_path)
    data = tmp_path / "data"
    actor = _ctx(tmp_path, "alice")
    bob = _ctx(tmp_path, "bob")
    admin = _ctx(tmp_path, "ada", "admin")
    capsule_id = _history(data, "demo", "alice")
    assert _call_ctx(bob, "capsule", "list")["capsules"] == []
    for ctx in (actor, admin):
        listed = _call_ctx(ctx, "capsule", "list")
        assert listed["count"] == 1 and listed["capsules"][0]["created_by"] == "alice"
    for ctx in (actor, bob, admin):
        for module, verb in (("capsule", "verify"), ("capsule", "export"), ("run", "run"), ("run", "resume")):
            reply = _call_ctx(ctx, module, verb, id=capsule_id, out=str(tmp_path / "export.json"))
            assert reply["code"] == "history_read_only"
    assert not (tmp_path / "export.json").exists()


def test_unowned_capsule_uses_root_owner_and_explicit_mapping_creator_is_honoured(tmp_path):
    _accounts(tmp_path)
    data = tmp_path / "data"
    seed_graph(data, _graph("legacy"), created_by="alice")
    legacy = capsule_build.build_capsule(data, "legacy", created_by="", resolver=resolver)
    explicit = capsule_build.build_capsule(
        data, "legacy",
        created_by={"root_id": "root-7", "account": "bob"},
        resolver=resolver,
    )

    alice = _ctx(tmp_path, "alice")
    bob = _ctx(tmp_path, "bob")
    boss = _ctx(tmp_path, "boss", "owner")
    admin = _ctx(tmp_path, "ada", "admin")
    assert _call_ctx(alice, "capsule", "list")["capsules"] == []
    assert _call_ctx(alice, "capsule", "export", id=legacy["capsule_id"], out=str(tmp_path / "no.json"))["code"] == "history_read_only"

    owned = _call_ctx(boss, "capsule", "list")
    by_id = {row["capsule_id"]: row for row in owned["capsules"]}
    assert by_id[legacy["capsule_id"]]["created_by"] == "boss"
    assert by_id[explicit["capsule_id"]]["created_by"] == "bob"
    assert _call_ctx(boss, "capsule", "verify", id=legacy["capsule_id"])["code"] == "history_read_only"

    assert _call_ctx(bob, "capsule", "list")["capsules"] == []
    bob_rows = _call_ctx({**bob, "root_id": "root-7"}, "capsule", "list")["capsules"]
    assert [row["capsule_id"] for row in bob_rows] == [explicit["capsule_id"]]
    assert bob_rows[0]["created_by"] == "bob"
    assert _call_ctx(bob, "capsule", "verify", id=explicit["capsule_id"])["code"] == "history_read_only"
    assert _call_ctx(bob, "capsule", "export", id=legacy["capsule_id"], out=str(tmp_path / "no2.json"))["code"] == "history_read_only"

    visible = _call_ctx(admin, "capsule", "list")
    assert {row["capsule_id"] for row in visible["capsules"]} == {legacy["capsule_id"], explicit["capsule_id"]}


def test_import_cannot_reassign_a_historical_capsule(tmp_path):
    _accounts(tmp_path)
    data = tmp_path / "data"
    original_id = _history(data, "demo", "alice")
    original = capsule_build.load_capsule(data, original_id)
    before = {p: p.read_bytes() for p in (data / "capsules").rglob("*.json")}
    exported = tmp_path / "other.json"
    for creator in ("alice", "bob", "mallory"):
        exported.write_text(json.dumps({**original["document"], "created_by": creator}), encoding="utf-8")
        rejected = _call_ctx(_ctx(tmp_path, "bob"), "capsule", "import", file=str(exported))
        assert rejected["code"] == "history_read_only"
    assert {p: p.read_bytes() for p in (data / "capsules").rglob("*.json")} == before
    assert _call_ctx(_ctx(tmp_path, "bob"), "capsule", "list")["capsules"] == []
    assert capsule_build.load_capsule(data, original_id)["created_by"] == "alice"


def test_owner_and_second_admin_share_graph_and_capsule_visibility(tmp_path):
    _accounts(tmp_path)
    alice = _ctx(tmp_path, "alice")
    bob = _ctx(tmp_path, "bob")
    boss = _ctx(tmp_path, "boss", "owner")
    ada = _ctx(tmp_path, "ada", "admin")

    alice_cid = _history(tmp_path / "data", "alice-graph", "alice")
    ada_cid = _history(tmp_path / "data", "ada-graph", "ada")

    expected = {"alice-graph": "alice", "ada-graph": "ada"}
    for admin_ctx in (boss, ada):
        graphs = _call_ctx(admin_ctx, "graph", "list")["graphs"]
        assert {row["graph_id"]: row["created_by"] for row in graphs} == expected
        for graph_id in expected:
            assert _call_ctx(admin_ctx, "graph", "show", graph_id=graph_id)["status"] == "succeeded"
        capsules = _call_ctx(admin_ctx, "capsule", "list")["capsules"]
        assert {row["capsule_id"] for row in capsules} == {alice_cid, ada_cid}
        for capsule_id in (alice_cid, ada_cid):
            assert _call_ctx(admin_ctx, "capsule", "verify", id=capsule_id)["code"] == "history_read_only"

    assert [row["graph_id"] for row in _call_ctx(alice, "graph", "list")["graphs"]] == ["alice-graph"]
    assert [row["capsule_id"] for row in _call_ctx(alice, "capsule", "list")["capsules"]] == [alice_cid]
    assert _call_ctx(alice, "capsule", "verify", id=ada_cid)["code"] == "history_read_only"
    assert _call_ctx(bob, "graph", "list")["graphs"] == []
    assert _call_ctx(bob, "capsule", "list")["capsules"] == []
