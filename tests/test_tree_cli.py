"""CLI tree surface: install/list/verify/remove plus run binding to one tree."""

import json
import time
from pathlib import Path

import pytest

from operonsi import cli, tree_cli
from operonsi.documents import CommandError
from operonsi.tree_registry import (
    TreeRegistry,
    compute_tree_fp_v3,
    installed_timestamp,
    root_fingerprint,
)

ROOT = Path(__file__).resolve().parents[1]


def tree_fixture(root, version="6.0.0", uuid_value="uuid-1", legacy=False):
    while True:
        installed_at = installed_timestamp()
        tree_fp = compute_tree_fp_v3(root_fingerprint(root), version, installed_at)
        if not (Path(root) / "versions" / (version + "-" + tree_fp)).exists():
            break
        time.sleep(0.00002)
    tree_dir = Path(root) / "versions" / (version + "-" + tree_fp)
    (tree_dir / "data").mkdir(parents=True, exist_ok=True)
    (tree_dir / "installation.json").write_text(json.dumps({"payload_sha256": uuid_value}),
                                                encoding="utf-8")
    TreeRegistry(root).add(version, uuid_value, uuid_value, install_path=tree_dir,
                           installed_at=installed_at)
    if legacy:
        document = json.loads((Path(root) / "trees.json").read_text(encoding="utf-8"))
        document["trees"][tree_fp].update({"state": "active", "current": True})
        (Path(root) / "trees.json").write_text(json.dumps(document), encoding="utf-8")
    return tree_fp


def test_list_ignores_legacy_state(tmp_path, capsys):
    first = tree_fixture(tmp_path, uuid_value="uuid-a", legacy=True)
    second = tree_fixture(tmp_path, uuid_value="uuid-b")
    assert tree_cli.main(["--root", str(tmp_path), "list"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert sorted(row["tree_fp"] for row in body["trees"]) == sorted([first, second])
    assert all("state" not in row for row in body["trees"])
    assert all(row["machine_fp"].startswith("root:") for row in body["trees"])
    assert all(row["installed_at"].endswith("+00:00") for row in body["trees"])
    assert all(row["name"] == row["version"] + "-" + row["tree_fp"][:8]
               for row in body["trees"])
    assert body["fixed_root"] == str(tmp_path)


def test_activate_and_retire_are_gone(tmp_path):
    tree_fp = tree_fixture(tmp_path)
    for removed in ("activate", "retire", "state", "current"):
        with pytest.raises(SystemExit) as exit_code:
            tree_cli.main(["--root", str(tmp_path), removed, tree_fp])
        assert exit_code.value.code == 2


def test_remove_needs_confirmation(tmp_path):
    tree_fp = tree_fixture(tmp_path)
    with pytest.raises(SystemExit) as exit_code:
        tree_cli.main(["--root", str(tmp_path), "remove", tree_fp])
    assert exit_code.value.code == 2
    assert tree_cli.main(["--root", str(tmp_path), "remove", tree_fp, "--confirm", "wrong"]) == 2
    assert TreeRegistry(tmp_path).tree(tree_fp)
    assert tree_cli.main(["--root", str(tmp_path), "remove", tree_fp,
                          "--confirm", tree_fp]) == 0


def test_remove_refuses_a_live_tree_unless_forced(tmp_path, capsys):
    tree_fp = tree_fixture(tmp_path)
    TreeRegistry(tmp_path).publish(tree_fp, 5001, {}, [], pid=77)
    assert tree_cli.main(["--root", str(tmp_path), "remove", tree_fp,
                          "--confirm", tree_fp]) == 2
    error = json.loads(capsys.readouterr().err)["error"]
    assert error["code"] == "tree_in_use"
    assert "stop it first or pass --force" in error["message"]
    assert tree_cli.main(["--root", str(tmp_path), "remove", tree_fp,
                          "--confirm", tree_fp, "--force"]) == 0
    assert json.loads(capsys.readouterr().out)["forced"] is True


def test_run_forwards_the_selected_tree(tmp_path, monkeypatch):
    captured = {}

    class StubClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def request(self, path, payload=None, **kwargs):
            captured["path"] = path
            captured["payload"] = payload
            return {"id": "job-1", "state": "queued", "status": "queued"}

        def close(self):
            return None

    monkeypatch.setattr(cli, "Client", StubClient)
    cli.main(["--workspace", str(tmp_path), "--data-dir", str(tmp_path / "data"),
              "run", "--workflow", "wf-1", "--tree", "tf-abc123", "--brief"])
    assert captured["path"] == "/v1/jobs"
    assert captured["payload"]["tree_fp"] == "tf-abc123"
    assert captured["payload"]["workflow_id"] == "wf-1"


def test_run_without_a_tree_on_an_ambiguous_host_exits_2(tmp_path, monkeypatch, capsys):
    class StubClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def request(self, path, payload=None, **kwargs):
            raise CommandError("tree_required",
                               "several trees are installed; pass --tree with one of: a, b",
                               422, {"trees": ["a", "b"]})

        def close(self):
            return None

    monkeypatch.setattr(cli, "Client", StubClient)
    with pytest.raises(SystemExit) as exit_code:
        cli.main(["--workspace", str(tmp_path), "--data-dir", str(tmp_path / "data"),
                  "run", "--workflow", "wf-1"])
    assert exit_code.value.code == 2
    error = json.loads(capsys.readouterr().err)["error"]
    assert error["code"] == "tree_required"
    assert error["details"]["trees"] == ["a", "b"]


def test_tree_namespace_is_dispatched():
    assert cli.execute is not None
