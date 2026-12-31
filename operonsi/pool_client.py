"""Client side of the fixed-root pool broker (D21).

Trees call ``call(root, op, ...)``; the broker is started on demand and a
missing socket is retried while it binds.  Only the broker writes the pool
index and leases, so concurrent admissions from several trees converge.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time

from .pool_broker import SCHEMA, BrokerError, socket_path


class PoolBrokerUnavailable(BrokerError):
    pass


def _request(root, payload, timeout=10.0):
    path = socket_path(root)
    if hasattr(socket, "AF_UNIX"):
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        address = path
        document = payload
    else:
        with open(path, encoding="utf-8") as stream:
            endpoint = json.load(stream)
        if (not isinstance(endpoint, dict) or endpoint.get("host") != "127.0.0.1"
                or type(endpoint.get("port")) is not int
                or not 1 <= endpoint["port"] <= 65535
                or not isinstance(endpoint.get("token"), str)
                or len(endpoint["token"]) != 64):
            raise ValueError("Invalid local broker endpoint")
        connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        address = (endpoint["host"], endpoint["port"])
        document = {"token": endpoint["token"], "request": payload}
    connection.settimeout(timeout)
    try:
        connection.connect(address)
        # A disconnected client may already have acquired a lease. Do not replay it.
        try:
            connection.sendall((json.dumps(document, sort_keys=True) + "\n").encode())
            with connection.makefile("r", encoding="utf-8") as stream:
                response = json.loads(stream.readline())
        except (OSError, ValueError) as exc:
            raise PoolBrokerUnavailable("pool_broker_unavailable", "No complete broker response") from exc
    finally:
        connection.close()
    if not isinstance(response, dict) or response.get("schema") != SCHEMA:
        raise PoolBrokerUnavailable("pool_broker_unavailable", "Invalid broker response")
    if response.get("error"):
        raise BrokerError(str(response["error"]), str(response.get("message") or ""))
    return response


def broker_running(root):
    try:
        status = _request(root, {"op": "status"}, timeout=0.5)
    except (OSError, ValueError, BrokerError):
        return False
    return status.get("root") == os.path.abspath(str(root))


def start_broker(root):
    """Spawn the broker if none is listening; returns the process or ``None``."""
    if broker_running(root):
        return None
    environment = dict(os.environ)
    environment.setdefault("PYTHONPATH", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    process = subprocess.Popen(
        [sys.executable, "-m", "operonsi.pool_broker", "--root", str(root)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL, env=environment, start_new_session=True,
    )
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if broker_running(root):
            return process
        if process.poll() is not None:
            return None
        time.sleep(0.05)
    return None


def ensure_broker(root):
    return start_broker(root)


def call(root, operation, autostart=True, **payload):
    payload = dict(payload)
    payload["op"] = operation
    for attempt in range(2):
        try:
            return _request(root, payload)
        except (FileNotFoundError, ConnectionRefusedError, ValueError) as exc:
            if attempt or not autostart:
                raise PoolBrokerUnavailable("pool_broker_unavailable", "pool broker is not listening") from exc
            ensure_broker(root)
