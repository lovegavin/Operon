"""Ownership boundaries for graphs and capsules through the root module catalog."""

from __future__ import annotations

import copy
import json

from operon import root_modules
from operon.accounts import Accounts
from operon.capsules import build as capsule_build
from operon.graphs import store as graph_store


def _declaration(slot=("python", 1), params_schema=None, outputs=("result",)):
    declaration = {
        "title": "stub operator",
        "entry": "demo.operators",
        "params_schema": params_schema or {"type": "object", "properties": {}},
        "outputs": [{"name": name, "media_type": "application/json"} for name in outputs],
        "artifacts": [],
    }
    if slot is not None:
        declaration["runtime"] = {"slot": {"name": slot[0], "protocol": slot[1]}}
    return declaration


DECLARATIONS = {
    ("demo", "1.0.0", "demo.load"): _declaration(outputs=("rows",)),
    ("demo", "1.0.0", "demo.write"): _declaration(
        slot=("python", 2),
        params_schema={
            "type": "object",
            "properties": {"format": {"type": "string"}},
            "required": ["format"],
        },
        outputs=("written",),
    ),
}


def resolver(name, version, operator):
    return DECLARATIONS.get((name, version, operator))


def _graph(graph_id="demo"):
    return copy.deepcopy({
        "graph_id": graph_id,
        "name": "Demo graph " + graph_id,
        "nodes": [
            {
                "id": "load",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.load",
                },
                "params": {},
            },
            {
                "id": "write",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.write",
                },
                "params": {"format": "json"},
            },
        ],
        "edges": [{"from": "load", "to": "write", "to_input": "rows"}],
    })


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

    saved = _call_ctx(alice, "graph", "save", graph=_graph("owned"))
    assert saved["status"] == "succeeded", saved
    assert root_modules._graph_owner(alice, "owned")[0] == "alice"

    assert _call_ctx(bob, "graph", "list")["graphs"] == []
    assert _call_ctx(bob, "graph", "show", graph_id="owned")["code"] == "forbidden"
    changed = _graph("owned")
    changed["name"] = "stolen"
    assert _call_ctx(bob, "graph", "save", graph=changed)["code"] == "forbidden"
    assert _call_ctx(bob, "graph", "delete", graph_id="owned")["code"] == "forbidden"

    own = _call_ctx(alice, "graph", "list")
    assert own["count"] == 1
    assert own["graphs"][0]["created_by"] == "alice"
    assert _call_ctx(alice, "graph", "show", graph_id="owned")["created_by"] == "alice"

    visible = _call_ctx(admin, "graph", "list")
    assert [row["graph_id"] for row in visible["graphs"]] == ["owned"]
    assert visible["graphs"][0]["created_by"] == "alice"
    assert _call_ctx(admin, "graph", "show", graph_id="owned")["status"] == "succeeded"
    removed = _call_ctx(admin, "graph", "delete", graph_id="owned")
    assert removed["status"] == "succeeded", removed
    assert _call_ctx(alice, "graph", "list")["count"] == 0


def test_unowned_legacy_graph_is_visible_only_to_root_owner(tmp_path):
    _accounts(tmp_path)
    graph_store.save_graph(tmp_path / "data", _graph("legacy"), created_by="")
    alice = _ctx(tmp_path, "alice")
    boss = _ctx(tmp_path, "boss", "owner")
    admin = _ctx(tmp_path, "ada", "admin")

    assert _call_ctx(alice, "graph", "list")["graphs"] == []
    assert _call_ctx(alice, "graph", "show", graph_id="legacy")["code"] == "forbidden"
    assert _call_ctx(alice, "graph", "delete", graph_id="legacy")["code"] == "forbidden"
    assert _call_ctx(alice, "graph", "save", graph=_graph("legacy"))["code"] == "forbidden"

    owned = _call_ctx(boss, "graph", "list")
    assert owned["count"] == 1
    assert owned["graphs"][0]["created_by"] == "boss"
    shown = _call_ctx(boss, "graph", "show", graph_id="legacy")
    assert shown["status"] == "succeeded", shown
    assert shown["created_by"] == "boss"

    visible = _call_ctx(admin, "graph", "list")
    assert visible["count"] == 1 and visible["graphs"][0]["created_by"] == "boss"
    assert _call_ctx(admin, "graph", "delete", graph_id="legacy")["deleted"] is True


