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

from .pool_broker import BrokerError, socket_path


class PoolBrokerUnavailable(BrokerError):
    pass


def _request(root, payload, timeout=10.0):
    path = socket_path(root)
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.settimeout(timeout)
    try:
        connection.connect(path)
        connection.sendall((json.dumps(payload, sort_keys=True) + "\n").encode())
        line = connection.makefile("r", encoding="utf-8").readline()
    finally:
        connection.close()
    response = json.loads(line or "{}")
    if response.get("error"):
        raise BrokerError(str(response["error"]), str(response.get("message") or ""))
    return response


def broker_running(root):
    return os.path.exists(socket_path(root))


def start_broker(root):
    """Spawn the broker if none is listening; returns the process or ``None``."""
    if broker_running(root):
        return None
    environment = dict(os.environ)
    environment.setdefault("PYTHONPATH", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    process = subprocess.Popen(
        [sys.executable, "-m", "operon.pool_broker", "--root", str(root)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL, env=environment, start_new_session=True,
    )
    deadline = time.time() + 10.0
    while time.time() < deadline:
        if broker_running(root):
            return process
        if process.poll() is not None:
            return None
        time.sleep(0.05)
    return None


def ensure_broker(root):
    if broker_running(root):
        return None
    return start_broker(root)


def call(root, operation, autostart=True, **payload):
    payload = dict(payload)
    payload["op"] = operation
    if autostart:
        ensure_broker(root)
    for attempt in range(2):
        try:
            return _request(root, payload)
        except (FileNotFoundError, ConnectionRefusedError):
            if attempt or not autostart:
                raise PoolBrokerUnavailable("pool_broker_unavailable", "pool broker is not listening")
            ensure_broker(root)
            time.sleep(0.05)
    raise PoolBrokerUnavailable("pool_broker_unavailable", "pool broker is not listening")
