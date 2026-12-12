"""Offline tests for the remote job ledger, runtime poller and inventory RPC.

Everything here runs against fakes: no socket, no SSH, no ``D:`` tree.  The
ledger is exercised as a real file so the atomic replace and corruption
recovery are covered for real; the runtime gets a fake manager/ops pair.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from operon.capsule.service import CapsuleService
from operon.documents import CommandError
from operon.remote.plan_service import RemotePlans
from operon.remote.runtime import (
    AWAITING_PULL,
    LEDGER_SCHEMA,
    PULLED,
    RUNNING,
    SUBMITTED,
    UNREACHABLE,
    RemoteJobLedger,
    RemoteRuntime,
    ledger_path,
)
from operon.remote_ops import (
    REMOTE_NOT_CONNECTED,
    REMOTE_UNREACHABLE,
    RemoteOps,
    RemoteOpsError,
)

LIBRARY_CHECK = lambda operators: {"ok": True, "detail": "test library", "missing": []}  # noqa: E731


# -- fixtures ------------------------------------------------------------
def make_capsule(root: Path) -> tuple[CapsuleService, dict]:
    """Smallest runnable capsule; mirrors tests/test_remote_ops.py."""
    def write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")

    source = root / "source"
    write(source / "graph.json", json.dumps(
        {"nodes": [{"id": "load", "kind": "operator", "position": {"x": 0, "y": 0},
                    "operator": "acf.read"}], "edges": []}))
    write(source / "operators" / "acf" / "operator.json", json.dumps({"id": "acf.read"}))
    write(source / "operators" / "acf" / "main.py", "VALUE = 1\n")
    write(source / "params" / "load" / "parameters.json", "{}")
    write(source / "inputs" / "load" / "sample.json", '{"value": 1}\n')
    write(source / "environment.lock.json", "{}")
    service = CapsuleService(root / "local-store", created_by="tester",
                             library_check=LIBRARY_CHECK)
    return service, service.build(source)


class FakeManager:
    def __init__(self, names: tuple[str, ...] = ("peer",)) -> None:
        self.state = {"profiles": {name: {"id": name} for name in names}}


class FakeOps:
    """One connection's worth of ``capsule_inventory``/``fetch_capsule``."""

    def __init__(self, inventory: dict | None = None, *,
                 connect_error: Exception | None = None,
                 fetch_error: Exception | None = None,
                 fetch_result: dict | None = None) -> None:
        self.inventory = inventory or {"capsules": [], "generated_at": "t"}
        self.connect_error = connect_error
        self.fetch_error = fetch_error
        self.fetch_result = fetch_result or {}
        self.connects = 0
        self.fetches: list[tuple[str, str]] = []

    def ensure_connection(self) -> dict:
        self.connects += 1
        if self.connect_error is not None:
            raise self.connect_error
        return {"connected": True}

    def capsule_inventory(self) -> dict:
        return self.inventory

    def fetch_capsule(self, capsule_id: str, *, run_id: str = "") -> dict:
        self.fetches.append((capsule_id, run_id))
        if self.fetch_error is not None:
            raise self.fetch_error
        return dict(self.fetch_result)


def inventory_for(capsule_id: str, run_id: str, state: str) -> dict:
    return {"generated_at": "2026-12-11T00:00:00Z",
            "capsules": [{"capsule_id": capsule_id, "plan_sha256": "a" * 64,
                          "imported_at": "2026-12-11T00:00:00Z",
                          "runs": [{"run_id": run_id, "state": state,
                                    "started_at": "2026-12-11T00:00:01Z",
                                    "finished_at": "", "receipt_sha256": ""}]}]}


def clocks() -> list[float]:
    return [1000.0]


def build_runtime(tmp_path: Path, ledger: RemoteJobLedger, ops: FakeOps,
                  clock: list[float]) -> RemoteRuntime:
    return RemoteRuntime(
        FakeManager(),
        ledger=ledger,
        interval=1.0,
        ops_factory=lambda connection, row: ops,
        clock=lambda: clock[0],
        logger=None,
    )


# -- ledger --------------------------------------------------------------
def test_ledger_writes_atomically_and_reloads(tmp_path: Path) -> None:
    path = tmp_path / "state" / "remote-jobs.json"
    ledger = RemoteJobLedger(path)
    ledger.upsert(connection="peer", job_id="run-1", capsule_id="sbx1_" + "a" * 64,
                  run_id="run-1", status=SUBMITTED, submitted_at="2026-12-11T00:00:00Z")
    ledger.update("run-1", connection="peer", status=RUNNING, last_poll_at="2026-12-11T00:00:20Z")

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema"] == LEDGER_SCHEMA
    (entry,) = payload["jobs"]
    assert entry["status"] == RUNNING
    assert entry["submitted_at"] == "2026-12-11T00:00:00Z"
    assert entry["last_poll_at"] == "2026-12-11T00:00:20Z"
    assert isinstance(entry["capsule_id"], str) and entry["capsule_id"].startswith("sbx1_")
    # No temporary file survives a completed write.
    assert list(path.parent.glob(".remote-jobs-*")) == []
    # A fresh instance (a restart) reads the same state.
    assert RemoteJobLedger(path).get("run-1", connection="peer")["status"] == RUNNING
    assert ledger_path(SimpleNamespace(data_dir=str(tmp_path / "state"))) == path


