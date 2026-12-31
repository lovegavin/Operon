"""Replay intact older runtime-bearing distributions under docs/protocol/operator-library.md."""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.assets import blob_store
from operonsi.capsules import interpreter, validation
from runtime_assets import install
from scripts.build_operator_runtime import SHA256
from scientific_observations import digest, identity
from test_packaged_scientific_replay import (
    CURRENT_RELEASES, MAPPING, PREVIOUS_RELEASES, _compare, _reference_key, _runtime_measure, _write,
)
from test_release_evidence_inventory import _archived_files, _historical_rows, _snapshot


@pytest.mark.skipif(not os.getenv("OPERONSI_SUPERSEDED_OUT"), reason="Requires verified historical distributions")
def test_superseded_runtime_distributions(tmp_path, monkeypatch, record_property):
    manifest = Path(os.environ["OPERONSI_HISTORY_WHEELS"])
    pin = os.environ["OPERONSI_HISTORY_WHEELS_SHA256"]
    paths = _snapshot(Path(os.environ["OPERONSI_HISTORY_ROOT"]), manifest, pin, tmp_path / "wheels")
    previous = set(PREVIOUS_RELEASES)
    assert len(previous) == 58 and previous <= paths.keys()
    rows = []
    mapping = Path(__file__).resolve().parents[1] / "assets/tables" / MAPPING
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    blob_store.add_asset(data, str(mapping))
    for pair in sorted(previous):
        wheel = paths[pair]
        archived = _historical_rows(pair, wheel)
        assert pair not in CURRENT_RELEASES and all(v["python_runtime"] for v in archived.values())
        for meta, source, files in _archived_files(pair, wheel.read_bytes()):
            key = identity(meta)
            old = archived.pop(key)
            assert old["files"] == {name: sha256(value).hexdigest() for name, value in files.items()}
            assert len(files) == 5 and old["wheel_sha256"] == digest(wheel)
            assert meta["python_runtime"] == old["python_runtime"]
            updated = _reference_key(key, PREVIOUS_RELEASES[pair])
            assert updated in interpreter.PUBLISHED_IDENTITIES
            interpreter.check_trusted({key: (meta, source.decode())})
            root = tmp_path / pair[0] / pair[1] / key[2]
            root.mkdir(parents=True)
            if pair[0] == "tables":
                _write(root / MAPPING, mapping.read_bytes())
            with monkeypatch.context() as patch:
                patch.chdir(root)
                try:
                    measured, execution = _runtime_measure(key, files, root, data, patch)
                except pytest.skip.Exception as exc:
                    pytest.fail(f"Missing reference for {key}: {exc}")
            saved = json.loads(files["validation.json"])
            assert all(rec["source_sha256"] == saved["source_sha256"] == old["source_sha256"] for rec in measured)
            actual = [case for result in measured for case in result["cases"]]
            replay = [_compare(meta, initial, live) for initial, live in zip(saved["cases"], actual, strict=True)]
            assert replay and execution["calls"] and execution["declaration"] == old["python_runtime"]
            rows.append(dict(old, replay=replay, execution=execution, superseded_by=updated))
        assert not archived
    roles = Counter(r["role"] for r in rows)
    assert len(rows) == len({r["identity"] for r in rows}) == 85 + 123 + 119 + 5
    assert roles == {"reader": 14, "computation": 307, "writer": 11}
    summary = dict(acceptance=False, platform=sys.platform, wheel_list_sha256=pin, runtime_sha256=SHA256,
                   mapping_sha256=digest(mapping), operators=len(rows), roles=roles,
                   comparisons=sum(len(r["replay"]) for r in rows),
                   executions=sum(len(r["execution"]["calls"]) for r in rows))
    assert summary["comparisons"] == 243 + 860 + 854 + 7
    report = validation.canonical(dict(summary, results=rows, scope="Independent references and declared runtime "
                                       "only. No old plan amended, no installation, capsule or release credit."))
    _write(Path(os.environ["OPERONSI_SUPERSEDED_OUT"]), report)
    receipt = dict(summary, sha256=sha256(report).hexdigest())
    record_property("superseded_science", validation.canonical(receipt).decode())
