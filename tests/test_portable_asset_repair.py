"""Offline environment failure and full rerun per docs/protocol/{capsule-run,asset-plan}.md."""

from functools import partial
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile

import pytest

from operonsi.table_data import REGION_DIGEST, REGION_FILE, REGION_SIZE
from test_analysis_exchange_flow import analysis_cli, export_cli
from test_codex_portable_peer_live import Initiator
from test_iris_table_capsule import _json


def _sha(data):
    return sha256(data).hexdigest()


def _replace_application(app, archive, tmp_path):
    """Reinstall from the same verified delivery, carrying only the isolated workspace forward."""
    installation = app.root.parent
    assert installation.resolve().is_relative_to(tmp_path.resolve()) and app.root.name == "workspace"
    fresh = tmp_path / "reinstall"
    fresh.mkdir()
    with archive.open("rb") as stream:
        assert file_digest(stream, "sha256").hexdigest() == app.proof["archive_sha256"]
        stream.seek(0)
        if os.name == "nt":
            with ZipFile(stream) as bundle:
                bundle.extractall(fresh)
        else:
            with tarfile.open(fileobj=stream, mode="r:gz") as bundle:
                bundle.extractall(fresh, filter="data")
    replacement = fresh / "OperonSI"
    assert replacement.resolve().is_relative_to(fresh.resolve())
    assert (replacement / "python").is_dir() and not (replacement / "workspace/data").exists()
    previous = tmp_path / "old-install"
    previous.mkdir()
    for item in installation.iterdir():
        if item != app.root:
            item.rename(previous / item.name)
    for item in replacement.iterdir():
        if item.name != "workspace":
            item.rename(installation / item.name)
    assert (previous / "python").is_dir() and Path(app.cli[0]).is_file()


def _run(cli, capsule, key, expected):
    queued = cli("submit", "--capsule", capsule, "--request-id", key)
    run = queued["run_id"]
    assert queued == dict(capsule_id=capsule, run_id=run, state="queued")
    deadline = time.monotonic() + 60
    while True:
        state = cli("status", "--run", run)
        assert state["capsule_id"] == capsule and state["run_id"] == run
        if state["state"] == expected:
            break
        assert state["state"] in ("queued", "started") and time.monotonic() < deadline, state
        time.sleep(.05)
    return cli("result", "--capsule", capsule, "--run", run, "--include-failed")["record"]


def _supply(app, cli, plan, original, source):
    capsule = json.loads(plan)["capsule_id"]
    target = ("--capsule", capsule)
    cli("import-capsule", *target, "--plan-stdin", stdin=plan)
    assert cli("discover")["operators"] == []
    resolved = app.call("asset", "resolve", *target, "--save")["receipt"]["detail"]
    assert resolved["frozen_asset_plan"] == dict(content=original, sha256=_sha(original.encode()))
    assert not resolved["local_edits"]
    saved = resolved["plan"]
    body = json.loads(original)
    assert {k: saved[k] for k in body} == body
    asset, = body["entries"]
    assert asset["id"] == "m49_regions" and "placement" not in asset
    assert asset["size"] == REGION_SIZE and asset["sha256"] == REGION_DIGEST
    location, = asset["sources"]
    assert location == dict(kind="local", mode="hardlink", path=REGION_FILE)
    verification, = app.call("asset", "list")["receipt"]["detail"]["verification_refs"]
    assert verification["plan_id"] == saved["plan_id"]
    check = ("verify-assets", "--plan-id", saved["plan_id"], "--content-sha256", verification["content_sha256"])
    stage = ("stage-file", "--path", location["path"], "--sha256", asset["sha256"], "--csv-stdin")
    blob = app.root / "data" / "assets/blobs" / asset["sha256"]
    cli(*stage, stdin=source.replace(b"Africa", b"Europe"), error="asset_mismatch")
    assert cli(*stage, stdin=source) == dict(created=True, path=REGION_FILE, bytes=REGION_SIZE, sha256=REGION_DIGEST)
    before = cli(*check)
    assert before["verified_count"] == 0 and before["entries"][0]["state"] == "missing" and not blob.exists()
    linked = cli("link", *target, "--sources", _json({asset["sha256"]: location["path"]}))
    assert linked["files"][0]["sha256"] == REGION_DIGEST
    staged, = (app.root / "data/workspaces").rglob(REGION_FILE)
    assert staged.samefile(blob) and blob.read_bytes() == source
    after = cli(*check)
    checked, = after["entries"]
    assert after["verified_count"] == 1 and checked["state"] == "verified"
    assert checked["sha256"] == REGION_DIGEST and checked["bytes"] == REGION_SIZE
    return dict(before=before, after=after, hardlink=True, rejected_changed_bytes=True)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABLE_WHEEL"), reason="Requires portable delivery and table wheel")
def test_portable_asset_repair(tmp_path, record_property):
    with TemporaryDirectory(dir=tmp_path, prefix="ar-") as folder:
        root = Path(folder)
        _exercise(root, record_property)
    assert not root.exists()
    record_property("temporary_root_removed", True)


