"""Recompute frozen plans on fresh portable installations per docs/protocol/capsule-run.md."""

import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import exchange
from test_analysis_exchange_flow import analysis_cli, replay_cli
from test_codex_portable_peer_live import Initiator
from test_public_case_matrix import _hash, _write


def replay(app, folder, pins, version, out):
    assert pins.keys() == {exchange.NAME, "record.json"}
    assert {name: _hash(folder / name) for name in pins} == pins
    source = folder / exchange.NAME
    plan = exchange.unpack(source.read_bytes())
    reference = (folder / "record.json").read_bytes()
    original = json.loads(reference)["record"]
    methods = [s["operator"] for s in original["steps"] if s["operator"]["library_id"] == "operonsi-matrix"]
    assert methods and {op["library_version"] for op in methods} == {version}
    assert original["status"] == "succeeded" and original["retain_forms"] and not original.get("reused_steps")
    assert not analysis_cli(app, "discover")["operators"]
    result, report = replay_cli(app, original, plan, reference, capsule_file=source)
    comparison = report["comparison"]
    assert comparison["match"] and not comparison["port_differences"]
    assert {row["name"]: row["match"] for row in comparison["outputs"]} == {
        name: True for name in original["file_sha256"]}
    assert result["file_sha256"] == original["file_sha256"]
    assert not analysis_cli(app, "discover")["operators"]
    assert {name: _hash(folder / name) for name in pins} == pins
    analysis_cli(app, "export-capsule", "--capsule", result["capsule_id"], "--run", result["run_id"],
                 "--output-dir", str(out))
    assert exchange.unpack((out / exchange.NAME).read_bytes()) == plan
    assert _hash(out / "record.json") == report["record_sha256"]
    report.update(acceptance=False, package=app.proof, matrix_version=version, peer_files=pins,
                  source_platform="win32" if sys.platform == "linux" else "linux", outputs=result["file_sha256"])
    _write(out / "comparison.json", report)
    return report


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_MATRIX_HISTORY"), reason="Requires pinned prior matrix exports")
def test_portable_replays_prior_matrix_releases_without_libraries(tmp_path, record_property):
    index = Path(os.environ["OPERONSI_TEST_MATRIX_HISTORY"])
    assert _hash(index) == os.environ["OPERONSI_TEST_MATRIX_HISTORY_SHA256"]
    prior = json.loads(index.read_bytes())
    assert prior.keys() == {"1.0.0", "1.1.0", "1.2.0"}
    out = Path(os.environ["OPERONSI_TEST_MATRIX_HISTORY_OUT"])
    out.mkdir()
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("alice", app.analyst)
    results = {}
    try:
        for version, item in prior.items():
            assert {item["platform"], sys.platform} == {"linux", "win32"}
            report = replay(app, Path(item["source"]), item["files"], version, out / version)
            assert report["original"] == item["run"] and report["capsule"] == item["capsule"]
            results[version] = report
        assert len({v["run"] for v in results.values()} | {v["original"] for v in results.values()}) == 6
        assert len(analysis_cli(app, "list")["capsules"]) == 3
    finally:
        app.call("logout")
    record_property("matrix_history", json.dumps(results))
