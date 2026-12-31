"""Exercise classification through the file boundary and independent replay, docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi import analysis
from operonsi.capsules import exchange, frozen, interpreter, validation
from operonsi.libraries import install_library, list_libraries, uninstall_library
from runtime_assets import install
from scripts import build_classification_library as library
from scripts.build_operator_runtime import SHA256, runtime_declaration
from test_analysis_surfaces import analysts, provisioned
from test_classification_evidence import A, B, IDS, TRUTH, params, verify
from test_official_form_formats import _node, official, workspace
from test_partition_graph import save
from test_public_case_matrix import _hash, _verify, _write


def graph():
    inputs = {port: dict(type="text", file=port+".csv") for port in ("labels", "scores_b")}
    nodes = [dict(_node("read_table", "input."+side, format="csv_header", info_columns="sid"), id=side)
             for side in inputs]
    writers, outputs = [], {}
    for method in sorted(library.TITLES):
        binding = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                       operator_id="classification."+method)
        ports = dict(labels="labels.form")
        if method != "decision_curve":
            ports["scores"] = "labels.form"
        if method == "roc_comparison":
            ports["scores_b"] = "scores_b.form"
        nodes.append(dict(id=method, operator=binding, params=params(method), inputs=ports))
        writers.append(dict(_node("to_csv", method+".form"), id="write_"+method))
        outputs[method] = "write_"+method+".csv"
    return dict(graph_id="scores_binary", inputs=inputs, nodes=nodes+writers, outputs=outputs)


def raw(invalid=False):
    y, a, b = TRUTH.copy(), A.copy(), B.copy()
    y[3] = a[6] = b[9] = None
    result = {}
    for key, cols in (("labels", {"truth": y, "a": a}), ("scores_b", {"b": b})):
        rows = list(zip(IDS, *cols.values(), strict=True))
        if key == "scores_b":
            rows = rows[3:] + rows[:3]
            if invalid:
                rows[1] = (rows[0][0], rows[1][1])
        stream = StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["sid", *cols])
        writer.writerows(rows)
        result[key] = stream.getvalue()
    return result


def verify_run(record, g, *, observations=None):
    import pandas as pd

    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert len(record["steps"]) == 16 and record["revision"] == analysis._digest(g)
    assert record["result"].keys() == record["file_sha256"].keys() == g["outputs"].keys()
    assert record["result_sha256"] == analysis._digest(record["result"])
    outputs, checks = {}, {}
    for node, step in zip(g["nodes"], record["steps"], strict=True):
        name = node["id"]
        assert step["status"] == "succeeded" and step["id"] == name and step["operator"] == node["operator"]
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
        outputs[name] = step["outputs"]
        if name not in library.TITLES:
            continue
        inputs = {k: outputs[v.split(".")[0]]["form"] for k, v in node["inputs"].items()}
        if observations is None:
            check = verify(name, inputs, node["params"], step["outputs"], "csv")
            omitted = {3, 6, 9} if name == "roc_comparison" else {3, 6}
            expected_ids = [v for i, v in enumerate(IDS) if i not in omitted]
        else:
            case, provenance, expected_ids = observations
            check = verify(name, inputs, node["params"], step["outputs"], case, provenance=provenance)
            omitted = set()
        assert check["input"]["included_ids"] == sorted(expected_ids)
        assert step["outputs"]["summary"]["missing_excluded"] == len(omitted)
        checks[name] = check
    assert checks.keys() == library.TITLES.keys()
    for name, text in record["result"].items():
        assert outputs["write_"+name]["csv"] == text
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
        form = outputs[name]["form"]
        reread = pd.read_csv(StringIO(text), float_precision="round_trip")
        assert list(reread.columns) == checks[name]["input"]["layout"]["features"]
        assert reread.astype(object).where(reread.notna(), None).values.tolist() == form["data"]
    return checks


def _missing_runtime(ws, cap):
    with pytest.raises(analysis.AnalysisError) as rejected:
        ws.run(cap)
    assert rejected.value.code == "environment_failed"
    r = ws.result(cap, rejected.value.details["run_id"], include_failed=True)["record"]
    assert r["steps"] == [] and "result" not in r and r["error"]["reason"] == "asset_not_found"
    assert not list(ws.base.parent.glob(".rt-*"))
    return r


def test_scores_frozen_integration(workspace, tmp_path, record_property):
    wheel = library.build(tmp_path / "wheels")
    receipt = install_library(workspace.data, wheel)
    g = graph()
    doc = workspace.export_graph(json.dumps(g))
    revision = workspace.save(json.dumps(g))["revision"]
    cap, bad = [workspace.build(revision, json.dumps(raw(flag)))["capsule_id"] for flag in (False, True)]
    path = workspace.capsules / cap / "plan.json"
    original = path.read_bytes()
    plan = json.loads(original)
    saved, files, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == g and files == raw() and len(ops) == 9
    assets = json.loads(plan["files"]["asset-plan.json"])
    assert len(assets["entries"]) == 1 and assets["entries"][0]["sha256"] == SHA256
    assert len(assets["operators"]) == len(ops) and all(len(v) == 1 for v in assets["operators"].values())
    for key, pair in ops.items():
        prefix = frozen._operator_dir(key)
        for k, value in runtime_declaration().items():
            assert pair[0][k] == value
        validation.check(key, pair, plan["files"][prefix+"/validation.json"].encode())
        if key[0] == library.LIBRARY["name"]:
            assert pair[1].encode() == library.source(key[2].split(".")[1])
            note = plan["files"][prefix+"/operator.md"]
            assert all(word in note for word in ("positive_label", "info.encoders", "info.missing_code", "剔除", "exclude"))
    blocked = _missing_runtime(workspace, cap)
    install(workspace.data)
    with pytest.raises(analysis.AnalysisError) as error:
        workspace.run(bad, retain_forms=True)
    assert error.value.code == "step_failed" and error.value.details["failed_step"] == "roc_comparison"
    failed = workspace.result(bad, error.value.details["run_id"], include_failed=True)["record"]
    assert failed["status"] == "failed" and "result" not in failed and "file_sha256" not in failed
    row = workspace.run(cap, retain_forms=True)
    checks = verify_run(row, g)
    uninstall_library(workspace.data, receipt["name"], receipt["version"])
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(row, run_id=replay["run_id"]) and replay["run_id"] != row["run_id"]
    assert workspace.result(cap, row["run_id"]) == row and original == path.read_bytes()
    assert workspace.result(cap, blocked["run_id"], include_failed=True)["record"] == blocked
    assert not list(workspace.base.parent.glob(".rt-*"))
    folder = Path(os.getenv("OPERONSI_SCORES_OUT", tmp_path / "out"))
    proof = dict(save(workspace, folder, row, g, doc["document"].encode(), inputs=raw()),
                 system=sys.platform, acceptance=False, checks=checks, wheel=_hash(wheel), replay=replay["run_id"])
    for name, value in (("blocked", blocked), ("failed", failed), ("uninstalled", replay), ("proof", proof)):
        _write(folder / (name+".json"), value)
    record_property("scores_graph", validation.canonical(proof).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_SCORES_PEER"), reason="Requires a fresh run from the opposite OS")
def test_independent_scores_replay(tmp_path, record_property):
    peer = Path(os.environ["OPERONSI_SCORES_PEER"])
    before = {p.name: _hash(p) for p in peer.iterdir()}
    sender = json.loads((peer / "proof.json").read_bytes())
    assert {sender["system"], sys.platform} == {"linux", "win32"}
    g = graph()
    filename = peer / (g["graph_id"]+".opgraph")
    original = json.loads((peer / "record.json").read_bytes())["record"]
    verified = _verify(original, peer, g["graph_id"], g, raw(), filename)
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
    checks = verify_run(replay, g)
    report = ws.compare(cap, replay["run_id"], (peer / "record.json").read_text(encoding="utf-8"))
    assert report["match"] and report["result_match"] and not report["port_differences"]
    assert report["reused_steps"] == report["reference_reused_steps"] == 0 and not report["remote"]
    assert replay == dict(original, run_id=replay["run_id"]) and replay["run_id"] != original["run_id"]
    folder = Path(os.environ["OPERONSI_SCORES_REPLAY"])
    proof = dict(save(ws, folder, replay, g, filename.read_bytes(), inputs=raw()), system=sys.platform,
                 checks=checks, comparison=report, original_sha256=before, acceptance=False)
    assert proof["plan_sha256"] == verified["plan_sha256"] and not list_libraries(ws.data)
    assert before == {p.name: _hash(p) for p in peer.iterdir()}
    _write(folder / "proof.json", proof)
    _write(folder / "blocked.json", blocked)
    record_property("scores_replay", validation.canonical(proof).decode())


@pytest.mark.usefixtures("provisioned")
def test_scores_interfaces(analysts, tmp_path, official, record_property):
    alice, _ = analysts
    for wheel in (official[0], library.build(tmp_path / "dist")):
        install_library(tmp_path / "data", wheel)
    g = graph()
    criteria = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"])
    result = alice.cli("discover", **criteria)
    assert result == alice.http("discover", **criteria) == alice.mcp("discover", **criteria)
    assert len(result["operators"]) == len(library.TITLES)
    for meta, desc in zip(result["operators"], result["operator_descriptions"], strict=True):
        assert desc["parameter_help"].keys() == meta["parameters"].keys()
        assert all(desc["form_info"][locale] and desc[locale] for locale in ("en", "zh"))
    revision = alice.mcp("save", graph=json.dumps(g))["revision"]
    cap = alice.http("build", revision=revision, inputs=json.dumps(raw()))["capsule_id"]
    rows = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=cap, retain_forms=True)
        assert row == alice.http("result", capsule=cap, run=row["run_id"])
        rows[call.__name__] = row
    assert len({v["run_id"] for v in rows.values()}) == 3
    for row in rows.values():
        assert row == dict(rows["cli"], run_id=row["run_id"])
    proof = dict(acceptance=False, capsule=cap, revision=revision, checks=verify_run(rows["cli"], g), records=rows)
    record_property("scores_interfaces", validation.canonical(proof).decode())
