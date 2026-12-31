"""End-to-end statistical checks per docs/protocol/{operator-library,graph,capsule-run}.md."""

import csv
from io import StringIO
import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library, uninstall_library
from scripts import build_statistics_library as stats
from scripts.check_form_info import check_output
from test_official_form_formats import official, workspace
from test_statistics_adjustment_graph import (
    _build, graph as adjustment_graph, installed, resume_branches, source as adjustment_source,
    verify_adjustments, verify_output as verify_simple,
)
from test_statistics_exact_evidence import (
    ABS_TOL, DESIGN, IDS, PAIRS, REL_TOL, ROWS, SIDES, SIGNS, TABLE, _compare, params, reference,
)
from test_statistics_validation_evidence import METHODS


def counts(name):
    return (SIGNS, PAIRS) if name == "sign_test" else (TABLE, ROWS)


def source(name, rows=None, ids=IDS):
    labels, default = counts(name)
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["test_id", *labels, "batch"])
    for i, (key, row) in enumerate(zip(ids, default if rows is None else rows, strict=True)):
        writer.writerow([key, *row, "B" if i % 2 else "A"])
    return stream.getvalue()


def graph(name, side="two-sided", version=stats.LIBRARY["version"]):
    g = adjustment_graph(version)
    g["graph_id"] = name
    reader, *others = g["nodes"]
    reader["params"].update(columns=",".join(reversed(counts(name)[0])), representation="counts")
    binding = dict(library_id=stats.LIBRARY["name"], library_version=version,
                   operator_id="statistics." + name)
    test = dict(id=name, operator=binding, inputs={"form": "read_table.form"}, params=params(name, side))
    for node in others:
        if node["id"] in METHODS:
            node["inputs"]["form"] = name + ".form"
    g["nodes"] = [reader, test, *others]
    return g


