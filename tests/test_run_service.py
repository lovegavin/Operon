"""Focused tests for the local run service (run/1 and journal/1; AC4/AC11)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from operon import run_service
from operon.assets import resolver as asset_resolver
from operon.capsules import build as capsule_build
from operon.graphs import store as graph_store
from operon.libraries.installer import install_library
from operon.libraries.manifest import SCHEMA_ID as LIBRARY_SCHEMA
from operon.libraries.package import build_library_wheel
from operon.slots.installer import install_slot

LIBRARY = "fake-lib"
VERSION = "1.0.0"
OPERATOR = "fake-lib.align"
SLOT_NAME = "fake-python"

ALIGNER = """\
import json
import sys
from pathlib import Path

request = json.loads(sys.stdin.readline())
Path("result.txt").write_text(str(request.get("params", {}).get("limit", 0)))
print(json.dumps({"schema": "slot-interpreter/1", "status": "ok", "outputs": {"rows": "result.txt"}, "log": "aligned"}))
"""

SLOW_ALIGNER = """\
import json
import sys
import time
from pathlib import Path

request = json.loads(sys.stdin.readline())
time.sleep(20)
Path("result.txt").write_text("slow")
print(json.dumps({"schema": "slot-interpreter/1", "status": "ok", "outputs": {"rows": "result.txt"}}))
"""

FAILING_ALIGNER = """\
import json
import sys

