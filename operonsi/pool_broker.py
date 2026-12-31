"""One pool broker per fixed root (design 2.5, D21).

The operator pool lives under ``<fixed-root>/pool`` and is shared by every tree
of that root.  Admission and leases must therefore have a single writer: a
resident broker owns ``pool/broker/index.json`` and ``pool/broker/leases.json``
and every tree talks to it over a local socket.  A tree never writes those
files directly, so concurrent imports converge instead of racing.

Transport uses a local socket or an authenticated loopback connection.
Repeated admission of the same asset reports reuse.

Run as ``python -m operonsi.pool_broker --root <fixed-root>``.  A second broker
for the same root exits immediately with ``already_running``.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hmac
import json
import os
import secrets
import socket
import time
import uuid

from .engine.fs import try_file_lease

SCHEMA = "pool-broker/1"


class BrokerError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def broker_dir(root):
    return os.path.join(str(root), "pool", "broker")


def socket_path(root):
    return os.path.join(broker_dir(root), "broker.sock")


def lock_path(root):
    return os.path.join(broker_dir(root), "broker.lock")


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return default
    return data if isinstance(data, dict) else default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = path + ".tmp-" + uuid.uuid4().hex[:8]
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temp, path)


class PoolBroker:
    def __init__(self, root):
        self.root = os.path.abspath(str(root))
        directory = broker_dir(self.root)
        os.makedirs(directory, exist_ok=True)
        self.index_path = os.path.join(directory, "index.json")
        self.leases_path = os.path.join(directory, "leases.json")

    # -- state ---------------------------------------------------------
    def _index(self):
        return _read_json(self.index_path, {"schema": SCHEMA, "assets": {}})

    def _leases(self):
        return _read_json(self.leases_path, {"schema": SCHEMA, "leases": {}})

    def _expire(self, leases):
        now = time.time()
        changed = False
        for lease_id, lease in list(leases.get("leases", {}).items()):
            if lease.get("expires_at", 0) <= now:
                del leases["leases"][lease_id]
                changed = True
        return changed

    # -- operations ----------------------------------------------------
    def admit(self, asset):
        asset_id = str((asset or {}).get("asset_id") or "").strip()
        if not asset_id:
            raise BrokerError("pool_invalid_request", "asset_id is required")
        digest = str(asset.get("digest") or "")
        index = self._index()
        if asset_id in index["assets"]:
            existing = index["assets"][asset_id]
            if existing.get("digest") and digest and existing["digest"] != digest:
                raise BrokerError("pool_asset_conflict",
                                  "asset %s is already admitted with a different digest" % asset_id)
            return {"schema": SCHEMA, "admitted": True, "reused": True, "asset_id": asset_id}
        index["assets"][asset_id] = {
            "asset_id": asset_id,
            "kind": str(asset.get("kind") or "operator"),
            "digest": str(asset.get("digest") or ""),
            "version": str(asset.get("version") or ""),
            "source": str(asset.get("source") or ""),
            "admitted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        _write_json(self.index_path, index)
        return {"schema": SCHEMA, "admitted": True, "asset_id": asset_id}

    def query(self, requirements):
        requirements = requirements or {}
        index = self._index()
        wanted = []
        wanted += [("operator", value) for value in requirements.get("operators", [])]
        wanted += [("dependency", value) for value in requirements.get("dependencies", [])]
        wanted += [("resource", value) for value in requirements.get("resources", [])]
        missing, available = [], []
        for kind, value in wanted:
            value = str(value)
            found = any(entry.get("kind") == kind and
                        (entry.get("asset_id") == value or entry.get("digest") == value)
                        for entry in index["assets"].values())
            (available if found else missing).append(kind + ":" + value)
        return {"schema": SCHEMA, "available": not missing, "missing": missing,
                "found": available, "assets": len(index["assets"])}

    def lease(self, assets, ttl=600):
        assets = [str(value) for value in (assets or []) if str(value)]
        if not assets:
            raise BrokerError("pool_invalid_request", "assets are required")
        ttl = max(1, min(int(ttl), 86400))
        leases = self._leases()
        self._expire(leases)
        lease_id = "lease-" + uuid.uuid4().hex[:12]
        leases["leases"][lease_id] = {
            "assets": assets,
            "created_at": time.time(),
            "expires_at": time.time() + ttl,
        }
        _write_json(self.leases_path, leases)
        return {"schema": SCHEMA, "lease_id": lease_id, "expires_in": ttl}

    def release(self, lease_id):
        leases = self._leases()
        if lease_id not in leases["leases"]:
            raise BrokerError("pool_lease_unknown", str(lease_id))
        del leases["leases"][lease_id]
        _write_json(self.leases_path, leases)
        return {"schema": SCHEMA, "released": lease_id}

    def gc(self):
        leases = self._leases()
        before = len(leases["leases"])
        self._expire(leases)
        _write_json(self.leases_path, leases)
        protected = sorted({asset for lease in leases["leases"].values()
                            for asset in lease.get("assets", [])})
        return {"schema": SCHEMA, "expired_leases": before - len(leases["leases"]),
                "active_leases": len(leases["leases"]), "protected_assets": protected}

    def status(self):
        return {"schema": SCHEMA, "root": self.root,
                "assets": len(self._index()["assets"]),
                "active_leases": len(self._leases()["leases"])}


class BrokerServer:
    def __init__(self, root):
        self.root = os.path.abspath(str(root))
        self.broker = PoolBroker(self.root)
        self.path = socket_path(self.root)
        self._lock = None

    def acquire(self):
        with ExitStack() as locks:
            if not locks.enter_context(try_file_lease(lock_path(self.root))):
                return False
            self._lock = locks.pop_all()
        return True

    def serve(self):
        if not self.acquire():
            print(json.dumps({"schema": SCHEMA, "status": "already_running"}))
            return 0
        with self._lock:
            return self._listen()

    def _listen(self):
        token = None
        if hasattr(socket, "AF_UNIX"):
            if os.path.exists(self.path):
                os.unlink(self.path)
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(self.path)
        else:
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.bind(("127.0.0.1", 0))
            token = secrets.token_hex(32)
            _write_json(self.path, {"host": "127.0.0.1", "port": listener.getsockname()[1],
                                    "token": token})
        listener.listen(16)
        print(json.dumps({"schema": SCHEMA, "status": "listening", "socket": self.path}), flush=True)
        try:
            while True:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(10)
                    try:
                        with connection.makefile("rb") as stream:
                            line = stream.readline()
                    except OSError:
                        continue
                    if not line:
                        continue
                    try:
                        envelope = json.loads(line.decode("utf-8"))
                        if token is not None:
                            if not isinstance(envelope, dict) or not hmac.compare_digest(
                                    str(envelope.get("token") or ""), token):
                                raise BrokerError("pool_unauthorized", "Invalid local broker token")
                            envelope = envelope.get("request")
                        if not isinstance(envelope, dict):
                            raise BrokerError("pool_invalid_request", "Request must be an object")
                        response = self.handle(envelope)
                    except BrokerError as exc:
                        response = {"schema": SCHEMA, "error": exc.code, "message": str(exc)}
                    except (ValueError, TypeError) as exc:
                        response = {"schema": SCHEMA, "error": "pool_invalid_request",
                                    "message": str(exc)}
                    try:
                        connection.sendall((json.dumps(response, sort_keys=True) + "\n").encode())
                    except OSError:
                        # A client disconnect must not take the shared broker down.
                        continue
        finally:
            listener.close()
            if token is None:
                try:
                    os.unlink(self.path)
                except OSError:
                    pass
            elif _read_json(self.path, {}).get("token") == token:
                try:
                    os.unlink(self.path)
                except OSError:
                    pass

    def handle(self, request):
        operation = str((request or {}).get("op") or "")
        if operation == "admit":
            return self.broker.admit(request.get("asset") or {})
        if operation == "query":
            return self.broker.query(request.get("requirements") or {})
        if operation == "lease":
            return self.broker.lease(request.get("assets") or [], request.get("ttl", 600))
        if operation == "release":
            return self.broker.release(str(request.get("lease_id") or ""))
        if operation == "gc":
            return self.broker.gc()
        if operation == "status":
            return self.broker.status()
        raise BrokerError("pool_unknown_operation", operation)


def main(argv=None):
    parser = argparse.ArgumentParser(description="OperonSI pool broker for one fixed root")
    parser.add_argument("--root", required=True)
    args = parser.parse_args(argv)
    return BrokerServer(args.root).serve()


if __name__ == "__main__":
    raise SystemExit(main())
