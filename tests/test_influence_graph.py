"""Exercise OLS diagnostics through docs/protocol/{graph,capsule,capsule-run}.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys

import pytest

import influence_reference as ref
from operonsi import analysis
from operonsi.capsules import exchange, frozen, interpreter, validation
from operonsi.libraries import install_library, list_libraries, uninstall_library
from runtime_assets import install
from scripts import build_influence_library as library
from scripts.build_operator_runtime import SHA256, runtime_declaration
from test_analysis_surfaces import analysts, provisioned
from test_classification_graph import _missing_runtime
from test_influence_evidence import verify
from test_official_form_formats import _node, official, workspace
from test_partition_graph import save
from test_public_case_matrix import _hash, _verify, _write


GROUPS = {
    "fit": ("cooks_distance", "leverage", "press", "standardized_residuals"),
    "deleted": ("covratio", "dfbetas", "dffits", "studentized_residuals"),
}


def raw(case, *, duplicate=False):
    ids, names, rows = ref.fixture(case)
    if duplicate:
        ids[1] = ids[0]
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["sid", *names])
    writer.writerows([key, *row] for key, row in zip(ids, rows, strict=True))
    return {"observations": stream.getvalue()}


def graph(case, group):
    _, names, _ = ref.fixture(case)
    inputs = {"observations": {"type": "text", "file": "observations.csv"}}
    nodes = [_node("read_table", "input.observations", format="csv_header", info_columns="sid")]
    writers, outputs = [], {}
    assert sorted(name for group_names in GROUPS.values() for name in group_names) == list(ref.NAMES)
    for name in GROUPS[group]:
        binding = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                       operator_id="influence." + name)
        nodes.append(dict(id=name, operator=binding, inputs=dict(form="read_table.form"),
                          params=dict(response=names[1], sample_key="sid")))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    return dict(graph_id=f"influence_{case}_{group}", inputs=inputs, nodes=nodes + writers, outputs=outputs)


def check_csv(text, form):
    import pandas as pd

    fields = sorted(form["labels"]["feature"], key=form["labels"]["feature"].get)
    ids = form["info"].get("sid")
    table = pd.read_csv(StringIO(text), dtype={"sid": str}, keep_default_na=False, float_precision="round_trip")
    assert list(table.columns) == fields + (["sid"] if ids else [])
    if ids:
        assert table.pop("sid").tolist() == ids
    assert table.values.tolist() == form["data"]


def verify_run(record, case, group):
    g = graph(case, group)
    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert len(record["steps"]) == 9 and record["revision"] == analysis._digest(g)
    assert record["result"].keys() == record["file_sha256"].keys() == g["outputs"].keys()
    assert record["result_sha256"] == analysis._digest(record["result"])
    outputs = {}
    for node, step in zip(g["nodes"], record["steps"], strict=True):
        assert step["status"] == "succeeded" and step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
        outputs[node["id"]] = step["outputs"]
    ids, names, rows = ref.fixture(case)
    form = outputs["read_table"]["form"]
    assert form["info"] == dict(sid=ids, missing_code=None) and form["axis_info"] == {"sample": ["sid"]}
    assert form["dims"] == ["sample", "feature"] and form["data"] == rows
    assert form["labels"] == dict(feature={v: i for i, v in enumerate(names)},
                                  sample={str(i): i for i in range(len(ids))})
    checks = {}
    for node in g["nodes"][1:5]:
        name = node["id"]
        checks[name] = verify(name, {"form": form}, node["params"], outputs[name], case)
        text = record["result"][name]
        assert outputs["write_" + name] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
        check_csv(text, outputs[name]["form"])
    assert checks.keys() == set(GROUPS[group])
    return checks


@pytest.mark.parametrize("group", GROUPS)
@pytest.mark.parametrize("case", ["missing", "iris"])
def test_frozen_influence(workspace, tmp_path, record_property, case, group):
    wheel = library.build(tmp_path / "wheels")
    receipt = install_library(workspace.data, wheel)
    g = graph(case, group)
    doc = workspace.export_graph(json.dumps(g))
    revision = workspace.save(json.dumps(g))["revision"]
    cap, bad = [workspace.build(revision, json.dumps(raw(case, duplicate=d)))["capsule_id"] for d in (False, True)]
    path = workspace.capsules / cap / "plan.json"
    original = path.read_bytes()
    plan = json.loads(original)
    saved, files, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == g and files == raw(case) and len(ops) == 6
    assets = json.loads(plan["files"]["asset-plan.json"])
    assert len(assets["entries"]) == 1 and assets["entries"][0]["sha256"] == SHA256
    assert len(assets["operators"]) == len(ops) and all(len(v) == 1 for v in assets["operators"].values())
    for key, pair in ops.items():
        prefix = frozen._operator_dir(key)
        assert runtime_declaration().items() <= pair[0].items()
        validation.check(key, pair, plan["files"][prefix + "/validation.json"].encode())
        if key[0] == library.LIBRARY["name"]:
            assert pair[1].encode() == library.source(key[2].split(".")[1])
            note = plan["files"][prefix + "/operator.md"]
            assert all(word in note for word in ("response", "sample_key", "info.missing_code", "剔除", "exclude"))
    blocked = _missing_runtime(workspace, cap)
    install(workspace.data)
    with pytest.raises(analysis.AnalysisError) as error:
        workspace.run(bad, retain_forms=True)
    assert error.value.code == "step_failed" and error.value.details["failed_step"] == GROUPS[group][0]
    failed = workspace.result(bad, error.value.details["run_id"], include_failed=True)["record"]
    assert failed["status"] == "failed" and "result" not in failed and "file_sha256" not in failed
    row = workspace.run(cap, retain_forms=True)
    checks = verify_run(row, case, group)
    uninstall_library(workspace.data, receipt["name"], receipt["version"])
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(row, run_id=replay["run_id"]) and replay["run_id"] != row["run_id"]
    assert workspace.result(cap, row["run_id"]) == row and original == path.read_bytes()
    assert workspace.result(cap, blocked["run_id"], include_failed=True)["record"] == blocked
    assert not list(workspace.base.parent.glob(".rt-*"))
    folder = Path(os.getenv("OPERONSI_INFLUENCE_OUT", tmp_path / "out")) / case / group
    proof = dict(save(workspace, folder, row, g, doc["document"].encode(), inputs=raw(case)),
                 system=sys.platform, acceptance=False, checks=checks, wheel=_hash(wheel), replay=replay["run_id"])
    for name, value in (("blocked", blocked), ("failed", failed), ("uninstalled", replay), ("proof", proof)):
        _write(folder / (name + ".json"), value)
    record_property("influence_graph", validation.canonical(proof).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_INFLUENCE_PEER"), reason="Requires a fresh run from the opposite OS")
@pytest.mark.parametrize("group", GROUPS)
@pytest.mark.parametrize("case", ["missing", "iris"])
def test_independent_influence_replay(tmp_path, record_property, case, group):
    peer = Path(os.environ["OPERONSI_INFLUENCE_PEER"]) / case / group
    before = {p.name: _hash(p) for p in peer.iterdir()}
    sender = json.loads((peer / "proof.json").read_bytes())
    assert {sender["system"], sys.platform} == {"linux", "win32"}
    g = graph(case, group)
    filename = peer / (g["graph_id"] + ".opgraph")
    original = json.loads((peer / "record.json").read_bytes())["record"]
    verified = _verify(original, peer, g["graph_id"], g, raw(case), filename)
    assert all(sender[k] == v for k, v in verified.items())
    ws = analysis.Workspace(tmp_path / "receiver", {"username": "bob", "created_at": "test"})
    assert not list_libraries(ws.data)
    archive = (peer / exchange.NAME).read_bytes()
    cap = ws.inspect_capsule(archive)["capsule_id"]
    assert cap == sender["capsule"]
    ws.import_capsule(archive, cap)
    blocked = _missing_runtime(ws, cap)
    install(ws.data)
    replay = ws.run(cap, retain_forms=True)
    checks = verify_run(replay, case, group)
    report = ws.compare(cap, replay["run_id"], (peer / "record.json").read_text(encoding="utf-8"))
    assert report["match"] and report["result_match"] and not report["port_differences"]
    assert report["reused_steps"] == report["reference_reused_steps"] == 0 and not report["remote"]
    assert replay == dict(original, run_id=replay["run_id"]) and replay["run_id"] != original["run_id"]
    folder = Path(os.environ["OPERONSI_INFLUENCE_REPLAY"]) / case / group
    proof = dict(save(ws, folder, replay, g, filename.read_bytes(), inputs=raw(case)), system=sys.platform,
                 checks=checks, comparison=report, original_sha256=before, acceptance=False)
    assert proof["plan_sha256"] == verified["plan_sha256"] and not list_libraries(ws.data)
    assert before == {p.name: _hash(p) for p in peer.iterdir()}
    _write(folder / "proof.json", proof)
    _write(folder / "blocked.json", blocked)
    record_property("influence_replay", validation.canonical(proof).decode())


@pytest.mark.parametrize("group", GROUPS)
@pytest.mark.usefixtures("provisioned")
def test_influence_interfaces(analysts, tmp_path, official, record_property, group):
    alice, _ = analysts
    for wheel in (official[0], library.build(tmp_path / "dist")):
        install_library(tmp_path / "data", wheel)
    g = graph("missing", group)
    criteria = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"])
    result = alice.cli("discover", **criteria)
    assert result == alice.http("discover", **criteria) == alice.mcp("discover", **criteria)
    assert {meta["operator_id"] for meta in result["operators"]} == {"influence." + name for name in ref.NAMES}
    for meta, desc in zip(result["operators"], result["operator_descriptions"], strict=True):
        assert runtime_declaration().items() <= meta.items()
        assert desc["parameter_help"].keys() == meta["parameters"].keys() == {"response", "sample_key"}
        assert all(desc["form_info"][locale] and desc[locale] for locale in ("en", "zh"))
    revision = alice.mcp("save", graph=json.dumps(g))["revision"]
    cap = alice.http("build", revision=revision, inputs=json.dumps(raw("missing")))["capsule_id"]
    rows = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=cap, retain_forms=True)
        assert row == alice.http("result", capsule=cap, run=row["run_id"])
        rows[call.__name__] = row
    assert len({v["run_id"] for v in rows.values()}) == 3
    for row in rows.values():
        assert row == dict(rows["cli"], run_id=row["run_id"])
    proof = dict(acceptance=False, capsule=cap, revision=revision,
                 checks=verify_run(rows["cli"], "missing", group), records=rows)
    record_property("influence_interfaces", validation.canonical(proof).decode())
