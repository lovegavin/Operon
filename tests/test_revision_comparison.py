"""Read-only comparisons of saved revisions under docs/protocol/graph.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi import analysis
from test_analysis_surfaces import analysts
from test_spatial_factorial import _base, _case, CONDITIONS


def _expected_changes(before, rounds, seed):
    expected = [dict(kind="parameter", node="domains", key="seed", before=42, after=seed)]
    if rounds:
        expected.append(dict(kind="parameter", node="smooth", key="rounds", before=4, after=rounds))
    else:
        smooth = next(n for n in before["nodes"] if n["id"] == "smooth")
        expected = [dict(kind="operator", key="smooth", before=smooth["operator"]), *expected,
                    dict(kind="connection", key="form", node="domains", before="smooth.form", after="scale.form"),
                    dict(kind="parameter", key="rounds", node="smooth", before=4),
                    dict(kind="connection", key="form", node="smooth", before="scale.form"),
                    dict(kind="connection", key="graph", node="smooth", before="lattice.graph")]
    return expected


def test_all_spatial_variables_and_no_hidden_control_changes(record_property):
    before = _base()
    results = []
    for rounds, seed in CONDITIONS:
        selected = _case(rounds, seed)
        changes = analysis._revision_changes(before, selected)
        assert changes == _expected_changes(before, rounds, seed)
        results.append(dict(revision=analysis._digest(selected), changes=changes))
    record_property("spatial_revision_changes", json.dumps({"base_revision": analysis._digest(before), "cases": results}))


def test_revision_comparison_preserves_number_tokens_node_bindings_and_missing_fields():
    before = _case(2, 1)
    node = before["nodes"][1]
    node["params"] = {"limit": 10**320, "flag": False, "value": 5.0, "zero": -0.0, "old": 0}
    selected = deepcopy(before)
    selected["nodes"].reverse()
    assert analysis._revision_changes(before, selected) == []
    other = next(n for n in selected["nodes"] if n["id"] == node["id"])
    other["params"] = {"limit": 10**320 + 1, "flag": 0, "value": 5, "zero": 0.0, "new": 0}
    other["operator"]["library_version"] = "3.0.0"
    changes = analysis._revision_changes(before, selected)
    assert changes[0] == dict(kind="operator", key=node["id"], before=node["operator"], after=other["operator"])
    assert [p["key"] for p in changes[1:]] == ["flag", "limit", "new", "old", "value", "zero"]
    assert "before" not in changes[3] and "after" not in changes[4]
    for diff in changes[1:]:
        assert diff["kind"] == "parameter" and diff["node"] == node["id"]
        for field, original in (("before", node), ("after", other)):
            if field in diff:
                assert analysis._encode(diff[field]) == analysis._encode(original["params"][diff["key"]])


def test_account_revision_comparison_across_surfaces(analysts, record_property):
    alice, bob = analysts
    original = alice.http("discover")["example"]["graph"]
    selected = deepcopy(original)
    selected.pop("name")
    selected["inputs"] = {"local": {"type": "text", "file": "changed.csv"}}
    reader = next(n for n in selected["nodes"] if n["id"] == "grouped")
    reader["inputs"]["csv"] = "input.local"
    reader["params"]["value"] = "revenue"
    selected["outputs"]["renamed"] = selected["outputs"].pop("chart")
    first = alice.cli("save", graph=json.dumps(original), create_only=True)
    second = alice.http("save", graph=json.dumps(selected), base_revision=first["revision"])
    params = dict(base_revision=first["revision"], revision=second["revision"])
    changes = [
        dict(kind="graph", key="name", before=original["name"]),
        dict(kind="input", key="csv", before=original["inputs"]["csv"]),
        dict(kind="input", key="local", after=selected["inputs"]["local"]),
        dict(kind="parameter", node="grouped", key="value", before="value", after="revenue"),
        dict(kind="connection", node="grouped", key="csv", before="input.csv", after="input.local"),
        dict(kind="output", key="chart", before="chart.svg"),
        dict(kind="output", key="renamed", after="chart.svg"),
    ]
    previous = alice.http("list")
    assert bob.cli("save", graph=json.dumps(selected)) == second
    for query, forbidden in [(alice.cli, bob.cli), (alice.http, bob.http), (alice.mcp, bob.mcp)]:
        assert query("show", **params) == dict(second, base_revision=first["revision"], changes=changes)
        assert query("show", revision=first["revision"]) == first
        assert query("show", revision=first["revision"], base_revision=first["revision"])["changes"] == []
        forbidden("show", **params, error="not_found")
        query("show", revision=second["revision"], base_revision="invalid", error="invalid_argument")
    assert alice.cli("list") == previous
    assert not previous["capsules"]
    record_property("revision_comparison", json.dumps(dict(params, changes=changes)))


def test_invalid_baseline_digest_blocks_review(tmp_path):
    ws = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    graph = analysis.discover()["example"]["graph"]
    lower = ws.save(json.dumps(graph))
    upper = ws.save(json.dumps(dict(graph, name="Revised")))
    (ws.graphs / (lower["revision"] + ".json")).write_bytes(analysis._encode(upper["graph"]))
    with pytest.raises(analysis.AnalysisError, match="digest mismatch"):
        ws.show(upper["revision"], base_revision=lower["revision"])
    assert ws.show(upper["revision"]) == upper


@pytest.mark.skipif(not os.getenv("OPERONSI_GRID_REVIEW_OUT"), reason="Needs both frozen spatial series")
def test_compare_saved_revisions_with_frozen_grid(analysts, tmp_path, record_property):
    from operonsi.capsules import exchange
    from operonsi.libraries import install_library
    from test_delivered_operator_inventory import _wheels
    from test_spatial_factorial import _changes, _design, _hash, _inputs, _verify, _write

    alice, _ = analysts
    for wheel in _wheels(tmp_path):
        if wheel.name.startswith("operonsi_library-"):
            install_library(tmp_path / "data", wheel)
    design, raw = _design(), _inputs()
    baseline = alice.http("save", graph=json.dumps(_base()), create_only=True)["revision"]
    assert baseline == design["baseline"]
    previous = baseline
    cases = []
    for index, expected in enumerate(design["variants"]):
        platform = ("LINUX", "WINDOWS")[index % 2]
        folder = Path(os.environ["OPERONSI_SPATIAL_" + platform]) / expected["case"]
        proof = json.loads((folder / "proof.json").read_bytes())
        assert all(proof[k] == v for k, v in expected.items())
        assert proof["package"]["platform"] == ("linux", "win32")[index % 2]
        assert proof["files"] == {name: _hash(folder / name)
                                  for name in ("record.json", "result.csv", exchange.NAME, "spatial_domains.opgraph")}
        record = json.loads((folder / "record.json").read_bytes())["record"]
        assert record["run_id"] == proof["run"] and record["capsule_id"] == proof["capsule"]
        plan = json.loads(exchange.unpack((folder / exchange.NAME).read_bytes()))
        frozen = json.loads(plan["files"]["graph.json"])
        _verify(record, frozen, raw, folder)
        assert _changes(frozen, proof["rounds"], proof["seed"]) == expected["changes"]
        saved = alice.mcp("save", graph=plan["files"]["graph.json"], base_revision=previous)
        assert saved["revision"] == expected["revision"] == record["revision"]
        previous = saved["revision"]
        cases.append(dict(case=proof["case"], source=platform, capsule=proof["capsule"], run=proof["run"],
                          revision=previous, archive_sha256=proof["files"][exchange.NAME],
                          record_sha256=proof["files"]["record.json"], rounds=proof["rounds"], seed=proof["seed"]))
    original = alice.http("list")
    assert len(original["graphs"]) == 21 and not original["capsules"]
    for row in cases:
        query = dict(revision=row["revision"], base_revision=baseline)
        review = alice.mcp("show", **query)
        assert review == alice.cli("show", **query) == alice.http("show", **query)
        assert review["revision"] == row["revision"] and review["base_revision"] == baseline
        assert analysis._digest(review["graph"]) == row["revision"]
        assert review["changes"] == _expected_changes(_base(), row["rounds"], row["seed"])
        row.update(changes=review["changes"], unexpected=[])
    assert alice.http("list") == original
    output = dict(baseline=baseline, input_sha256=design["input_sha256"], cases=cases,
                  surfaces=["cli", "http", "mcp"], researcher_review=None,
                  retrospective=True, acceptance=False)
    _write(Path(os.environ["OPERONSI_GRID_REVIEW_OUT"]), output)
    record_property("grid_review", json.dumps(output, ensure_ascii=False))
