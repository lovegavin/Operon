"""Separate file transfer scheduling for docs/protocol/remote-connection.md."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar, copy_context
from functools import partial
from threading import Event


# Leave the ordinary command workers available for cancellation, polling and edits.
_WORKERS = 8
_POOL = ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix="operonsi-transfer")
_DISCONNECTED = ContextVar("operonsi_transfer_disconnected", default=None)
_DATA = frozenset({
    "transfer.start", "transfer.get", "transfer.put", "transfer.finish",
    "workspace.text", "workspace.edit", "analysis.export", "analysis.export-graph", "analysis.export-capsule",
})


def scheduled(command):
    return command in _DATA


@contextmanager
def request_context():
    """A keep-alive server may start a new request inside the previous send."""
    marker = _DISCONNECTED.set(None)
    try:
        yield
    finally:
        _DISCONNECTED.reset(marker)


def check_connection():
    signal = _DISCONNECTED.get()
    if signal is not None and signal.is_set():
        from src.web.v0.errors import ApiError
        raise ApiError("disconnected", "Transfer interrupted", status=499)


@asynccontextmanager
async def observe(receive, *, body_received=False):
    """Read ASGI disconnect once, after the transport has consumed the request body."""
    signal = Event()
    marker = _DISCONNECTED.set(signal)
    lost = asyncio.Event()

    async def watch():
        try:
            while (await receive())["type"] != "http.disconnect":
                await asyncio.sleep(0)
        except (ConnectionError, OSError):
            pass
        signal.set()
        lost.set()

    monitor = asyncio.create_task(watch()) if body_received else None

    async def read():
        nonlocal monitor
        if monitor is not None:
            await lost.wait()
            return {"type": "http.disconnect"}
        message = await receive()
        if message["type"] == "http.disconnect":
            signal.set()
            lost.set()
        elif message["type"] == "http.request" and not message.get("more_body"):
            monitor = asyncio.create_task(watch())
        return message

    try:
        yield read
    finally:
        signal.set()
        _DISCONNECTED.reset(marker)
        if monitor is not None:
            monitor.cancel()
            with suppress(asyncio.CancelledError):
                await monitor


async def run(function, *args, **kwargs):
    """Copy both the authenticated request context and its cancellation signal."""
    signal = _DISCONNECTED.get()
    context = copy_context()
    call = partial(function, *args, **kwargs)

    def invoke():
        check_connection()
        return call()

    try:
        return await asyncio.get_running_loop().run_in_executor(_POOL, context.run, invoke)
    except asyncio.CancelledError:
        if signal is not None:
            signal.set()
        raise