def verify_output(record, name, side="two-sided", reverse=False, version=stats.LIBRARY["version"]):
    labels, rows = counts(name)
    ids = IDS[::-1] if reverse else IDS
    if reverse:
        rows = rows[::-1]
    assert record["status"] == "succeeded" and record["retain_forms"]
    g = graph(name, side, version)
    assert record["revision"] == analysis._digest(g)
    assert list(g["outputs"].keys()) == sorted(METHODS) and set(record["result"]) == set(METHODS)
    for node, step in zip(g["nodes"], record["steps"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["status"] == "succeeded" and step["outputs_sha256"] == analysis._digest(step["outputs"])
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
    out = {s["id"]: s["outputs"] for s in record["steps"]}
    assert len(out) == 10
    data = out["read_table"]["form"]
    annotations = dict(missing_code=None, test_id=ids, batch=["A", "B"] * 3)
    samples = {str(i): i for i in range(len(rows))}
    assert data == dict(dims=["sample", "feature"], data=[r[::-1] for r in rows],
                        labels=dict(sample=samples, feature={k: i for i, k in enumerate(reversed(labels))}),
                        info=dict(annotations, representation="counts"), axis_info={"sample": ["test_id", "batch"]})
    raw = out[name]["form"]
    column = name + "_p"
    check_output(raw)
    assert raw["dims"] == data["dims"] and raw["labels"] == dict(sample=samples, feature={column: 0})
    assert raw["info"] == dict(annotations, representation="pvalue") and raw["axis_info"] == data["axis_info"]
    assert out[name]["summary"] == dict(test=name, design=DESIGN[name], alternative=side, tests=len(rows),
                                         count_columns=labels, p_value_column=column)
    refs = [reference(name, row, side) for row in rows]
    expected = [v for _, v in refs]
    observed = [p for p, in raw["data"]]
    absolute, relative = _compare(expected, observed)
    checks = verify_adjustments(record, out, raw, expected, ids, column, ABS_TOL)
    assert all(item["max_relative"] <= REL_TOL for item in checks.values())
    checks[name] = dict(reference=refs[0][0], method=side, test_ids=ids, expected=expected, observed=observed,
                        tolerance=ABS_TOL, max_abs=absolute, max_relative=relative)
    for item in checks.values():
        item["relative_tolerance"] = REL_TOL
    return checks


CASES = [(name, side) for name in sorted(DESIGN) for side in (SIDES[:1] if name == "mcnemar" else SIDES)]


@pytest.mark.parametrize("name,side", CASES)
def test_frozen_counts_to_four_corrected_files(installed, name, side, record_property):
    pytest.importorskip("statsmodels")
    pytest.importorskip("pandas")
    ws = installed
    g = graph(name, side)
    cap = _build(ws, g, source(name))
    plan = json.loads((ws.capsules / cap / "plan.json").read_bytes())
    saved, _, operators = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == g and len(operators) == 7
    assert len([path for path in plan["files"] if path.endswith("/validation.json")]) == 7
    for key, pair in operators.items():
        folder = frozen._operator_dir(key)
        validation.check(key, pair, plan["files"][folder + "/validation.json"].encode())
        if key[0] == stats.LIBRARY["name"]:
            assert key[1] == stats.LIBRARY["version"] and pair[1].encode() == stats.source(key[-1].split(".")[1])
        if key[-1] == "statistics." + name:
            text = plan["files"][folder + "/operator.md"]
            assert all(term in text for term in (DESIGN[name], "info.representation", "sample_key", "1000"))
    first = ws.run(cap, retain_forms=True)
    checks = verify_output(first, name, side)
    other = _build(ws, g, source(name, counts(name)[1][::-1], IDS[::-1]))
    reverse = ws.run(other, retain_forms=True)
    reversed_checks = verify_output(reverse, name, side, True)
    for key in checks:
        assert checks[key]["observed"] == reversed_checks[key]["observed"][::-1]
    assert first["run_id"] != reverse["run_id"] and ws.result(cap, first["run_id"]) == first
    record_property("exact_graph", json.dumps(dict(initial=first["run_id"], reordered=reverse["run_id"],
                    counts=counts(name)[1], checks=checks, reversed_checks=reversed_checks), allow_nan=False))


@pytest.mark.parametrize("name", sorted(DESIGN))
@pytest.mark.parametrize("fault", ["missing", "negative", "fraction", "unknown", "design", "empty", "duplicate",
                                   "repeated", "too_many"])
def test_stop_at_first_unsuitable_step(installed, name, fault, record_property):
    g = graph(name)
    rows, labels = [r[:] for r in counts(name)[1]], IDS.copy()
    reader, test, _, second = g["nodes"][:4]
    if fault in {"missing", "negative", "fraction", "too_many"}:
        rows[0][0] = {"missing": None, "negative": -1, "fraction": 2.25, "too_many": 1000}[fault]
    elif fault == "unknown":
        reader["params"].pop("representation")
    elif fault == "design":
        test["params"]["design"] = "paired_binary" if name == "fisher_exact" else "independent"
    elif fault == "empty":
        rows[0] = {"mcnemar": [1, 0, 0, 1], "fisher_exact": [0, 0, 2, 3], "sign_test": [0, 0, 1]}[name]
    elif fault == "duplicate":
        labels[1] = labels[0]
    else:
        second["inputs"]["form"] = "bh_adjust.form"
    cap = _build(installed, g, source(name, rows, labels))
    with pytest.raises(analysis.AnalysisError) as exc:
        installed.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    run = exc.value.details["run_id"]
    row = installed.result(cap, run, include_failed=True)["record"]
    expected = "read_table" if fault in {"negative", "fraction"} else ("bonferroni" if fault == "repeated" else name)
    assert row["steps"][-1]["id"] == expected and row["steps"][-1]["status"] == "failed"
    assert row["status"] == "failed" and "result" not in row and "file_sha256" not in row
    assert not any(s["id"].startswith("write_") for s in row["steps"])
    record_property("exact_rejected", json.dumps(dict(fault=fault, name=name, record=row)))


def test_same_name_different_library_versions(workspace, tmp_path, record_property):
    pytest.importorskip("pandas")
    pytest.importorskip("statsmodels")
    ws = workspace
    cap, records, before = {}, {}, {}
    for version in ("1.0.0", "1.1.0"):
        install_library(ws.data, stats.build(tmp_path / "statistics", version=version))
        cap[version] = _build(ws, adjustment_graph(version), adjustment_source())
        before[version] = (ws.capsules / cap[version] / "plan.json").read_bytes()
        records[version] = ws.run(cap[version], retain_forms=True)
        verify_simple(records[version])
    old, new = records.values()
    assert old["revision"] != new["revision"] and old["capsule_id"] != new["capsule_id"]
    assert old["result"] == new["result"]
    assert _build(ws, adjustment_graph("1.0.0"), adjustment_source()) == cap["1.0.0"]
    uninstall_library(ws.data, stats.LIBRARY["name"], "1.0.0")
    with pytest.raises(analysis.AnalysisError) as exc:
        ws.build(old["revision"], json.dumps({"source": adjustment_source()}))
    assert exc.value.code == "build_failed"
    assert _build(ws, adjustment_graph("1.1.0"), adjustment_source()) == cap["1.1.0"]
    replay = ws.run(cap["1.0.0"], retain_forms=True)
    assert replay == dict(old, run_id=replay["run_id"]) and replay["run_id"] != old["run_id"]
    for v, cid in cap.items():
        assert (ws.capsules / cid / "plan.json").read_bytes() == before[v]
        assert ws.result(cid, records[v]["run_id"]) == records[v]
    record_property("exact_versions", json.dumps(dict(old=old["run_id"], new=new["run_id"],
                    replay=replay["run_id"], capsules=cap, revisions=[old["revision"], new["revision"]])))


def test_resume_preserves_fanout(installed, monkeypatch, record_property):
    cap = _build(installed, graph("fisher_exact"), source("fisher_exact"))
    resume_branches(installed, cap, (2, 3, 6, 8), monkeypatch, record_property, "exact_resume")
