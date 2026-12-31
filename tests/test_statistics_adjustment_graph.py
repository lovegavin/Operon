"""Check four independent branches per docs/protocol/{graph,capsule,capsule-run}.md."""

import csv
from io import StringIO
import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library, uninstall_library
from scripts import build_statistics_library as stats
from scripts.check_form_info import check_output
from test_analysis_checkpoints import _fail_at
from test_official_form_formats import _node, official, workspace
from test_statistics_validation_evidence import IDS, LIMIT, METHODS, PARAMS, VALUES, reference


def source(values=VALUES, ids=IDS):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["test_id", "raw_p", "batch"])
    for i, (key, value) in enumerate(zip(ids, values, strict=True)):
        writer.writerow([key, value, "A" if i % 2 == 0 else "B"])
    return stream.getvalue()


def graph(version=stats.LIBRARY["version"]):
    reader = _node("read_table", "input.source", format="csv_header", columns="raw_p", info_columns="test_id,batch")
    nodes, writers, outputs = [reader], [], {}
    for name in sorted(METHODS):
        binding = dict(library_id=stats.LIBRARY["name"], library_version=version,
                       operator_id="statistics." + name)
        nodes.append(dict(id=name, operator=binding, inputs={"form": "read_table.form"}, params=dict(PARAMS)))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    return dict(graph_id="adjustments", inputs={"source": {"type": "text", "file": "family.csv"}},
                nodes=nodes + writers, outputs=outputs)


def verify_output(record, values=VALUES, ids=IDS):
    assert record["status"] == "succeeded" and record["retain_forms"]
    out = {s["id"]: s["outputs"] for s in record["steps"]}
    raw = out["read_table"]["form"]
    assert raw["data"] == [[v] for v in values] and raw["info"]["test_id"] == ids
    assert set(record["result"]) == set(METHODS)
    assert len(out) == len(record["steps"]) == 9
    return verify_adjustments(record, out, raw, values, ids, "raw_p", LIMIT)


def verify_adjustments(record, out, raw, values, ids, source_column, tolerance):
    import pandas as pd

    fields = raw["axis_info"]["sample"]
    assert fields in (["test_id"], ["test_id", "batch"]) and raw["info"]["test_id"] == ids
    checks = {}
    for name in METHODS:
        ref, method, expected = reference(name, values)
        form = out[name]["form"]
        check_output(form)
        column = name + "_p"
        observed = [v for v, in form["data"]]
        assert form["labels"] == dict(sample=raw["labels"]["sample"], feature={column: 0})
        retained = {k: v for k, v in raw["info"].items() if k != "representation"}
        assert form["axis_info"] == raw["axis_info"] and form["info"] == dict(retained, transform=name)
        assert out[name]["summary"] == dict(tests=len(ids), adjustment=name, source_column=source_column,
                                            adjusted_column=column)
        errors = [abs(a - b) for a, b in zip(expected, observed, strict=True)]
        maximum = max(errors)
        assert maximum <= tolerance
        assert all(v == 0 for v, x in zip(observed, expected, strict=True) if x == 0)
        relative = max((d / x for d, x in zip(errors, expected, strict=True) if x), default=0.0)
        assert record["result"][name] == out["write_" + name]["csv"]
        frame = pd.read_csv(StringIO(record["result"][name]), keep_default_na=False,
                            dtype={"test_id": str, "batch": str}, float_precision="round_trip")
        assert frame.columns.tolist() == [column, *fields]
        for field in fields:
            assert frame[field].tolist() == raw["info"][field]
        assert frame[column].tolist() == observed
        checks[name] = dict(reference=ref, method=method, test_ids=ids, expected=expected, observed=observed,
                            tolerance=tolerance, max_abs=maximum, max_relative=relative, writer_reread=pd.__version__)
    return checks


@pytest.fixture
def installed(workspace, tmp_path):
    install_library(workspace.data, stats.build(tmp_path / "statistics"))
    return workspace


def _build(ws, g, text):
    revision = ws.save(json.dumps(g))["revision"]
    return ws.build(revision, json.dumps({"source": text}))["capsule_id"]