def _exercise(tmp_path, record_property):
    archive = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"]).resolve()
    wheel = Path(os.environ["OPERONSI_TEST_TABLE_WHEEL"]).resolve()
    wheel_hash = _sha(wheel.read_bytes())
    assert wheel_hash == os.environ["OPERONSI_TEST_TABLE_SHA256"]
    source = (wheel.parent / REGION_FILE).read_bytes()
    assert len(source) == REGION_SIZE and _sha(source) == REGION_DIGEST
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    manager = app.root.parent / ("tables.cmd" if os.name == "nt" else "tables")
    subprocess.run([manager, "install", wheel], cwd=app.cwd, env=app.env, check=True, timeout=30)
    cli = partial(analysis_cli, app)
    app.login("alice", app.analyst)
    example = cli("discover", "--library-id", "tables", "--library-version", "1.3.0",
                  "--operator-id", "table.m49_region")["example"]
    graph = example["graph"]
    # A ready branch must not run while a later operator's environment is missing.
    regions = graph["nodes"][0]
    grouped = dict(regions, id="by_code", operator=dict(regions["operator"], operator_id="table.group"),
                   params={"group": regions["params"]["column"], "value": regions["params"]["value"]})
    graph["nodes"].insert(0, grouped)
    graph["nodes"].append(dict(graph["nodes"][-1], id="by_code_report", inputs={"groups": "by_code.form"}))
    graph["outputs"]["codes"] = "by_code_report.report"
    saved = cli("save", "--graph-stdin", stdin=_json(graph).encode())
    revision = saved["revision"]
    built = cli("build", "--revision", revision, "--inputs-stdin", stdin=_json(example["inputs"]).encode())
    capsule = built["capsule_id"]
    target = ("--capsule", capsule)
    path, = (app.root / "data/analysis").glob(f"*/capsules/{capsule}/plan.json")
    plan = export_cli(app, capsule, revision)["plan.json"]
    assert path.read_bytes() == plan
    frozen = json.loads(plan)
    original = frozen["files"]["asset-plan.json"]
    assert REGION_DIGEST not in frozen["manifest"].values()
    nodes = json.loads(frozen["files"]["graph.json"])["nodes"]
    assert nodes[0]["id"] == "by_code" and len(nodes) == 5
    assert not cli("assets", *target)["files"][0]["verified"]
    cache = path.parents[2] / "cache"
    runs = path.parent / "runs"
    pids = []

    with app.serve(on_start=lambda server: pids.append(server.pid)):
        failure = _run(cli, capsule, "without-asset", "failed")
    assert failure["status"] == "failed" and failure["steps"] == [] and "result" not in failure
    assert failure["error"]["code"] == "environment_failed" and REGION_DIGEST in failure["error"]["message"]
    failed_file = runs / (failure["run_id"] + ".json")
    failed = failed_file.read_bytes()
    assert json.loads(failed)["record"] == failure
    assert path.read_bytes() == plan and not list(cache.iterdir())
    cli("stage-file", "--path", REGION_FILE, "--sha256", REGION_DIGEST, "--csv-stdin", stdin=source, error="forbidden")
    app.call("logout")

    _replace_application(app, archive, tmp_path)
    app.login("owner", app.owner)
    verification = _supply(app, cli, plan, original, source)
    app.call("logout")
    app.login("alice", app.analyst)
    assert cli("assets", *target)["files"][0]["verified"]
    assert path.read_bytes() == plan and failed_file.read_bytes() == failed
    with app.serve(on_start=lambda server: pids.append(server.pid)):
        success = _run(cli, capsule, "after-repair", "succeeded")
        jobs = cli("jobs", "--expanded")["jobs"]
    assert success["status"] == "succeeded" and "resume_from" not in success and not success.get("reused_steps")
    assert success["run_id"] != failure["run_id"] and len(jobs) == 2
    assert {j["run_id"]: (j["state"], j["completed"], j["total"]) for j in jobs} == {
        failure["run_id"]: ("failed", 0, 5), success["run_id"]: ("succeeded", 5, 5)}
    assert all(j["capsule_id"] == capsule and j["revision"] == revision for j in jobs)
    for step, node in zip(success["steps"], nodes, strict=True):
        assert not step.get("reused") and step["status"] == "succeeded"
        assert (step["id"], step["operator"]) == (node["id"], node["operator"])
        for key, value in step["outputs"].items():
            assert _sha(_json(value).encode()) == step["port_sha256"][key]
    assert [(r["group"], r["sum"]) for r in success["steps"][0]["outputs"]["groups"]] == [("002", 4), ("142", 4)]
    assert [(r["group"], r["sum"]) for r in success["steps"][1]["outputs"]["groups"]] == [("Africa", 4), ("Asia", 4)]
    assert _sha(_json(success["result"]).encode()) == success["result_sha256"]
    assert cli("result", *target, "--run", failure["run_id"], "--include-failed") == {"record": failure}
    files = export_cli(app, capsule, revision, success)
    successful_file = runs / (success["run_id"] + ".json")
    assert files["record.json"] == successful_file.read_bytes()
    assert set(runs.glob("*.json")) == {failed_file, successful_file}
    assert files["plan.json"] == path.read_bytes() == plan and failed_file.read_bytes() == failed
    assert not list(cache.iterdir())
    app.call("logout")
    record_property("asset_repair", _json(dict(
        acceptance=False, table_sha256=wheel_hash, plan_sha256=_sha(plan), asset_plan_sha256=_sha(original.encode()),
        asset_sha256=REGION_DIGEST, verification=verification, gateway_pids=pids, jobs=jobs,
        failure=failure, success=success, failure_sha256=_sha(failed), success_sha256=_sha(files["record.json"]),
        plan_unchanged=True, failure_unchanged=True, cache_empty_after_both=True, operators_after_reinstall=0)))
