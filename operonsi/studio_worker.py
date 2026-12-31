"""Relay ASGI calls over a private socket inherited by a verified Studio runtime."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys

from . import studio_bootstrap as boot, version


# JSON carries the ASGI metadata. File bytes never pass through JSON or pickle.
_FRAME = struct.Struct("!III")


class _Channel:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    async def send(self, stream, event):
        meta = dict(event)
        body = meta.pop("body", b"")
        if "headers" in meta:
            meta["headers"] = [[a.decode("latin1"), b.decode("latin1")] for a, b in meta["headers"]]
        for key in ("raw_path", "query_string"):
            if key in meta:
                meta[key] = meta[key].decode("latin1")
        encoded = json.dumps(meta, separators=(",", ":")).encode()
        # No suspension between the prefix and payload of a multiplexed message.
        self.writer.write(_FRAME.pack(stream, len(encoded), len(body)))
        self.writer.write(encoded)
        if body:
            self.writer.write(body)
        await self.writer.drain()

    async def read(self):
        stream, size, length = _FRAME.unpack(await self.reader.readexactly(_FRAME.size))
        meta = json.loads(await self.reader.readexactly(size))
        if "headers" in meta:
            meta["headers"] = [(a.encode("latin1"), b.encode("latin1")) for a, b in meta["headers"]]
        for key in ("raw_path", "query_string"):
            if key in meta:
                meta[key] = meta[key].encode("latin1")
        if meta["type"] in ("http.request", "http.response.body"):
            meta["body"] = await self.reader.readexactly(length)
        return stream, meta

    async def close(self):
        self.writer.close()
        with contextlib.suppress(OSError):
            await self.writer.wait_closed()


def _spawn(target, config):
    """Pass one unnamed socket to the child. No additional listener or public launch arguments."""
    parent, child = socket.socketpair()
    process = None
    try:
        opts = {"pass_fds": (child.fileno(),)} if os.name != "nt" else {}
        process = subprocess.Popen([str(boot.python_for(target)), "-I", "-B", "-X", "utf8",
                                    "-m", "operonsi.studio_worker"], stdin=subprocess.PIPE, **opts)
        address = child.share(process.pid).hex() if os.name == "nt" else child.fileno()
        with process.stdin:
            process.stdin.write(json.dumps(dict(config, socket=address, listener=os.getpid())).encode())
        return process, parent
    except BaseException:
        parent.close()
        if process is not None:
            process.kill()
            process.wait()
        raise
    finally:
        child.close()


class StudioWorker:
    def __init__(self, process, channel):
        self.process, self.channel = process, channel
        self.ids = itertools.count(1)
        self.pending = {}
        self.package_controller = None
        self.package_calls = set()
        self.empty = asyncio.Event()
        self.empty.set()
        self.reader = asyncio.create_task(self._read())

    @classmethod
    async def start(cls, target, config, package):
        process, sock = await asyncio.to_thread(_spawn, target, config)
        try:
            async with asyncio.timeout(45):
                channel = _Channel(*await asyncio.open_connection(sock=sock))
                stream, ready = await channel.read()
                if stream or ready != {"type": "ready", "root": config["root"], "pid": process.pid,
                                       "product": package.product, "build": package.build}:
                    raise ValueError("Unexpected Studio worker identity")
                worker = cls(process, channel)
                health = await worker._get("/ready")
                bootstrap = await worker._get("/api/bootstrap")
                product = bootstrap["product"]
                if (health.get("ok") is not True
                        or health.get("build") != package.build or product["version"] != package.product
                        or product["build"] != package.build or process.poll() is not None):
                    raise ValueError("Studio worker is not healthy on this root")
                return worker
        except BaseException:
            if 'channel' in locals():
                await channel.close()
            else:
                sock.close()
            if process.poll() is None:
                process.kill()
            await asyncio.to_thread(process.wait)
            raise

    async def _package(self, event):
        """Dispatch only studio.package, with the listener's own catalog and account checks."""
        from src.web.v0.commands import find_command
        from src.web.v0.errors import ApiError
        from .accounts import Accounts
        from .paths import data_dir, secrets_dir
        from .url_operations import execute

        reply = {"type": "package.reply", "id": event["id"]}
        loop = asyncio.get_running_loop()

        def run():
            controller = self.package_controller
            root = controller.root
            accounts = Accounts(data_dir(root), secrets_dir(root), execution_root=root)
            accounts.studio_update, accounts.service_loop = controller, loop
            spec = find_command(root, "studio.package")
            return execute(root, accounts, event["token"], spec, event["args"], mcp=event["mcp"])

        try:
            reply["result"] = await asyncio.to_thread(run)
        except ApiError as error:
            reply.update(error=error.code, message=error.message, status=error.status)
        except Exception:
            reply.update(error="unavailable", message="Cannot contact the update controller", status=503)
        with contextlib.suppress(OSError):
            await self.channel.send(0, reply)

    async def _read(self):
        try:
            while True:
                stream, event = await self.channel.read()
                if not stream and event["type"] == "package.call":
                    task = asyncio.create_task(self._package(event))
                    self.package_calls.add(task)
                    task.add_done_callback(self.package_calls.discard)
                elif stream in self.pending:
                    self.pending[stream].put_nowait(event)
        except (EOFError, OSError, ValueError):
            for queue in self.pending.values():
                queue.put_nowait({"type": "closed"})

    async def _get(self, path):
        response = bytearray()

        async def receive():
            return {"type": "http.request", "body": b""}

        async def send(event):
            if event.get("status", 200) != 200:
                raise ValueError("Studio worker probe failed")
            response.extend(event.get("body", b""))

        await self({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
                    "http_version": "1.1", "method": "GET", "scheme": "https", "path": path,
                    "raw_path": path.encode(), "root_path": "", "query_string": b"", "headers": [],
                    "client": ["127.0.0.1", 1], "server": ["127.0.0.1", 80]}, receive, send)
        return json.loads(response)

    async def __call__(self, scope, receive, send):
        if self.reader.done():
            raise ConnectionError("Studio worker exited")
        stream = next(self.ids)
        self.pending[stream] = queue = asyncio.Queue()
        self.empty.clear()
        request = {k: scope[k] for k in ("type", "asgi", "http_version", "method", "scheme", "path", "raw_path",
                                        "root_path", "query_string", "headers", "client", "server") if k in scope}

        async def feed():
            try:
                await self.channel.send(stream, await receive())
            except OSError:
                await self.channel.send(stream, {"type": "http.disconnect"})

        incoming = None
        finished = False
        try:
            await self.channel.send(stream, request)
            while True:
                event = await queue.get()
                kind = event["type"]
                if kind == "done":
                    finished = True
                    return
                if kind == "closed":
                    raise ConnectionError("Studio worker disconnected")
                if kind == "receive":
                    incoming = asyncio.create_task(feed())
                else:
                    await send(event)
                    await self.channel.send(stream, {"type": "sent"})
        finally:
            if incoming is not None:
                incoming.cancel()
            if not finished:
                with contextlib.suppress(OSError):
                    await self.channel.send(stream, {"type": "abort"})
            self.pending.pop(stream)
            if not self.pending:
                self.empty.set()

    async def control(self, action):
        await self.channel.send(0, {"type": action})

    async def drain(self):
        with contextlib.suppress(OSError):
            await self.control("retire")
        await self.empty.wait()
        await self.channel.close()
        await self.reader
        await asyncio.gather(*tuple(self.package_calls), return_exceptions=True)
        await asyncio.to_thread(self.process.wait)