def test_agent_capsule_boundaries_and_admin_visibility(tmp_path, monkeypatch):
    _accounts(tmp_path)
    monkeypatch.setattr(capsule_build, "installed_operator_resolver", lambda data: resolver)
    alice = _ctx(tmp_path, "alice")
    bob = _ctx(tmp_path, "bob")
    admin = _ctx(tmp_path, "ada", "admin")
    assert _call_ctx(alice, "graph", "save", graph=_graph())["status"] == "succeeded"
    built = _call_ctx(alice, "capsule", "build", graph="demo")
    assert built["status"] == "succeeded", built
    capsule_id = built["capsule_id"]

    assert capsule_build.load_capsule(tmp_path / "data", capsule_id)["created_by"] == "alice"
    assert _call_ctx(bob, "capsule", "list")["capsules"] == []
    assert _call_ctx(bob, "capsule", "export", id=capsule_id, out=str(tmp_path / "bob.json"))["code"] == "forbidden"
    assert not (tmp_path / "bob.json").exists()
    assert _call_ctx(bob, "capsule", "verify", id=capsule_id)["code"] == "forbidden"
    assert _call_ctx(bob, "run", "run", capsule_id=capsule_id)["code"] == "forbidden"
    assert _call_ctx(bob, "run", "resume", capsule=capsule_id, run="run1_x")["code"] == "forbidden"

    listed = _call_ctx(alice, "capsule", "list")
    assert listed["count"] == 1 and listed["capsules"][0]["created_by"] == "alice"
    assert _call_ctx(alice, "capsule", "verify", id=capsule_id)["ok"] is True
    assert _call_ctx(alice, "capsule", "export", id=capsule_id, out=str(tmp_path / "alice.json"))["status"] == "succeeded"

    visible = _call_ctx(admin, "capsule", "list")
    assert visible["count"] == 1 and visible["capsules"][0]["created_by"] == "alice"
    assert _call_ctx(admin, "capsule", "verify", id=capsule_id)["ok"] is True
    assert _call_ctx(admin, "capsule", "export", id=capsule_id, out=str(tmp_path / "admin.json"))["status"] == "succeeded"


def test_unowned_capsule_uses_root_owner_and_explicit_mapping_creator_is_honoured(tmp_path, monkeypatch):
    _accounts(tmp_path)
    monkeypatch.setattr(capsule_build, "installed_operator_resolver", lambda data: resolver)
    data = tmp_path / "data"
    graph_store.save_graph(data, _graph("legacy"), created_by="alice")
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
    assert _call_ctx(alice, "capsule", "export", id=legacy["capsule_id"], out=str(tmp_path / "no.json"))["code"] == "forbidden"

    owned = _call_ctx(boss, "capsule", "list")
    by_id = {row["capsule_id"]: row for row in owned["capsules"]}
    assert by_id[legacy["capsule_id"]]["created_by"] == "boss"
    assert by_id[explicit["capsule_id"]]["created_by"] == "bob"
    assert _call_ctx(boss, "capsule", "verify", id=legacy["capsule_id"])["ok"] is True

    bob_rows = _call_ctx(bob, "capsule", "list")["capsules"]
    assert [row["capsule_id"] for row in bob_rows] == [explicit["capsule_id"]]
    assert bob_rows[0]["created_by"] == "bob"
    assert _call_ctx(bob, "capsule", "verify", id=explicit["capsule_id"])["ok"] is True
    assert _call_ctx(bob, "capsule", "export", id=legacy["capsule_id"], out=str(tmp_path / "no2.json"))["code"] == "forbidden"

    visible = _call_ctx(admin, "capsule", "list")
    assert {row["capsule_id"] for row in visible["capsules"]} == {legacy["capsule_id"], explicit["capsule_id"]}


