"""Cancellation and in-flight block accounting under docs/protocol/security.md."""

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep

import httpx
import pytest

from operonsi import transfer_usage
from test_studio_analysis_live import _studio_ca
from test_workspace_contract_review import site, upload_info, digest


@pytest.mark.parametrize("direction", ["upload", "download"])
def test_cancel_during_throttle_does_not_charge_or_reuse_batch(site, monkeypatch, direction):
    path = "~/data/in-flight"
    content = b"waiting"
    source = site.workspace / "data" / "in-flight"
    if direction == "download":
        source.write_bytes(content)
        start = dict(direction=direction, path=path)
    else:
        start = upload_info(path, content)
    site.limits(**{direction + "_bytes_per_second": 1})
    first = site.call("transfer.start", **start)["transfer_id"]
    payload = dict(transfer_id=first, index=0)
    if direction == "upload":
        payload.update(data=base64.b64encode(content).decode(), sha256=digest(content))
    waiting = Event()
    original = transfer_usage._budget

    def observe(*args, **kwargs):
        result = original(*args, **kwargs)
        if kwargs.get("reserve_rate"):
            waiting.set()
        return result

    monkeypatch.setattr(transfer_usage, "_budget", observe)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(site.request, "transfer.put" if direction == "upload" else "transfer.get", **payload)
        assert waiting.wait(4)
        assert site.call("transfer.cancel", transfer_id=first)["cancelled"]
        fresh = site.call("transfer.start", **start)
        assert fresh["transfer_id"] != first
        reply = pending.result(timeout=3)
        assert reply.status_code == 404 and reply.json()["error"]["code"] == "not_found"
    assert not (site.transfers / first).exists()
    assert site.usage()[direction + "ed_bytes"] == 0
    assert site.call("transfer.start", **start)["verified"] == {}
    assert source.exists() == (direction == "download")


@pytest.mark.parametrize("operation", ["upload", "edit", "text", "download"])
def test_interrupted_direct_http_transfer_stops_while_rate_limited(site, monkeypatch, operation):
    path = "~/data/ordinary.txt"
    source = site.workspace / "data/ordinary.txt"
    original = b"original"
    if operation != "upload":
        source.write_bytes(original)
    outgoing = operation in ("text", "download")
    direction = "download" if outgoing else "upload"
    site.limits(**{direction + "_bytes_per_second": 1})
    started, stopped = Event(), Event()
    rate = transfer_usage._budget
    from src.web.v0 import workspace_upload
    verify = workspace_upload._check

    def check(*args):
        try:
            return verify(*args)
        except Exception:
            stopped.set()
            raise

    def observe(*args, **kwargs):
        result = rate(*args, **kwargs)
        if kwargs.get("reserve_rate"):
            started.set()
        return result

    monkeypatch.setattr(workspace_upload, "_check", check)
    monkeypatch.setattr(transfer_usage, "_budget", observe)

    async def interrupt():
        async with httpx.AsyncClient(base_url=site.client.base_url, headers=site.alice,
                                    verify=_studio_ca(site.root), trust_env=False) as web:
            if outgoing:
                task = web.get("/api/workspace/" + operation, params={"path": path})
            elif operation == "upload":
                task = web.post("/api/workspace/upload", params={"directory": "~/data/", "name": source.name},
                                content=b"changed")
            else:
                task = web.put("/api/workspace/text", params={"path": path, "sha256": digest(original)},
                               content=b"changed")
            pending = asyncio.create_task(task)
            try:
                assert await asyncio.to_thread(started.wait, 5)
                await asyncio.sleep(0.05)
                assert not pending.done()
            finally:
                pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending

    asyncio.run(interrupt())
    # StreamingResponse itself cancels the download coroutine on disconnect.
    if operation != "download":
        assert stopped.wait(2.5)
    deadline = monotonic() + 2.5
    state = site.ws.storage.state
    while list(state.glob("*.part")) and monotonic() < deadline:
        sleep(0.05)
    assert not list(state.glob("*.part"))
    assert site.usage()[direction + "ed_bytes"] == 0
    if operation == "upload":
        assert not source.exists()
    else:
        assert source.read_bytes() == original