def test_exact_identities_freeze_once_and_survive_removal(installed, record_property):
    pytest.importorskip("statsmodels")
    pytest.importorskip("pandas")
    ws = installed
    cap = _build(ws, graph(), source())
    path = ws.capsules / cap / "plan.json"
    before = path.read_bytes()
    plan = json.loads(before)
    saved, _, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == graph() and len(ops) == 6
    assert len([file for file in plan["files"] if file.endswith("/validation.json")]) == 6
    for key, pair in ops.items():
        if key[0] == stats.LIBRARY["name"]:
            folder = frozen._operator_dir(key)
            assert pair[1].encode() == stats.source(key[-1].split(".")[1])
            text = plan["files"][folder + "/operator.md"]
            assert all(term in text for term in ("confirm_raw", "sample_key", "info.missing_code", "info.encoders"))
            evidence = plan["files"][folder + "/validation.json"].encode()
            validation.check(key, pair, evidence)
    complete = ws.run(cap, retain_forms=True)
    checks = verify_output(complete)
    ordered = _build(ws, graph(), source(VALUES[::-1], IDS[::-1]))
    alternate = ws.run(ordered, retain_forms=True)
    verify_output(alternate, VALUES[::-1], IDS[::-1])
    for name, item in checks.items():
        assert item["observed"][::-1] == [v for row in alternate["steps"] if row["id"] == name
                                          for v, in row["outputs"]["form"]["data"]]
    uninstall_library(ws.data, stats.LIBRARY["name"], stats.LIBRARY["version"])
    with pytest.raises(analysis.AnalysisError) as exc:
        ws.build(complete["revision"], json.dumps({"source": source()}))
    assert exc.value.code == "build_failed"
    replay = ws.run(cap, retain_forms=True)
    assert replay["run_id"] != complete["run_id"] and replay == dict(complete, run_id=replay["run_id"])
    assert path.read_bytes() == before and ws.result(cap, complete["run_id"]) == complete
    plain = ws.run(cap)
    assert "form" not in plain["steps"][0]["outputs"] and plain["result"] == complete["result"]
    for old, new in zip(complete["steps"], plain["steps"], strict=True):
        assert new["port_sha256"] == old["port_sha256"] and new["outputs_sha256"] == old["outputs_sha256"]
        assert new["outputs"] == {k: v for k, v in old["outputs"].items() if k != "form"}
    record_property("adjustment_graph", json.dumps(dict(checks=checks, initial=complete["run_id"],
                    reordered=alternate["run_id"], after_removal=replay["run_id"], default=plain["run_id"])))


@pytest.mark.parametrize("fault", ["required", "type", "connection"])
def test_reject_wrong_bindings_before_build(installed, fault):
    g = graph()
    node = g["nodes"][2]
    if fault == "required":
        node["params"].pop("confirm_raw")
    elif fault == "type":
        node["params"]["confirm_raw"] = 1
    else:
        node["inputs"]["form"] = "bh_adjust.summary"
    with pytest.raises(analysis.AnalysisError) as exc:
        installed.save(json.dumps(g))
    assert exc.value.code == "invalid_graph" and not installed.list()["capsules"]


@pytest.mark.parametrize("fault", ["duplicate", "unconfirmed", "missing", "repeated", "outside"])
def test_invalid_input_stops_writers(installed, fault, record_property):
    g = graph()
    values, labels = VALUES.copy(), IDS.copy()
    if fault == "duplicate":
        labels[0] = labels[1]
    elif fault == "unconfirmed":
        g["nodes"][2]["params"]["confirm_raw"] = False
    elif fault == "repeated":
        g["nodes"][2]["inputs"]["form"] = "bh_adjust.form"
    elif fault == "missing":
        values[1] = None
    else:
        values[5] = 1.1
    cap = _build(installed, g, source(values, labels))
    with pytest.raises(analysis.AnalysisError) as exc:
        installed.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    run = exc.value.details["run_id"]
    row = installed.result(cap, run, include_failed=True)["record"]
    assert row["status"] == "failed" and "result" not in row and "file_sha256" not in row
    assert row["steps"][-1]["id"] == ("bonferroni" if fault in {"repeated", "unconfirmed"} else "bh_adjust")
    record_property("adjustment_rejected", json.dumps(dict(fault=fault, record=row)))


def test_resume_before_last_branch_and_after_first_writer(installed, monkeypatch, record_property):
    ws = installed
    cap = _build(ws, graph(), source())
    resume_branches(ws, cap, (5, 7), monkeypatch, record_property, "adjustment_resume")


def resume_branches(ws, cap, stops, monkeypatch, record_property, key):
    full = ws.run(cap, retain_forms=True)
    pairs = []
    for stop in stops:
        with monkeypatch.context() as patch:
            _fail_at(patch, stop)
            with pytest.raises(analysis.AnalysisError) as exc:
                ws.run(cap, retain_forms=True)
        failed = exc.value.details["run_id"]
        old = ws.result(cap, failed, include_failed=True)["record"]
        assert old["steps"][:-1] == full["steps"][:stop-1] and "result" not in old
        with monkeypatch.context() as patch:
            calls = _fail_at(patch, 100)
            resumed = ws.run(cap, resume_from=failed, retain_forms=True)
        assert resumed["steps"] == full["steps"] and resumed["result"] == full["result"]
        assert resumed["reused_steps"] == stop - 1 and resumed["resume_from"] == failed
        assert calls == [s["operator"]["operator_id"] for s in full["steps"][stop-1:]]
        assert ws.result(cap, failed, include_failed=True)["record"] == old
        pairs.append(dict(source=failed, resumed=resumed["run_id"], reused=stop - 1, executed=calls))
    record_property(key, json.dumps(dict(original=full["run_id"], pairs=pairs)))
