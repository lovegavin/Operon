"""Capsule visibility in root.targets and the remote root.inventory handler."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import sys
from types import SimpleNamespace

from operonsi import root_cli, root_inventory
from operonsi.accounts import Accounts
from operonsi.capsules import build as capsule_build
from legacy_graph_fixture import seed_graph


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


def _graph():
    return copy.deepcopy(
        {
            "graph_id": "demo",
            "name": "Demo graph",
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
        }
    )


def _invoke(root, argv, stdin_text=None):
    out = io.StringIO()
    err = io.StringIO()
    previous_stdin = sys.stdin
    if stdin_text is not None:
        sys.stdin = io.StringIO(stdin_text)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = root_cli.main(["--root", str(root)] + list(argv))
    finally:
        sys.stdin = previous_stdin
    return code, out.getvalue(), err.getvalue()


def _login(root, username, password):
    code, out, err = _invoke(
        root,
        ["login", "--user", username, "--password-stdin"],
        password + "\n",
    )
    assert code == 0, (out, err)


def _seed(tmp_path):
    root = tmp_path / "root"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("analyst80", "agent", password="analyst-pass-1")
    accounts.create("lima80", "agent", password="lima-pass-1")
    accounts.create("ada", "admin", password="ada-pass-1")
    data = root / "data"
    seed_graph(data, _graph(), created_by="owner")
    capsule_ids = {}
    for owner in ("owner", "analyst80", "lima80"):
        built = capsule_build.build_capsule(
            data,
            "demo",
            created_by=owner,
            resolver=resolver,
            created_at="2026-01-01T00:00:00Z",
        )
        capsule_ids[owner] = built["capsule_id"]
    assert len(set(capsule_ids.values())) == 3
    return root, accounts, capsule_ids


def _ids(document):
    return [row["capsule_id"] for row in document["capsules"]]


def test_analyst_root_targets_exposes_only_owned_local_capsules(tmp_path):
    root, accounts, capsule_ids = _seed(tmp_path)

    _login(root, "analyst80", "analyst-pass-1")
    code, out, err = _invoke(root, ["--json", "root", "targets"])
    assert code == 0, (out, err)
    payload = json.loads(out)
    assert payload["schema"] == "root-targets/1"
    local = next(row for row in payload["targets"] if row.get("local"))
    assert local["ok"] is True
    assert local["analysis_history"] == "empty" and local["next_action"] == "capsule.list"
    assert "slots" not in local and "slot_protocols" not in local["capsules"][0]
    assert local["account"] == "analyst80"
    assert local["role"] == "user"
    assert local["admin"] is False
    assert _ids(local) == [capsule_ids["analyst80"]]
    row = local["capsules"][0]
    assert row["created_by"] == "analyst80"
    assert row["step_count"] == 2
    assert {
        "step_count",
        "created_at",
        "created_by",
        "runs_succeeded",
        "last_run_status",
    } <= set(row)
    assert capsule_ids["owner"] not in _ids(local)
    assert capsule_ids["lima80"] not in _ids(local)

    # An absent identity is anonymous, not an implicit administrator.
    assert _ids(root_inventory.inventory(root / "data")) == []

    # Owners and admins still enumerate every capsule.
    _login(root, "owner", "owner-pass-1")
    code, out, err = _invoke(root, ["--json", "root", "targets"])
    assert code == 0, (out, err)
    owner_local = next(
        row for row in json.loads(out)["targets"] if row.get("local")
    )
    assert set(_ids(owner_local)) == set(capsule_ids.values())
    admin = root_inventory.inventory(root / "data", account="ada", role="admin")
    assert set(_ids(admin)) == set(capsule_ids.values())
    anonymous = root_inventory.inventory(root / "data", account="", role="anonymous")
    assert _ids(anonymous) == []
    assert not _ids(root_inventory.inventory(root / "data", account="", role="admin"))
    assert not _ids(root_inventory.inventory(root / "data", account="analyst80", role="anonymous"))


def test_remote_management_methods_are_denied_at_the_transport(tmp_path):
    import pytest

    root, accounts, capsule_ids = _seed(tmp_path)
    data = root / "data"
    app = root_cli.RootApp(root, stdout=io.StringIO(), stderr=io.StringIO())
    analyst_token = accounts.issue_remote_session("analyst80")["session_token"]
    for method, params in [
        ("root.inventory", {"remote_session": analyst_token}),
        ("capsule.remove", {"remote_session": analyst_token, "capsule": capsule_ids["owner"]}),
        ("capsule.build", {"remote_session": analyst_token}),
    ]:
        with pytest.raises(root_cli.CLIError) as caught:
            app._remote_dispatch(method, params)
        assert caught.value.code == "remote_method_forbidden"
        assert caught.value.details["method"] == method

    # A denied management call is a transport rejection, not a partial write.
    index = json.loads(capsule_build.index_path(data).read_text(encoding="utf-8"))
    assert {row["capsule_id"] for row in index["capsules"]} == set(capsule_ids.values())
    assert capsule_build.load_capsule(data, capsule_ids["owner"])["capsule_id"] == capsule_ids["owner"]


def test_root_targets_saved_ssh_and_https_addresses_cannot_receive_runs(tmp_path):
    root, accounts, capsule_ids = _seed(tmp_path)
    _login(root, "analyst80", "analyst-pass-1")
    app = root_cli.RootApp(
        root,
        json_output=True,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    )
    app.remote_adapter.list = lambda: [
        {
            "name": "lima80",
            "channel": "ssh",
            "ssh_host": "example.invalid",
            "session_expires_at": "2099-01-01T00:00:00Z",
            "account": "analyst80",
            "root_id": "remote-root",
            "version": "0.0.0",
            "last_connected": "2026-12-16T00:00:00Z",
            "session_saved": True,
        },
        {
            "name": "lima81",
            "channel": "https",
            "target": "https://user:private@legacy.invalid:2/?key=private",
            "account": "",
            "root_id": "",
            "version": "",
            "last_connected": "",
            "session_saved": False,
        },
        {
            "name": "lima82",
            "channel": "https",
            "target": "https://example.invalid:2/",
        },
    ]

    def refuse(*args, **kwargs):
        raise AssertionError("root.targets must not call the remote root")

    app.remote_adapter.execute_named = refuse

    assert app.cmd_root_targets(SimpleNamespace()) == root_cli.EXIT_OK
    payload = json.loads(app.stdout.getvalue())
    rows = {row["target"]: row for row in payload["targets"] if not row.get("local")}
    remote = rows["lima80"]
    assert remote["ok"] is remote["selectable"] is False
    assert remote["identity_verified"] is remote["transport_supported"] is True
    assert remote["logged_in"] is True
    assert remote["account"] == "analyst80"
    assert remote["admin"] is False
    assert "connected" not in remote
    assert remote["channel"] == "ssh"
    assert remote["state"] == "saved" and remote["next_action"] == "remote.check"
    assert "private" not in app.stdout.getvalue()
    assert not {"session_token", "session_saved", "credential_ref"}.intersection(remote)
    # A saved sign-in permits a check, never a transfer or inventory read.
    for key in ("libraries", "slots", "capsules", "compute_nodes"):
        assert key not in remote

    unsigned = rows["lima81"]
    assert unsigned["ok"] is False
    assert unsigned["logged_in"] is False
    assert unsigned["account"] == ""
    assert unsigned["admin"] is False
    assert unsigned["display_target"] == "-" and "legacy.invalid" not in app.stdout.getvalue()
    assert "service_address" not in unsigned
    assert unsigned["state"] == "unsupported" and unsigned["next_action"] is None

    service = rows["lima82"]
    assert service["display_target"] == "example.invalid:2"
    assert service["service_address"] == "https://example.invalid:2/"
    assert service["state"] == "unverified" and service["next_action"] is None
    assert service["transport_supported"] and not unsigned["transport_supported"]
    for row in (unsigned, service):
        assert "workspace_url" not in row and row["analysis_submission"] is False
        for key in ("ok", "selectable", "logged_in", "identity_verified"):
            assert row[key] is False


def test_inventory_legacy_and_mapped_capsule_ownership(tmp_path):
    root = tmp_path / "root"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("alice", "agent", password="alice-pass-1")
    accounts.create("bob", "agent", password="bob-pass-1")
    data = root / "data"
    seed_graph(data, _graph(), created_by="owner")
    legacy = capsule_build.build_capsule(
        data,
        "demo",
        created_by="",
        resolver=resolver,
        created_at="2026-01-01T00:00:00Z",
    )
    explicit = capsule_build.build_capsule(
        data,
        "demo",
        created_by={"root_id": "root-7", "account": "bob"},
        resolver=resolver,
        created_at="2026-01-01T00:00:00Z",
    )

    assert _ids(root_inventory.inventory(data)) == []
    assert _ids(root_inventory.inventory(data, account="alice", role="agent")) == []
    assert not _ids(root_inventory.inventory(data, account="bob", role="agent"))
    bob = root_inventory.inventory(data, account="bob", role="agent", root_id="root-7")
    assert _ids(bob) == [explicit["capsule_id"]]
    assert bob["capsules"][0]["created_by"] == "bob"
    assert _ids(root_inventory.inventory(data, account="bob", role="agent", root_id="root-8")) == []
    owner = root_inventory.inventory(data, account="owner", role="owner")
    by_id = {row["capsule_id"]: row for row in owner["capsules"]}
    assert set(by_id) == {legacy["capsule_id"], explicit["capsule_id"]}
    assert by_id[legacy["capsule_id"]]["created_by"] == "owner"
    assert by_id[explicit["capsule_id"]]["created_by"] == "bob"


def _remove_capsule(app, token, capsule_id):
    return app._remote_dispatch(
        "capsule.remove", {"remote_session": token, "capsule": capsule_id}
    )


def test_remote_capsule_remove_is_forbidden_at_the_transport(tmp_path):
    import pytest

    root, accounts, capsule_ids = _seed(tmp_path)
    data = root / "data"
    app = root_cli.RootApp(root, stdout=io.StringIO(), stderr=io.StringIO())
    owner_token = accounts.issue_remote_session("owner")["session_token"]
    admin_token = accounts.issue_remote_session("ada")["session_token"]
    analyst_token = accounts.issue_remote_session("analyst80")["session_token"]

    for token in (analyst_token, owner_token, admin_token, "not-a-session"):
        with pytest.raises(root_cli.CLIError) as caught:
            _remove_capsule(app, token, capsule_ids["owner"])
        assert caught.value.code == "remote_method_forbidden"
        assert caught.value.details == {"method": "capsule.remove"}

    # A known target, missing capsule id, or denial attempt must not be a write.
    index_bytes = capsule_build.index_path(data).read_bytes()
    for capsule_id in list(capsule_ids.values()) + ["not-a-capsule-id"]:
        with pytest.raises(root_cli.CLIError) as caught:
            _remove_capsule(app, owner_token, capsule_id)
        assert caught.value.code == "remote_method_forbidden"
        assert capsule_build.load_capsule(data, capsule_ids["owner"])["capsule_id"] == capsule_ids["owner"]
        assert capsule_build.index_path(data).read_bytes() == index_bytes

    # The fixture helper remains independent of the remote command surface.
    local_removed = capsule_build.remove_capsule(data, capsule_ids["owner"])
    assert local_removed["deleted"] is True
    assert local_removed["verified_gone"] is True
    assert capsule_build.load_capsule(data, capsule_ids["analyst80"])["capsule_id"] == capsule_ids["analyst80"]


def test_remove_capsule_helper_updates_index_and_rejects_missing(tmp_path):
    import pytest

    root, accounts, capsule_ids = _seed(tmp_path)
    data = root / "data"
    removed = capsule_build.remove_capsule(data, capsule_ids["analyst80"])
    assert removed == {
        "capsule_id": capsule_ids["analyst80"],
        "deleted": True,
        "verified_gone": True,
    }
    index = json.loads(capsule_build.index_path(data).read_text(encoding="utf-8"))
    assert capsule_ids["analyst80"] not in {row["capsule_id"] for row in index["capsules"]}
    with pytest.raises(capsule_build.CapsuleError) as caught:
        capsule_build.remove_capsule(data, capsule_ids["analyst80"])
    assert caught.value.code == "capsule_not_found"
    with pytest.raises(capsule_build.CapsuleError) as caught:
        capsule_build.remove_capsule(data, "../outside")
    assert caught.value.code == "capsule_invalid"


def test_historical_delegation_commands_never_contact_a_peer(tmp_path, monkeypatch):
    root, _, ids = _seed(tmp_path)
    _login(root, "analyst80", "analyst-pass-1")
    root_cli.RemoteAdapter(root, root / "data").add("lab", "https", target="https://lab.example")

    def refuse(*args, **kwargs):
        raise AssertionError("historical commands must not contact or resolve a peer")

    for method in ("get", "execute", "execute_named"):
        monkeypatch.setattr(root_cli.RemoteAdapter, method, refuse)
    before = {p: p.read_bytes() for p in (root / "data" / "capsules").glob("*.json")}
    for name in ("peer", "lab"):
        for owner in ("owner", "analyst80"):
            for flags in ([], ["--expected-root-id", "pinned"],
                          ["--expected-root-id", "pinned", "--expected-account", "reviewed"]):
                args = ["--json", "remote", "run", name, "--capsule", ids[owner], *flags]
                code, out, err = _invoke(root, args)
                assert code == root_cli.EXIT_USAGE, (out, err)
                assert json.loads(err)["error"]["code"] == "remote_management_removed"
    assert {p: p.read_bytes() for p in (root / "data" / "capsules").glob("*.json")} == before
    assert not (root / "data" / "runs").exists()


def test_inventory_run_summary_uses_the_viewers_identity(tmp_path, monkeypatch):
    from operonsi.assets import resolver as assets

    root, _, ids = _seed(tmp_path)
    data = root / "data"

    def refuse(*args, **kwargs):
        raise AssertionError("history must not re-resolve assets")

    monkeypatch.setattr(assets, "resolve", refuse)
    for index, (actor, status) in enumerate([
        ("analyst80", "succeeded"), ("lima80", "succeeded"),
        ({"root_id": "other", "account": "analyst80"}, "failed"),
    ]):
        run_id = "run1_" + str(index) * 32
        path = data / "runs" / run_id / "run.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({
            "run_id": run_id, "capsule_id": ids["analyst80"], "status": status,
            "created_at": f"2026-01-01T00:00:0{index}Z", "actor": actor,
        }), encoding="utf-8")
    mine, = root_inventory.inventory(data, account="analyst80", role="agent", root_id="local")["capsules"]
    assert mine["runs_succeeded"] == 1 and mine["last_run_status"] == "succeeded"
    assert "asset_unresolved" not in mine
    rows = root_inventory.inventory(data, account="ada", role="admin")["capsules"]
    all_runs = next(row for row in rows if row["capsule_id"] == ids["analyst80"])
    assert all_runs["runs_succeeded"] == 2 and all_runs["last_run_status"] == "failed"
