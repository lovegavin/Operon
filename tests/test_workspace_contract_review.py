"""Independent URL checks for docs/protocol/security.md, remote-connection.md and graph.md."""

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from threading import Barrier, Event
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from operonsi import transfer_usage, workspace_io
from operonsi.accounts import Accounts, AccountsError
from operonsi.analysis import Workspace
from operonsi.lan_identity import ensure_identity
from operonsi.serve import create_gateway
from test_studio_analysis_live import _serve_studio, _studio_ca


def digest(data):
    return hashlib.sha256(data).hexdigest()


def concurrently(*jobs):
    start = Barrier(len(jobs))

    def run(job):
        start.wait(timeout=10)
        return job()

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        return list(pool.map(run, jobs))


class Gateway:
    def __init__(self, root, accounts, client, owner):
        self.root = root
        self.accounts = accounts
        self.client = client
        self.password = owner["password"]
        self.owner = self.login("owner", self.password)
        self.alice = self.create("alice")
        self._mcp = {}
        self.workspace = accounts.workspace_directory(accounts.data_root, "alice")
        self.shared = accounts.data_root / "root-workspace"
        row = next(r for r in accounts.list() if r["username"] == "alice")
        self.ws = Workspace(accounts.data_root, row, root=root)
        self.transfers = self.ws.storage.state / "transfers"

    def create(self, name):
        password = name + "-Test-12345"
        self.accounts.create(name, password=password)
        return self.login(name, password)

    def login(self, name, password):
        result = self.client.post("/api/auth/login", json={"account": name, "password": password})
        return self.headers(result.raise_for_status().json()["token"])

    @staticmethod
    def headers(key):
        return {"Authorization": "Bearer " + key}

    def request(self, command, *, auth=None, ticket=None, **args):
        body = {"command": command, "args": args}
        if ticket:
            body["ticket"] = ticket
        return self.client.post("/api/execute", headers=auth or self.alice, json=body)

    def call(self, command, **kwargs):
        response = self.request(command, **kwargs)
        assert response.status_code == 200 and response.json()["ok"], response.text
        return response.json()["result"]

    def manage(self, command, **args):
        reply = self.client.post("/api/elevated", headers=self.owner, json={
            "purpose": command, "password": self.password})
        ticket = reply.raise_for_status().json()["ticket"]
        return self.call(command, auth=self.owner, ticket=ticket, **args)

    def limits(self, **limits):
        row = self.usage()
        for field in ("storage_bytes", "upload_bytes_per_second", "download_bytes_per_second",
                      "monthly_upload_bytes", "monthly_download_bytes"):
            limits.setdefault(field, row[field])
        return self.manage("account.set-storage", name="alice", created_at=row["created_at"], **limits)

    def usage(self, auth=None):
        row, = self.call("account.storage", auth=auth)["accounts"]
        return row

    def upload(self, name, data, directory="~/data/", auth=None):
        return self.client.post("/api/workspace/upload", headers=auth or self.alice, content=data,
                                params={"directory": directory, "name": name})

    def download(self, path, auth=None):
        return self.client.get("/api/workspace/download", headers=auth or self.alice, params={"path": path})

    def cli(self, *args, owner=False):
        username, password = ("owner", self.password) if owner else ("alice", "alice-Test-12345")
        proc = subprocess.run([sys.executable, "-m", "operonsi.entry", "--url", str(self.client.base_url),
                               "--ca-file", str(self.root / "data/OperonSI-Trust.cer"),
                               "--user", username, "--password-stdin", *args], capture_output=True,
                              input=password + "\n", text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    @asynccontextmanager
    async def mcp_session(self, owner=False):
        if owner not in self._mcp:
            auth = self.owner if owner else self.alice
            self._mcp[owner] = self.call("mcp-token.issue", auth=auth, scope="@all")["key"]

        # A silent SSE interval can exceed HTTPX's default five seconds during a run.
        # Bound the RPC as well as the transport, including a lost SSE response.
        async with httpx.AsyncClient(headers=self.headers(self._mcp[owner]), trust_env=False,
                                     verify=_studio_ca(self.root), timeout=httpx.Timeout(20, read=30)) as http:
            async with streamable_http_client(str(self.client.base_url.join("/mcp")),
                                              http_client=http) as (read, write, _):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=45)) as session:
                    await session.initialize()
                    yield session

    def mcp(self, command=None, *, owner=False, **args):
        async def invoke():
            async with self.mcp_session(owner) as session:
                if command is None:
                    return {tool.name for tool in (await session.list_tools()).tools}
                return await session.call_tool(command, args)

        result = asyncio.run(invoke())
        if command is None:
            return result
        assert not result.isError, result.content
        return json.loads(result.content[0].text)


@contextmanager
def active_gateway(root, port=0):
    with socket.socket() as listener:
        if os.name != "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        cert, key, _ = ensure_identity(root, ["127.0.0.1"])
        app = create_gateway(root, allow_configured_mcp=True, advertised_endpoint=origin + "/mcp")
        with _serve_studio(app, listener, ssl_certfile=cert, ssl_keyfile=key), \
                httpx.Client(base_url=origin, verify=_studio_ca(root), trust_env=False, timeout=20) as client:
            yield client


