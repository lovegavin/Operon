"""Serve this root's gateway; entered by ``operonsi gateway serve``.

The built-in argv from :func:`operonsi.gateway.default_gateway_command` runs this
module as ``python -m operonsi gateway serve``.  The process chooses a loopback
address (``gateway.json`` may pin host/port; ``0`` means an ephemeral port),
records the PID, port and a fresh ``instance_id``, then serves the plan,
instruction, health and handshake routes until SIGTERM.  A clean exit removes
its own record so the next ``ensure_gateway`` starts a fresh instance.
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import sys
from pathlib import Path

from . import gateway


def _listen(host, port):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
        return sock, sock.getsockname()[1]
    except OSError:
        sock.close()
        raise


def serve(*, root=None, settings=None, host=None, port=None):
    """Run the gateway in this process until SIGTERM; returns the exit code."""

    if root is None:
        # ensure_gateway pins the root for the child so a checkout path and a
        # configured pool directory agree on where gateway.json lives.
        root = os.environ.get("OPERONSI_GATEWAY_ROOT") or None
    directory = Path(gateway.pool_root(root, settings))
    directory.mkdir(parents=True, exist_ok=True)
    host, port = gateway.serve_address(directory, host=host, port=port)
    sock, bound_port = _listen(host, port)
    from .gateway_app import create_gateway_app

    registration = None
    try:
        import uvicorn

        app = create_gateway_app(root=directory, settings=settings)

        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False,
                                               lifespan="off"))

        def _request_shutdown(*_args):
            server.should_exit = True

        app.state.request_shutdown = _request_shutdown
        # Install before the record exists: a SIGTERM that arrives between the
        # record write and uvicorn's own handlers must still shut down cleanly.
        if os.name != "nt":
            signal.signal(signal.SIGTERM, _request_shutdown)
            signal.signal(signal.SIGINT, _request_shutdown)
        registration = gateway.mark_serving(directory, pid=os.getpid(), host=host, port=bound_port)
        if registration is None:
            raise gateway.GatewayError("Cannot confirm ownership of this gateway", code="gateway_unverified")
        server.run(sockets=[sock])
    finally:
        try:
            if registration:
                gateway.clear_serving(directory, pid=os.getpid(), instance_id=registration["instance_id"])
        finally:
            sock.close()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="operonsi gateway serve")
    parser.add_argument("--host", help="Loopback address; defaults to gateway.json or 127.0.0.1")
    parser.add_argument("--port", type=int, help="Loopback port; 0 selects an available one")
    parser.add_argument("--root", type=Path, help="Gateway root; defaults to the managed pool")
    options = parser.parse_args(sys.argv[1:] if argv is None else argv)
    return serve(root=options.root, host=options.host, port=options.port)
