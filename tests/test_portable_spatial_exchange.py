"""Offline Studio-to-CLI replay on another OS under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operon.analysis import _digest
from test_analysis_exchange_flow import replay_cli
from test_codex_portable_peer_live import Initiator
from test_portable_https_spatial import _reference
from test_spatial_capsule import check_domain_csv, check_public_rows
from test_studio_spatial_live import INPUT_DIGEST


@pytest.mark.skipif(not os.getenv("OPERON_TEST_SPATIAL_PEER"), reason="Requires the other OS's Studio downloads")
def test_replay_spatial_downloads_without_installed_libraries(tmp_path, record_property):
    peer = Path(os.environ["OPERON_TEST_SPATIAL_PEER"])
    studio, plan, original = _reference(peer)
    source = studio["package"]
    assert source["platform"] == ("linux" if os.name == "nt" else "win32")
    assert source["mode"] == "portable" and source["archive_sha256"] == os.environ["OPERON_TEST_SPATIAL_PEER_SHA256"]
    files = json.loads(plan)["files"]
    raw = {name: files["inputs/" + sha256(name.encode()).hexdigest() + ".txt"] for name in ("counts", "reference")}
    assert _digest(raw) == studio["input_sha256"] == INPUT_DIGEST
    checked = check_public_rows(raw, original)
    reference = peer / (original["run_id"] + ".json")
    record = reference.read_bytes()
    assert sha256(record).hexdigest() == studio["files"][reference.name]

    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("alice", app.analyst)
    try:
        archive = peer / (original["capsule_id"] + ".operon")
        report_digest = studio["files"][archive.name]
        assert sha256(archive.read_bytes()).hexdigest() == report_digest
        replay, report = replay_cli(app, original, plan, record, capsule_file=archive)
        report["operon_sha256"] = report_digest
        assert check_public_rows(raw, replay) == checked
        assert all(item["match"] for item in report["comparison"]["outputs"])
        if studio["entry"] == "writer":
            dest = tmp_path / "received"
            bundle = app.call("analysis", "export", "--capsule", replay["capsule_id"], "--run", replay["run_id"],
                              "--output", "domains_csv", "--output-dir", str(dest))
            data = (dest / "result.csv").read_bytes()
            assert data == (peer / "result.csv").read_bytes()
            proof = check_domain_csv(replay, data)
            assert proof["sha256"] == bundle["files"]["result.csv"]["sha256"] == studio["files"]["result.csv"]
            report["writer"] = proof
        assert app.call("analysis", "discover")["operators"] == []
    finally:
        app.call("logout")
    assert reference.read_bytes() == record and sha256(archive.read_bytes()).hexdigest() == report_digest
    record_property("offline_spatial", json.dumps(dict(
        acceptance=False, source=source, destination=app.proof, input_sha256=INPUT_DIGEST,
        entry=studio["entry"], checked=checked, replay=report), ensure_ascii=False))
