"""Check count graphs, independent references and CSV round trips under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library, uninstall_library
from scripts import build_statistics_library as stats
from test_analysis_surfaces import analysts
from test_official_form_formats import official, workspace
from test_statistics_adjustment_graph import _build, graph as family, installed, verify_adjustments
from test_statistics_contingency_evidence import METHODS, ROWS, TOLERANCE, parameters, reference, verify
from test_statistics_exact_evidence import IDS, REL_TOL, TABLE
from test_statistics_exact_graph import source as count_source


def source(rows=ROWS, ids=IDS):
    return count_source("fisher_exact", rows, ids)


def graph(name, version=stats.LIBRARY["version"], correction=False):
    assert name in METHODS and name in stats.MEMBERS[version]
    g = family(version)
    g["graph_id"] = name
    reader, *rest = g["nodes"]
    reader["params"].update(columns=",".join(reversed(TABLE)), representation="counts")
    binding = dict(library_id="operonsi-statistics", library_version=version, operator_id="statistics." + name)
    test = dict(id=name, operator=binding, inputs={"form": "read_table.form"}, params=parameters(name, correction))
    for node in rest:
        if node["id"] in stats.ADJUSTMENTS:
            node["inputs"]["form"] = name + ".form"
    g["nodes"] = [reader, test, *rest]
    return g


def verify_output(record, name, version=stats.LIBRARY["version"], correction=False, reverse=False):
    g = graph(name, version, correction)
    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert record["revision"] == analysis._digest(g)
    assert set(record["result"]) == set(g["outputs"]) == set(stats.ADJUSTMENTS)
    assert record["result_sha256"] == analysis._digest(record["result"])
    assert record["file_sha256"] == {k: sha256(v.encode()).hexdigest() for k, v in record["result"].items()}
    out = {}
    for node, step in zip(g["nodes"], record["steps"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["status"] == "succeeded" and step["outputs_sha256"] == analysis._digest(step["outputs"])
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
        out[step["id"]] = step["outputs"]
    assert len(out) == 10
    ids, rows = (IDS[::-1], ROWS[::-1]) if reverse else (IDS, ROWS)
    data = out["read_table"]["form"]
    assert data == dict(dims=["sample", "feature"], data=[row[::-1] for row in rows],
                        labels=dict(sample={str(i): i for i in range(len(ids))},
                                    feature={k: i for i, k in enumerate(reversed(TABLE))}),
                        info=dict(missing_code=None, test_id=ids, batch=["A", "B"] * 3, representation="counts"),
                        axis_info={"sample": ["test_id", "batch"]})
    p = parameters(name, correction)
    ref, settings, expected = reference(name, rows, p)
    observed, error = verify(name, out[name], data, p, expected)
    raw = out[name]["form"]
    checks = verify_adjustments(record, out, raw, [row[1] for row in expected], ids, name + "_p", TOLERANCE)
    assert all(r["max_relative"] <= REL_TOL for r in checks.values())
    checks[name] = dict(reference=ref, settings=settings, test_ids=ids, expected=expected, observed=observed,
                        max_abs=error, tolerance=TOLERANCE, sparse=out[name]["summary"]["expected_below_five"])
    return checks


@pytest.mark.parametrize("name,correction", [("chi_square", False), ("chi_square", True), ("g_test", False)])
def test_contingency_frozen_graph(installed, name, correction, record_property):
    ws = installed
    g = graph(name, correction=correction)
    cap = _build(ws, g, source())
    path = ws.capsules / cap / "plan.json"
    before = path.read_bytes()
    plan = json.loads(before)
    saved, _, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == g and len(ops) == 7
    assert len([k for k in plan["files"] if k.endswith("/validation.json")]) == 7
    for key, pair in ops.items():
        folder = frozen._operator_dir(key)
        validation.check(key, pair, plan["files"][folder + "/validation.json"].encode())
        if key[2] == "statistics." + name:
            assert pair[1].encode() == stats.source(name)
            text = plan["files"][folder + "/operator.md"]
            assert all(s in text for s in ("independent", "1000", "info.representation=counts", "expected cell below five"))
    first = ws.run(cap, retain_forms=True)
    checks = verify_output(first, name, correction=correction)
    other = _build(ws, g, source(ROWS[::-1], IDS[::-1]))
    second = ws.run(other, retain_forms=True)
    reordered = verify_output(second, name, correction=correction, reverse=True)
    for k in checks:
        assert checks[k]["observed"] == reordered[k]["observed"][::-1]
    uninstall_library(ws.data, stats.LIBRARY["name"], stats.LIBRARY["version"])
    again = ws.run(cap, retain_forms=True)
    assert again == dict(first, run_id=again["run_id"])
    assert len({r["run_id"] for r in (first, second, again)}) == 3 and path.read_bytes() == before
    assert ws.result(cap, first["run_id"]) == first
    record_property("contingency_graph", json.dumps(dict(name=name, capsule=cap, correction=correction,
                    runs=[r["run_id"] for r in (first, second, again)], plan_sha256=sha256(before).hexdigest(),
                    checks=checks, reversed_checks=reordered), allow_nan=False))


@pytest.mark.parametrize("name", sorted(METHODS))
@pytest.mark.parametrize("fault", ["blank", "fraction", "near_integer", "margin", "duplicate", "design", "unknown"])
def test_failed_count_graph_keeps_no_partial_results(installed, name, fault, record_property):
    rows, ids = [row[:] for row in ROWS], IDS.copy()
    g = graph(name)
    reader, test = g["nodes"][:2]
    if fault in ("blank", "fraction", "near_integer"):
        rows[1][0] = {"blank": "", "fraction": "11.75", "near_integer": "11.0000000000000001"}[fault]
    elif fault == "margin":
        rows[-1] = [0, 0, 3, 4]
    elif fault == "duplicate":
        ids[-1] = ids[0]
    elif fault == "design":
        test["params"]["design"] = "paired_binary"
    else:
        reader["params"].pop("representation")
    cap = _build(installed, g, source(rows, ids))
    with pytest.raises(analysis.AnalysisError) as exc:
        installed.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    run = exc.value.details["run_id"]
    record = installed.result(cap, run, include_failed=True)["record"]
    last = "read_table" if fault in ("fraction", "near_integer") else name
    assert record["steps"][-1]["id"] == last and record["steps"][-1]["status"] == "failed"
    assert record["status"] == "failed" and not {"result", "file_sha256"} & record.keys()
    assert not any(s["id"].startswith("write_") for s in record["steps"])
    record_property("contingency_failure", json.dumps(dict(name=name, fault=fault, record=record), allow_nan=False))


@pytest.mark.parametrize("name", sorted(METHODS))
def test_contingency_cli_http_mcp(analysts, tmp_path, official, name, record_property):
    alice, _ = analysts
    for wheel in (official[0], stats.build(tmp_path / "statistics")):
        install_library(tmp_path / "data", wheel)
    g = graph(name)
    rev = alice.mcp("save", graph=json.dumps(g))["revision"]
    cap = alice.http("build", revision=rev, inputs=json.dumps({"source": source()}))["capsule_id"]
    records = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=cap, retain_forms=True)
        assert row == alice.http("result", capsule=cap, run=row["run_id"])
        records[call.__name__] = row
    assert len({r["run_id"] for r in records.values()}) == 3
    for row in records.values():
        assert row == dict(records["cli"], run_id=row["run_id"])
    checks = verify_output(records["cli"], name)
    record_property("contingency_interfaces", json.dumps(dict(operator=name, capsule=cap, revision=rev, checks=checks,
                    runs={k: r["run_id"] for k, r in records.items()}), allow_nan=False))
