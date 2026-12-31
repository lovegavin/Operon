"""Every process a tree starts is registered to that tree and dies with it."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from operonsi import processes
from operonsi.tree_registry import TreeRegistry, compute_tree_fp_v3, installed_timestamp, root_fingerprint

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
SLEEP = [PYTHON, "-c", "import time; time.sleep(60)"]


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _tree_cli(*arguments):
    return subprocess.run([PYTHON, "-m", "operonsi.tree_cli", *[str(item) for item in arguments]],
                          cwd=str(ROOT), env=_env(), capture_output=True,
                          text=True, timeout=120)


def _make_tree(root, version="6.0.0", install_uuid_value="install-uuid-processes"):
    root = Path(root)
    installed_at = installed_timestamp()
    tree_fp = compute_tree_fp_v3(root_fingerprint(root), version, installed_at)
    tree_dir = root / "versions" / (version + "-" + tree_fp)
    tree_dir.mkdir(parents=True)
    (tree_dir / "OperonSI Studio.exe").write_bytes(b"MZ-operonsi-entry")
    record = TreeRegistry(root).add(version, "0" * 64, install_uuid_value, install_path=tree_dir,
                                    installed_at=installed_at)
    assert record["tree_fp"] == tree_fp
    return tree_fp, tree_dir


def _gone(pid, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not processes.probe_process(pid).get("alive"):
            return True
        time.sleep(0.05)
    return False


def _until(predicate, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_spawn_registers_and_terminate_tree_kills(tmp_path):
    tree_fp, tree_dir = _make_tree(tmp_path)
    child = processes.spawn_managed(SLEEP, kind="job", label="sleepy",
                                    root=tmp_path, tree_fp=tree_fp)
    try:
        listing = processes.list_processes(tree_fp=tree_fp, root=tmp_path)
        assert listing["alive"] == 1
        entry = listing["processes"][0]
        assert entry["pid"] == child.pid
        assert entry["kind"] == "job" and entry["label"] == "sleepy"
        assert entry["verdict"] == "managed"
        registry = processes.registry_path(tmp_path, tree_fp)
        assert registry == tmp_path / "run" / "processes" / (tree_fp + ".json")
        assert registry.is_file()

        report = processes.terminate_tree(tree_fp, root=tmp_path, timeout=5.0)
        assert [item["pid"] for item in report["terminated"]] == [child.pid]
        assert report["remaining"] == []
        assert _gone(child.pid)
        assert processes.count_processes(tree_fp, root=tmp_path) == 0
    finally:
        child.poll()
        processes.terminate_tree(tree_fp, root=tmp_path, timeout=2.0)


def test_normal_exit_unregisters_the_process(tmp_path):
    tree_fp, _ = _make_tree(tmp_path)
    child = processes.spawn_managed([PYTHON, "-c", "import time; time.sleep(0.2)"],
                                    kind="job", root=tmp_path, tree_fp=tree_fp)
    assert child.wait(timeout=10) == 0
    assert _until(lambda: processes.count_processes(tree_fp, root=tmp_path) == 0)
    assert _until(lambda: processes.list_processes(tree_fp=tree_fp, root=tmp_path)["processes"] == [])


def test_unverified_pid_is_reported_not_killed(tmp_path):
    tree_fp, _ = _make_tree(tmp_path)
    unrelated = subprocess.Popen(SLEEP)
    try:
        processes.register_process(tmp_path, tree_fp, unrelated.pid, kind="job",
                                   label="impostor", cmd=[PYTHON, "-c", "print('not it')"])
        report = processes.terminate_tree(tree_fp, root=tmp_path, timeout=3.0)
        assert report["terminated"] == []
        assert [item["pid"] for item in report["unverified"]] == [unrelated.pid]
        assert unrelated.poll() is None
    finally:
        processes.terminate_tree(tree_fp, root=tmp_path, timeout=2.0)
        unrelated.terminate()
        unrelated.wait(timeout=10)


def test_tree_close_cli_ends_managed_processes(tmp_path):
    tree_fp, _ = _make_tree(tmp_path)
    child = processes.spawn_managed(SLEEP, kind="job", root=tmp_path, tree_fp=tree_fp)
    try:
        for arguments in (["processes", "--tree", tree_fp], ["close", "--tree", tree_fp], ["list"]):
            public = subprocess.run([PYTHON, "-m", "operonsi", "tree", "--root", str(tmp_path), *arguments],
                                    cwd=ROOT, env=_env(), capture_output=True, text=True, timeout=15)
            assert public.returncode != 0 and "unknown_command" in public.stderr
            assert child.poll() is None
        listed = _tree_cli("--root", tmp_path, "processes", "--tree", tree_fp)
        assert listed.returncode == 0, listed.stderr
        document = json.loads(listed.stdout)
        assert document["fixed_root"] == str(tmp_path.resolve())
        listing = document["trees"][0]
        assert listing["tree_fp"] == tree_fp
        assert [item["pid"] for item in listing["processes"]] == [child.pid]
        assert listing["processes"][0]["verdict"] == "managed"

        closed = _tree_cli("close", "--root", tmp_path, "--tree", tree_fp)
        assert closed.returncode == 0, closed.stderr
        report = json.loads(closed.stdout)
        assert report["ok"] is True
        assert [item["pid"] for item in report["terminated"]] == [child.pid]
        assert _gone(child.pid)

        processes_document = json.loads(
            _tree_cli("--root", tmp_path, "processes", "--tree", tree_fp).stdout)
        assert processes_document["trees"][0]["processes"] == []

        trees = json.loads(_tree_cli("--root", tmp_path, "list").stdout)
        record = next(item for item in trees["trees"] if item["tree_fp"] == tree_fp)
        assert record["processes"] == 0
    finally:
        processes.terminate_tree(tree_fp, root=tmp_path, timeout=2.0)
