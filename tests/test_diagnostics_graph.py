"""Independent regression tests through CSV and frozen plans under docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library, uninstall_library
from runtime_assets import install
from scripts import build_diagnostics_library as library
from scripts.build_operator_runtime import SHA256, runtime_declaration
from test_analysis_surfaces import analysts, provisioned
from test_classification_graph import _missing_runtime
from test_diagnostics_evidence import fixture, verify
from test_influence_graph import check_csv
from test_official_form_formats import _node, official, workspace


def graph_and_inputs(case):
    form = fixture("breusch_godfrey", case)[0]["form"]
    assert form["dims"] == ["sample", "feature"]
    columns = form["labels"]["feature"]
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["sid", *sorted(columns, key=columns.get)])
    for key, row in zip(form["info"]["sid"], form["data"], strict=True):
        writer.writerow([key, *row])
    nodes = [_node("read_table", "input.table", format="csv_header", info_columns="sid")]
    writers, outputs = [], {}
    for name in sorted(library.METHODS):
        inputs, params = fixture(name, case)
        assert inputs["form"] == form
        key = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                   operator_id="diagnostics." + name)
        nodes.append(dict(id=name, operator=key, inputs={"form": "read_table.form"}, params=params))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    graph = dict(graph_id="diagnostics_" + case, nodes=nodes + writers, outputs=outputs,
                 inputs={"table": {"type": "text", "file": "observations.csv"}})
    return graph, {"table": stream.getvalue()}


def check_run(graph, case, record):
    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert record["revision"] == analysis._digest(graph)
    assert record["result_sha256"] == analysis._digest(record["result"])
    assert record["file_sha256"].keys() == record["result"].keys() == graph["outputs"].keys()
    values, deviations = {}, {}
    for step, node in zip(record["steps"], graph["nodes"], strict=True):
        assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
        assert step["port_sha256"] == {port: analysis._digest(v) for port, v in step["outputs"].items()}
        values[node["id"]] = step["outputs"]
    original = fixture("breusch_godfrey", case)[0]["form"]
    form = values["read_table"]["form"]
    assert form == dict(original, axis_info={"sample": ["sid"]}, info=dict(sid=original["info"]["sid"], missing_code=None))
    for node in graph["nodes"][1:1+len(library.METHODS)]:
        name = node["id"]
        check = verify(name, case, {"form": form}, node["params"], values[name])
        deviations[name] = check["deviation"]
        text = record["result"][name]
        assert values["write_" + name] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
        check_csv(text, values[name]["form"])
    return deviations


def test_replay_after_uninstall_with_missing_predictors(workspace, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.diagnostic")
    wheel = library.build(tmp_path / "wheels")
    receipt = install_library(workspace.data, wheel)
    graph, raw = graph_and_inputs("missing_x")
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps(raw))["capsule_id"]
    path = workspace.capsules / cap / "plan.json"
    before = path.read_bytes()
    plan = json.loads(before)
    saved, files, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == graph and files == raw and len(ops) == 2 + len(library.METHODS)
    assets = json.loads(plan["files"]["asset-plan.json"])
    assert len(assets["entries"]) == 1 and assets["entries"][0]["sha256"] == SHA256
    assert len(assets["operators"]) == len(ops) and all(len(v) == 1 for v in assets["operators"].values())
    for key, pair in ops.items():
        assert runtime_declaration().items() <= pair[0].items()
        prefix = frozen._operator_dir(key)
        validation.check(key, pair, plan["files"][prefix + "/validation.json"].encode())
        if key[0] == library.LIBRARY["name"]:
            assert pair[1].encode() == library.source(key[2].split(".")[1])
            note = plan["files"][prefix + "/operator.md"]
            assert all(word in note for word in ("response", "sample_key", "info.missing_code", "剔除", "excluded"))
    blocked = _missing_runtime(workspace, cap)
    install(workspace.data)
    result = workspace.run(cap, retain_forms=True)
    deviations = check_run(graph, "missing_x", result)
    uninstall_library(workspace.data, receipt["name"], receipt["version"])
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(result, run_id=replay["run_id"]) and result["run_id"] != replay["run_id"]
    assert workspace.result(cap, result["run_id"]) == result and path.read_bytes() == before
    assert workspace.result(cap, blocked["run_id"], include_failed=True)["record"] == blocked
    assert not list(workspace.base.parent.glob(".rt-*"))
    record_property("diagnostics_graph", validation.canonical(dict(
        capsule=cap, plan=sha256(before).hexdigest(), wheel=sha256(wheel.read_bytes()).hexdigest(),
        blocked=blocked["run_id"], blocked_steps=blocked["steps"], runtime=SHA256, run=result, replay=replay,
        deviations=deviations, acceptance=False)).decode())


@pytest.mark.usefixtures("provisioned")
def test_same_diagnostics_through_three_interfaces(analysts, official, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.diagnostic")
    alice, _ = analysts
    for wheel in (official[0], library.build(tmp_path / "dist")):
        install_library(tmp_path / "data", wheel)
    filters = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"])
    listing = alice.cli("discover", **filters)
    assert listing == alice.http("discover", **filters) == alice.mcp("discover", **filters)
    assert {m["operator_id"] for m in listing["operators"]} == {"diagnostics." + name for name in library.METHODS}
    for meta, desc in zip(listing["operators"], listing["operator_descriptions"], strict=True):
        assert runtime_declaration().items() <= meta.items()
        assert desc["parameter_help"].keys() == meta["parameters"].keys()
        assert all(desc["form_info"][lang] and desc[lang] for lang in ("zh", "en"))
    graph, inputs = graph_and_inputs("mixed")
    revision = alice.mcp("save", graph=json.dumps(graph))["revision"]
    capsule = alice.http("build", revision=revision, inputs=json.dumps(inputs))["capsule_id"]
    records = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=capsule, retain_forms=True)
        assert row == alice.http("result", capsule=capsule, run=row["run_id"])
        records[call.__name__] = row
    assert len({r["run_id"] for r in records.values()}) == 3
    assert all(r == dict(records["cli"], run_id=r["run_id"]) for r in records.values())
    deviations = check_run(graph, "mixed", records["cli"])
    record_property("diagnostics_interfaces", validation.canonical(dict(
        acceptance=False, records=records, deviations=deviations, capsule=capsule, revision=revision)).decode())