def test_ledger_quarantines_corrupt_file_and_rebuilds(tmp_path: Path) -> None:
    path = tmp_path / "remote-jobs.json"
    path.write_text("{not json", encoding="utf-8")
    ledger = RemoteJobLedger(path)

    assert ledger.entries() == []
    backups = list(path.parent.glob("remote-jobs.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not json"

    ledger.upsert(connection="peer", job_id="run-2", status=SUBMITTED)
    assert [item["job_id"] for item in ledger.entries()] == ["run-2"]
    assert json.loads(path.read_text(encoding="utf-8"))["jobs"][0]["job_id"] == "run-2"


def test_ledger_concurrent_appends_do_not_lose_entries(tmp_path: Path) -> None:
    path = tmp_path / "remote-jobs.json"

    def worker(index: int) -> None:
        ledger = RemoteJobLedger(path)
        for step in range(10):
            ledger.upsert(connection="peer", job_id=f"run-{index}-{step}", status=SUBMITTED)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    entries = RemoteJobLedger(path).entries()
    assert len(entries) == 80
    assert len({item["job_id"] for item in entries}) == 80
    json.loads(path.read_text(encoding="utf-8"))  # always valid JSON


# -- runtime state machine ----------------------------------------------
def test_runtime_advances_submitted_running_awaiting_pull_pulled_once(
        tmp_path: Path) -> None:
    capsule_id, run_id = "sbx1_" + "b" * 64, "run-7"
    ledger = RemoteJobLedger(tmp_path / "remote-jobs.json")
    ledger.upsert(connection="peer", job_id=run_id, capsule_id=capsule_id,
                  run_id=run_id, status=SUBMITTED)
    clock = clocks()
    ops = FakeOps(inventory_for(capsule_id, run_id, "running"))
    runtime = build_runtime(tmp_path, ledger, ops, clock)

    first = runtime.poll_once()
    assert first["connections"][0]["state"] == "ok"
    assert ledger.get(run_id)["status"] == RUNNING
    assert ops.connects == 1

    # Peer reports completion, but the first pull fails: stay pending.
    ops.inventory = inventory_for(capsule_id, run_id, "completed")
    ops.fetch_error = RemoteOpsError("remote_timeout", "archive not ready")
    runtime.poll_once()
    entry = ledger.get(run_id)
    assert entry["status"] == AWAITING_PULL
    assert entry["last_error"] == "archive not ready"
    assert ops.fetches == [(capsule_id, run_id)]

    # Backoff expires; the next pass pulls exactly once and latches pulled.
    clock[0] += 31
    ops.fetch_error = None
    ops.fetch_result = {"capsule_id": capsule_id, "run_id": run_id,
                        "receipt": str(tmp_path / "receipt.json"), "local_path": "x"}
    runtime.poll_once()
    entry = ledger.get(run_id)
    assert entry["status"] == PULLED
    assert entry["receipt_path"] == str(tmp_path / "receipt.json")
    assert entry["last_error"] == ""
    assert len(ops.fetches) == 2

    runtime.poll_once()
    assert len(ops.fetches) == 2  # idempotent: pulled jobs are never refetched
    assert ledger.get(run_id)["status"] == PULLED


def test_runtime_marks_unreachable_backs_off_and_recovers(tmp_path: Path) -> None:
    capsule_id, run_id = "sbx1_" + "c" * 64, "run-9"
    ledger = RemoteJobLedger(tmp_path / "remote-jobs.json")
    ledger.upsert(connection="peer", job_id=run_id, capsule_id=capsule_id,
                  run_id=run_id, status=SUBMITTED)
    clock = clocks()
    ops = FakeOps(connect_error=RemoteOpsError(REMOTE_UNREACHABLE, "network down"))
    runtime = build_runtime(tmp_path, ledger, ops, clock)

    summary = runtime.poll_once()
    assert summary["connections"][0]["state"] == "unreachable"
    assert ledger.get(run_id)["status"] == UNREACHABLE
    assert "network down" in ledger.get(run_id)["last_error"]
    assert runtime.state()["connections"]["peer"]["connected"] is False
    assert ops.connects == 1

    # The backoff window suppresses a second connection attempt (no busy loop).
    summary = runtime.poll_once()
    assert summary["connections"][0]["state"] == "backoff"
    assert ops.connects == 1

    # Recovery after the window continues the same job.
    clock[0] += 31
    ops.connect_error = None
    ops.inventory = inventory_for(capsule_id, run_id, "running")
    summary = runtime.poll_once()
    assert summary["connections"][0]["state"] == "ok"
    assert ledger.get(run_id)["status"] == RUNNING
    assert runtime.state()["connections"]["peer"]["connected"] is True


def test_runtime_start_stop_is_idempotent(tmp_path: Path) -> None:
    ledger = RemoteJobLedger(tmp_path / "remote-jobs.json")
    runtime = build_runtime(tmp_path, ledger, FakeOps(), clocks())
    runtime.interval = 0.05
    runtime.start()
    assert runtime.running is True
    runtime.start()  # second start keeps one thread
    runtime.stop()
    assert runtime.running is False


# -- capsule_inventory RPC ----------------------------------------------
class FakeCapsuleService:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.items = [
            {"capsule_id": "sbx1_" + "d" * 64, "plan_sha256": "1" * 64,
             "created_at": "2026-12-11T00:00:00Z"},
            {"capsule_id": "sbx1_" + "e" * 64, "plan_sha256": "2" * 64,
             "created_at": "2026-12-11T00:01:00Z"},
        ]
        run_dir = self.runs_dir(self.items[0]["capsule_id"]) / "run-1"
        run_dir.mkdir(parents=True)
        (run_dir / "run.json").write_text(json.dumps(
            {"state": "completed", "started_at": "2026-12-11T00:02:00Z",
             "finished_at": "2026-12-11T00:03:00Z"}), encoding="utf-8")
        self.run_receipt_path(self.items[0]["capsule_id"], "run-1").write_text(
            "receipt", encoding="utf-8")

    def list(self) -> list[dict]:
        return [dict(item) for item in self.items]

    def runs(self, capsule_id: str) -> list[str]:
        return ["run-1"] if capsule_id == self.items[0]["capsule_id"] else []

    def runs_dir(self, capsule_id: str) -> Path:
        return self.root / "runs" / capsule_id

    def run_receipt_path(self, capsule_id: str, run_id: str) -> Path:
        path = self.root / "receipts" / capsule_id / f"{run_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


def test_capsule_inventory_rpc_shape(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    plans = RemotePlans(workspace)
    plans._capsules = lambda: FakeCapsuleService(tmp_path / "store")  # type: ignore[method-assign]

    answer = plans.handle("capsule_inventory", {"workspace": str(workspace), "connection": "peer"})

    assert answer["generated_at"]
    assert [item["capsule_id"] for item in answer["capsules"]] == [
        "sbx1_" + "d" * 64, "sbx1_" + "e" * 64]
    assert answer["capsules"][0]["plan_sha256"] == "1" * 64
    assert answer["capsules"][1]["runs"] == []
    run = answer["capsules"][0]["runs"][0]
    assert run["state"] == "completed"
    assert run["started_at"] == "2026-12-11T00:02:00Z"
    assert len(run["receipt_sha256"]) == 64
    rendered = json.dumps(answer)
    for forbidden in ("path", str(tmp_path), ".operon", "archive_b64"):
        assert forbidden not in rendered


def test_capsule_inventory_rejects_foreign_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    plans = RemotePlans(workspace)
    with pytest.raises(CommandError) as raised:
        plans.handle("capsule_inventory",
                     {"workspace": str(tmp_path / "other"), "connection": "peer"})
    assert raised.value.code == "unauthorized"
    assert raised.value.status == 403
    # Unknown verbs still fail the method allow-list before any handler runs.
    with pytest.raises(ValueError):
        plans.handle("capsule_inventory_evil", {"workspace": str(workspace)})


# -- submit auto-connect ------------------------------------------------
class ConnectTransport:
    """Transport whose session starts closed and records connect attempts."""

    def __init__(self, error: Exception | None = None) -> None:
        self.connected = False
        self.error = error
        self.connects = 0

    def connect(self) -> dict:
        self.connects += 1
        if self.error is not None:
            raise self.error
        self.connected = True
        return {"connected": True}

    def call(self, method, params=None):  # pragma: no cover - not reached here
        raise AssertionError(f"unexpected call: {method}")

    def close(self) -> None:
        self.connected = False


def test_submit_capsule_ensures_connection_once(tmp_path: Path) -> None:
    transport = ConnectTransport()
    ops = RemoteOps(transport, key="peer", capsule_service=None)

    # It gets past ensure_connection (one connect), then preflight refuses for
    # lack of a local capsule service -- which proves the connection came first.
    with pytest.raises(RemoteOpsError) as raised:
        ops.submit_capsule(tmp_path / "missing.capsule")
    assert transport.connects == 1
    assert raised.value.code != REMOTE_NOT_CONNECTED


def test_submit_capsule_reports_remote_unreachable(tmp_path: Path) -> None:
    transport = ConnectTransport(error=OSError("network down"))
    ops = RemoteOps(transport, key="peer", capsule_service=None)

    with pytest.raises(RemoteOpsError) as raised:
        ops.submit_capsule(tmp_path / "missing.capsule")
    assert raised.value.code == REMOTE_UNREACHABLE
    assert "network down" in raised.value.message
    assert transport.connects == 1
