"""Reconcile local comparison logic with independent 151673 results under docs/protocol/capsule-run.md."""

from itertools import combinations
import json
from math import comb
import os
from pathlib import Path

import pytest

from operonsi import analysis, analysis_trace
from operonsi.capsules import exchange
from test_spatial_factorial import CONDITIONS, _design, _hash, _write


@pytest.mark.skipif(not os.getenv("OPERONSI_TRACE_GRID_OUT"), reason="Needs both stored grids and paired comparisons")
def test_trace_matches_seventy_independent_pairs_without_importing_records(record_property):
    path = Path(os.environ["OPERONSI_TRACE_REFERENCE"])
    reference = json.loads(path.read_bytes())
    expected = _design()
    assert reference["baseline"] == expected["baseline"] and reference["input_sha256"] == expected["input_sha256"]
    snapshots = {}
    for index, trial in enumerate(expected["variants"]):
        platform = ("LINUX", "WINDOWS")[index % 2]
        root = Path(os.environ["OPERONSI_SPATIAL_" + platform]) / trial["case"]
        proof = json.loads((root / "proof.json").read_bytes())
        assert all(proof[k] == v for k, v in trial.items())
        assert proof["files"]["record.json"] == _hash(root / "record.json")
        assert proof["files"][exchange.NAME] == _hash(root / exchange.NAME)
        external = json.loads((root / "record.json").read_bytes())
        plan = json.loads(exchange.unpack((root / exchange.NAME).read_bytes()))
        graph, raw, operators = analysis.Workspace._verify_plan(proof["capsule"], plan, history=True)
        assert analysis._digest(raw) == expected["input_sha256"]
        assert analysis._digest(graph) == trial["revision"]
        record = analysis.Workspace._verify_record(proof["capsule"], proof["run"], graph, operators, external)
        assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
        assert record["run_id"] == reference["trials"][trial["case"]]["run"]
        snapshots[trial["rounds"], trial["seed"]] = analysis_trace.snapshot(graph, raw, operators, record)
    pairs = {}
    for ref in reference["paired"]:
        a, b = tuple(ref["a"]), tuple(ref["b"])
        assert (a, b) not in pairs and a < b
        report = analysis_trace.trace(snapshots[a], snapshots[b])
        expected_first = "domains" if a[0] == b[0] else "smooth"
        assert not report["raw_input_changes"]
        assert report["first_steps"] == [expected_first]
        assert report["changed_results"] == ["domains_csv"] and not report["result_match"]
        steps = {s["id"]: s for s in report["steps"]}
        for name in ("matrix", "labels", "depth", "lattice", "scale"):
            assert not steps[name]["ports"] and not steps[name]["upstream"]
        assert steps["write"]["upstream"] == steps["evaluate"]["upstream"] == ["domains.assignments"]
        assignment, = [p for p in steps["domains"]["ports"] if p["port"] == "assignments"]
        assert assignment["audit"]["row_key"] == "spot" and assignment["audit"]["cells"] == 3639
        assert not assignment["audit"]["metadata_changes"] and not assignment["audit"]["samples_reordered"]
        metric = assignment["audit"]["partition"]
        assert metric["adjusted_rand_index"] == pytest.approx(ref["ari"], abs=1e-12, rel=0)
        assert metric["changed_labels"] == ref["unaligned_difference"]
        cells = ref["contingency"]
        within = sum(comb(n, 2) for row in cells for n in row)
        pairs_a, pairs_b = (sum(comb(sum(row), 2) for row in array) for array in (cells, zip(*cells, strict=True)))
        assert metric["changed_pairs"] == pairs_a + pairs_b - 2 * within
        assert metric["total_pairs"] == comb(3639, 2)
        pairs[a, b] = dict(a=a, b=b, reference_ari=ref["ari"], changed_spots=ref["changed_after_alignment"],
                           comparison=report)
    assert pairs.keys() == {(a, b) for a, b in combinations(CONDITIONS, 2) if a[0] == b[0] or a[1] == b[1]}
    assert len(pairs) == 70
    out = Path(os.environ["OPERONSI_TRACE_GRID_OUT"])
    _write(out, dict(pairs=list(pairs.values()), reference_sha256=_hash(path), reference_methods=reference["methods"],
                     imported_records=0, additional_runs=0, acceptance=False))
    record_property("audit_pairs", json.dumps(dict(count=len(pairs), sha256=_hash(out))))
