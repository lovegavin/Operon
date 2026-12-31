import json

from operonsi.pool_runtime import (
    append_task_log,
    read_environment_states,
    read_task_log,
    write_environment_state,
)


def test_pool_log_is_visible_to_every_tree_of_the_root(tmp_path):
    path = append_task_log(tmp_path, "install-env-1", "downloading core.tar.zst")
    assert path == str(tmp_path / "pool" / "logs" / "install-env-1.log")
    assert "downloading" in read_task_log(tmp_path, "install-env-1")
    assert read_task_log(tmp_path, "missing") == ""


def test_environment_install_state_is_published_atomically(tmp_path):
    write_environment_state(tmp_path, "core", "installing", progress=0.4, detail="wheel 2/5")
    states = read_environment_states(tmp_path)
    assert states["core"]["status"] == "installing"
    assert states["core"]["progress"] == 0.4
    write_environment_state(tmp_path, "core", "ready", progress=1.0)
    assert read_environment_states(tmp_path)["core"]["status"] == "ready"
    assert json.loads((tmp_path / "pool" / "state" / "core.json").read_text())["progress"] == 1.0


def test_states_survive_an_unparsable_file(tmp_path):
    (tmp_path / "pool" / "state").mkdir(parents=True)
    (tmp_path / "pool" / "state" / "broken.json").write_text("{")
    write_environment_state(tmp_path, "ok", "ready")
    assert set(read_environment_states(tmp_path)) == {"ok"}
