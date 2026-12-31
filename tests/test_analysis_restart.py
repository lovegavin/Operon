"""Restart and replay through the CLI (docs/protocol/capsule-run.md)."""

import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from runtime_assets import install as install_runtime


SOURCE = Path(__file__).resolve().parents[1]


def test_new_owner_offline_replay_and_integrity(tmp_path):
    # Standalone source copy: removing the table library here cannot change the checkout.
    install = tmp_path / "isolated install"
    root = tmp_path / "用户根"
    shutil.copytree(SOURCE / "operonsi", install / "operonsi", ignore=shutil.ignore_patterns("__pycache__"))
    library = install / "library" / "tables"
    shutil.copytree(SOURCE / "library" / "tables", library)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHONPATH"))}

    env["PYTHONPATH"] = str(SOURCE)  # Shared SDK and web storage, not the copied root.

    def cli(*args, stdin="", error=None):
        process = subprocess.run(
            [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root), "--json", *args],
            input=stdin, encoding="utf-8", capture_output=True, timeout=20, cwd=install, env=env,
        )
        if error:
            assert process.returncode != 0
            assert json.loads(process.stderr)["error"]["code"] == error
            return
        if process.returncode:
            raise AssertionError(f"{args[:2]} failed: {process.stderr[-450:]}")
        if args[:2] == ("account", "bootstrap"):
            assert json.loads(process.stdout)["password_delivery"] == "stderr"
            return next(line.split(": ", 1)[1] for line in process.stderr.splitlines()
                        if line.startswith("one-time password for "))
        return json.loads(process.stdout)

    cli("account", "bootstrap-token")
    password = cli("account", "bootstrap", "--user", "alice", "--token-file")
    login = ("login", "--user", "alice", "--password-stdin")
    assert cli(*login, stdin=password + "\n")["logged_in"]
    graph = cli("analysis", "discover")["example"]["graph"]
    revision = cli("analysis", "save", "--graph", json.dumps(graph))["revision"]
    inputs = json.dumps({"csv": 'group,value\r\n"红,一",-7\r\n蓝,2\r\n蓝,\r\n蓝,8\r\n'})
    build = ("analysis", "build", "--revision", revision, "--inputs", inputs)
    capsule = cli(*build)["capsule_id"]
    plan, = (root / "data" / "analysis").glob(f"*/capsules/{capsule}/plan.json")
    original = plan.read_bytes()
    assert cli("logout")["logged_out"]
    library.rename(install / "removed-tables")
    assert cli(*login, stdin=password + "\n")["logged_in"]
    assert cli("analysis", "discover")["operators"] == []
    install_runtime(root / "data")
    cli(*build, error="build_failed")
    run = ("analysis", "run", "--capsule", capsule)
    with ThreadPoolExecutor(max_workers=3) as pool:
        records = list(pool.map(lambda _: cli(*run), range(3)))
    ids = {record["run_id"] for record in records}
    assert len(ids) == 3
    for record in records:
        assert record["status"] == "succeeded" and record["revision"] == revision
        assert record["result"].keys() == {"chart", "report"}
        assert record["steps"][0]["outputs"].keys() == {"groups"}
        assert record["steps"][0]["outputs"]["groups"] == [
            {"group": "红,一", "count": 1, "sum": -7, "mean": -7},
            {"group": "蓝", "count": 2, "sum": 10, "mean": 5},
        ]
        assert cli("analysis", "result", "--capsule", capsule, "--run", record["run_id"]) == record
    exported = cli("analysis", "export", "--capsule", capsule, "--run", records[0]["run_id"])
    assert exported["groups_source"] == "grouped.groups"
    assert exported["files"].keys() == {"chart.svg", "report.txt"}
    assert exported["files"]["report.txt"]["content"] == records[0]["result"]["report"]
    assert set(cli("analysis", "list")["capsules"][0]["runs"]) == ids
    assert not list((plan.parents[2] / "cache").iterdir())
    assert plan.read_bytes() == original

    # Simulate local storage damage in this disposable installation only.
    bad = records[0]["run_id"]
    path = plan.parent / "runs" / (bad + ".json")
    path.write_bytes(path.read_bytes().replace(b'"mean":5.0', b'"mean":6.0'))
    for verb in ("result", "export"):
        cli("analysis", verb, "--capsule", capsule, "--run", bad, error="integrity_error")
    assert cli("analysis", "result", "--capsule", capsule, "--run", records[1]["run_id"]) == records[1]
    plan.write_bytes(original.replace(b"-7", b"-9", 1))
    cli(*run, error="invalid_plan")
    cli("analysis", "export", "--capsule", capsule, "--run", records[1]["run_id"], error="invalid_plan")
    assert {p.stem for p in path.parent.glob("*.json")} == ids
    assert not list((plan.parents[2] / "cache").iterdir())
