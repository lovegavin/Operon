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
                "runtime": {},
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
        "runtime": {},
    }
    record = capsule_build.build_capsule(
        env["data"],
        "align-graph",
        slots=[f"{SLOT_NAME}=1"],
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
