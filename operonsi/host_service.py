"""Local process control for the listener in docs/protocol/remote-connection.md."""

from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .engine.fs import try_file_lease
from .mcp_service import _live_record
from .paths import data_dir, default_root, secrets_dir
from .accounts import Accounts, AccountsError
from .authorization import allows_capability


def _accounts(root):
    return Accounts(data_dir(root), secrets_dir(root))


def _authorize(root, options):
    accounts = _accounts(root)
    if not accounts.accounts_path.is_file():
        raise ValueError("Create the root owner first with account bootstrap-token and account bootstrap.")
    user = options.user
    if options.password_stdin:
        if not user:
            user = sys.stdin.readline().rstrip("\r\n")
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        if not sys.stdin.isatty():
            raise ValueError("A local admin is required. Use --user NAME --password-stdin.")
        user = user or input("OperonSI account: ").strip()
        password = getpass.getpass("Password: ")
    if not user or not password:
        raise ValueError("A local admin is required.")
    actor = accounts.verify_password(user, password)
    if not allows_capability(actor, "root.service"):
        raise ValueError("Only the local admin may start or stop OperonSI.")
    return accounts, actor["username"]


def authorize_start(root, options):
    if getattr(options, "service_approval_stdin", False):
        if options.password_stdin or options.user:
            raise ValueError("Choose one service authentication method.")
        _accounts(root).consume_elevated(sys.stdin.readline().strip(), "host.start")
    else:
        _authorize(root, options)


def consume_stop(root, instance, path):
    # A marker alone never authorizes shutdown. Check the account again in the running process.
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            return False
        with path.open("rb") as stream:
            ticket = stream.read(512).decode("ascii")
        _accounts(root).consume_elevated(ticket, "host.stop", service_instance=instance)
    except (AccountsError, OSError, ValueError):
        # A concurrent replacement or an unreadable marker is not a shutdown.
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True


def service_lock(root):
    data = data_dir(root)
    data.mkdir(parents=True, exist_ok=True)
    return try_file_lease(data / "service.lock")


def stop_request(root, instance):
    if not isinstance(instance, str) or not re.fullmatch("[a-f0-9]{32}", instance):
        raise ValueError("Invalid local service identity")
    return data_dir(root) / (".stop-" + instance)


def _state(root):
    # A stale PID in a copied workspace never gives permission to signal a process.
    path = data_dir(root) / "service.lock"
    if not path.exists():
        return "stopped", None
    with try_file_lease(path, create=False) as free:
        if free:
            return "stopped", None
        record = _live_record(root)
        if not record or not record.get("instance") or not record.get("listeners"):
            return "starting or stopping", None
        marker = stop_request(root, record["instance"])
        stopping = marker.is_file() and not marker.is_symlink()
        return ("stopping" if stopping else "running"), record


def _report(root, state, record):
    print("OperonSI " + state + (f" (PID {record['pid']})" if record else ""))
    if record and state == "running":
        print(f"  Studio: {record['listeners']['studio']['url']}")
        if record.get("addresses") == ["127.0.0.1"]:
            print("  Local access only. No LAN address selected.")
        if record.get("trust_sha256"):
            print(f"  Local HTTPS trust certificate: {data_dir(root) / 'OperonSI-Trust.cer'}")
            print(f"  SHA-256: {record['trust_sha256']}")


def _start(root, args, ticket):
    if any(arg.startswith(("--root", "--mcp-token", "--service-approval")) for arg in args):
        raise ValueError("Select the installation by its script. Use deployment settings for credentials.")
    # A previous crash can leave an endpoint with a PID already reused by the OS.
    # Wait for a new generation even when a competing start acquires the lock.
    previous = (_live_record(root) or {}).get("instance")
    log = data_dir(root) / "service.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, *(["-I"] if sys.flags.isolated else []), "-B", "-X", "utf8",
               "-m", "operonsi.entry", "--root", str(root), "host", "serve", "--service-approval-stdin", *args]
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    if log.is_symlink() or (log.exists() and (not log.is_file() or log.stat().st_nlink != 1)):
        raise ValueError("Expected an ordinary local service log")
    with open(log, "ab", opener=lambda name, flags: os.open(name, flags | getattr(os, "O_NOFOLLOW", 0), 0o600)) as output:
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output, stderr=output,
                                 start_new_session=os.name != "nt", creationflags=flags)
    with child.stdin:
        child.stdin.write((ticket + "\n").encode("ascii"))
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        state, record = _state(root)
        if state == "running" and record["instance"] != previous:
            _report(root, state, record)
            return 0
        if child.poll() is not None and state == "stopped":
            raise ValueError(f"Startup failed. See {log}")
        time.sleep(.1)
    raise ValueError(f"Startup not confirmed. Check status and {log}")


def control(root, argv):
    action = argv[0] if argv else "status"
    if action not in ("start", "status", "stop") or (action == "status" and len(argv) > 1):
        raise ValueError("Usage: service start [host serve options] | status | stop")
    if action != "status":
        parser = argparse.ArgumentParser(prog="service " + action, allow_abbrev=False)
        parser.add_argument("--user")
        parser.add_argument("--password-stdin", action="store_true")
        options, extra = parser.parse_known_args(argv[1:])
        if action == "stop" and extra:
            raise ValueError("Unexpected stop arguments")
        accounts, user = _authorize(root, options)
    state, record = _state(root)
    if action == "start" and state == "stopped":
        return _start(root, extra, accounts.issue_elevated(user, "host.start")["token"])
    if action != "stop" or state == "stopped":
        _report(root, state, record)
        return 0 if action == "status" or state in ("running", "stopped") else 3
    if record is None:
        raise ValueError("Service is changing state. Check status before retrying.")
    # The host consumes only its own one-time filename. No network shutdown route.
    path = stop_request(root, record["instance"])
    if state != "stopping":
        ticket = accounts.issue_elevated(user, "host.stop", service_instance=record["instance"])["token"]
        import tempfile
        fd, temporary = tempfile.mkstemp(prefix=".stop-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(ticket.encode("ascii"))
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        state, current = _state(root)
        if state == "stopped" or (current and current["instance"] != record["instance"]):
            path.unlink(missing_ok=True)
            _report(root, state, current)
            return 0
        time.sleep(.1)
    raise ValueError("Still draining. Check status later. No process was killed.")


def main(*, root=None, argv=None):
    try:
        return control(Path(root or default_root()).expanduser().resolve(), sys.argv[1:] if argv is None else argv)
    except (AccountsError, EOFError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"OperonSI: {error}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
