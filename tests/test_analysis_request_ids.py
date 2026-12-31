"""Retry and process interruption under docs/protocol/capsule-run.md."""

import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from operonsi import analysis
from runtime_assets import install
from test_analysis_surfaces import _build, analysts, provisioned


CSV = "\ufeff门店,实收\r\n杭州,21\r\n苏州,3\r\n杭州,22\r\n"
REQUEST_ID = "invoice_A-2"
USER = {"username": "alice", "created_at": "test"}


def failure(code, fn, *args, **kwargs):
    with pytest.raises(analysis.AnalysisError) as exc:
        fn(*args, **kwargs)
    assert exc.value.code == code
    return exc.value.details


@pytest.mark.usefixtures("provisioned")
def test_read_original_run_after_library_removal_without_resetting_the_current_graph(analysts, monkeypatch):
    alice, bob = analysts
    def prepare(call):
        graph = analysis._group_graph("门店", "实收")
        saved = call("save", graph=json.dumps(graph), create_only=True)
        return _build(call, revision=saved["revision"], inputs=json.dumps({"csv": CSV}))["capsule_id"]

    capsule = prepare(alice.http)
    args = dict(capsule=capsule, request_id=REQUEST_ID)
    original = alice.http("run", **args)
    assert original["result"].keys() == {"chart", "report"}
    assert original["steps"][0]["outputs"]["groups"][0]["sum"] == 43
    edited = alice.cli("show", revision=original["revision"])["graph"]
    edited["name"] = "另一个修订"
    newer = alice.cli("save", graph=json.dumps(edited), base_revision=original["revision"])
    history = alice.http("list")
    assert [row["revision"] for row in history["graphs"] if row["current"]] == [newer["revision"]]
    assert prepare(bob.mcp) == capsule
    bob_copy = bob.mcp("run", **args)
    assert bob_copy["run_id"] != original["run_id"] and bob_copy["capsule_id"] == capsule
    bob.http("result", capsule=capsule, run=original["run_id"], error="not_found")
    monkeypatch.setattr(analysis, "TABLES", alice.root / "no library")
    assert alice.cli("discover")["operators"] == []
    for submit in (alice.cli, alice.http, alice.mcp):
        assert submit("run", **args) == original
        submit("run", **args, retain_forms=True, error="request_conflict")
        assert submit("list") == history
    retry = dict(capsule=capsule, request_id="manual_run")
    second = alice.mcp("run", **retry)
    assert second["run_id"] != original["run_id"]
    assert second["result"] == original["result"]
    assert second["steps"] == original["steps"]
    assert alice.http("run", **retry) == alice.cli("run", **retry) == second
    assert len(alice.http("list")["capsules"][0]["runs"]) == 2


def _prepare(ws, csv=CSV):
    graph = analysis._group_graph("门店", "实收")
    revision = ws.save(json.dumps(graph))["revision"]
    capsule = ws.build(revision, json.dumps({"csv": csv}))["capsule_id"]
    return dict(capsule=capsule, request_id=REQUEST_ID)


def test_bad_input_does_not_consume_a_number_and_execution_failure_does(tmp_path):
    install(tmp_path)
    ws = analysis.Workspace(tmp_path, USER)
    bad = _prepare(ws, CSV.replace("21", "invalid"))
    args = _prepare(ws)
    assert args["capsule"] != bad["capsule"]
    failure("not_found", ws.run, "cap_" + "0" * 64, request_id=REQUEST_ID)
    for key in ("", " user", "../a", "a/b", "x\n", "a" * 65, 1, True):
        failure("invalid_argument", ws.run, args["capsule"], request_id=key)
    assert not list((ws.base / "requests").glob("*/claim.json"))
    assert not any(item["runs"] for item in ws.list()["capsules"])
    failed = failure("step_failed", ws.run, **bad)
    assert failed["failed_step"]
    assert failure("step_failed", analysis.Workspace(tmp_path, USER).run, **bad) == failed
    failure("request_conflict", ws.run, **args)
    assert ws.run(args["capsule"], request_id="corrected")["status"] == "succeeded"
    assert sum(len(item["runs"]) for item in ws.list()["capsules"]) == 2
    assert not list((ws.base / "cache").iterdir())


def test_damaged_request_or_run_must_never_schedule_replacement(tmp_path, monkeypatch):
    install(tmp_path)
    ws = analysis.Workspace(tmp_path, USER)
    args = _prepare(ws)
    first = ws.run(**args)
    claim, = (ws.base / "requests").glob("*/claim.json")
    original = claim.read_bytes()
    assert REQUEST_ID not in original.decode() and "门店" not in original.decode()
    assert original == analysis._encode(json.loads(original))
    capsule = ws.capsules / first["capsule_id"]
    plan = (capsule / "plan.json").read_bytes()
    assert REQUEST_ID.encode() not in plan
    path, = (capsule / "runs").glob("*.json")
    record = path.read_bytes()
    monkeypatch.setattr(analysis.interpreter, "execute", lambda *a, **k: pytest.fail("unexpected run"))
    monkeypatch.setattr(analysis, "_catalog", lambda: pytest.fail("unexpected catalog read"))
    for key in ("run_id", "capsule_id", "signature", "key", "sha256"):
        claim.write_bytes(analysis._encode({**json.loads(original), key: "0" * 64}))
        failure("integrity_error", ws.run, **args)
    claim.write_bytes(original)
    path.write_bytes(b"{}")
    failure("integrity_error", ws.run, **args)
    assert path.read_bytes() == b"{}"
    path.write_bytes(record)
    assert ws.run(**args) == first
    assert list((capsule / "runs").iterdir()) == [path]
    assert (capsule / "plan.json").read_bytes() == plan


def test_active_request_then_killed_worker_cannot_repeat_a_step(tmp_path):
    # Pause immediately after the first real operator returns. Kill the process
    # without any Python cleanup, then recover from an independent workspace.
    script = """
import json
from pathlib import Path
import sys
import time
from operonsi import analysis
data = Path(sys.argv[1])
ws = analysis.Workspace(data, json.loads(sys.argv[2]))
run = analysis.interpreter._run
def pause(*args, **kwargs):
    output = run(*args, **kwargs)
    (data / 'step-done').write_text('ok')
    time.sleep(120)
    return output
analysis.interpreter._run = pause
ws.run(**json.loads(sys.stdin.read()))
"""
    install(tmp_path)
    ws = analysis.Workspace(tmp_path, USER)
    args = _prepare(ws)
    with subprocess.Popen([sys.executable, "-B", "-c", script, str(tmp_path), json.dumps(USER)],
                          cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE) as process:
        try:
            process.stdin.write(json.dumps(args).encode())
            process.stdin.close()
            deadline = time.monotonic() + 30
            while not (tmp_path / "step-done").is_file():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(.05)
            assert any((ws.base / "cache").iterdir())
            failure("request_in_progress", ws.run, **args)
            assert ws.list()["capsules"][0]["runs"] == []
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=15)
    interrupted = failure("worker_interrupted", ws.run, **args)
    assert interrupted["failed_step"] is None
    assert failure("worker_interrupted", ws.run, **args) == interrupted
    assert ws.list()["capsules"][0]["runs"] == [interrupted["run_id"]]
    assert not list((ws.base / "cache").iterdir())
    record = json.loads(next(ws.capsules.glob("*/runs/*.json")).read_bytes())["record"]
    assert record["steps"] == [] and record["status"] == "failed" and "result" not in record
    new = ws.run(interrupted["capsule_id"], request_id="fresh")
    assert new["status"] == "succeeded" and new["run_id"] != interrupted["run_id"]
