"""Local read-only difference attribution under docs/protocol/{graph,capsule-run}.md."""

from copy import deepcopy
from itertools import product
import json
import sys

import pytest

from operonsi import analysis, mcp_server
from operonsi.accounts import Accounts
from operonsi.analysis_trace import _audit, _partition
from test_analysis_metric_review import CSV, _graph as metric
from test_analysis_named_outputs import _json, _node
from test_analysis_surfaces import analysts, provisioned


def _run(client, g, raw, *, audit=True):
    revision = client.http("save", graph=_json(g))["revision"]
    cap = client.http("build", revision=revision, inputs=_json(raw))["capsule_id"]
    return client.http("run", capsule=cap, retain_forms=audit)


def _ids(base, selected):
    return dict(base_capsule=base["capsule_id"], base_run=base["run_id"],
                capsule=selected["capsule_id"], run=selected["run_id"])


def _branches():
    graph = metric("实收")
    graph["inputs"]["separate"] = {"type": "text", "file": "second.csv"}
    graph["nodes"].extend([
        _node("control", "table.group", {"csv": "input.separate"}, group="部门", value="预算"),
        _node("report", "report.summary", {"groups": "control.form"}),
    ])
    graph["outputs"]["report"] = "report.report"
    return graph


def _step(report, name):
    return next(step for step in report["steps"] if step["id"] == name)


def _form_delta(report):
    return next(p for p in _step(report, "grouped")["ports"] if p["port"] == "form")["audit"]