@pytest.fixture
def site(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")
    with active_gateway(tmp_path) as client:
        yield Gateway(tmp_path, accounts, client, owner)


def test_url_catalogs_expose_only_current_service_commands(site):
    retired = {"host.status", "host.serve", "host.service", "host.run", "mcp.serve", "root.uninstall",
               "root.update", "root.shared-mount", "analysis.delegate", "analysis.collect", "analysis.review",
               "analysis.request-assets", "analysis.stage-file", "analysis.link", "analysis.import-csv",
               "library-installer.install", "library-installer.deploy-assets", "asset.add"}
    active = {"root.status", "analysis.submit", "workspace.list", "canvas.list", "mail.list"}
    for owner in (False, True):
        catalog = {r["id"] for r in site.cli("catalog", owner=owner)["commands"]}
        assert active <= catalog
        assert not retired & catalog
        assert not any(command.startswith("remote.") for command in catalog)
        tools = site.mcp(owner=owner)
        assert {name.replace(".", "__") for name in active} <= tools
        assert not {name.replace(".", "__").replace("-", "_") for name in retired} & tools
        assert not any(tool.startswith("remote__") for tool in tools)
        auth = site.owner if owner else site.alice
        assert site.request("host.status", auth=auth).status_code in (403, 404)
        assert site.client.get("/api/status", headers=auth).status_code == 200


def test_url_status_module_and_receipt_responses_omit_host_paths(site, tmp_path):
    private = (tmp_path.resolve(), Path(transfer_usage.__file__).resolve().parent)

    def check(command, reply):
        text = json.dumps(reply, ensure_ascii=False).replace(chr(92) * 2, "/").casefold()
        for path in private:
            assert path.as_posix().casefold() not in text, command

    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    for command in ("module.pages", "asset.list", "asset.status", "env.status", "receipt.ls"):
        response = site.request(command, auth=key).raise_for_status().json()
        assert response["ok"]
        check(command, response)
        check(command, site.mcp(command.replace(".", "__")))
    history = site.cli("receipt", "ls")
    check("receipt.ls", history)
    records = history["result"]["receipts"]
    assert records
    for row in records:
        detail = "/api/receipts/" + row["receipt_id"]
        check(detail, site.client.get(detail, headers=site.alice).raise_for_status().json())
        check("receipt.show", site.call("receipt.show", id=row["receipt_id"]))
        check("receipt.wait", site.call("receipt.wait", plan_id=row["plan_id"], timeout=1))
    for route in ("/api/status", "/api/receipts", "/api/tasks", "/api/libraries"):
        check(route, site.client.get(route, headers=site.alice).raise_for_status().json())


def test_provisioning_guards_and_repairs_missing_directories(site):
    home = site.workspace
    shared = site.shared
    assert all((home / name).is_dir() for name in ("graphs", "capsules", "receipts", "data", "mailbox"))
    assert all((home / "mailbox" / name).is_dir() for name in ("inbox", "sent", "drafts", "notifications", "trash"))
    assert all((shared / name).is_dir() for name in ("operator-packages", "root-packages", "capsules", "asset-plans"))
    (home / "mailbox" / "trash").rmdir()
    (shared / "operator-packages").rmdir()
    site.call("workspace.list")
    site.call("workspace.list", auth=site.owner, path="@root/")
    assert (home / "mailbox" / "trash").is_dir() and (shared / "operator-packages").is_dir()
    for path in ("~/graphs", "~/mailbox/drafts", "@root/capsules"):
        auth = site.owner if path.startswith("@root") else site.alice
        for action in ("rename", "delete"):
            assert site.request("workspace.change", auth=auth, path=path, action=action, name="new").status_code == 403
    for path in ("~/receipts/", "~/mailbox/inbox/", "@root/asset-plans/"):
        assert site.upload("example.json", b"{}", path, auth=site.owner).status_code == 403


def test_picker_scope_extensions_and_shared_accounting(site):
    path = "@root/operator-packages/"
    assert site.request("workspace.list", kind="library").status_code == 403
    before = site.usage(site.owner)
    for name in ("first.whl", "second.txt", "third.zip"):
        assert site.upload(name, b"abc", path, site.owner).status_code == 201
    page = site.call("workspace.list", auth=site.owner, kind="library")
    assert [r["name"] for r in page["entries"]] == ["first.whl"]
    assert not page["parent"] and page["path"].rstrip("/") == path.rstrip("/")
    for kind in ("graph", "capsule", "studio", "plan", "shared_capsule"):
        assert site.request("workspace.list", auth=site.owner, path=path, kind=kind).status_code == 403
    assert site.request("workspace.list", auth=site.owner, path="~/data/", kind="library").status_code == 403
    assert site.download(path + "first.whl", site.owner).content == b"abc"
    assert site.request("workspace.paste", auth=site.owner, sources=[path + "first.whl"],
                        destination="~/data/").status_code == 403
    assert site.usage(site.owner) == before
    traffic = json.loads((site.ws.storage.state.parent / "shared" / "traffic.json").read_bytes())
    actor, = traffic["actors"].values()
    assert (actor["username"], actor["created_at"]) == ("owner", before["created_at"])
    assert (actor["uploaded_bytes"], actor["downloaded_bytes"]) == (9, 3)


def test_shared_staging_forbids_creation_and_clipboard_including_admin(site):
    packages = "@root/operator-packages/"
    shared = packages + "first.whl"
    personal = "~/data/private.txt"
    assert site.upload("first.whl", b"material", packages, site.owner).status_code == 201
    assert site.upload("private.txt", b"private", auth=site.owner).status_code == 201
    key = site.headers(site.call("api-token.issue", auth=site.owner, scope="@all")["key"])
    for auth in (site.owner, key):
        for path in ("@root/new", packages + "new", "@root/capsules/new", "@root/root-packages/new"):
            for action in ("mkdir", "touch"):
                args = dict(action=action, path=path)
                assert site.request("workspace.change", auth=auth, **args).status_code == 403
                reply = site.client.post("/api/workspace/files", headers=auth, params=args)
                assert reply.status_code == 403
        for move in (True, False):
            for sources, destination in (([shared], "@root/root-packages/"), ([shared], "@root/"),
                                         ([shared], "~/data/"), ([personal], packages),
                                         ([personal, shared], "~/graphs/")):
                result = site.request("workspace.paste", auth=auth, sources=sources, destination=destination, move=move)
                assert result.status_code == 403 and result.json()["error"]["code"] == "permission_denied"
    assert not any(site.shared.rglob("new"))
    assert not (site.shared / "root-packages/first.whl").exists()
    assert site.download(shared, site.owner).content == b"material"
    assert site.download(personal, site.owner).content == b"private"
    site.call("workspace.change", auth=site.owner, action="mkdir", path="~/data/dir")
    site.call("workspace.paste", auth=site.owner, sources=[personal], destination="~/data/dir")
    site.call("workspace.paste", auth=site.owner, sources=[personal], destination="~/graphs/", move=True)
    assert site.download("~/data/dir/private.txt", site.owner).content == b"private"
    assert site.download("~/graphs/private.txt", site.owner).content == b"private"
    assert site.download(personal, site.owner).status_code == 404


def test_workspace_modified_order_is_global_and_stable_across_clients(site, monkeypatch):
    from operonsi import file_browse

    folder = site.workspace / "graphs"
    (folder / "middle").mkdir()
    for name in ("old.opgraph", "Zulu.opgraph", "alpha.OPGRAPH", "skip.txt"):
        (folder / name).write_bytes(b"{}")
    for name, seconds in (("Zulu.opgraph", 2), ("alpha.OPGRAPH", 2), ("middle", 1), ("old.opgraph", 0)):
        stamp = 1_650_000_000_123_456_700 + seconds * 1_000_000_000
        os.utime(folder / name, ns=(stamp, stamp))
    assert site.upload("new.opgraph", b"{}", "~/graphs/").status_code == 201
    args = dict(path="~/graphs/", kind="graph", sort="modified", descending=True)
    key = site.headers(site.call("api-token.issue", scope="workspace.list")["key"])
    listing = site.call("workspace.list", auth=key, **args)
    newest = ["new.opgraph", "alpha.OPGRAPH", "Zulu.opgraph", "middle", "old.opgraph"]
    oldest = ["old.opgraph", "middle", "alpha.OPGRAPH", "Zulu.opgraph", "new.opgraph"]
    assert [row["name"] for row in listing["entries"]] == newest
    for row in listing["entries"]:
        assert type(row["modified_ms"]) is int
        assert row["modified_ms"] == (folder / row["name"]).stat().st_mtime_ns // 1_000_000
    assert site.cli("workspace", "list", "--args", json.dumps(args))["result"] == listing
    assert site.mcp("workspace__list", **args) == listing
    for sort in ("name", "type", "bytes"):
        rows = site.call("workspace.list", **{**args, "sort": sort})["entries"]
        assert rows[0]["name"] == "middle"

    monkeypatch.setattr(file_browse, "MAX_ENTRIES", 2)
    for descending, expected in ((True, newest), (False, oldest)):
        rows = []
        for offset in (0, 2, 4):
            params = {**args, "offset": offset, "descending": descending}
            page = site.client.get("/api/files", headers=site.alice, params=params).raise_for_status().json()
            assert page["entries"] == site.call("workspace.list", auth=key, **params)["entries"]
            assert page["truncated"] == (offset < 4)
            rows.extend(page["entries"])
        assert [row["name"] for row in rows] == expected


def test_shared_material_reports_server_write_time_after_block_upload(site):
    path = "@root/operator-packages/review.whl"
    body = b"staged material"
    transfer = site.call("transfer.start", auth=site.owner, **upload_info(path, body))
    put(site, transfer, body, auth=site.owner)
    site.call("transfer.finish", auth=site.owner, transfer_id=transfer["transfer_id"])
    args = dict(path="@root/operator-packages/", kind="library", sort="modified")
    row, = site.call("workspace.list", auth=site.owner, **args)["entries"]
    assert row["path"] == path
    assert row["modified_ms"] == (site.shared / "operator-packages/review.whl").stat().st_mtime_ns // 1_000_000
    assert site.request("workspace.list", **args).status_code == 403


def test_monthly_limits_are_shared_between_clients_and_reset_in_root_zone(site, monkeypatch):
    class Clock(datetime):
        instant = datetime(2031, 3, 1, 7, 59, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    monkeypatch.setenv("OPERONSI_TIMEZONE", "America/Los_Angeles")
    monkeypatch.setattr(transfer_usage, "datetime", Clock)
    site.limits(monthly_upload_bytes=5, monthly_download_bytes=5)
    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    replies = concurrently(lambda: site.upload("a", b"hello"), lambda: site.upload("b", b"world", auth=key))
    assert sorted(r.status_code for r in replies) == [201, 413]
    path = next(r.json()["path"] for r in replies if r.status_code == 201)
    replies = concurrently(lambda: site.download(path), lambda: site.download(path, key))
    assert sorted(r.status_code for r in replies) == [200, 413]
    result = next(r for r in replies if r.status_code == 200)
    assert result.headers["content-disposition"].startswith("attachment")
    assert "no-store" in result.headers["cache-control"]
    row = site.usage()
    assert (row["month"], row["uploaded_bytes"], row["downloaded_bytes"], row["used_bytes"]) == ("2031-02", 5, 5, 5)
    Clock.instant = datetime(2031, 3, 1, 8, tzinfo=timezone.utc)
    row = site.usage()
    assert (row["month"], row["uploaded_bytes"], row["downloaded_bytes"], row["used_bytes"]) == ("2031-03", 0, 0, 5)
    assert site.upload("c", b"again", auth=key).status_code == 201


def test_storage_admission_copy_and_reduction(site):
    site.limits(storage_bytes=5)
    replies = concurrently(lambda: site.upload("a", b"hello"), lambda: site.upload("b", b"world"))
    assert sorted(r.status_code for r in replies) == [201, 413]
    path = next(r.json()["path"] for r in replies if r.status_code == 201)
    args = {"sources": [path], "destination": "~/graphs/"}
    assert site.request("workspace.paste", **args).status_code == 413
    before = site.usage()
    site.limits(storage_bytes=10)
    site.call("workspace.paste", **args)
    assert site.request("workspace.paste", **args, move=True).status_code == 409
    after = site.usage()
    assert before["used_bytes"] == 5 and after["used_bytes"] == 10
    assert all(after[k] == before[k] for k in ("uploaded_bytes", "downloaded_bytes"))
    site.limits(storage_bytes=1)
    previous = site.call("workspace.text", path=path)
    assert site.request("workspace.edit", path=path, content="longer", sha256=previous["sha256"]).status_code == 413
    site.call("workspace.edit", path=path, content="small", sha256=previous["sha256"])
    site.call("workspace.edit", path=path, content="ok", sha256=digest(b"small"))
    assert site.download(path).content == b"ok"
    assert site.usage()["used_bytes"] == 7


def upload_info(path, data):
    return {"path": path, "direction": "upload", "bytes": len(data), "sha256": digest(data)}


def put(site, transfer, data, index=0, **kwargs):
    size = transfer["block_size"]
    chunk = data[index * size:(index + 1) * size]
    return site.call("transfer.put", transfer_id=transfer["transfer_id"], index=index,
                     data=base64.b64encode(chunk).decode("ascii"), sha256=digest(chunk), **kwargs)


def test_resume_across_http_and_cli_only_pays_for_sent_payload(site, tmp_path):
    source = tmp_path / "upload.bin"
    target = tmp_path / "download.bin"
    data = bytes(range(256)) * 800
    source.write_bytes(data)
    path = "~/data/" + source.name
    args = upload_info(path, data)
    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    transfer = site.call("transfer.start", auth=key, **args)
    assert transfer["blocks"] >= 3
    first = put(site, transfer, data, 1, auth=key)
    assert put(site, transfer, data, 1, auth=key) == first
    assert site.download(path).status_code == 404
    assert site.usage()["used_bytes"] == 0
    assert site.call("transfer.start", **args)["verified"] == {"1": first["sha256"]}
    site.cli("upload", "--from", str(source), "--to", "~/data/")
    assert (site.workspace / "data" / source.name).read_bytes() == data
    assert not (site.transfers / transfer["transfer_id"]).exists()
    assert site.usage()["uploaded_bytes"] == len(data) + first["bytes"]
    site.cli("download", "--from", path, "--to", str(target))
    assert target.read_bytes() == data and not list(tmp_path.glob("*.part"))
    assert site.usage()["downloaded_bytes"] == len(data)


def test_cross_root_copy_requires_separate_logins_and_charges_only_each_client_leg(tmp_path):
    @contextmanager
    def serve(name):
        root = tmp_path / name
        accounts = Accounts(root / "data", root / "secrets")
        accounts.mint_bootstrap_token()
        owner = accounts.bootstrap("owner")
        with active_gateway(root) as client:
            yield Gateway(root, accounts, client, owner)

    body = bytes(range(256)) * 600
    target = tmp_path / "relay.bin"
    with serve("origin") as source:
        path = source.upload("relay.bin", body).raise_for_status().json()["path"]
        login = source.alice
        api = source.headers(source.call("api-token.issue", scope="@all")["key"])
        before = source.usage()
        source.cli("download", "--from", path, "--to", str(target))
        assert target.read_bytes() == body
        after = source.usage()
        assert after["uploaded_bytes"] == before["uploaded_bytes"]
        assert after["used_bytes"] == before["used_bytes"]
        assert after["downloaded_bytes"] == before["downloaded_bytes"] + len(body)

    with serve("destination") as destination:
        for credential in (login, api):
            assert destination.request("workspace.list", auth=credential).status_code == 401
        assert destination.download(path).status_code == 404
        destination.limits(monthly_upload_bytes=len(body), monthly_download_bytes=1)
        destination.cli("upload", "--from", str(target), "--to", "~/data/")
        assert (destination.workspace / "data" / target.name).read_bytes() == body
        after = destination.usage()
        assert after["uploaded_bytes"] == after["used_bytes"] == len(body)
        assert after["downloaded_bytes"] == 0
        assert destination.download(path).status_code == 413


def test_revoked_credential_and_wrong_direction_cannot_publish(site):
    data = b"sample"
    path = "~/data/unfinished"
    grant = site.call("api-token.issue", scope="@all")
    key = site.headers(grant["key"])
    transfer = site.call("transfer.start", auth=key, **upload_info(path, data))
    put(site, transfer, data, auth=key)
    site.call("api-token.revoke", key_id=grant["key_id"])
    ident = transfer["transfer_id"]
    assert site.request("transfer.finish", transfer_id=ident, auth=key).status_code == 401
    download_only = site.headers(site.call("api-token.issue", scope="transfer.*,workspace.download")["key"])
    for action in ("finish", "cancel"):
        assert site.request("transfer." + action, transfer_id=ident, auth=download_only).status_code == 403
    assert site.download(path).status_code == 404
    assert site.call("transfer.finish", transfer_id=ident)["sha256"] == digest(data)
    assert site.download(path).content == data


def test_transfer_cancel_and_expiry(site):
    data = b"payload"
    args = upload_info("~/data/partial", data)
    transfer = site.call("transfer.start", **args)
    put(site, transfer, data)
    folder = site.transfers / transfer["transfer_id"]
    assert site.call("transfer.cancel", transfer_id=transfer["transfer_id"])["cancelled"]
    assert not folder.exists()
    transfer = site.call("transfer.start", **args)
    put(site, transfer, data)
    folder = site.transfers / transfer["transfer_id"]
    past = time.time() - 24 * 3600 - 10
    os.utime(folder, (past, past))
    assert site.call("transfer.start", **args)["verified"] == {}
    assert site.download(args["path"]).status_code == 404


def test_failed_preflight_does_not_use_transfer_slots(site):
    site.limits(monthly_upload_bytes=1)
    reply = site.request("transfer.start", **upload_info("~/data/over", b"large"))
    assert reply.status_code == 413
    assert not [f for f in site.transfers.glob("*") if f.is_dir()]


def test_failed_final_digest_discards_staging(site):
    transfer = site.call("transfer.start", **upload_info("~/data/invalid", b"expected"))
    put(site, transfer, b"mismatch")
    reply = site.request("transfer.finish", transfer_id=transfer["transfer_id"])
    assert reply.json()["error"]["code"] == "integrity_error"
    assert site.download(transfer["path"]).status_code == 404
    assert not (site.transfers / transfer["transfer_id"]).exists()


@pytest.mark.parametrize("move", [False, True])
def test_clipboard_failure_on_second_file_preserves_all_sources(site, monkeypatch, move):
    files = {"one.txt": b"one", "two.txt": b"two"}
    for name, content in files.items():
        assert site.upload(name, content).status_code == 201
    rename = workspace_io.os.rename
    failed = False

    def fail_second(source, destination, **kwargs):
        nonlocal failed
        if not failed and Path(destination).name == "two.txt":
            failed = True
            raise OSError("Destination became unavailable")
        return rename(source, destination, **kwargs)

    with monkeypatch.context() as pinned:
        pinned.setattr(workspace_io.os, "rename", fail_second)
        reply = site.request("workspace.paste", sources=["~/data/" + name for name in files],
                             move=move, destination="~/graphs/")
    assert failed and reply.status_code == 409
    for name, content in files.items():
        assert (site.workspace / "data" / name).read_bytes() == content
        assert not (site.workspace / "graphs" / name).exists()
    assert site.usage()["used_bytes"] == sum(map(len, files.values()))


def test_single_url_multi_client_canvas_revisions_and_retries(site):
    created = site.call("canvas.create", request_id="first")
    other = site.call("canvas.create", request_id="second")
    cid = created["canvas_id"]
    assert created["draft"]["graph_id"] == "graph_" + cid[3:]
    assert created["draft"]["graph_id"] != other["draft"]["graph_id"]
    assert site.mcp("canvas__create", request_id="first") == created
    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    draft = created["draft"] | {"nodes": [{
        "key": "n1", "title": "table.group", "x": 48, "y": 92, "idDraft": "unfinished",
        "operator": {"library_id": "tables", "library_version": "1.4.2", "operator_id": "table.group"},
        "params": {}, "finals": {},
    }]}
    first = {"canvas_id": cid, "base": created["sequence"], "draft": draft}
    edits = [dict(first, request_id=name, draft=draft | {"name": name}) for name in ("alpha", "beta")]
    replies = concurrently(lambda: site.request("canvas.update", auth=key, **edits[0]),
                           lambda: site.request("canvas.update", **edits[1]))
    assert sorted(r.status_code for r in replies) == [200, 409]
    accepted = next(i for i, r in enumerate(replies) if r.status_code == 200)
    assert replies[1 - accepted].json()["error"]["code"] == "revision_conflict"
    winner = edits[accepted]
    assert site.call("canvas.update", **winner)["sequence"] == first["base"] + 1
    changed = site.request("canvas.update", **dict(winner, draft=draft))
    assert changed.status_code == 409 and changed.json()["error"]["code"] == "request_conflict"
    current = site.mcp("canvas__get", canvas_id=cid)
    assert current["draft"] == winner["draft"]
    current = site.mcp("canvas__update", canvas_id=cid, base=current["sequence"],
                       request_id="gamma", draft=draft | {"name": "agent"})
    replay = site.call("canvas.update", **winner)
    assert replay["accepted_sequence"] == created["sequence"] + 1
    assert replay["sequence"] == current["sequence"] and replay["draft"]["name"] == "agent"
    assert current.pop("accepted_sequence") == current["sequence"]
    assert site.cli("canvas", "get", "--args", json.dumps({"canvas_id": cid}))["result"] == current
    bob = site.create("bob")
    assert site.request("canvas.get", auth=bob, canvas_id=cid).status_code == 404
    assert site.call("canvas.list", auth=bob)["canvases"] == []
    site.call("canvas.close", request_id="closed", canvas_id=cid, base=current["sequence"])
    assert other.pop("accepted_sequence") == other["sequence"]
    assert site.call("canvas.get", canvas_id=other["canvas_id"]) == other
    assert [row["canvas_id"] for row in site.call("canvas.list")["canvases"]] == [other["canvas_id"]]


def test_draft_growth_refusal_preserves_prior_sequence(site):
    created = site.call("canvas.create", request_id="first")
    site.limits(storage_bytes=site.usage()["used_bytes"])
    rejected = site.request("canvas.update", request_id="big", canvas_id=created["canvas_id"],
                            base=created["sequence"], draft=created["draft"] | {"name": "growth" * 50})
    assert rejected.status_code == 413
    assert created.pop("accepted_sequence") == created["sequence"]
    assert site.call("canvas.get", canvas_id=created["canvas_id"]) == created


def test_legacy_owner_keeps_creation_identity_workspace_and_audit_after_url_login(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")
    peer = accounts.login_remote("owner", owner["password"])["session_token"]
    path = accounts.workspace_directory(accounts.data_root, "owner") / "data" / "existing.txt"
    path.write_text("preserved", encoding="utf-8")
    prior = accounts.audit_path.read_bytes()
    stored = json.loads(accounts.accounts_path.read_bytes())
    stored.pop("identity_model", None)
    original = stored["accounts"]["owner"]
    original.pop("is_owner", None)
    original["role"] = "owner"
    accounts.accounts_path.write_text(json.dumps(stored), encoding="utf-8")

    with active_gateway(tmp_path) as client:
        site = Gateway(tmp_path, accounts, client, owner)
        assert site.request("workspace.list", auth=site.headers(peer)).status_code == 401
        assert site.download("~/data/existing.txt", auth=site.owner).content == b"preserved"
        assert site.download("~/data/existing.txt").status_code == 404
        profile = site.cli("auth", "profile", owner=True)["result"]
        assert profile["role"] == "admin" and profile["is_owner"]
        assert profile["created_at"] == owner["account"]["created_at"]
        assert site.mcp("auth__profile", owner=True)["created_at"] == profile["created_at"]

    fresh = Accounts(tmp_path / "data", tmp_path / "secrets")
    row, = (r for r in fresh.list() if r["is_owner"])
    assert (row["username"], row["role"], row["created_at"]) == ("owner", "admin", profile["created_at"])
    assert fresh.audit_path.read_bytes().startswith(prior) and fresh.verify_audit_chain()
    assert path.read_bytes() == b"preserved"


@pytest.mark.parametrize("roles", [("owner", "owner"), ("admin", "admin")])
def test_ambiguous_legacy_ownership_stops_migration_without_changing_existing_files(tmp_path, roles):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap("first")
    accounts.create("second")
    stored = json.loads(accounts.accounts_path.read_bytes())
    stored.pop("identity_model", None)
    for name, role in zip(("first", "second"), roles):
        row = stored["accounts"][name]
        row.pop("is_owner", None)
        row["role"] = role
    raw = json.dumps(stored).encode("utf-8")
    accounts.accounts_path.write_bytes(raw)
    prior = accounts.audit_path.read_bytes()
    with pytest.raises(AccountsError) as failure:
        Accounts(tmp_path / "data", tmp_path / "secrets").list()
    assert failure.value.code == "state_corrupt"
    assert accounts.accounts_path.read_bytes() == raw
    assert accounts.audit_path.read_bytes() == prior


def test_url_account_creation_does_not_claim_an_unowned_legacy_workspace(site):
    prior = site.accounts.data_root / "workspaces" / "bob" / "data" / "previous.txt"
    prior.parent.mkdir(parents=True)
    prior.write_bytes(b"retired identity")
    created = site.manage("account.create", name="bob")
    fresh = site.login("bob", created["password"])
    assert site.usage(fresh)["used_bytes"] == 0
    assert site.download("~/data/previous.txt", fresh).status_code == 404
    assert site.call("workspace.list", auth=fresh, path="~/data/")["entries"] == []
    assert site.upload("previous.txt", b"new identity", auth=fresh).status_code == 201
    assert site.download("~/data/previous.txt", fresh).content == b"new identity"
    assert prior.read_bytes() == b"retired identity"


def test_recreated_identity_cannot_resume_prior_draft_or_transfer(site):
    site.limits(storage_bytes=8192, monthly_upload_bytes=30, monthly_download_bytes=30)
    old = site.usage()
    draft = site.call("canvas.create", request_id="open")
    transfer = site.call("transfer.start", **upload_info("~/data/in-flight", b"old"))
    put(site, transfer, b"old")
    assert site.upload("only-first", b"original").status_code == 201
    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    site.manage("account.delete", name="alice", created_at=old["created_at"])
    created = site.manage("account.create", name="alice")
    fresh = site.login("alice", created["password"])
    row = site.usage(fresh)
    assert row["created_at"] != old["created_at"]
    assert row["remaining_bytes"] is None
    assert all(not row[field] for field in ("used_bytes", "uploaded_bytes", "downloaded_bytes",
                                            "monthly_upload_bytes", "monthly_download_bytes"))
    for auth in (site.alice, key):
        assert site.request("canvas.list", auth=auth).status_code == 401
    assert site.download("~/data/only-first", fresh).status_code == 404
    assert site.request("canvas.get", auth=fresh, canvas_id=draft["canvas_id"]).status_code == 404
    assert site.request("transfer.finish", auth=fresh, transfer_id=transfer["transfer_id"]).status_code == 404
    assert site.call("canvas.create", auth=fresh, request_id="open")["canvas_id"] != draft["canvas_id"]


def test_loopback_rate_is_shared_across_credentials(site):
    site.limits(upload_bytes_per_second=25, download_bytes_per_second=25)
    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    start = time.monotonic()
    replies = concurrently(lambda: site.upload("a", b"A" * 10), lambda: site.upload("b", b"B" * 10, auth=key))
    assert time.monotonic() - start >= 0.75
    assert [r.status_code for r in replies] == [201, 201]
    start = time.monotonic()
    replies = concurrently(lambda: site.download("~/data/a", key), lambda: site.download("~/data/b"))
    assert time.monotonic() - start >= 0.75
    assert [r.content for r in replies] == [b"A" * 10, b"B" * 10]
    current = site.usage()
    assert current["uploaded_bytes"] == current["downloaded_bytes"] == 20


def test_restart_restores_unfinished_transfer_draft_and_credential_revocation(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")
    content = bytes(range(256)) * 512
    args = upload_info("~/data/continued.bin", content)
    with active_gateway(tmp_path) as client:
        site = Gateway(tmp_path, accounts, client, owner)
        port = client.base_url.port
        site.limits(monthly_upload_bytes=len(content))
        key = site.call("api-token.issue", scope="@all")
        auth = site.headers(key["key"])
        transfer = site.call("transfer.start", auth=auth, **args)
        part = put(site, transfer, content, auth=auth)
        assert transfer["blocks"] == 2
        created = site.call("canvas.create", auth=auth, request_id="setup")
        cid = created["canvas_id"]
        draft = created["draft"] | {"name": "unfinished"}
        change = dict(base=created["sequence"], canvas_id=cid, draft=draft, request_id="rename")
        row = site.mcp("canvas__update", **change)
        site.call("api-token.revoke", key_id=key["key_id"])
        before = site.usage()
    with active_gateway(tmp_path, port) as client:
        site.client = client
        site.alice = site.login("alice", "alice-Test-12345")
        assert site.request("transfer.start", auth=auth, **args).status_code == 401
        assert site.request("canvas.get", auth=auth, canvas_id=cid).status_code == 401
        assert site.usage() == before
        assert site.mcp("canvas__update", **change) == row
        assert site.call("canvas.get", canvas_id=cid)["draft"] == draft
        assert site.download(args["path"]).status_code == 404
        resumed = site.call("transfer.start", **args)
        assert resumed["transfer_id"] == transfer["transfer_id"]
        assert resumed["verified"] == {"0": part["sha256"]}
        put(site, resumed, content, 1)
        site.call("transfer.finish", transfer_id=resumed["transfer_id"])
        assert site.download(args["path"]).content == content
        after = site.usage()
        assert after["uploaded_bytes"] == after["downloaded_bytes"] == len(content)
        assert after["used_bytes"] == before["used_bytes"] + len(content)


def test_two_administrators_use_root_traffic_and_demotion_blocks_pending_publication(site):
    original = site.usage()
    account = {"name": "alice", "created_at": original["created_at"]}
    site.limits(monthly_upload_bytes=1, monthly_download_bytes=1, storage_bytes=1)
    site.manage("account.set-role", role="admin", **account)
    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    before = site.usage(key), site.usage(site.owner)
    shared = "@root/operator-packages/"
    data = b"shared material"
    assert site.upload("staged.txt", data, shared, auth=site.owner).status_code == 201
    assert site.download(shared + "staged.txt", key).content == data
    pending = site.call("transfer.start", auth=key, **upload_info(shared + "more.txt", data))
    put(site, pending, data, auth=key)
    assert (site.usage(key), site.usage(site.owner)) == before
    history = json.loads((site.ws.storage.state.parent / "shared" / "traffic.json").read_bytes())
    actors = {a["username"]: a for a in history["actors"].values()}
    assert actors.keys() == {"alice", "owner"}
    assert actors["alice"]["created_at"] == original["created_at"]
    assert actors["alice"]["downloaded_bytes"] == actors["alice"]["uploaded_bytes"] == len(data)
    assert actors["owner"]["uploaded_bytes"] == len(data)
    site.manage("account.set-role", role="user", **account)
    assert site.request("transfer.finish", auth=key, transfer_id=pending["transfer_id"]).status_code == 403
    assert site.download(shared + "staged.txt", key).status_code == 403
    assert not (site.shared / "operator-packages/more.txt").exists()
    assert site.download(shared + "staged.txt", site.owner).content == data
    assert site.upload("small", data, auth=key).status_code == 413


def test_url_clients_share_one_adoption_run_and_extracted_output(site):
    from runtime_assets import install

    def cli(command, *, owner=False, **args):
        return site.cli(*command.split("."), "--args", json.dumps(args), owner=owner)["result"]

    install(site.accounts.data_root)
    user = site.headers(site.call("api-token.issue", scope="@all")["key"])
    admin = site.headers(site.call("api-token.issue", auth=site.owner, scope="@all")["key"])
    example = site.call("analysis.discover", auth=user)["example"]
    assert site.upload("source.csv", example["inputs"]["csv"].encode(), auth=user).status_code == 201
    item = cli("analysis.inspect", path="~/data/source.csv", graph_inputs=True)
    saved = site.mcp("analysis__save", graph=json.dumps(example["graph"]), files={"csv": item}, create_only=True)
    frozen = cli("analysis.build-files", revision=saved["revision"], binding_sha256=saved["binding_sha256"], files={})
    capsule = frozen["capsule_id"]
    archive = site.mcp("workspace__save_capsule", path="~/capsules/entry.opcapsule", capsule=capsule)

    contact = next(r for r in site.call("mail.contacts", auth=user)["contacts"] if r["username"] == "owner")
    sent = site.mcp("mail__send", to="owner", created_at=contact["created_at"], subject="Review",
                    body="Please review this capsule.", attachments=[archive["path"]], confirm_private=True)
    msg = cli("mail.read", owner=True, folder="inbox", message=sent["message"])
    assert msg["credential"] == "mcp" and msg["attachments"][0]["sha256"] == archive["sha256"]
    accepted = site.mcp("mail__review", owner=True, message=sent["message"], index=0,
                        sha256=archive["sha256"], decision="accept")
    assert accepted["reviewer"] == "owner" and accepted["path"] == "@root/capsules/entry.opcapsule"
    before = cli("library.adopt", owner=True, file=accepted["path"])
    assert before["name"] == capsule and not before["reviewed"]
    wheel = site.call("library.adopt", auth=admin, file=accepted["path"], name="chosen", sha256=before["sha256"])
    review = site.mcp("library__review", owner=True, file=wheel["file"])
    assert review["sha256"] == wheel["wheel_sha256"]
    assert not (site.accounts.data_root / "libraries/chosen").exists()
    published = cli("library.apply", owner=True, file=wheel["file"], sha256=review["sha256"])
    assert published["name"] == "chosen" and published["capsule_id"] == capsule
    assert published["operators"] == before["operators"]
    reader = example["graph"]["nodes"][0]["operator"]
    plan = cli("asset.generate", owner=True, library=reader["library_id"], version=reader["library_version"],
               operators=[reader["operator_id"]])
    assert site.mcp("asset__inventory", owner=True)["plans"] == [plan]
    assert site.download(plan["path"], admin).status_code == 403
    ref = {k: plan[k] for k in ("plan_id", "content_sha256")}
    preview = site.mcp("asset__deploy", owner=True, **ref)
    assert preview["dry_run"] and preview["network_downloads"] == 0
    applied = site.call("asset.deploy", auth=admin, confirm=True, **ref)
    assert applied["skipped"] and not applied["installed"] and applied["network_downloads"] == 0

    request = {"capsule": capsule, "request_id": "same-request"}
    run = cli("analysis.submit", **request)["run_id"]
    assert site.mcp("analysis__submit", **request)["run_id"] == run
    deadline = time.monotonic() + 30
    while True:
        receipt = site.call("workspace.receipt", auth=user, run=run)
        if receipt["state"] not in ("queued", "started"):
            break
        assert time.monotonic() < deadline, receipt
        time.sleep(.1)
    assert receipt["state"] == "succeeded" and receipt["revision"] == saved["revision"]
    assert cli("capsule.receipts")["items"] == [receipt]
    assert site.mcp("capsule__receipts")["items"] == [receipt]
    assert site.call("capsule.receipts", auth=admin)["items"] == []
    before = site.usage()
    selection = dict(capsule=capsule, run=run, destination="~/data/")
    report = site.mcp("capsule__extract", outputs=["report"], **selection)["files"]["report.txt"]
    chart = cli("capsule.extract", outputs=["chart"], **selection)["files"]["chart.svg"]
    after = site.usage()
    assert after["used_bytes"] - before["used_bytes"] == report["bytes"] + chart["bytes"]
    assert after["downloaded_bytes"] == before["downloaded_bytes"]
    for file in (report, chart):
        raw = site.download(file["path"], user).raise_for_status().content
        assert digest(raw) == file["sha256"] and len(raw) == file["bytes"]
    assert site.usage()["downloaded_bytes"] - after["downloaded_bytes"] == chart["bytes"] + report["bytes"]


def save_bound_graph(site, graph, csv):
    assert site.upload("source.csv", csv.encode()).status_code == 201
    item = site.call("analysis.inspect", path="~/data/source.csv", graph_inputs=True)
    saved = site.call("analysis.save", graph=json.dumps(graph), files={"csv": item}, create_only=True)
    return dict(revision=saved["revision"], binding_sha256=saved["binding_sha256"], files={})


def build_personal_example(site, *, writers):
    from runtime_assets import install

    install(site.accounts.data_root)
    example = site.call("analysis.discover")["example"]
    graph = example["graph"]
    if not writers:
        graph = graph | {"nodes": graph["nodes"][:1], "outputs": {}}
    selection = save_bound_graph(site, graph, example["inputs"]["csv"])
    return site.call("analysis.build-files", **selection)["capsule_id"]


def test_url_runs_without_writers_publish_independent_logs_and_no_results(site):
    capsule = build_personal_example(site, writers=False)
    archive = site.call("workspace.save-capsule", path="~/capsules/logs.opcapsule", capsule=capsule)
    user = site.headers(site.call("api-token.issue", scope="@all")["key"])
    original = site.download(archive["path"], user).raise_for_status().content
    assert digest(original) == archive["sha256"]
    first = site.mcp("analysis__run", capsule=capsule, request_id="log-1")
    saved = site.cli("capsule", "save-record", "--args", json.dumps({
        "capsule": capsule, "run": first["run_id"], "path": "~/data/first.json"}))["result"]
    log = site.download(saved["path"], user).raise_for_status().content
    assert digest(log) == saved["sha256"] and json.loads(log)["record"] == first
    second = site.call("analysis.run", auth=user, capsule=capsule, request_id="log-2")
    assert first["run_id"] != second["run_id"] and first["steps"] == second["steps"]
    for record in (first, second):
        selected = dict(capsule=capsule, run=record["run_id"])
        assert record["status"] == "succeeded" and record["result"] == record["file_sha256"] == {}
        assert record["result_sha256"] == digest(b"{}")
        step, = record["steps"]
        assert step["outputs"].keys() == {"groups"} and step["port_sha256"].keys() == {"groups", "form"}
        receipt = site.call("workspace.receipt", auth=user, run=selected["run"])
        assert receipt["state"] == "succeeded" and receipt["completed"] == receipt["total"] == 1
        assert site.mcp("analysis__result", **selected) == record
        denied = site.request("capsule.extract", auth=user, destination="~/data/", **selected)
        assert denied.status_code == 400 and denied.json()["error"]["code"] == "invalid_argument"
    assert sorted(p.name for p in (site.workspace / "data").iterdir()) == ["first.json", "source.csv"]
    assert site.download(saved["path"], user).raise_for_status().content == log
    assert site.download(archive["path"], user).raise_for_status().content == original


def test_slow_mcp_run_survives_client_timeout_and_reconnects_once(site, monkeypatch):
    from operonsi.capsules import interpreter

    capsule = build_personal_example(site, writers=False)
    request = dict(capsule=capsule, request_id="slow-request")
    started, release = Event(), Event()
    calls = []
    execute = interpreter._run

    def held(*args):
        calls.append(args[1][0]["operator_id"])
        started.set()
        assert release.wait(timeout=30)
        return execute(*args)

    async def disconnect():
        async with site.mcp_session() as session:
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(session.call_tool("analysis__run", request), timeout=5.25)

    monkeypatch.setattr(interpreter, "_run", held)
    try:
        asyncio.run(disconnect())
        assert started.is_set()
        pending, = site.mcp("capsule__receipts")["items"]
        assert pending["state"] == "started"
    finally:
        release.set()
    deadline = time.monotonic() + 30
    while True:
        current, = site.mcp("capsule__receipts")["items"]
        assert current["run_id"] == pending["run_id"]
        if current["state"] != "started":
            break
        assert time.monotonic() < deadline
        time.sleep(.1)
    assert current["state"] == "succeeded"
    record = site.mcp("analysis__result", capsule=capsule, run=pending["run_id"])
    assert record["run_id"] == pending["run_id"] and record["status"] == "succeeded"
    assert site.call("analysis.result", capsule=capsule, run=record["run_id"]) == record
    receipt, = site.call("capsule.receipts")["items"]
    assert receipt["run_id"] == record["run_id"] and receipt["state"] == "succeeded"
    assert calls == ["table.group"]


def test_url_resume_requires_the_selected_checkpoint_and_fresh_run_restarts(site, monkeypatch):
    from operonsi.capsules import interpreter

    capsule = build_personal_example(site, writers=True)
    user = site.headers(site.call("api-token.issue", scope="@all")["key"])
    issued = []
    invoke = interpreter._run

    def fail_once(*args):
        issued.append(args[1][0]["operator_id"])
        if len(issued) == 2:
            raise ValueError("Interrupted second step")
        return invoke(*args)

    monkeypatch.setattr(interpreter, "_run", fail_once)
    reply = site.request("analysis.run", auth=user, capsule=capsule, request_id="stopped")
    assert not reply.json()["ok"] and reply.json()["error"]["code"] == "step_failed", reply.text
    source = reply.json()["error"]["detail"]["run_id"]
    assert issued == ["table.group", "chart.bar"]
    selected = dict(capsule=capsule, run=source, include_failed=True)
    failed = site.mcp("analysis__result", **selected)["record"]
    assert failed["status"] == "failed" and "result" not in failed
    assert failed["checkpoint"] == {"completed": 1, "total": 3, "remote": False}
    assert site.call("workspace.receipt", auth=user, run=source)["state"] == "failed"
    request = dict(capsule=capsule, resume_from=source, request_id="continue")
    resumed = site.mcp("analysis__run", **request)
    assert resumed["resume_from"] == source and resumed["reused_steps"] == 1
    assert site.call("analysis.run", auth=user, **request) == resumed
    assert issued[2:] == ["chart.bar", "report.summary"]
    reset = dict(capsule=capsule, request_id="start-over")
    fresh = site.cli("analysis", "run", "--args", json.dumps(reset))["result"]
    assert issued[4:] == ["table.group", "chart.bar", "report.summary"]
    assert "resume_from" not in fresh and not fresh.get("reused_steps")
    assert len({source, resumed["run_id"], fresh["run_id"]}) == 3
    assert resumed["steps"] == fresh["steps"] and resumed["result"] == fresh["result"]
    assert site.call("analysis.result", auth=user, **selected)["record"] == failed
    assert {row["run_id"] for row in site.mcp("capsule__receipts")["items"]} == {
        source, resumed["run_id"], fresh["run_id"]}


def test_url_renamed_collection_preserves_homonyms_and_rejects_duplicate_identities(site):
    from operonsi.libraries import LibraryError, uninstall_library
    from operonsi.libraries.installer import _workspace_package
    from operonsi.libraries.manifest import validate_manifest
    from test_table_group_precision import _install_group

    example = site.call("analysis.discover")["example"]
    reader = example["graph"]["nodes"][0]
    native = reader["operator"]
    second = dict(native, library_id="external")
    _install_group(site.ws, second)
    graph = example["graph"] | {"nodes": [reader, reader | {"id": "other", "operator": second}], "outputs": {}}
    selection = save_bound_graph(site, graph, example["inputs"]["csv"])
    capsule = site.call("analysis.build-files", **selection)["capsule_id"]
    archive = site.call("workspace.save-capsule", path="~/capsules/pair.opcapsule", capsule=capsule)
    owner = next(r for r in site.call("mail.contacts")["contacts"] if r["username"] == "owner")
    sent = site.mcp("mail__send", to="owner", created_at=owner["created_at"], subject="Same local IDs",
                    attachments=[archive["path"]], body="Please review both origins.", confirm_private=True)
    review = site.call("mail.review", auth=site.owner, message=sent["message"], index=0,
                       sha256=archive["sha256"], decision="accept")
    args = {"file": review["path"], "name": "pair", "sha256": archive["sha256"]}
    wheel = site.mcp("library__adopt", owner=True, **args)
    assert wheel["operators"] == [second, native] and wheel["subset"]
    package, _ = _workspace_package(site.shared / wheel["file"].split("/", 1)[1])
    manifest = package["manifest"]
    same = manifest | {"operators": [*manifest["operators"], manifest["operators"][0]]}
    with pytest.raises(LibraryError) as duplicate:
        validate_manifest(same, package["files"])
    assert duplicate.value.code == "library_manifest_invalid"
    uninstall_library(site.ws.data, second["library_id"], second["library_version"])
    missing = site.request("analysis.build-files", **selection).json()
    assert not missing["ok"] and missing["error"]["code"] == "build_failed"
    reviewed = site.call("library.review", auth=site.owner, file=wheel["file"])
    installed = site.call("library.apply", auth=site.owner, file=wheel["file"], sha256=reviewed["sha256"])
    assert installed["name"] == "pair" and installed["operators"] == [second, native] and installed["subset"]
    assert site.mcp("analysis__build_files", **selection)["capsule_id"] == capsule


@pytest.mark.parametrize("prefix", [0, 256 * 1024])
def test_source_change_while_download_waits_never_charges_unsent_bytes(site, monkeypatch, prefix):
    path = "~/data/item.txt"
    content = b"x" * prefix + b"initial"
    received = bytearray()
    assert site.upload("item.txt", content).status_code == 201
    waiting, release = Event(), Event()
    budget = transfer_usage._budget

    def pause(*args, **kwargs):
        result = budget(*args, **kwargs)
        if args[1] == "download" and args[2] == len(content) - prefix and kwargs.get("reserve_rate"):
            waiting.set()
            assert release.wait(6)
        return result

    def receive():
        with site.client.stream("GET", "/api/workspace/download", headers=site.alice, params={"path": path}) as reply:
            reply.raise_for_status()
            for block in reply.iter_raw():
                received.extend(block)

    monkeypatch.setattr(transfer_usage, "_budget", pause)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(receive)
        try:
            assert waiting.wait(6)
            edit = site.client.put("/api/workspace/text", headers=site.alice,
                                   params={"path": path, "sha256": digest(content)}, content=b"changed")
        finally:
            release.set()
        if os.name == "nt" and edit.status_code in (403, 409):
            # Some Windows filesystems hold a deny-replace lock until the stream closes.
            assert edit.json()["error"]["code"] in ("permission_denied", "workspace_busy")
            pending.result(timeout=5)
            assert received == content
            assert site.usage()["downloaded_bytes"] == len(content)
            return
        assert edit.status_code == 200, edit.text
        with pytest.raises(httpx.RemoteProtocolError):
            pending.result(timeout=5)
    assert received == content[:prefix]
    assert site.usage()["downloaded_bytes"] == len(received)
    assert site.download(path).raise_for_status().content == b"changed"
    assert site.usage()["downloaded_bytes"] == len(received) + len(b"changed")
