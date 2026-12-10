"""Trees run concurrently; only the same tree twice is refused."""
import pytest

from operon.run_lease import TreeInstanceRunning, acquire, lease_path, read_lease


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