def test_keepalive_request_does_not_inherit_completed_transfer():
    from operonsi import transfer_dispatch
    from src.web.v0.app import PrivateResponses
    from src.web.v0.errors import ApiError

    async def exercise():
        ready = asyncio.Event()

        async def command(scope, receive, send):
            await ready.wait()
            await asyncio.to_thread(transfer_dispatch.check_connection)

        async def serve_next():
            await ready.wait()
            with pytest.raises(ApiError):
                transfer_dispatch.check_connection()
            await PrivateResponses(command)({"type": "http", "path": "/api/execute"}, None, None)

        # Model the ASGI server scheduling the next request in the previous
        # response's send callback, before its transfer context has exited.
        async with transfer_dispatch.observe(None):
            next_request = asyncio.create_task(serve_next())
        ready.set()
        await next_request

    asyncio.run(exercise())


@pytest.mark.parametrize("direction", ["upload", "download"])
def test_resume_across_month_debits_new_blocks_and_retries_only(site, monkeypatch, direction):
    active_month = "2030-12"
    monkeypatch.setattr(transfer_usage, "month", lambda: active_month)
    path = "~/data/year-boundary"
    source = site.workspace / "data/year-boundary"
    data = b"a" * 65536 + b"last"
    if direction == "download":
        source.write_bytes(data)
        start = dict(direction=direction, path=path)
    else:
        start = upload_info(path, data)
    site.limits(**{"monthly_" + direction + "_bytes": len(data)})
    batch = site.call("transfer.start", **start)
    assert batch["blocks"] == 2
    key = direction + "ed_bytes"

    def chunk(index):
        part = data[index * batch["block_size"]:(index + 1) * batch["block_size"]]
        args = dict(transfer_id=batch["transfer_id"], index=index)
        if direction == "download":
            return site.request("transfer.get", **args)
        return site.request("transfer.put", **args, data=base64.b64encode(part).decode(), sha256=digest(part))

    first = chunk(0).raise_for_status().json()["result"]
    assert site.usage()[key] == first["bytes"]
    active_month = "2031-01"
    assert site.usage()[key] == 0
    tail = len(data) - first["bytes"]
    site.limits(**{"monthly_" + direction + "_bytes": tail * 2})
    resumed = site.call("transfer.start", **start)
    assert resumed["transfer_id"] == batch["transfer_id"]
    assert resumed["verified"] == {"0": first["sha256"]}
    assert site.usage()[key] == 0
    for i in (1, 2):
        assert chunk(1).raise_for_status().json()["result"]["bytes"] == tail
        assert site.usage()[key] == tail * i
    assert chunk(1).status_code == 413
    assert site.call("transfer.finish", transfer_id=batch["transfer_id"])["sha256"] == digest(data)
    assert source.read_bytes() == data
    assert site.usage()[key] == tail * 2


@pytest.mark.parametrize("length", [0, 1, 256 * 1024, 256 * 1024 + 1])
def test_download_releases_source_before_client_can_edit(site, length):
    content = b"x" * length
    source = site.workspace / "data/ready"
    source.write_bytes(content)
    assert site.download("~/data/ready").raise_for_status().content == content
    source.write_bytes(b"next")
    assert site.download("~/data/ready").raise_for_status().content == b"next"
    assert site.usage()["downloaded_bytes"] == length + 4


def test_block_changed_during_download_wait_is_not_delivered_or_charged(site, monkeypatch):
    path = "~/data/modified"
    assert site.upload("modified", b"before").status_code == 201
    start = site.call("transfer.start", direction="download", path=path)
    transfer = start["transfer_id"]
    waiting, release = Event(), Event()
    budget = transfer_usage._budget

    def throttle(*args, **kwargs):
        result = budget(*args, **kwargs)
        if args[1] == "download" and kwargs.get("reserve_rate"):
            waiting.set()
            assert release.wait(6)
        return result

    monkeypatch.setattr(transfer_usage, "_budget", throttle)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(site.request, "transfer.get", index=0, transfer_id=transfer)
        try:
            assert waiting.wait(5)
            site.call("workspace.edit", path=path, sha256=digest(b"before"), content="latest")
        finally:
            release.set()
        response = pending.result(timeout=5)
    assert response.status_code == 409 and response.json()["error"]["code"] == "file_changed"
    assert site.usage()["downloaded_bytes"] == 0
    assert not (site.transfers / transfer).exists()
    assert site.download(path).content == b"latest"