json.loads(sys.stdin.readline())
sys.stderr.write("slot exploded\\n")
sys.exit(2)
"""


def _library_source(tmp_path: Path) -> Path:
    source = tmp_path / "libsrc"
    operators = source / "operators"
    operators.mkdir(parents=True)
    (operators / "__init__.py").write_bytes(b"")
    (operators / "align.py").write_bytes(b"def run(context, params):\n    return {}\n")
    manifest = {
        "schema": LIBRARY_SCHEMA,
        "library": {"name": LIBRARY, "version": VERSION},
        "operators": [
            {
                "id": OPERATOR,
                "title": "Align rows",
                "entry": "operators.align:run",
                "params_schema": {
                    "type": "object",
                    "properties": {"limit": {"type": "integer"}},
                },
                "outputs": [{"name": "rows", "type": "table"}],
                "artifacts": [],
                "runtime": {"slot": {"name": SLOT_NAME, "protocol": 1}},
            }
        ],
        "vendor": [],
        "requires": {"python": ">=3.10", "sdk": LIBRARY_SCHEMA},
    }
    (source / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    return source


def _slot_source(tmp_path: Path, payload: str = ALIGNER) -> Path:
    source = tmp_path / "slotsrc"
    directory = source / "payload"
    directory.mkdir(parents=True)
    (directory / "slot_main.py").write_text(payload, encoding="utf-8")
    manifest = {
        "schema": "slot-manifest/1",
        "name": SLOT_NAME,
        "version": "1.0.0",
        "protocol": 1,
        "sdk": {"required": "operator-sdk/1"},
        "entry": {"command": ["python", "-m", "slot_main"], "mode": "stdio"},
        "capabilities": ["align"],
        "stateful": False,
        "limits": {"max_seconds": 120},
        "created_at": "2026-01-01T00:00:00Z",
        "built_by": "tests",
    }
    (source / "slot-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return source


def _env(tmp_path: Path, payload: str = ALIGNER) -> dict:
    data = tmp_path / "data"
    wheel = build_library_wheel(_library_source(tmp_path), out=tmp_path)
    install_library(data, wheel)
    install_slot(data, _slot_source(tmp_path, payload))
    return {"data": data}


def _capsule(tmp_path: Path, env: dict) -> str:
    graph = {
        "graph_id": "align-graph",
        "name": "Align",
        "nodes": [
            {
                "id": "align",
                "operator": {
                    "library": {"name": LIBRARY, "version": VERSION},
                    "operator": OPERATOR,
                },
                "params": {"limit": 3},
            }
        ],
        "edges": [],
    }
    graph_store.save_graph(env["data"], graph, created_by="alice")
    declaration = {
        "title": "Align rows",
        "entry": "operators.align:run",
        "params_schema": {"type": "object", "properties": {"limit": {"type": "integer"}}},
        "outputs": [{"name": "rows", "media_type": "text/plain"}],
        "artifacts": [],
        "runtime": {"slot": {"name": SLOT_NAME, "protocol": 1}},
    }
    record = capsule_build.build_capsule(
        env["data"],
        "align-graph",
        created_by="alice",
        resolver=lambda name, version, operator: declaration,
    )
    return record["capsule_id"]


def _plan(env: dict) -> str:
    plan = asset_resolver.resolve(env["data"], {"schema": "asset-requirements/1", "requirements": []}, "alice", capsule_id="cap")
    asset_resolver.save_plan(env["data"], plan)
    return plan["plan_id"]


def test_run_succeeds_and_records_journal(tmp_path: Path) -> None:
    env = _env(tmp_path)
    capsule_id = _capsule(tmp_path, env)
    record = run_service.start(env["data"], capsule_id, asset_plan=_plan(env), actor="alice")
    assert record["schema"] == "run/1"
    assert record["status"] == "succeeded", record
    assert record["steps"][0]["status"] == "succeeded"
    directory = env["data"] / "runs" / record["run_id"]
    assert (directory / "run.json").is_file()
    events = run_service.journal_events(env["data"], record["run_id"])
    assert [event["event"] for event in events] == ["start", "start", "finish", "finish"]
    assert run_service.status(env["data"], record["run_id"])["status"] == "succeeded"


def test_run_reports_slot_failure(tmp_path: Path) -> None:
    env = _env(tmp_path, FAILING_ALIGNER)
    capsule_id = _capsule(tmp_path, env)
    with pytest.raises(run_service.RunError) as failure:
        run_service.start(env["data"], capsule_id, asset_plan=_plan(env), actor="alice")
    assert failure.value.code == "slot_failed"
    runs = env["data"] / "runs"
    run_id = next(path.name for path in runs.iterdir())
    stored = run_service.status(env["data"], run_id)
    assert stored["status"] == "failed"
    events = run_service.journal_events(env["data"], run_id)
    assert events[-1]["event"] == "fail"


def test_cancel_stops_a_running_slot(tmp_path: Path) -> None:
    env = _env(tmp_path, SLOW_ALIGNER)
    capsule_id = _capsule(tmp_path, env)
    plan_id = _plan(env)
    holder: dict = {}

    def execute() -> None:
        try:
            holder["record"] = run_service.start(env["data"], capsule_id, asset_plan=plan_id, actor="alice")
        except Exception as error:  # pragma: no cover - surfaced below
            holder["error"] = error

    thread = threading.Thread(target=execute)
    thread.start()
    runs = env["data"] / "runs"
    run_dir = None
    for _ in range(200):
        entries = list(runs.iterdir()) if runs.is_dir() else []
        if entries:
            run_dir = entries[0]
            break
        time.sleep(0.02)
    assert run_dir is not None
    run_id = run_dir.name
    result = run_service.cancel(env["data"], run_id)
    thread.join(timeout=25)
    assert not thread.is_alive()
    assert "error" not in holder, holder
    record = holder["record"]
    assert result["cancelled"] is True
    assert record["status"] == "cancelled"
    events = run_service.journal_events(env["data"], run_id)
    assert events[-1]["event"] in ("cancel", "fail")


def test_unknown_capsule_and_run_are_stable_errors(tmp_path: Path) -> None:
    env = _env(tmp_path)
    with pytest.raises(run_service.RunError) as missing:
        run_service.start(env["data"], "cap1_" + "0" * 64, asset_plan="asp1_0", actor="alice")
    assert missing.value.code == "capsule_not_found"
    with pytest.raises(run_service.RunError) as unknown:
        run_service.status(env["data"], "run1_" + "0" * 32)
    assert unknown.value.code == "run_not_found"


def test_uploaded_capsule_runs_on_target_without_persisting_in_pool(tmp_path: Path) -> None:
    source = _env(tmp_path / "source")
    capsule_id = _capsule(tmp_path / "source", source)
    document = capsule_build.load_capsule(source["data"], capsule_id)["document"]
    target = _env(tmp_path / "target")
    assert not capsule_build.capsule_path(target["data"], capsule_id).exists()

    record = run_service.start(
        target["data"], capsule_id, actor="bob", uploaded_capsule=document
    )
    assert record["status"] == "succeeded", record
    assert record["capsule_id"] == capsule_id
    assert record["asset_plan"].startswith("asp1_")
    assert "entries" not in record and "unresolved" not in record
    assert not capsule_build.capsule_path(target["data"], capsule_id).exists()
    assert capsule_build.list_capsules(target["data"]) == []
    assert list((target["data"] / "plans").glob("*.json")) == []


def test_uploaded_capsule_is_removed_after_target_preflight_failure(tmp_path: Path) -> None:
    source = _env(tmp_path / "source")
    capsule_id = _capsule(tmp_path / "source", source)
    document = capsule_build.load_capsule(source["data"], capsule_id)["document"]
    target_data = tmp_path / "target" / "data"
    target_data.mkdir(parents=True)

    with pytest.raises(run_service.RunError) as failed:
        run_service.start(
            target_data, capsule_id, actor="bob", uploaded_capsule=document
        )
    assert failed.value.code == "slot_not_installed", failed.value
    assert not capsule_build.capsule_path(target_data, capsule_id).exists()
    assert capsule_build.list_capsules(target_data) == []
    assert list((target_data / "plans").glob("*.json")) == []


def test_same_uploaded_capsule_runs_concurrently_without_early_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _env(tmp_path / "source")
    capsule_id = _capsule(tmp_path / "source", source)
    document = capsule_build.load_capsule(source["data"], capsule_id)["document"]
    # Use a short sleep so the first run stays inside _execute while the
    # second upload starts, without making the regression test slow.
    target = _env(tmp_path / "target", SLOW_ALIGNER.replace("time.sleep(20)", "time.sleep(0.25)"))
    staged = capsule_build.capsule_path(target["data"], capsule_id)
    assert not staged.exists()

    original_execute = run_service._execute
    first_entered = threading.Event()
    second_entered = threading.Event()
    allow_first = threading.Event()
    allow_second = threading.Event()
    order = []
    order_lock = threading.Lock()

    def gated_execute(data, run_id, on_progress=None, plan=None):
        with order_lock:
            order.append(run_id)
            place = len(order)
        if place == 1:
            first_entered.set()
            assert allow_first.wait(10), "first run was never released"
        else:
            second_entered.set()
            # Waiting here makes the regression deterministic: the first run
            # can finish and enter its finally block before this one reloads
            # the staged capsule inside _execute.
            assert allow_second.wait(10), "second run was never released"
        return original_execute(data, run_id, on_progress, plan=plan)

    monkeypatch.setattr(run_service, "_execute", gated_execute)
    results = []
    errors = []
    result_lock = threading.Lock()

    def worker():
        try:
            result = run_service.start(
                target["data"], capsule_id, actor="bob", uploaded_capsule=document
            )
            with result_lock:
                results.append(result)
        except Exception as error:  # pragma: no cover - assertion reports it
            with result_lock:
                errors.append(repr(error))

    first = threading.Thread(target=worker)
    second = None
    first.start()
    try:
        assert first_entered.wait(10), "first run never reached _execute"
        second = threading.Thread(target=worker)
        second.start()
        assert second_entered.wait(10), "second run never reached _execute"
        assert staged.exists()
        allow_first.set()
        first.join(15)
        assert not first.is_alive()
        assert not errors, errors
        # The first run exited, but the second still owns a reference.
        assert staged.exists()
    finally:
        allow_first.set()
        allow_second.set()
        first.join(15)
        if second is not None:
            second.join(15)

    assert not errors, errors
    assert len(results) == 2
    assert all(result["status"] == "succeeded" for result in results), results
    assert not staged.exists()
    assert capsule_build.list_capsules(target["data"]) == []



def test_uploaded_capsule_rejects_an_explicit_asset_plan(tmp_path: Path) -> None:
    source = _env(tmp_path / "source")
    capsule_id = _capsule(tmp_path / "source", source)
    document = capsule_build.load_capsule(source["data"], capsule_id)["document"]
    target = _env(tmp_path / "target")
    plan_id = _plan(target)

    with pytest.raises(run_service.RunError) as failed:
        run_service.start(
            target["data"], capsule_id, asset_plan=plan_id, actor="bob",
            uploaded_capsule=document,
        )
    assert failed.value.code == "asset_plan_forbidden", failed.value
    assert not capsule_build.capsule_path(target["data"], capsule_id).exists()
    assert capsule_build.list_capsules(target["data"]) == []
    # The explicitly named plan was an existing local plan, not a new write.
    assert [path.name for path in (target["data"] / "plans").glob("*.json")] == [plan_id + ".json"]


def test_uploaded_capsule_unresolved_assets_fail_without_saving_a_plan(tmp_path: Path) -> None:
    source = _env(tmp_path / "source")
    capsule_id = _capsule(tmp_path / "source", source)
    document = json.loads(json.dumps(capsule_build.load_capsule(source["data"], capsule_id)["document"]))
    document["requirements"] = {
        "assets": {
            "schema": "asset-requirements/1",
            "requirements": [
                {
                    "id": "rows",
                    "kind": "file",
                    "mount": "input",
                    "required": True,
                    "selector": {"path_hint": "not-present.csv"},
                }
            ],
        }
    }
    capsule_id = capsule_build.make_capsule_id(document)
    document["capsule_id"] = capsule_id
    target = _env(tmp_path / "target")

    with pytest.raises(run_service.RunError) as failed:
        run_service.start(
            target["data"], capsule_id, actor="bob", uploaded_capsule=document
        )
    assert failed.value.code == "asset_unresolved", failed.value
    detail = failed.value.detail or {}
    assert detail.get("unresolved"), detail
    assert detail["unresolved"][0].get("requirement_id") == "rows"
    assert "plans" not in detail  # only the failure summary crosses the boundary
    assert list((target["data"] / "plans").glob("*.json")) == []
    assert capsule_build.list_capsules(target["data"]) == []
    assert not capsule_build.capsule_path(target["data"], capsule_id).exists()
