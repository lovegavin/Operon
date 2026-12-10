"""Host run lease: one application instance per fixed root."""
import os

import pytest

from operon.run_lease import HostInstanceRunning, acquire, lease_path, read_lease


def test_second_instance_is_refused_then_allowed_after_release(tmp_path):
    first = acquire(tmp_path, tree_fp="tf-one")
    with pytest.raises(HostInstanceRunning):
        acquire(tmp_path, tree_fp="tf-two")
    first.release()
    second = acquire(tmp_path, tree_fp="tf-two")
    second.release()


def test_lease_file_is_recorded(tmp_path):
    lease = acquire(tmp_path, tree_fp="tf-a")
    assert os.path.isfile(lease_path(tmp_path))
    assert read_lease(tmp_path)["tree_fp"] == "tf-a"
    lease.release()