async def _serve(app, channel):
    calls = {}

    async def dispatch(stream, scope, inputs, sent, aborted):
        async def receive():
            if aborted.is_set():
                return {"type": "http.disconnect"}
            await channel.send(stream, {"type": "receive"})
            return await inputs.get()

        async def send(event):
            if aborted.is_set():
                raise ConnectionError("Studio client disconnected")
            await channel.send(stream, event)
            if (await sent.get())["type"] == "abort":
                raise ConnectionError("Studio client disconnected")

        try:
            await app(scope, receive, send)
        except ConnectionError:
            if not aborted.is_set():
                raise
        except Exception:
            # Starlette can re-raise after sending the error response.
            import logging
            logging.getLogger(__name__).exception("Studio request failed")
        finally:
            calls.pop(stream, None)
            with contextlib.suppress(OSError):
                await channel.send(stream, {"type": "done"})

    package_ids = itertools.count(1)
    packages = {}

    async def forward(token, args, mcp):
        from src.web.v0.errors import ApiError

        identifier = next(package_ids)
        packages[identifier] = pending = asyncio.get_running_loop().create_future()
        try:
            await channel.send(0, {"type": "package.call", "id": identifier, "token": token, "args": args, "mcp": mcp})
            reply = await pending
            if "error" in reply:
                raise ApiError(reply["error"], reply["message"], status=reply["status"])
            return reply["result"]
        finally:
            packages.pop(identifier, None)

    controller = app.state.studio_update
    controller.forward_package = forward
    controller.queue_enabled.clear()
    async with app.router.lifespan_context(app):
        await channel.send(0, dict(type="ready", root=str(app.state.root), pid=os.getpid(),
                                   product=version.PRODUCT, build=version.build_int()))
        try:
            while True:
                stream, event = await channel.read()
                kind = event["type"]
                if not stream:
                    if kind == "package.reply":
                        pending = packages.get(event["id"])
                        if pending is not None and not pending.done():
                            pending.set_result(event)
                    elif kind == "activate":
                        controller.queue_enabled.set()
                    elif kind == "retire":
                        controller.queue_stop.set()
                elif kind == "http":
                    inputs, sent = asyncio.Queue(), asyncio.Queue()
                    aborted = asyncio.Event()
                    task = asyncio.create_task(dispatch(stream, event, inputs, sent, aborted))
                    calls[stream] = task, inputs, sent, aborted
                elif stream in calls:
                    _, inputs, sent, aborted = calls[stream]
                    if kind == "abort":
                        aborted.set()
                        inputs.put_nowait({"type": "http.disconnect"})
                        sent.put_nowait(event)
                    else:
                        (sent if kind == "sent" else inputs).put_nowait(event)
        except (EOFError, OSError):
            controller.queue_stop.set()
            for pending in packages.values():
                if not pending.done():
                    pending.set_exception(ConnectionError("Studio listener disconnected"))
            running = list(calls.values())
            for task, *_ in running:
                task.cancel()
            await asyncio.gather(*(task for task, *_ in running), return_exceptions=True)


async def main():
    from .serve import create_gateway

    config = json.load(sys.stdin.buffer)
    address = config["socket"]
    sock = socket.fromshare(bytes.fromhex(address)) if os.name == "nt" else socket.socket(fileno=address)
    channel = _Channel(*await asyncio.open_connection(sock=sock))
    try:
        app = create_gateway(Path(config["root"]), mcp_token=config["token"], releases_dir=config["releases"],
                             allow_configured_mcp=True, advertised_endpoint=config["endpoint"],
                             compute_service=config.get("compute_service"))
        app.state.studio_update.listener_pid = config["listener"]
        await _serve(app, channel)
    finally:
        await channel.close()


if __name__ == "__main__":
    asyncio.run(main())
