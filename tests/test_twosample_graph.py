"""Verify docs/protocol/{graph,capsule,capsule-run}.md on the two-sample library."""

import csv
from hashlib import sha256
from io import StringIO
import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library, uninstall_library
from runtime_assets import install
from scripts import build_twosample_library as library
from scripts.build_operator_runtime import SHA256, runtime_declaration
from test_classification_graph import _missing_runtime
from test_official_form_formats import _node, official, workspace
from test_twosample_evidence import ATOL, FEATURES, REFERENCES, fixture, prepare, verify


def graph_and_inputs(case):
    first = fixture("mood_scale", case)[0]["form"]
    ids, arms = first["info"]["sid"], first["info"]["arm"]
    text = StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(["sid", "arm", *FEATURES])
    for sid, arm, row in zip(ids, arms, first["data"], strict=True):
        writer.writerow([sid, arm, *row])
    nodes = [_node("read_table", "input.table", format="csv_header", info_columns="sid,arm")]
    outputs, writers = {}, []
    for name in sorted(REFERENCES):
        inputs, params = fixture(name, case)
        assert inputs["form"] == first
        key = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                   operator_id="twosample." + name)
        nodes.append(dict(id=name, operator=key, inputs={"form": "read_table.form"}, params=params))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    g = dict(graph_id="two_" + case, inputs={"table": {"type": "text", "file": "observations.csv"}},
             nodes=nodes + writers, outputs=outputs)
    return g, {"table": text.getvalue()}


def check_run(g, case, record):
    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert record["revision"] == analysis._digest(g)
    assert record["result_sha256"] == analysis._digest(record["result"])
    assert record["file_sha256"].keys() == record["result"].keys() == g["outputs"].keys()
    values, deviations = {}, {}
    for step, node in zip(record["steps"], g["nodes"], strict=True):
        assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
        assert step["port_sha256"] == {port: analysis._digest(v) for port, v in step["outputs"].items()}
        values[node["id"]] = step["outputs"]
    form = values["read_table"]["form"]
    original = fixture("mood_scale", case)[0]["form"]
    assert form["data"] == original["data"] and form["labels"] == original["labels"]
    assert form["info"] == {k: original["info"][k] for k in ("sid", "arm", "missing_code")}
    for node in g["nodes"][1:5]:
        name = node["id"]
        check = verify(name, case, {"form": form}, node["params"], values[name])
        deviations[name] = check["deviation"]
        text = record["result"][name]
        assert values["write_" + name] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
        fields, *rows = csv.reader(StringIO(text))
        assert fields == [name + "_p", "test_id"]
        assert [k for _, k in rows] == FEATURES
        assert [[float(p)] for p, _ in rows] == values[name]["form"]["data"]
    return deviations


@pytest.mark.parametrize("case", ["ties", "asymmetric"])
def test_two_sample_frozen_graph(workspace, tmp_path, case, record_property):
    pytest.importorskip("scipy.stats")
    wheel = library.build(tmp_path / "wheels")
    receipt = install_library(workspace.data, wheel)
    g, raw = graph_and_inputs(case)
    revision = workspace.save(json.dumps(g))["revision"]
    cap = workspace.build(revision, json.dumps(raw))["capsule_id"]
    path = workspace.capsules / cap / "plan.json"
    before = path.read_bytes()
    plan = json.loads(before)
    graph, files, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert graph == g and files == raw and len(ops) == 6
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
            assert all(word in note for word in ("sample_key", "group_key", "info.missing_code",
                                                  "info.representation=pvalue", "检验", "Test"))
    blocked = _missing_runtime(workspace, cap)
    install(workspace.data)
    result = workspace.run(cap, retain_forms=True)
    deviations = check_run(g, case, result)
    uninstall_library(workspace.data, receipt["name"], receipt["version"])
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(result, run_id=replay["run_id"]) and result["run_id"] != replay["run_id"]
    assert workspace.result(cap, result["run_id"]) == result and path.read_bytes() == before
    assert workspace.result(cap, blocked["run_id"], include_failed=True)["record"] == blocked
    assert not list(workspace.base.parent.glob(".rt-*"))
    record_property("twosample_graph", validation.canonical(dict(
        case=case, capsule=cap, plan=sha256(before).hexdigest(), wheel=sha256(wheel.read_bytes()).hexdigest(),
        blocked=blocked["run_id"], blocked_steps=blocked["steps"], runtime=SHA256, run=result, replay=replay,
        deviations=deviations, tolerance=ATOL, acceptance=False)).decode())


@pytest.mark.parametrize("name, cases", [("mood_scale", ["ties"]),
                                        ("yuen_test", ["transpose", "ties", "missing", "reversed"])])
def test_statistics_on_previous_disagreements(name, cases, tmp_path, record_property):
    """Compare t or z and p on identical complete groups. The historical full output has a different contract."""
    pytest.importorskip("scipy.stats")
    from test_source_scale_measurements import _fixture, _reference

    _, raw, run = prepare(name, tmp_path / name)
    checks = []
    for case in cases:
        _, previous, samples = _fixture(name, case)
        fields, values, _, _ = _reference(name, previous, samples)
        stat = REFERENCES[name][1]
        expected = [float(values[fields.index(key)]) for key in [stat, "p"]]
        groups = [str(i) for i, sample in enumerate(samples) for _ in sample]
        ids = [f"row{i}" for i in range(len(groups))]
        rows = [[float(v)] for sample in samples for v in sample]
        form = dict(dims=["sample", "feature"], data=rows, info=dict(missing_code=None, sid=ids, arm=groups),
                    labels=dict(sample={k: i for i, k in enumerate(ids)}, feature={"measure": 0}),
                    axis_info={"sample": ["sid", "arm"]})
        _, params = fixture(name, "ties")
        params["first"] = "0"
        output = run({"form": form}, params)
        observed = [output["summary"]["values"][0], output["form"]["data"][0][0]]
        deviation = validation._difference(expected, observed)
        assert deviation <= ATOL and output["summary"]["sizes"] == list(map(len, samples))
        checks.append(dict(case=case, fields=[stat, "p"], expected=expected, observed=observed, deviation=deviation,
                           tolerance=ATOL, only_complete_values=True, historical_validation=False))
    record_property("twosample_recheck", json.dumps(dict(name=name, source_sha256=sha256(raw).hexdigest(), checks=checks)))
