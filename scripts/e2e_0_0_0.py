"""End-to-end check for the OperonSI 1.0.0 trial build.

The script creates throwaway roots under the system temp directory and drives
the real command line through subprocesses.  It never touches ``~/.operonsi``
and prints one ``PASS`` line per verified behaviour; any failure aborts with
the captured command, exit code and stderr.

Usage::

    python scripts/e2e_0_0_0.py [--keep]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PY = sys.executable
CHECKS: list[str] = []
FAILED: list[str] = []


def cli(root: Path, argv: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess:
    command = [PY, "-m", "operonsi.root_cli", "--root", str(root), *argv]
    environment = dict(os.environ)
    environment["PYTHONIOENCODING"] = "utf-8"
    environment.pop("OPERONSI_TOKEN", None)
    environment.pop("OPERONSI_TICKET", None)
    return subprocess.run(
        command,
        cwd=str(REPO),
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
    )


def fail(step: str, result: subprocess.CompletedProcess) -> None:
    FAILED.append(step)
    print("FAIL %s (exit %s)" % (step, result.returncode))
    print("  cmd: %s" % " ".join(result.args))
    print("  out: %s" % result.stdout.strip()[-800:])
    print("  err: %s" % result.stderr.strip()[-800:])
    raise SystemExit(1)


def ok(step: str, result: subprocess.CompletedProcess, expect: int = 0) -> subprocess.CompletedProcess:
    if result.returncode != expect:
        fail(step, result)
    CHECKS.append(step)
    print("PASS %s" % step)
    return result


def payload(result: subprocess.CompletedProcess) -> dict:
    try:
        return json.loads(result.stdout)
    except ValueError:
        # Some commands print a human line before the JSON document.
        for line in reversed(result.stdout.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                return json.loads(line)
        raise


def password_from(text: str) -> str:
    match = re.search(r"one-time password for '([^']+)': (\S+)", text)
    if not match:
        raise SystemExit("no one-time password in: %r" % text)
    return match.group(2)


def ticket(root: Path, purpose: str, password: str) -> str:
    result = cli(root, ["elevated", "issue", "--purpose", purpose, "--password-stdin", "--json"], password + "\n")
    ok("ticket %s" % purpose, result)
    document = payload(result)
    token = document.get("token") or document.get("ticket")
    if not token:
        raise SystemExit("ticket payload has no token: %r" % document)
    return token


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true", help="keep the temporary roots")
    options = parser.parse_args()
    base = Path(tempfile.mkdtemp(prefix="operonsi-e2e-"))
    root = base / "root-a"
    peer = base / "root-b"
    root.mkdir()
    peer.mkdir()
    try:
        _run(base, root, peer)
    finally:
        if not options.keep and not FAILED:
            shutil.rmtree(base, ignore_errors=True)
        else:
            print("artifacts kept at %s" % base)
    print("\n%d checks passed" % len(CHECKS))
    return 0


def _write_slot_source(path: Path) -> Path:
    payload = path / "payload" / "e2e_slot"
    payload.mkdir(parents=True)
    (payload / "__init__.py").write_text("VALUE = 'ok'\n", encoding="utf-8")
    manifest = {
        "schema": "slot-manifest/1",
        "name": "e2e-slot",
        "version": "1.0.0",
        "protocol": 1,
        "sdk": {"required": "operator-sdk/1"},
        "entry": {"command": ["python", "-m", "e2e_slot"], "mode": "stdio"},
        "capabilities": ["run"],
        "stateful": False,
        "limits": {},
        "created_at": "2026-12-12T00:00:00Z",
        "built_by": "e2e",
    }
    (path / "slot-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def _write_library_source(path: Path) -> Path:
    operators = path / "operators"
    operators.mkdir(parents=True)
    (operators / "__init__.py").write_text("", encoding="utf-8")
    (operators / "count.py").write_text(
        "def run(context, params):\n    return [{'rows': params.get('limit', 0)}]\n",
        encoding="utf-8",
    )
    manifest = {
        "schema": "operator-sdk/1",
        "library": {"name": "e2e-core", "version": "1.0.0"},
        "operators": [
            {
                "id": "e2e-core.count",
                "title": "Count rows",
                "entry": "operators.count:run",
                "params_schema": {"type": "object", "properties": {"limit": {"type": "integer"}}, "required": ["limit"]},
                "outputs": [{"name": "rows", "type": "table"}],
                "artifacts": [],
                "runtime": {},
            }
        ],
        "vendor": [],
        "requires": {"python": ">=3.10", "sdk": "operator-sdk/1"},
    }
    (path / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def _run(base: Path, root: Path, peer: Path) -> None:
    # 1. anonymous status exposes version and build only
    result = ok("anonymous root status", cli(root, ["root", "status", "--json"]))
    document = payload(result)
    assert document.get("version") == "1.0.0", document
    assert isinstance(document.get("build"), int), document
    assert document.get("public") is True, document

    # 2. bootstrap token is a file and one-shot
    token_file = root / "bootstrap.token"
    ok("bootstrap token mint", cli(root, ["account", "bootstrap-token", "--token-file", str(token_file)]))
    assert token_file.is_file()
    bootstrap = ok(
        "bootstrap admin",
        cli(root, ["account", "bootstrap", "--user", "admin", "--token-file", str(token_file), "--json"]),
    )
    admin_password = password_from(bootstrap.stderr + bootstrap.stdout)
    assert not token_file.exists(), "bootstrap token must be consumed"

    # 3. login and profile
    ok("login admin", cli(root, ["login", "--user", "admin", "--password-stdin"], admin_password + "\n"))
    profile = payload(ok("profile", cli(root, ["profile", "--json"])))
    assert profile.get("role") == "owner", profile

    # 4. account lifecycle with tickets
    create_token = ticket(root, "account.create", admin_password)
    created_result = ok(
        "account create agent",
        cli(root, ["account", "create", "agent-one", "--role", "agent", "--ticket", create_token, "--json"]),
    )
    created = payload(created_result)
    agent_password = password_from(created_result.stderr + created_result.stdout)
    listed = payload(ok("account list", cli(root, ["account", "list", "--json"])))
    assert any(item.get("username") == "agent-one" for item in listed.get("accounts", [])), listed
    for verb in ("disable", "enable"):
        verb_token = ticket(root, "account." + verb, admin_password)
        ok("account %s" % verb, cli(root, ["account", verb, "agent-one", "--ticket", verb_token]))
    reset_token = ticket(root, "account.reset", admin_password)
    reset = ok("account reset", cli(root, ["account", "reset", "agent-one", "--ticket", reset_token, "--json"]))
    reset_password = password_from(reset.stderr + reset.stdout)
    ok("agent login after reset", cli(root, ["login", "--user", "agent-one", "--password-stdin"], reset_password + "\n"))
    ok("agent profile", cli(root, ["profile", "--json"]))
    ok("login back as admin", cli(root, ["login", "--user", "admin", "--password-stdin"], admin_password + "\n"))

    # 5. slot product: build, install, list, uninstall
    slot_source = _write_slot_source(base / "slot-src")
    wheel = base / "e2e-slot-1.0.0.opslot"
    ok("slot build", cli(root, ["slot-build", "build", "--source", str(slot_source), "--out", str(wheel)]))
    install_token = ticket(root, "slot-installer.install", admin_password)
    ok("slot install", cli(root, ["slot-installer", "install", "--file", str(wheel), "--ticket", install_token]))
    slots = payload(ok("slot list", cli(root, ["slot-installer", "list", "--json"])))
    assert any(item.get("name") == "e2e-slot" for item in slots.get("slots", [])), slots
    uninstall_token = ticket(root, "slot-installer.uninstall", admin_password)
    ok("slot uninstall", cli(root, ["slot-installer", "uninstall", "e2e-slot", "1.0.0", "--ticket", uninstall_token]))

    # 6. library product: build, install, list, uninstall
    library_source = _write_library_source(base / "library-src")
    library_wheel = base / "operonsi_library-e2e-core-1.0.0-py3-none-any.whl"
    ok("library build", cli(root, ["library-build", "build", "--source", str(library_source), "--out", str(library_wheel)]))
    library_token = ticket(root, "library-installer.install", admin_password)
    ok("library install", cli(root, ["library-installer", "install", "--file", str(library_wheel), "--ticket", library_token]))
    libraries = payload(ok("library list", cli(root, ["library-installer", "list", "--json"])))
    assert any(item.get("name") == "e2e-core" for item in libraries.get("libraries", [])), libraries
    operators = payload(ok("operator list", cli(root, ["operator", "list", "--json"])))
    assert any("e2e-core" in (item.get("identifier") or item.get("id") or "") for item in operators.get("operators", [])), operators
    library_uninstall = ticket(root, "library-installer.uninstall", admin_password)
    ok("library uninstall", cli(root, ["library-installer", "uninstall", "e2e-core", "1.0.0", "--ticket", library_uninstall]))

    # 7. mailbox: submit a plan and read it back
    plan_file = base / "plan.json"
    plan_file.write_text(json.dumps({"module": "slot-installer", "version": "1", "kind": "slot-install", "payload": {"slot": "e2e-slot"}}), encoding="utf-8")
    ok("mailbox put", cli(root, ["mailbox", "put", "--module", "slot-installer", "--version", "1", "--file", str(plan_file)]))
    mailbox = payload(ok("mailbox ls", cli(root, ["mailbox", "ls", "--module", "slot-installer", "--version", "1", "--json"])))
    assert mailbox.get("plans"), mailbox

    # 8. receipts exist for the mutating commands
    receipts = payload(ok("receipt ls", cli(root, ["receipt", "ls", "--json"]))).get("receipts", [])
    assert len(receipts) >= 8, receipts
    assert any(item.get("command") == "slot-installer.install" for item in receipts), receipts
    first = receipts[0]
    shown = payload(ok("receipt show", cli(root, ["receipt", "show", first["receipt_id"], "--json"])))
    assert shown.get("receipt_id") == first["receipt_id"]

    # 9. audit log lists the actions
    audit = payload(ok("root audit", cli(root, ["root", "audit", "--limit", "20", "--json"])))
    assert audit.get("entries"), audit

    # 10. backup and restore into a second root
    backup_dir = base / "backup"
    backup_dir.mkdir()
    backup = payload(
        ok(
            "root backup",
            cli(root, ["root", "backup", "--out", str(backup_dir), "--verify", "--json", "--ticket", ticket(root, "root.backup", admin_password)]),
        )
    )
    assert backup.get("files", 0) > 5, backup
    restored_root = base / "root-restored"
    restored_root.mkdir()
    ok("root restore", cli(restored_root, ["root", "restore", "--from", str(backup_dir), "--json"]))
    ok("restored login", cli(restored_root, ["login", "--user", "admin", "--password-stdin"], admin_password + "\n"))
    assert (restored_root / "data" / "accounts" / "accounts.json").is_file(), "restored accounts missing"

    # 11. remote loopback: peer root answers auth.login; management RPC is forbidden
    peer_token_file = peer / "bootstrap.token"
    ok("peer bootstrap token", cli(peer, ["account", "bootstrap-token", "--token-file", str(peer_token_file)]))
    peer_bootstrap = ok(
        "peer bootstrap",
        cli(peer, ["account", "bootstrap", "--user", "admin", "--token-file", str(peer_token_file), "--json"]),
    )
    peer_password = password_from(peer_bootstrap.stderr + peer_bootstrap.stdout)
    exec_command = '"%s" -m operonsi.root_cli --root "%s" __remote-exec' % (PY, peer)
    ok(
        "remote add loopback",
        cli(root, ["remote", "add", "--name", "peer", "--channel", "loopback", "--exec", exec_command, "--remote-root", str(peer), "--account", "admin"]),
    )
    ok("remote login", cli(root, ["remote", "login", "peer", "--password-stdin"], peer_password + "\n"))
    connected = payload(ok("remote connect", cli(root, ["remote", "connect", "peer", "--json"])))
    assert connected.get("channel") == "loopback", connected
    remote_plan = base / "remote-plan.json"
    remote_plan.write_text(json.dumps({"probe": True}), encoding="utf-8")
    refused = cli(
        root,
        ["mailbox", "put", "--remote", "peer", "--module", "slot-installer", "--version", "1", "--kind", "slot-install", "--file", str(remote_plan), "--ticket", ticket(root, "mailbox.put", admin_password), "--json"],
    )
    ok("remote mailbox put forbidden", refused, expect=3)
    refused_doc = json.loads(refused.stderr)
    assert refused_doc["error"]["code"] == "remote_method_forbidden", refused_doc
    assert "only accepts capsule run requests" in refused_doc["error"]["message"], refused_doc

    # 12. MCP token: issue, list, revoke
    issued = payload(
        ok("mcp-token issue", cli(root, ["mcp-token", "issue", "--account", "admin", "--scope", "root.*", "--expires", "7d", "--json"]))
    )
    assert issued.get("key"), issued
    keys = payload(ok("mcp-token list", cli(root, ["mcp-token", "list", "--json"])))
    assert keys.get("keys"), keys
    ok("mcp-token revoke", cli(root, ["mcp-token", "revoke", issued.get("key_id") or issued["key"]]))
    elevated = payload(ok("elevated list", cli(root, ["elevated", "list", "--json"])))
    assert isinstance(elevated.get("tickets"), list), elevated

    # 13. host state and one drained round
    host_status = payload(ok("host status", cli(root, ["host", "status", "--json"])))
    assert host_status.get("root") or host_status.get("state") is not None, host_status
    ok("host run once", cli(root, ["host", "run", "--once"]))

    # 14. uninstall keeps data when asked
    ok("peer login", cli(peer, ["login", "--user", "admin", "--password-stdin"], peer_password + "\n"))
    uninstall_token = ticket(peer, "root.uninstall", peer_password)
    ok("root uninstall keep-data", cli(peer, ["root", "uninstall", "--yes", "--keep-data", "--ticket", uninstall_token]))
    assert (peer / "data").exists(), "data must survive --keep-data"


if __name__ == "__main__":
    raise SystemExit(main())
