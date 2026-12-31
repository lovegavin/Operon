"""Independent table library visibility under docs/protocol/operator-library.md."""

import json

import pytest

from operonsi import analysis, mcp_server
from test_install_wheels import wheels
from test_web_v0 import env, _owner_headers


@pytest.mark.parametrize("account", ["owner", "viewer"])
def test_standalone_tables_are_read_only_across_workspace_interfaces(env, wheels, monkeypatch, account):
    root, accounts, web = env
    _, library, _ = wheels
    directory = root / "separate installation" / "library" / "tables"
    monkeypatch.setattr(analysis, "TABLES", directory)
    headers = _owner_headers(web, username=account, password=account + "-pass-1")
    key = accounts.issue_mcp_key(account)["key"]
    expected = analysis.table_library()
    assert expected["state"] == "absent"
    assert web.get("/api/libraries").status_code == 401

    def check_inventory():
        listed = web.get("/api/libraries", headers=headers).raise_for_status().json()["result"]
        inventory = {"action": "library_list", "libraries": [], "table_library": expected}
        if account == "owner":
            inventory["release_url"] = "https://github.com/lovegavin/OperonSI/releases/tag/operator-libraries"
        assert listed == inventory
        assert mcp_server.dispatch_tool(root, key, "library-installer.list", {}) == listed
        targets = mcp_server.dispatch_tool(root, key, "root.targets", {})["targets"]
        local, = [row for row in targets if row["local"]]
        assert local["table_library"] == expected and local["next_action"] == "analysis.discover"
        assert str(directory) not in json.dumps(local)

    check_inventory()
    # A renamed wheel still belongs to the installation, independent of the workspace.
    staged = web.post("/api/packages/stage?name=renamed.whl", content=library.read_bytes(), headers=headers)
    if account == "viewer":
        assert staged.status_code == 403
        return
    command = "library-installer.install"
    ticket = web.post("/api/elevated", headers=headers, json={
        "password": "owner-pass-1", "purpose": command,
    }).raise_for_status().json()["ticket"]
    action = {"command": command, "args": {"file": staged.raise_for_status().json()["path"]}, "ticket": ticket}
    error = web.post("/api/execute", headers=headers, json=action).raise_for_status().json()["error"]
    assert error["code"] == "library_wheel_invalid", error
    for launcher in ("./tables", r".\tables.cmd", "./bin/tables", r".\bin\tables.cmd"):
        assert launcher not in error["message"], error
    assert not directory.exists()
    check_inventory()
    from scripts import portable_tables
    portable_tables.install(library, directory)
    expected = analysis.table_library()
    assert expected["state"] == "ready" and len(expected["operators"]) == 4
    check_inventory()
    (directory / "table.group/operator.py").unlink()
    expected = analysis.table_library()
    assert expected["state"] == "incomplete"
    check_inventory()
