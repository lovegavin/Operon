"""Offline plan interchange between two packaged roots (docs/protocol/capsule-run.md)."""

import hashlib
import json
import os
from pathlib import Path
import re

import pytest

from operonsi.capsules.exchange import unpack
from test_analysis_exchange_flow import analysis_cli, compare_cli, replay_cli
from test_codex_portable_peer_live import _browser
from test_iris_table_capsule import _check_groups, _json
from test_studio_analysis_live import studio_chrome
from test_studio_portable_canvas_live import (
    OUTPUTS, _check_bindings, _check_cards, _check_comparison, _check_files, _check_frames, _check_selection,
    iris_installation,
)


def _check_outputs(comparison, record):
    _check_bindings(record["steps"])
    _check_files(record)
    _check_bindings(comparison["steps"])
    expected = []
    for name, source in OUTPUTS.items():
        digest = hashlib.sha256(_json(record["result"][name]).encode()).hexdigest()
        expected.append(dict(name=name, source=source, match=True, sha256=digest, reference_sha256=digest))
    assert comparison["outputs"] == expected


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_IRIS_PEER"), reason="Requires opposite-platform Iris evidence")
def test_replay_peer_iris_plans_without_library(tmp_path, record_property):
    peer = Path(os.environ["OPERONSI_TEST_IRIS_PEER"])
    proof = json.loads((peer / "canvas.json").read_bytes())
    assert proof["package"]["mode"] == "portable"
    assert proof["package"]["archive_sha256"] == os.environ["OPERONSI_TEST_IRIS_PEER_SHA256"]
    assert proof["package"]["platform"] == ("linux" if os.name == "nt" else "win32")
    app = iris_installation(tmp_path, record_property)
    assert app.proof["runtime_sha256"] == proof["package"]["runtime_sha256"]
    first, repeat = proof["runs"]
    changed = proof["changed_input"]["record"]
    assert first["revision"] == repeat["revision"] == changed["revision"] == proof["revision"]
    assert first["capsule_id"] == repeat["capsule_id"] != changed["capsule_id"]
    peer_runs = {entry["run_id"] for entry in (first, repeat, changed)}
    assert len(peer_runs) == 3

    def reference(record):
        assert re.fullmatch(r"run_[0-9a-f]{32}", record["run_id"])
        name = record["run_id"] + ".json"
        data = (peer / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == proof["records"][name]
        return data

    app.login("alice", app.analyst)
    reports = []
    try:
        assert analysis_cli(app, "list") == {"graphs": [], "capsules": []}
        for original in (first, changed):
            capsule = original["capsule_id"]
            assert re.fullmatch(r"cap_[0-9a-f]{64}", capsule)
            name = capsule + ".opcapsule"
            plan = (peer / name).read_bytes()
            digest = hashlib.sha256(plan).hexdigest()
            assert digest == proof["plans"][name]
            record = reference(original)
            result, report = replay_cli(app, original, unpack(plan), record, capsule_file=peer / name)
            report["archive_sha256"] = digest
            _check_bindings(result["steps"])
            assert result["run_id"] not in peer_runs
            _check_outputs(report["comparison"], original)
            if original is first:
                report["repeat"] = compare_cli(app, result, repeat, reference(repeat))
                _check_outputs(report["repeat"], repeat)
            else:
                # A different raw input shares the graph revision, not the frozen plan identity.
                analysis_cli(app, "compare", "--capsule", capsule, "--run", result["run_id"], "--reference-stdin",
                             stdin=reference(first), error="invalid_reference")
            assert (peer / name).read_bytes() == plan and reference(original) == record
            reports.append(report)
        assert reports[0]["run"] != reports[1]["run"]
        assert {entry["capsule_id"]: entry["runs"] for entry in analysis_cli(app, "list")["capsules"]} == {
            report["capsule"]: [report["run"]] for report in reports}
        assert app.call("analysis", "discover")["operators"] == []
    finally:
        app.call("logout")
    record_property("offline_plan_exchange", json.dumps(dict(source=proof["package"], destination=app.proof,
                                                              plans=reports, network_transfer=False)))


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_IRIS_PEER"), reason="Requires opposite-platform Iris evidence")
@pytest.mark.parametrize("changed", [False, True], ids=["original-150", "changed-75"])
def test_open_peer_downloads_in_studio(studio_chrome, tmp_path, record_property, changed):
    peer = Path(os.environ["OPERONSI_TEST_IRIS_PEER"])
    proof = json.loads((peer / "canvas.json").read_bytes())
    assert proof["package"]["mode"] == "portable"
    assert proof["package"]["archive_sha256"] == os.environ["OPERONSI_TEST_IRIS_PEER_SHA256"]
    assert proof["package"]["platform"] == ("linux" if os.name == "nt" else "win32")
    app = iris_installation(tmp_path, record_property)
    assert app.proof["runtime_sha256"] == proof["package"]["runtime_sha256"]
    _receive_iris(app, peer, proof, studio_chrome, tmp_path, record_property, changed=changed)


def _receive_iris(app, peer, proof, studio_chrome, tmp_path, record_property, *, changed=False):
    original, replacement = proof["runs"][0], proof["changed_input"]["record"]
    assert original["revision"] == replacement["revision"] == proof["revision"]
    assert original["capsule_id"] != replacement["capsule_id"]
    assert original["result_sha256"] != replacement["result_sha256"]
    first, rows = (replacement, 75) if changed else (original, 150)
    _check_files(first)
    grouped, = (step for step in first["steps"] if step["id"] == "n1")
    assert grouped["outputs"].keys() == {"groups"}
    expected_groups = proof["changed_input"]["reference"] if changed else proof["reference"]["groups"]
    _check_groups(grouped["outputs"]["groups"], expected_groups)
    assert sum(group["count"] for group in grouped["outputs"]["groups"]) == rows
    assert len(proof["frames"]) == 24
    _check_frames(peer, proof["frames"], 1)
    capsule, run = first["capsule_id"], first["run_id"]
    assert re.fullmatch(r"cap_[0-9a-f]{64}", capsule) and re.fullmatch(r"run_[0-9a-f]{32}", run)
    plan = peer / f"{capsule}.opcapsule"
    reference = peer / f"{run}.json"
    assert hashlib.sha256(plan.read_bytes()).hexdigest() == proof["plans"][plan.name]
    assert hashlib.sha256(reference.read_bytes()).hexdigest() == proof["records"][reference.name]
    shots = Path(os.environ.get("OPERONSI_TEST_CANVAS_FRAMES", tmp_path / "frames"))
    if changed:
        shots = shots / "changed-input"
    shots.mkdir(parents=True, exist_ok=True)
    assert not (shots / "received.json").exists() and not any(shots.glob("*.png"))
    with app.serve() as web:
        build = web.get("/api/status").raise_for_status().json()["product"]["build"]
        assert build == proof["builds"][0] == proof["builds"][1]
        with _browser(web, tmp_path / "receive", studio_chrome) as studio:
            result = studio("canvas-receive", password=app.analyst, plan=str(plan), capsule=capsule,
                            reference=str(reference), directory=str(shots))
    received, frames = result["received"], result["frames"]
    assert received["capsule"] == capsule
    assert received["run"] not in {item["run_id"] for item in (*proof["runs"], replacement)}
    assert received["receipt"]["run_id"] == received["run"] and received["receipt"]["capsule_id"] == capsule
    assert hashlib.sha256(received["outputs"].encode()).hexdigest() == first["result_sha256"]
    assert json.loads(received["outputs"]) == first["result"]
    assert received["steps"] == [dict(id=s["id"], outputs=s["outputs"]) for s in first["steps"]]
    folder, = (app.root / "data/analysis").glob(f"*/capsules/{capsule}")
    assert (folder / "plan.json").read_bytes() == unpack(plan.read_bytes())
    path, = (folder / "runs").glob("*.json")
    assert path.name == received["run"] + ".json"
    assert json.loads(path.read_bytes())["record"] == dict(first, run_id=received["run"])
    _check_cards(received)
    _check_comparison(result, first)
    assert result["viewport"] == proof["viewport"]
    assert [f["view"] for f in frames] == ["browse", "inspect", "preview", "canvas", "compare", "comparison"]
    _check_frames(shots, frames, len(proof["frames"]) + 1)
    _check_selection(frames[0], plan)
    _check_selection(frames[4], reference)
    for i, frame in enumerate(frames):
        assert frame["revision"] == ""
        assert [row["run"] for row in frame["queue"]] == ([] if i < 3 else [received["run"]])
        if i >= 3:
            assert frame["run"] == received["run"] and frame["state"] == "succeeded"
    assert hashlib.sha256(plan.read_bytes()).hexdigest() == proof["plans"][plan.name]
    assert hashlib.sha256(reference.read_bytes()).hexdigest() == proof["records"][reference.name]
    app.login("alice", app.analyst)
    try:
        if app.proof["mode"] == "portable":
            assert app.call("analysis", "discover")["operators"] == []
        assert analysis_cli(app, "list") == {"graphs": [], "capsules": [
            {"capsule_id": capsule, "revision": first["revision"], "runs": [received["run"]]}]}
        record = analysis_cli(app, "result", "--capsule", capsule, "--run", received["run"])
        _check_bindings(record["steps"])
        comparison = compare_cli(app, record, first, reference.read_bytes())
        _check_outputs(comparison, first)
    finally:
        app.call("logout")
    evidence = dict(acceptance=False, rows=rows, build=build, source=proof["package"], destination=app.proof,
                    comparison=comparison, output_cards=received["cards"], comparison_labels=result["match"],
                    comparison_sha256=result["digests"], frames=frames, viewport=result["viewport"])
    with (shots / "received.json").open("x", encoding="utf-8") as out:
        json.dump(evidence, out, ensure_ascii=False, indent=2)
    record_property("studio_peer_exchange", json.dumps(evidence, ensure_ascii=False))
