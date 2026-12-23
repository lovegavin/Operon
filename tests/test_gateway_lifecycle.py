"""The managed gateway exists only while something needs it.

Lifecycle under test: ``status`` never spawns; the first ``ensure_gateway``
spawns one registered process; a watchdog retires it after the idle window;
``stop`` is explicit; ``tree close`` takes it down with the tree.

A real gateway binary is not required: every test injects a ``gateway_command``
that just sleeps, which is exactly the contract the pool relies on.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from operon import gateway, processes, tree_cli
from operon.tree_registry import TreeRegistry, compute_tree_fp, machine_id

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
COMMAND = [PYTHON, "-c", "import time; time.sleep(60)"]


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _cli(*arguments):
    return subprocess.run([PYTHON, "-B", "-m", "operon.entry", *[str(item) for item in arguments]],
                          cwd=str(ROOT), env=_env(), capture_output=True,
                          text=True, timeout=120)


def _make_tree(root, version="6.0.0", install_uuid_value="install-uuid-gateway"):
    root = Path(root)
    tree_fp = compute_tree_fp(machine_id(root), install_uuid_value)
    tree_dir = root / "versions" / (version + "-" + tree_fp)
    tree_dir.mkdir(parents=True)
    (tree_dir / "Operon Studio.exe").write_bytes(b"MZ-operon-entry")
    record = TreeRegistry(root).add(version, "0" * 64, install_uuid_value,
                                    install_path=tree_dir)
    return record["tree_fp"], tree_dir


def _gone(pid, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not processes.probe_process(pid).get("alive"):
            return True
        time.sleep(0.05)
    return False


def _until(predicate, timeout=12.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_status_does_not_start_anything(tmp_path):
    state = tmp_path / "pool"
    document = gateway.status(root=state, command=COMMAND)
    assert document["configured"] is True
    assert document["running"] is False
    assert document["pid"] is None
    assert not (state / "gateway.json").exists()


def test_empty_gateway_command_is_rejected(tmp_path):
    # Configuration may replace the argv but cannot cancel the gateway role.
    with pytest.raises(gateway.GatewayError) as info:
        gateway.ensure_gateway(root=tmp_path / "pool", command="")
    assert info.value.code == "gateway_config_invalid"


def test_ensure_starts_exactly_one_gateway_and_reports_status(tmp_path):
    state = tmp_path / "pool"
    first = gateway.ensure_gateway(root=state, command=COMMAND, idle_seconds=60)
    pid = first["pid"]
    try:
        assert first["started"] is True
        assert first["running"] is True
        assert pid and processes.probe_process(pid)["alive"]
        path = gateway.state_path(state)
        previous = json.loads(path.read_text(encoding="utf-8"))
        assert "schema" not in previous
        old = {"schema": 1, "protocol_major": 1, "protocols": {"plan-publish": 1}, "capabilities": []}
        path.write_text(json.dumps({**previous, **old}), encoding="utf-8")
        assert not old.keys() & gateway.touch(root=state).keys()

        second = gateway.ensure_gateway(root=state, command=COMMAND, idle_seconds=60)
        assert second["started"] is False
        assert second["pid"] == pid
        assert not old.keys() & json.loads(path.read_text(encoding="utf-8")).keys()

        info = gateway.status(root=state, command=COMMAND, idle_seconds=60)
        assert info["running"] is True and info["ready"] is False
        assert info["pid"] == pid
        assert info["uptime"] is not None and info["uptime"] >= 0
        assert info["last_used_at"]
        assert info["idle_seconds"] == 60
        assert info["command"] == COMMAND
        assert info["state_file"].endswith("gateway.json")
    finally:
        gateway.stop_gateway(root=state, timeout=5.0)
    assert _gone(pid)


def test_idle_gateway_retires_itself(tmp_path):
    state = tmp_path / "pool"
    document = gateway.ensure_gateway(root=state, command=COMMAND, idle_seconds=0.5)
    pid = document["pid"]
    assert gateway.status(root=state, command=COMMAND, idle_seconds=0.5)["running"] is True
    assert _until(lambda: not gateway.status(
        root=state, command=COMMAND, idle_seconds=0.5)["running"])
    assert _gone(pid)
    assert not (state / "gateway.json").exists()


def test_busy_gateway_postpones_idle_retirement(tmp_path):
    state = tmp_path / "pool"
    gateway.bind_busy_check(lambda: True, root=state)
    gateway.ensure_gateway(root=state, command=COMMAND, idle_seconds=0.5)
    try:
        time.sleep(1.2)
        assert gateway.status(root=state, command=COMMAND, idle_seconds=0.5)["running"] is True
    finally:
        gateway.bind_busy_check(None, root=state)
    assert _until(lambda: not gateway.status(
        root=state, command=COMMAND, idle_seconds=0.5)["running"])
    gateway.stop_gateway(root=state, timeout=5.0)


def test_stop_reports_and_clears_state(tmp_path):
    state = tmp_path / "pool"
    pid = gateway.ensure_gateway(root=state, command=COMMAND)["pid"]
    document = gateway.stop_gateway(root=state, timeout=5.0)
    assert document["stopped"] is True
    assert document["running"] is False
    assert document["pid"] == pid
    assert _gone(pid)
    assert gateway.status(root=state, command=COMMAND)["running"] is False


def test_a_foreign_pid_is_not_killed(tmp_path):
    state = tmp_path / "pool"
    state.mkdir(parents=True)
    unrelated = subprocess.Popen([PYTHON, "-c", "import time; time.sleep(60)"])
    try:
        probe = processes.probe_process(unrelated.pid)
        record = {
            "schema": 1,
            "pid": unrelated.pid,
            "pgid": unrelated.pid,
            "command": COMMAND,
            # A live PID whose recorded identity does not match must never be
            # signalled, even though the recorded command line looks familiar.
            "start_token": "foreign-token",
            "started_at": time.time(),
            "last_used_at": time.time(),
            "idle_seconds": 60.0,
        }
        assert probe.get("alive") is True
        (state / "gateway.json").write_text(json.dumps(record), encoding="utf-8")
        with pytest.raises(gateway.GatewayError) as info:
            gateway.ensure_gateway(root=state, command=COMMAND)
        assert info.value.code == "gateway_unverified"
        foreign = gateway.stop_gateway(root=state, timeout=3.0)
        assert foreign["stopped"] is False and foreign.get("unverified") is True
        assert unrelated.poll() is None
    finally:
        try:
            (state / "gateway.json").unlink()
        except FileNotFoundError:
            pass
        unrelated.terminate()
        unrelated.wait(timeout=10)


def test_tree_close_stops_a_managed_gateway(tmp_path, monkeypatch):
    root = tmp_path / "install"
    tree_fp, _ = _make_tree(root)
    state = tmp_path / "pool"
    monkeypatch.setattr(processes, "resolve_tree_identity",
                        lambda code_root=None: (root, tree_fp))
    pid = gateway.ensure_gateway(root=state, command=COMMAND)["pid"]
    try:
        assert processes.list_processes(tree_fp=tree_fp, root=root)["alive"] == 1
        report = tree_cli.close(root, tree_fp)
        assert report["ok"] is True
        assert [item["pid"] for item in report["terminated"]] == [pid]
        assert _gone(pid)
        assert gateway.status(root=state, command=COMMAND)["running"] is False
    finally:
        gateway.stop_gateway(root=state, timeout=5.0)


def test_retired_gateway_commands_do_not_control_a_managed_process(tmp_path, monkeypatch):
    admission = tmp_path / "admission"
    state = admission / "managed-pool"
    monkeypatch.setenv("OPERON_ADMISSION_DIR", str(admission))
    pid = gateway.ensure_gateway(root=state, command=COMMAND)["pid"]
    try:
        for args in (("pool", "gateway", "status"), ("pool", "gateway", "stop"), ("gateway", "status")):
            rejected = _cli("--root", tmp_path, *args)
            assert rejected.returncode != 0 and "unknown_command" in rejected.stderr
        status = gateway.status(root=state, command=COMMAND)
        assert status["running"] is True and status["pid"] == pid
        assert gateway.stop_gateway(root=state, timeout=5.0)["stopped"] is True
        assert _gone(pid)
    finally:
        gateway.stop_gateway(root=state, timeout=5.0)
