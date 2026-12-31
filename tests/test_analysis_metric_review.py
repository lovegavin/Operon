"""Review archived steps for two valid graphs with the same final chart under docs/protocol/capsule-run.md."""

import csv
import hashlib
import io
import json
from xml.etree import ElementTree

import pytest

from test_analysis_surfaces import analysts, provisioned


CSV = "部门,实收,预算\nA,3,4\nA,5,\nB,4,3\nB,,5\n"
INTENT = "按部门统计实收，跳过空白，核对有效笔数与合计，绘制均值图。"


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _graph(column):
    return {
        "graph_id": "department_means",
        "inputs": {"csv": {"type": "text", "file": "departments.csv"}},
        "nodes": [
            {"id": "grouped", "operator": {"library_id": "tables", "library_version": "1.4.2", "operator_id": "table.group"},
             "inputs": {"csv": "input.csv"}, "params": {"group": "部门", "value": column}},
            {"id": "chart", "operator": {"library_id": "tables", "library_version": "1.4.2", "operator_id": "chart.bar"},
             "inputs": {"groups": "grouped.form"}, "params": {}},
        ],
        "outputs": {"figure": "chart.svg"},
    }


def _expected(column):
    rows = list(csv.DictReader(io.StringIO(CSV)))
    groups = []
    for department in ("A", "B"):
        values = [int(row[column]) for row in rows if row["部门"] == department and row[column]]
        groups.append(dict(group=department, count=len(values), sum=sum(values), mean=sum(values) / len(values)))
    return groups


@pytest.mark.usefixtures("provisioned")
def test_archived_steps_distinguish_metrics_with_identical_final_charts(analysts, record_property):
    alice, _ = analysts
    saved = alice.http("save", graph=_json(_graph("实收")))
    edited = alice.http("save", graph=_json(_graph("预算")), base_revision=saved["revision"])
    runs = []
    for revision in (saved["revision"], edited["revision"]):
        built = alice.cli("build", revision=revision, inputs=_json({"csv": CSV}))
        record = alice.http("run", capsule=built["capsule_id"])
        assert record["revision"] == revision and record["capsule_id"] == built["capsule_id"]
        runs.append(record)

    history = alice.mcp("list")
    assert [g["revision"] for g in history["graphs"] if g["current"]] == [edited["revision"]]
    for key in ("revision", "capsule_id", "run_id"):
        assert runs[0][key] != runs[1][key]

    # The reviewer uses only archived results and the revision identified by each run.
    evidence = []
    for original, column in zip(runs, ("实收", "预算"), strict=True):
        ids = dict(capsule=original["capsule_id"], run=original["run_id"])
        record = alice.mcp("result", **ids)
        assert record == original and record["status"] == "succeeded"
        graph = alice.mcp("show", revision=record["revision"])["graph"]
        assert graph == _graph(column) and _sha(_json(graph)) == record["revision"]
        for node, step in zip(graph["nodes"], record["steps"], strict=True):
            assert (step["id"], step["operator"], step["status"]) == (node["id"], node["operator"], "succeeded")
            for port, value in step["outputs"].items():
                assert step["port_sha256"][port] == _sha(_json(value))
            if step["id"] == "chart":
                assert step["outputs_sha256"] == _sha(_json(step["outputs"]))
            else:
                assert set(step["port_sha256"]) == {"groups", "form"}
        grouping, chart = record["steps"]
        assert grouping["outputs"] == {"groups": _expected(column)}
        svg = chart["outputs"]["svg"]
        assert record["result"] == {"figure": svg}
        root = ElementTree.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        assert root.findtext(ns + "title") == "各组均值"
        assert [bar.findtext(ns + "title") for bar in root.findall(ns + "g")] == ["A: 4", "B: 4"]
        export = alice.mcp("export", **ids, format="json")
        content = _json(record["result"])
        assert _sha(content) == record["result_sha256"]
        header = {k: record[k] for k in ("revision", "capsule_id", "run_id", "status", "result_sha256")}
        assert export == {**header, "files": {"outputs.json": {
            "content": content, "bytes": len(content.encode()), "sha256": _sha(content), "media_type": "application/json"}}}
        evidence.append(dict(graph=graph, record=record, export=export, svg_sha256=_sha(svg)))

    actual, budget = runs
    assert actual["steps"][1] == budget["steps"][1]
    assert actual["result_sha256"] == budget["result_sha256"]
    assert evidence[0]["export"]["files"] == evidence[1]["export"]["files"]
    first, second = (run["steps"][0] for run in runs)
    assert first["outputs_sha256"] != second["outputs_sha256"]
    for key in ("source_sha256", "metadata_sha256"):
        assert first[key] == second[key]
    delta = {a["group"]: {key: b[key] - a[key] for key in ("count", "sum", "mean")}
             for a, b in zip(first["outputs"]["groups"], second["outputs"]["groups"], strict=True)}
    assert delta == {"A": {"count": -1, "sum": -4, "mean": 0}, "B": {"count": 1, "sum": 4, "mean": 0}}
    assert alice.mcp("list") == history
    record_property("analysis_metric_review", _json(dict(
        synthetic=True, csv=CSV, intent=INTENT, expected_column="实收", runs=evidence,
        budget_minus_actual=delta, final_files_equal=True, history_unchanged=True,
        review="in-process MCP result, show and export", model_judgement=False, acceptance=False)))


@pytest.mark.usefixtures("provisioned")
def test_column_history_finds_the_frozen_metric_even_when_only_the_figure_is_final(analysts, record_property):
    alice, bob = analysts
    named = {}
    base = {}
    for column in ("实收", "预算"):
        saved = alice.http("save", graph=_json(_graph(column)), **base)
        base = {"base_revision": saved["revision"]}
        plan = alice.cli("build", revision=saved["revision"], inputs=_json({"csv": CSV}))
        named[column] = alice.http("run", capsule=plan["capsule_id"])
    standard = alice.cli("group", csv=CSV, group="部门", value="实收")
    before = alice.cli("list")

    def row(record):
        return {key: record[key] for key in ("capsule_id", "revision", "run_id", "status")}

    searches = {}
    for column, record in named.items():
        query = dict(group="部门", value=column)
        matches = [dict(row(record), matched_steps=["grouped"])]
        if column == "实收":
            matches.append(row(standard))
        expected = {**query, "matches": sorted(matches, key=lambda r: r["capsule_id"])}
        for read in (alice.cli, alice.http, alice.mcp):
            searches[column] = read("list", **query)
            assert searches[column] == expected
        assert bob.mcp("list", **query) == {**query, "matches": []}
        ids = dict(capsule=record["capsule_id"], run=record["run_id"])
        assert alice.mcp("result", **ids)["steps"][0]["outputs"]["groups"] == _expected(column)
        alice.mcp("export", **ids, error="unsupported_export")
        assert alice.mcp("export", **ids, format="json")["files"].keys() == {"outputs.json"}
    assert alice.cli("list") == before
    record_property("column_history", _json(dict(searches=searches, history=before, history_unchanged=True)))

    def damage(run):
        path, = (alice.root / "data/analysis").glob(f"*/capsules/*/runs/{run['run_id']}.json")
        path.write_bytes(b"{}")

    damage(named["预算"])
    assert alice.mcp("list", group="部门", value="实收") == searches["实收"]
    damage(named["实收"])
    assert alice.mcp("list", group="部门", value="实收") == {
        "group": "部门", "value": "实收", "matches": [row(standard)], "unavailable_count": 1}