@pytest.mark.usefixtures("provisioned")
def test_verified_branch_trace_across_surfaces_and_scopes(analysts, tmp_path, record_property):
    alice, bob = analysts
    g = _branches()
    raw = {"csv": CSV, "separate": CSV}
    base = _run(alice, g, raw)
    edit = deepcopy(g)
    edit["nodes"][0]["params"]["value"] = "预算"
    adjusted = _run(alice, edit, raw)
    change = _run(alice, g, dict(raw, csv=CSV.replace("A,3,4", "A,9,4")))
    ordinary = _run(alice, g, raw, audit=False)
    independent = _run(alice, g, dict(raw, separate=CSV.replace("B,4,3", "B,4,6")))
    both = _run(alice, g, {k: CSV.replace("A,3,4", "A,9,6") for k in raw})
    before = alice.http("list")
    same_bytes = _run(bob, g, raw)
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    for missing in ("analysis.result", "analysis.preview", "analysis.show", None):
        scopes = {"analysis.trace", "analysis.result", "analysis.preview", "analysis.show"}
        scopes.discard(missing)
        key = accounts.issue_mcp_key("alice", scope=",".join(sorted(scopes)))["key"]
        visible = {t.command.id for t in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
        assert ("analysis.trace" in visible) == (missing is None)
        if missing:
            denied = mcp_server.dispatch_tool(tmp_path, key, "analysis.trace", _ids(base, adjusted))
            assert denied["error"]["code"] == "scope_denied"
        else:
            alice.server = mcp_server.build_server(tmp_path, key)
    cases = {}
    for title, other, first, results in (
            ("parameter", adjusted, ["grouped"], []),
            ("raw", change, ["grouped"], ["figure"]),
            ("separate", independent, ["control"], ["report"]),
            ("both", both, ["control", "grouped"], ["figure", "report"]),
            ("ordinary", ordinary, [], [])):
        ids = _ids(base, other)
        report = alice.mcp("trace", **ids)
        assert alice.cli("trace", **ids) == alice.http("trace", **ids) == report
        assert report["first_steps"] == first
        assert report["changed_results"] == results and report["result_match"] == (not results)
        assert report["base"]["result_sha256"] == base["result_sha256"]
        assert report["selected"]["result_sha256"] == other["result_sha256"]
        assert CSV not in str(report)
        for step in report["steps"]:
            assert not step["binding_changed"] and step["presence"] == "both"
            if step["id"] in ("report", "control") and "control" not in first:
                assert not step["ports"] and not step["upstream"] and not step["raw_inputs"]
        cases[title] = report

    assert cases["parameter"]["changes"] == [
        dict(kind="parameter", node="grouped", key="value", before="实收", after="预算")]
    assert not cases["parameter"]["raw_input_changes"]
    assert _step(cases["parameter"], "chart")["upstream"] == ["grouped.form"]
    assert not _step(cases["parameter"], "chart")["ports"]
    assert not cases["raw"]["changes"] and cases["raw"]["raw_input_changes"] == ["csv"]
    assert _step(cases["raw"], "grouped")["raw_inputs"] == ["csv"]
    delta = _form_delta(cases["raw"])
    assert delta["state"] == "aligned" and delta["row_key"] == "sample_label"
    assert delta["different_values"] == 2 and delta["max_abs"] == 6 and delta["max_relative_nonzero_base"] == .75
    assert _form_delta(alice.http("trace", **_ids(ordinary, change))) == {"state": "not_retained"}
    assert not cases["ordinary"]["selected"]["retain_forms"]
    assert all(not s["ports"] for s in cases["ordinary"]["steps"])
    for read in (alice.cli, alice.http, alice.mcp):
        unavailable = read("trace", **_ids(base, change), sample_key="未提供的标识")
        assert unavailable["sample_key"] == "未提供的标识"
        assert _form_delta(unavailable) == {"state": "unaligned", "annotation": "未提供的标识"}
    assert alice.http("list") == before
    for read in (alice.cli, alice.http, alice.mcp):
        read("trace", **_ids(same_bytes, base), error="not_found")
        read("trace", **_ids(base, base), error="invalid_argument")
    record_property("branch_differences", json.dumps(cases, ensure_ascii=False))
    source, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/" + base["run_id"] + ".json")
    source.write_bytes(b"{}")
    alice.http("trace", **_ids(base, adjusted), error="integrity_error")


@pytest.mark.usefixtures("provisioned")
def test_trace_detects_new_deleted_and_rewired_steps(analysts):
    alice, _ = analysts
    graph = _branches()
    base = _run(alice, metric("实收"), {"csv": CSV})
    extra = _run(alice, graph, {"csv": CSV, "separate": CSV})
    for a, b, status in ((base, extra, "added"), (extra, base, "removed")):
        changes = alice.cli("trace", **_ids(a, b))
        assert changes["raw_input_changes"] == ["separate"] and changes["changed_results"] == ["report"]
        assert changes["first_steps"] == ["control"]
        assert _step(changes, "control")["presence"] == status
        assert _step(changes, "report")["upstream"] == ["control.form"]
    graph["nodes"][3]["inputs"] = {"groups": "grouped.form"}
    other = _run(alice, graph, {"csv": CSV, "separate": CSV})
    result = alice.cli("trace", **_ids(extra, other))
    assert result["first_steps"] == ["report"] and not result["raw_input_changes"]
    assert result["changes"] == [dict(kind="connection", node="report", key="groups",
                                      before="control.form", after="grouped.form")]


def _assignment(spots, clusters):
    return dict(dims=["sample", "feature"], data=[[n] for n in clusters],
                labels={"sample": {str(i): i for i in range(len(spots))}, "feature": {"cluster": 0}},
                info=dict(spot=list(spots), missing_code=None, x=[ord(s) for s in spots]), axis_info={"sample": ["spot", "x"]})


def test_spot_alignment_separates_order_relabeling_and_changed_membership():
    base = _assignment("abcd", [0, 0, 1, 1])
    for spots, groups, labels, pairs, ari in (
            ("dbac", [1, 0, 0, 1], 0, 0, 1),
            ("abcd", [1, 1, 0, 0], 4, 0, 1),
            ("dcba", [0, 0, 1, 1], 4, 0, 1),
            ("abcd", [0, 1, 0, 1], 2, 4, -.5)):
        result = _audit(base, _assignment(spots, groups), partition=True)
        assert result["partition"] == dict(adjusted_rand_index=ari, changed_pairs=pairs,
                                           total_pairs=6, changed_labels=labels)
        assert result["samples_reordered"] == (spots != "abcd") and not result["metadata_changes"]
    damaged = _assignment("abcc", [0, 0, 1, 1])
    assert _audit(base, damaged, partition=True)["state"] == "unaligned"
    assert _audit(base, _assignment("abce", [0, 0, 1, 1]), partition=True)["state"] == "different_axes"
    changed = _assignment("abcd", [None, 0, 1, 1])
    changed["info"]["x"][0] = 0
    report = _audit(base, changed)
    assert report["missingness_changes"] == 1 and report["metadata_changes"] == ["x"]
    left, right = _assignment("ab", [10**250, -1.7e308]), _assignment("ab", [10**250 + 1, 1.7e308])
    report = _audit(left, right)
    assert report["different_values"] == 2 and int(report["max_abs"]) > 10**308
    json.dumps(report, allow_nan=False)


def test_sample_annotation_is_explicit_and_survives_axis_reversal():
    first = dict(dims=["sample", "feature"], labels={"sample": {"0": 0, "1": 1}, "feature": {"a": 0, "b": 1}},
                 data=[[1, None], [2, 4]], info=dict(ID=["01", "1"], missing_code=None, unit=["m", "s"]),
                 axis_info={"sample": ["ID"], "feature": ["unit"]})
    second = dict(first, dims=["feature", "sample"], data=[[4, None], [2, 1]],
                  labels={"sample": first["labels"]["sample"], "feature": {"b": 0, "a": 1}},
                  info=dict(ID=["1", "01"], missing_code=None, unit=["s", "m"]))
    assert _audit(first, second)["missingness_changes"] == 2
    detail = _audit(first, second, sample_key="ID")
    assert detail["transposed"] and detail["samples_reordered"] and detail["features_reordered"]
    assert detail["row_key"] == "annotation" and detail["annotation"] == "ID"
    assert not detail["metadata_changes"] and detail["compared"] == 3 and detail["different_values"] == 0
    for ids in (["1", "1"], [" ", "01"], [1, 2], [None, "1"]):
        invalid = dict(second, info=dict(second["info"], ID=ids))
        assert _audit(first, invalid, sample_key="ID")["state"] == "unaligned"
    assert _audit(first, second, sample_key="id")["state"] == "unaligned"
    spatial = _assignment("abc", [1, 2, 3])
    assert _audit(spatial, spatial, sample_key="ID")["row_key"] == "spot"


def test_partition_counts_against_independent_ari():
    ari = pytest.importorskip("sklearn.metrics").adjusted_rand_score
    for a, b in product(((0, 0, 0, 0), (0, 1, 2, 3), (1, 0, 1, 0), (8, 8, 5, 7)), repeat=2):
        actual = _partition(a, b)
        assert actual["adjusted_rand_index"] == pytest.approx(ari(a, b), abs=1e-14)
        assert actual["changed_pairs"] == sum(
            (a[i] == a[j]) != (b[i] == b[j]) for i in range(len(a)) for j in range(i + 1, len(a)))


@pytest.mark.parametrize("left,right", [
    (0, 2**53 - 1), (0, 2**53), (1, 2**53 + 2), (-2**53, 1),
    (2**53, 2**53 + 1), (1.0, 10**60 + 2), (10**250 + 2, 1.0),
    (0, 2**1000 + 1), (2**1000 + 1, 0), (-10**308, 10**308),
    (1, int(sys.float_info.max)), (-1, int(sys.float_info.max)),
], ids=["safe", "boundary", "above", "opposite-signs", "neighbors", "large-right", "large-left",
        "wide-right", "wide-left", "overflow", "below-limit", "one-over-limit"])
def test_exact_whole_differences_survive_json(left, right, record_property):
    audit = _audit(_assignment("a", [left]), _assignment("a", [right]))
    actual = json.loads(json.dumps(audit, allow_nan=False))
    expected = abs(int(right) - int(left))
    record_property("whole_difference", _json(dict(before=left, after=right, expected=expected, audit=actual)))
    assert actual["different_values"] == 1
    encoded = str(expected) if expected > sys.float_info.max else expected
    assert actual["max_abs"] == encoded
    if 2**53 <= expected <= sys.float_info.max:
        assert type(actual["max_abs"]) is int
    if not left:
        assert actual["max_relative_nonzero_base"] is None
    elif abs(left) == 1:
        assert actual["max_relative_nonzero_base"] == encoded
    else:
        assert actual["max_relative_nonzero_base"] == expected / abs(int(left))


@pytest.mark.usefixtures("provisioned")
def test_trace_large_whole_differences_across_interfaces(analysts, record_property):
    alice, _ = analysts
    graph = metric("实收")
    graph["nodes"] = graph["nodes"][:1]
    graph["outputs"] = {}
    numbers = (1, 2**53 + 2, 10**60 + 2)
    runs = [_run(alice, graph, {"csv": f"部门,实收\nA,{value}\n"}) for value in numbers]
    original = alice.http("list")
    reports = []
    for a, b in ((0, 1), (0, 2), (2, 1), (1, 0)):
        args = _ids(runs[a], runs[b])
        reports_by_interface = [read("trace", **args) for read in (alice.cli, alice.http, alice.mcp)]
        report, http, mcp = reports_by_interface
        assert _json(report) == _json(http) == _json(mcp)
        assert report["first_steps"] == ["grouped"] and report["raw_input_changes"] == ["csv"]
        assert report["result_match"] and not report["changed_results"]
        audit = _form_delta(report)
        expected = abs(numbers[b] - numbers[a])
        assert audit["different_values"] == 2 and audit["max_abs"] == expected
        relative = expected if numbers[a] == 1 else expected / numbers[a]
        assert audit["max_relative_nonzero_base"] == relative
        reports.append(dict(args=args, expected=expected, relative=relative, report=report))
    assert alice.http("list") == original
    record_property("trace_integer_interfaces", _json(dict(inputs=numbers, records=runs,
                                                          interfaces=["CLI", "HTTP", "MCP"], reports=reports)))
