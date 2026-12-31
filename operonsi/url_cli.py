"""URL client for application commands under docs/protocol/remote-connection.md."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import ssl
import sys
from time import monotonic, sleep

import httpx

from .mcp_service import validate_endpoint

_UPDATE_TIMEOUT = 600.0


class RequestFailed(Exception):
    def __init__(self, response):
        self.response = response


def _json(response):
    try:
        body = response.json()
    except ValueError:
        raise ValueError("Expected a JSON response from the selected service") from None
    if not isinstance(body, dict):
        raise ValueError("Invalid service response")
    if not response.is_success or body.get("ok") is False:
        raise RequestFailed(body)
    return body


def _read_secret(prompt, pipe):
    value = sys.stdin.readline().rstrip("\r\n") if pipe else getpass.getpass(prompt)
    if not value:
        raise ValueError("Missing credential")
    return value


def _transfer(client, command, source, destination):
    from .url_transfer import download, upload

    def call(action, **fields):
        response = client.post("api/execute", json={"command": "transfer." + action, "args": fields},
                               timeout=httpx.Timeout(120.0, read=None))
        return _json(response)["result"]

    return (upload if command == "upload" else download)(call, source, destination)


def _await_update(client, reply, confirmation):
    # The service rechecks the initiating session before activating a staged release.
    # Keep a one-command login until that decision, without resubmitting the install.
    tag = confirmation.get("tag") if isinstance(confirmation, dict) else None
    deadline = monotonic() + _UPDATE_TIMEOUT
    status = {"command": "studio.package", "args": {"action": "status"}}
    while True:
        result = reply.get("result")
        state = result.get("state") if isinstance(result, dict) else None
        if not (reply.get("ok") is True and isinstance(tag, str) and isinstance(result, dict)
                and result.get("tag") == tag and state in ("switching", "updated")):
            raise RequestFailed({"ok": False, "error": {"code": "update_unconfirmed", "state": state,
                                 "message": "Could not confirm the selected update. Check studio.package status."}})
        if state == "updated":
            installed = result.get("installed")
            if not isinstance(installed, str) or tag != "studio-v" + installed:
                raise RequestFailed({"ok": False, "error": {"code": "update_unconfirmed",
                                     "message": "Installed version does not match the selected update."}})
            return reply
        sleep(min(0.5, max(0.0, deadline - monotonic())))
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        try:
            reply = _json(client.post("api/execute", json=status, timeout=min(120.0, remaining)))
        except httpx.TimeoutException:
            break
    raise RequestFailed({"ok": False, "error": {"code": "update_timeout",
                         "message": "Update result unknown. Check studio.package status before retrying."}})


def _run(options, client):
    command = ".".join(options.operation)
    session = os.environ.get("OPERONSI_SESSION")
    if options.session_stdin:
        session = _read_secret("Session: ", True)
    username = options.user
    if command in ("login", "auth.login") or username:
        if not username:
            raise ValueError("Specify --user NAME")
        password = _read_secret("Password: ", options.password_stdin)
        result = _json(client.post("api/auth/login", json={"account": username, "password": password}))
        if command in ("login", "auth.login"):
            return result
        session = result["token"]
    if not session or not session.startswith("v1."):
        raise ValueError("Log in with --user NAME or supply the CLI login session via --session-stdin")
    client.headers["Authorization"] = "Bearer " + session
    try:
        if command in ("logout", "auth.logout"):
            return _json(client.post("api/auth/logout"))
        if command in ("catalog", "status"):
            return _json(client.get("api/" + command))
        if command == "upload" or command == "download":
            if not options.source or not options.destination:
                raise ValueError("Specify both --from and --to")
            return _transfer(client, command, options.source, options.destination)
        if command in ("approve", "elevated.issue"):
            if not options.purpose:
                raise ValueError("Specify --purpose COMMAND")
            approval = {"purpose": options.purpose, "password": _read_secret("Confirm password: ", options.password_stdin)}
            return _json(client.post("api/elevated", json=approval))
        args = json.loads(options.args)
        if not isinstance(args, dict):
            raise ValueError("--args expects a JSON object")
        payload = {"command": command, "args": args}
        if options.ticket_stdin:
            payload["ticket"] = _read_secret("Approval: ", True)
        if command == "account.password":
            args.update(old=True, new=True)
            payload["stdin"] = "".join(_read_secret(prompt, options.password_stdin) + "\n"
                                       for prompt in ("Current password: ", "New password: ", "Repeat password: "))
        if options.source_path is not None:
            payload["source_path"] = options.source_path
        reply = _json(client.post("api/execute", json=payload))
        if username and command.strip() == "studio.package" and args.get("action") == "install":
            return _await_update(client, reply, args.get("confirmation"))
        return reply
    finally:
        if username and command not in ("logout", "auth.logout"):
            try:
                client.post("api/auth/logout")
            except httpx.HTTPError:
                pass


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="operonsi", allow_abbrev=False,
        description="Use the service URL to log in or run a catalog command. "
                    "HTTPS is required. Login prints a temporary session once.",
        epilog="Examples: operonsi --url URL login --user NAME  |  operonsi --url URL --session-stdin "
               "canvas list  |  operonsi --url URL --user NAME upload --from FILE --to '~/data/'")
    parser.add_argument("--url", default=os.environ.get("OPERONSI_URL"))
    parser.add_argument("--ca-file", default=os.environ.get("OPERONSI_CA_FILE"),
                        help="Public OperonSI-Trust.cer obtained from the administrator")
    parser.add_argument("--user")
    parser.add_argument("--password-stdin", action="store_true", help="Read one password per line")
    parser.add_argument("--session-stdin", action="store_true", help="Read a session from stdin or set OPERONSI_SESSION")
    parser.add_argument("--ticket-stdin", action="store_true", help="Read a one-time approval from stdin")
    parser.add_argument("--purpose", help="Command ID for an approval")
    parser.add_argument("--args", default="{}", help="JSON object with the command arguments")
    parser.add_argument("--json", action="store_true", help="Replies are always JSON")
    parser.add_argument("--source-path", help="Personal workspace file to inspect or import")
    parser.add_argument("--from", dest="source", help="Upload from a local file or download from a workspace file")
    parser.add_argument("--to", dest="destination", help="Upload to a workspace directory or download to a local file")
    parser.add_argument("operation", nargs="+", help="login, logout, catalog, status, approve, upload, download or FAMILY VERB")
    options = parser.parse_args(argv)
    try:
        if not options.url:
            raise ValueError("Specify the service URL using --url or OPERONSI_URL")
        if options.user and options.session_stdin:
            raise ValueError("Select one authentication method")
        origin = options.url.removesuffix("/")
        validate_endpoint(origin + "/mcp")
        # Include the OS trust store (including Windows CurrentUser) unless a
        # client explicitly selected a certificate bundle for this connection.
        verify = ssl.create_default_context(cafile=options.ca_file or os.environ.get("SSL_CERT_FILE") or None)
        with httpx.Client(base_url=origin + "/", verify=verify, follow_redirects=False, timeout=120.0) as client:
            response = _run(options, client)
        print(json.dumps(response, ensure_ascii=False, allow_nan=False))
        return 0
    except KeyboardInterrupt:
        print(json.dumps({"error": {"code": "cancelled", "message": "Transfer or command cancelled"}}),
              file=sys.stderr)
        return 130
    except RequestFailed as error:
        print(json.dumps(error.response, ensure_ascii=False), file=sys.stderr)
        return 3
    except httpx.TransportError as error:
        if "CERTIFICATE_VERIFY_FAILED" in str(error):
            print(json.dumps({"error": {"code": "certificate_untrusted",
                              "message": "Check the HTTPS address and the administrator's certificate. "
                                         "Use --ca-file OperonSI-Trust.cer to select a verified certificate."}}),
                  file=sys.stderr)
            return 3
        message = ("Connection interrupted. Re-run the same transfer to resume verified blocks"
                   if options.operation[0] in ("upload", "download") else "Connection interrupted")
        print(json.dumps({"error": {"code": "disconnected", "message": message}}), file=sys.stderr)
        return 3
    except (OSError, ValueError, httpx.HTTPError, KeyError, TypeError, EOFError) as error:
        message = str(error) if isinstance(error, ValueError) else "Check the server connection and selected files"
        print(json.dumps({"error": {"code": "client_error", "message": message}}), file=sys.stderr)
        return 2