def test_capsule_import_rekeys_to_importer_and_rejects_tampered_id(tmp_path, monkeypatch):
    _accounts(tmp_path)
    monkeypatch.setattr(capsule_build, "installed_operator_resolver", lambda data: resolver)
    alice = _ctx(tmp_path, "alice")
    bob = _ctx(tmp_path, "bob")
    admin = _ctx(tmp_path, "ada", "admin")
    data = tmp_path / "data"
    assert _call_ctx(alice, "graph", "save", graph=_graph())["status"] == "succeeded"
    built = _call_ctx(alice, "capsule", "build", graph="demo")
    original_id = built["capsule_id"]
    exported_path = tmp_path / "exported.json"
    assert _call_ctx(alice, "capsule", "export", id=original_id, out=str(exported_path))["status"] == "succeeded"

    imported = _call_ctx(bob, "capsule", "import", file=str(exported_path))
    assert imported["status"] == "succeeded", imported
    imported_id = imported["capsule_id"]
    assert imported_id != original_id
    loaded = capsule_build.load_capsule(data, imported_id)
    assert loaded["created_by"] == "bob" and loaded["document"]["created_by"] == "bob"
    assert loaded["capsule_id"] == imported_id == capsule_build.make_capsule_id(loaded["document"])
    original = capsule_build.load_capsule(data, original_id)
    assert original["created_by"] == "alice"
    assert original["capsule_id"] == original_id == capsule_build.make_capsule_id(original["document"])

    assert [row["capsule_id"] for row in _call_ctx(alice, "capsule", "list")["capsules"]] == [original_id]
    bob_rows = _call_ctx(bob, "capsule", "list")["capsules"]
    assert [row["capsule_id"] for row in bob_rows] == [imported_id]
    assert bob_rows[0]["created_by"] == "bob"
    admin_rows = _call_ctx(admin, "capsule", "list")["capsules"]
    assert {row["capsule_id"] for row in admin_rows} == {original_id, imported_id}

    tampered = json.loads(exported_path.read_text(encoding="utf-8"))
    tampered["created_by"] = "mallory"
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    before = set((data / "capsules").glob("*.json"))
    rejected = _call_ctx(bob, "capsule", "import", file=str(tampered_path))
    assert rejected["status"] == "failed" and rejected["code"] == "capsule_invalid"
    assert "capsule_id does not recompute" in rejected["message"]
    assert set((data / "capsules").glob("*.json")) == before
def test_owner_and_second_admin_share_graph_and_capsule_visibility(tmp_path, monkeypatch):
    _accounts(tmp_path)
    monkeypatch.setattr(capsule_build, "installed_operator_resolver", lambda data: resolver)
    alice = _ctx(tmp_path, "alice")
    bob = _ctx(tmp_path, "bob")
    boss = _ctx(tmp_path, "boss", "owner")
    ada = _ctx(tmp_path, "ada", "admin")

    assert _call_ctx(alice, "graph", "save", graph=_graph("alice-graph"))["status"] == "succeeded"
    alice_cap = _call_ctx(alice, "capsule", "build", graph="alice-graph")
    assert alice_cap["status"] == "succeeded", alice_cap
    assert _call_ctx(ada, "graph", "save", graph=_graph("ada-graph"))["status"] == "succeeded"
    ada_cap = _call_ctx(ada, "capsule", "build", graph="ada-graph")
    assert ada_cap["status"] == "succeeded", ada_cap
    alice_cid, ada_cid = alice_cap["capsule_id"], ada_cap["capsule_id"]

    expected = {"alice-graph": "alice", "ada-graph": "ada"}
    for admin_ctx in (boss, ada):
        graphs = _call_ctx(admin_ctx, "graph", "list")["graphs"]
        assert {row["graph_id"]: row["created_by"] for row in graphs} == expected
        for graph_id in expected:
            assert _call_ctx(admin_ctx, "graph", "show", graph_id=graph_id)["status"] == "succeeded"
        capsules = _call_ctx(admin_ctx, "capsule", "list")["capsules"]
        assert {row["capsule_id"] for row in capsules} == {alice_cid, ada_cid}
        for capsule_id in (alice_cid, ada_cid):
            assert _call_ctx(admin_ctx, "capsule", "verify", id=capsule_id)["ok"] is True

    assert [row["graph_id"] for row in _call_ctx(alice, "graph", "list")["graphs"]] == ["alice-graph"]
    assert [row["capsule_id"] for row in _call_ctx(alice, "capsule", "list")["capsules"]] == [alice_cid]
    assert _call_ctx(alice, "capsule", "verify", id=ada_cid)["code"] == "forbidden"
    assert _call_ctx(bob, "graph", "list")["graphs"] == []
    assert _call_ctx(bob, "capsule", "list")["capsules"] == []
