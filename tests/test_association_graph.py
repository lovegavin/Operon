"""Run categorical associations from CSV through frozen writers under docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library, uninstall_library
from runtime_assets import install
from scripts import build_association_library as library
from scripts.build_operator_runtime import SHA256, runtime_declaration
from test_association_evidence import ATOL, fixture, verify
from test_classification_graph import _missing_runtime
from test_official_form_formats import _node, official, workspace


def graph_and_inputs(case):
    form = fixture("somers_d", case)[0]["form"]
    columns = form["labels"]["feature"]
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["category", *sorted(columns, key=columns.get)])
    for key, row in zip(form["info"]["category"], form["data"], strict=True):
        writer.writerow([key, *row])
    nodes = [_node("read_table", "input.table", format="csv_header", info_columns="category",
                   representation="counts")]
    writers, outputs = [], {}
    for name in sorted(library.METHODS):
        inputs, params = fixture(name, case)
        assert inputs["form"] == form
        key = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                   operator_id="association." + name)
        nodes.append(dict(id=name, operator=key, inputs={"form": "read_table.form"}, params=params))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    return dict(graph_id="association_" + case, nodes=nodes + writers, outputs=outputs,
                inputs={"table": {"type": "text", "file": "frequencies.csv"}}), {"table": stream.getvalue()}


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
    original = fixture("somers_d", case)[0]["form"]
    form = values["read_table"]["form"]
    assert form["data"] == original["data"] and form["labels"] == original["labels"]
    assert form["info"] == {k: original["info"][k] for k in ("category", "missing_code", "representation")}
    for node in graph["nodes"][1:1+len(library.METHODS)]:
        name = node["id"]
        check = verify(name, case, {"form": form}, node["params"], values[name])
        deviations[name] = check["deviation"]
        text = record["result"][name]
        assert values["write_" + name] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
        header, row = csv.reader(StringIO(text))
        assert header == [name] and len(row) == 1
        assert [[float(row[0])]] == values[name]["form"]["data"]
    return deviations


@pytest.mark.parametrize("case", ["ordered", "transpose"])
def test_verified_plan_survives_uninstall(workspace, tmp_path, case, record_property):
    pytest.importorskip("scipy.stats")
    wheel = library.build(tmp_path / "wheels")
    receipt = install_library(workspace.data, wheel)
    graph, raw = graph_and_inputs(case)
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
            assert all(word in note for word in ("row_key", "info.missing_code", "info.representation=counts",
                                                "系数", "coefficient"))
    blocked = _missing_runtime(workspace, cap)
    install(workspace.data)
    result = workspace.run(cap, retain_forms=True)
    deviations = check_run(graph, case, result)
    uninstall_library(workspace.data, receipt["name"], receipt["version"])
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(result, run_id=replay["run_id"]) and result["run_id"] != replay["run_id"]
    assert workspace.result(cap, result["run_id"]) == result and path.read_bytes() == before
    assert workspace.result(cap, blocked["run_id"], include_failed=True)["record"] == blocked
    assert not list(workspace.base.parent.glob(".rt-*"))
    record_property("association_graph", validation.canonical(dict(
        case=case, capsule=cap, plan=sha256(before).hexdigest(), wheel=sha256(wheel.read_bytes()).hexdigest(),
        blocked=blocked["run_id"], blocked_steps=blocked["steps"], runtime=SHA256, run=result, replay=replay,
        deviations=deviations, tolerance=ATOL, acceptance=False)).decode())
