"""Trees run concurrently; only the same tree twice is refused."""
import errno
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from operonsi import run_lease
from operonsi.run_lease import TreeInstanceRunning, acquire, lease_path, read_lease
from operonsi.tree_registry import TreeRegistry


def test_two_trees_may_run_at_once(tmp_path):
    first = acquire(tmp_path, tree_fp="tf-one")
    second = acquire(tmp_path, tree_fp="tf-two")
    try:
        assert read_lease(tmp_path, "tf-one")["tree_fp"] == "tf-one"
        assert read_lease(tmp_path, "tf-two")["tree_fp"] == "tf-two"
        assert lease_path(tmp_path, "tf-one") != lease_path(tmp_path, "tf-two")
    finally:
        first.release()
        second.release()


def test_same_tree_twice_is_refused_and_released(tmp_path):
    first = acquire(tmp_path, tree_fp="tf-same")
    with pytest.raises(TreeInstanceRunning) as error:
        acquire(tmp_path, tree_fp="tf-same")
    assert error.value.code == "tree_instance_running"
    first.release()
    second = acquire(tmp_path, tree_fp="tf-same")
    second.release()


def test_tree_fp_is_required(tmp_path):
    with pytest.raises(ValueError):
        acquire(tmp_path, tree_fp="")


def test_child_can_read_holder_but_cannot_acquire_until_released(tmp_path):
    script = """
import json, sys
from operonsi.run_lease import acquire, read_lease, TreeInstanceRunning
root = sys.argv[1]
try:
    lease = acquire(root, 'tf-shared')
except TreeInstanceRunning as error:
    print(json.dumps([error.code, read_lease(root, 'tf-shared')]))
else:
    lease.release()
    print(json.dumps(['released', None]))
"""

    def child():
        result = subprocess.run([sys.executable, "-B", "-c", script, str(tmp_path)],
                                cwd=Path(__file__).resolve().parents[1], capture_output=True,
                                check=True, text=True, timeout=20)
        return json.loads(result.stdout)

    registry = TreeRegistry(tmp_path)
    first = acquire(tmp_path, "tf-shared")
    try:
        assert registry.runtime_uses("tf-shared") == ["lease"]
        outcome, record = child()
        assert outcome == "tree_instance_running"
        assert record == read_lease(tmp_path, "tf-shared")
        assert record["pid"] == os.getpid() and record["tree_fp"] == "tf-shared"
    finally:
        first.release()
    assert registry.runtime_uses("tf-shared") == []
    assert child() == ["released", None]


def test_read_unlocked_metadata_starts_at_the_first_json_byte(tmp_path):
    path = Path(lease_path(tmp_path, "tf-shared"))
    document = {"tree_fp": "tf-shared", "pid": 1234}
    path.write_text(json.dumps(document), encoding="utf-8")
    assert read_lease(tmp_path, "tf-shared") == document


@pytest.mark.parametrize("operation", ["open", "lock", "sync"])
def test_permission_error_does_not_become_contention_or_leave_a_lock(tmp_path, monkeypatch, operation):
    def denied(*args, **kwargs):
        raise PermissionError(errno.EACCES, "denied")

    with monkeypatch.context() as patch:
        if operation == "open":
            patch.setattr(run_lease, "open", denied, raising=False)
        elif operation == "sync":
            patch.setattr(run_lease.os, "fsync", denied)
        elif os.name == "nt":
            import ctypes

            def access_denied(*args):
                raise ctypes.WinError(5)  # ERROR_ACCESS_DENIED

            patch.setattr(run_lease, "_windows_lock", access_denied)
        else:
            # POSIX flock explicitly uses EACCES to indicate lock contention.
            import fcntl

            def restricted(*args):
                raise PermissionError(errno.EPERM, "denied")

            patch.setattr(fcntl, "flock", restricted)
        with pytest.raises(PermissionError):
            acquire(tmp_path, "tf-shared")
    acquire(tmp_path, "tf-shared").release()
