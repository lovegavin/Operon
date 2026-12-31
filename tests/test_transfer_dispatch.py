"""Transfer scheduling and dropped sockets under docs/protocol/remote-connection.md."""

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, current_thread

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from operonsi import block_transfer, transfer_dispatch
from test_studio_analysis_live import _studio_ca
from test_workspace_contract_review import site, upload_info, digest


@pytest.mark.parametrize("client_kind", ["api", "mcp"])
@pytest.mark.parametrize("direction", ["upload", "download"])
def test_interrupted_block_resumes_once_without_debiting_an_uncommitted_block(
        site, monkeypatch, client_kind, direction):
    data = b"uninterrupted" * 500
    path = "~/data/partial"
    if direction == "download":
        (site.workspace / "data/partial").write_bytes(data)
        request = {"path": path, "direction": "download"}
    else:
        request = upload_info(path, data)
    transfer = site.call("transfer.start", **request)
    args = {"transfer_id": transfer["transfer_id"], "index": 0}
    action = "get" if direction == "download" else "put"
    if direction == "upload":
        args.update(data=base64.b64encode(data).decode(), sha256=digest(data))
    site.limits(**{direction + "_bytes_per_second": len(data) // 4})
    auth = site.headers(site.call(client_kind + "-token.issue", scope="@all")["key"])
    origin = str(site.client.base_url).rstrip("/")
    started, stopped = Event(), Event()
    original = block_transfer.execute

    def observe(ws, operation, fields, authorize):
        if operation != action:
            return original(ws, operation, fields, authorize)
        started.set()
        try:
            return original(ws, operation, fields, authorize)
        finally:
            stopped.set()

    async def close_socket():
        async def interrupt(work):
            pending = asyncio.create_task(work)
            try:
                assert await asyncio.to_thread(started.wait, 5)
                await asyncio.sleep(0.1)
                assert not pending.done()
            finally:
                pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending

        async with httpx.AsyncClient(headers=auth, verify=_studio_ca(site.root), trust_env=False) as web:
            if client_kind == "api":
                await interrupt(web.post(origin + "/api/execute", json={"command": "transfer." + action, "args": args}))
            else:
                async with streamable_http_client(origin + "/mcp", http_client=web) as (read, write, _):
                    async with ClientSession(read, write) as mcp:
                        await mcp.initialize()
                        await interrupt(mcp.call_tool("transfer__" + action, args))

    with monkeypatch.context() as context:
        context.setattr(block_transfer, "execute", observe)
        asyncio.run(close_socket())
        assert stopped.wait(2.5), "Rate-limited block continued after its transport closed"
    assert site.usage()[direction + "ed_bytes"] == 0
    site.limits(**{direction + "_bytes_per_second": 0})
    resumed = site.call("transfer.start", **request)
    assert resumed["transfer_id"] == transfer["transfer_id"] and not resumed["verified"]
    assert site.call("transfer." + action, **args)["sha256"] == digest(data)
    assert site.call("transfer.finish", transfer_id=transfer["transfer_id"])["sha256"] == digest(data)
    assert (site.workspace / "data/partial").read_bytes() == data
    assert site.usage()[direction + "ed_bytes"] == len(data)


def test_busy_block_workers_leave_interactive_commands_and_cancel_available(site, monkeypatch):
    gate, full, mutex = Event(), Event(), Lock()
    workers = set()
    total = transfer_dispatch._WORKERS
    start = site.call("transfer.start", **upload_info("~/data/cancel", b"placeholder"))
    execute = block_transfer.execute

    def hold(ws, action, fields, authorize):
        if action == "start":
            with mutex:
                workers.add(current_thread().name)
                if len(workers) == total:
                    full.set()
            assert gate.wait(12)
        return execute(ws, action, fields, authorize)

    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    monkeypatch.setattr(block_transfer, "execute", hold)
    with ThreadPoolExecutor(max_workers=total) as pool:
        try:
            work = [pool.submit(site.call, "transfer.start", auth=key, **upload_info("~/data/b" + str(i), b"1"))
                    for i in range(total)]
            assert full.wait(6)
            assert all(name.startswith("operonsi-transfer") for name in workers)
            assert site.call("transfer.cancel", transfer_id=start["transfer_id"])["cancelled"]
            assert site.mcp("canvas__list") == site.call("canvas.list", auth=key) == {"canvases": []}
        finally:
            gate.set()
        assert all(job.result()["direction"] == "upload" for job in work)
