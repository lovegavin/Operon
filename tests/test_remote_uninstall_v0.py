"""Remote slot/library uninstall: CLI, loopback E2E, and per-call admin auth."""

from __future__ import annotations

import contextlib
import io
import json
import shlex
import sys

import pytest

from operon import root_cli
from operon.accounts import Accounts
from operon.libraries.installer import install_library, library_path
from operon.libraries.manifest import SCHEMA_ID
from operon.libraries.package import build_library_wheel
from operon.root_remote import RemoteAdapter, RemoteError

SLOT = "audit-slot"
LIBRARY = "audit-lib"
VERSION = "1.0.0"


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


def _bootstrap(root):
    token_file = root / "bootstrap.token"
    code, out, err = _invoke(
        root, ["account", "bootstrap-token", "--token-file", str(token_file)]
    )
    assert code == 0, (out, err)
    code, out, err = _invoke(
        root,
        ["account", "bootstrap", "--user", "admin", "--token-file", str(token_file)],
    )
    assert code == 0, (out, err)
    for line in out.splitlines():
        if line.startswith("One-time password:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError("bootstrap did not print a one-time password: %r" % out)


def _loopback_exec(server_root):
    return shlex.join([sys.executable, "-B", "-m", "operon.entry", "--root", str(server_root), "__remote-exec"])


def _make_pair(tmp_path):
    client = tmp_path / "client"
    admin_password = _bootstrap(client)
    code, out, err = _invoke(
        client, ["login", "--user", "admin", "--password-stdin"], admin_password + "\n"
    )
    assert code == 0, (out, err)
    server = tmp_path / "server"
    return client, server, _bootstrap(server)


def _historical(server):
    return server / "data" / "slots" / SLOT / VERSION / "untouched"


def _install_fixtures(server, tmp_path):
    old = _historical(server)
    old.parent.mkdir(parents=True)
    old.write_bytes(b"historical")

    source = tmp_path / "library-source"
    (source / "operators").mkdir(parents=True)
    (source / "operators" / "__init__.py").write_bytes(b"")
    (source / "operators" / "count.py").write_bytes(
        b"def run(context, params):\n    return []\n"
    )
    (source / "library.json").write_text(
        json.dumps(
            {
                "schema": SCHEMA_ID,
                "library": {"name": LIBRARY, "version": VERSION},
                "operators": [
                    {
                        "id": f"{LIBRARY}.count",
                        "title": "Count rows",
                        "entry": "operators.count:run",
                        "params_schema": {"type": "object", "properties": {}},
                        "outputs": [{"name": "rows", "type": "table"}],
                        "artifacts": [],
                        "runtime": {"slot": {"name": "python", "protocol": 1}},
                    }
                ],
                "vendor": [],
                "requires": {"python": ">=3.10", "sdk": SCHEMA_ID},
            }
        ),
        encoding="utf-8",
    )
    install_library(server / "data", build_library_wheel(source))


def _adapter(client, server, server_password):
    adapter = RemoteAdapter(client, client / "data", actor="admin")
    adapter.add("lima80", "loopback", exec=_loopback_exec(server), account="admin")
    signed = adapter.login("lima80", server_password)
    assert signed["account"] == "admin"
    return adapter


def _assert_removed(code, out, err, command):
    assert code == root_cli.EXIT_USAGE, (out, err)
    error = json.loads(err)["error"]
    assert error["code"] == "remote_management_removed"
    assert error["details"]["command"] == command
    assert "remote.run" not in error["details"]["allowed"]
    assert "remote.check" in error["details"]["allowed"]


def test_remote_uninstall_cli_is_removed_and_keeps_server_inventory(tmp_path):
    client, server, server_password = _make_pair(tmp_path)
    _install_fixtures(server, tmp_path)
    adapter = _adapter(client, server, server_password)
    old = _historical(server)
    installed_library = library_path(server / "data", LIBRARY, VERSION)
    assert old.read_bytes() == b"historical"
    assert installed_library.is_dir()

    # Inventory is no longer a cross-root management RPC either, even for an
    # admin session on the client side.
    with pytest.raises(RemoteError) as caught:
        adapter.execute_named("lima80", "root.inventory", {})
    assert caught.value.code == "remote_method_forbidden"
    assert caught.value.details == {"method": "root.inventory"}

    for argv, command in (
        (
            ["--json", "remote", "uninstall-slot", "lima80", SLOT, "--version", VERSION],
            "remote.uninstall-slot",
        ),
        (
            ["--json", "remote", "uninstall-library", "lima80", LIBRARY, "--version", VERSION],
            "remote.uninstall-library",
        ),
    ):
        code, out, err = _invoke(client, argv)
        _assert_removed(code, out, err, command)

    # Retired commands are rejected before dispatch and leave both installed
    # products on the receiving root untouched.
    assert old.read_bytes() == b"historical"
    assert installed_library.is_dir()


def test_retired_remote_management_methods_are_rejected_even_for_admin_session(tmp_path):
    client, server, server_password = _make_pair(tmp_path)
    _install_fixtures(server, tmp_path)
    accounts = Accounts(server / "data", server / "secrets")
    token = accounts.issue_remote_session("admin")["session_token"]
    app = root_cli.RootApp(server, stdout=io.StringIO(), stderr=io.StringIO())

    for method, key, name in (
        ("slot.uninstall", "slot", SLOT),
        ("library.uninstall", "library", LIBRARY),
    ):
        for params in (
            {"remote_session": token, key: name, "version": VERSION},
            {key: name, "version": VERSION},
        ):
            with pytest.raises(root_cli.CLIError) as caught:
                app._remote_dispatch(method, params)
            assert caught.value.code == "remote_method_forbidden"
            assert caught.value.details == {"method": method}

    assert _historical(server).read_bytes() == b"historical"
    assert library_path(server / "data", LIBRARY, VERSION).is_dir()
