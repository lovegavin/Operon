"""Test frozen inference branches under docs/protocol/{graph,capsule,capsule-run}.md."""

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
from operonsi.libraries import install_library, uninstall_library
from scripts import build_statistics_library as stats
from test_analysis_surfaces import analysts
from test_official_form_formats import official, workspace
from test_public_case_matrix import _hash, _verify, _write
from test_statistics_adjustment_graph import _build, graph as family, verify_adjustments
import test_statistics_normality_evidence as normality
import test_statistics_observation_evidence as observations
from test_statistics_observation_evidence import ABS_TOL, FEATURES, METHODS, compare


def _evidence(name):
    return normality if name in normality.METHODS else observations


def source(name, invalid=False):
    form = _evidence(name).fixture(name)
    text = StringIO(newline="")
    writer = csv.writer(text)
    keys = form["axis_info"]["sample"]
    writer.writerow([*keys, *FEATURES])
    if invalid:
        form["data"][-1][-1] = None
    for i, row in enumerate(form["data"]):
        writer.writerow([*(form["info"][field][i] for field in keys), *row])
    return text.getvalue()


def graph(name, version=stats.LIBRARY["version"]):
    assert name in stats.MEMBERS[version]
    g = family(version)
    g["graph_id"] = name
    reader, *branches = g["nodes"]
    reader["params"].update(columns='001,1,"长度,mm"', info_columns="row_id,arm,subject")
    ref = dict(library_id=stats.LIBRARY["name"], library_version=version,
               operator_id="statistics." + name)
    params = next(_evidence(name).settings(name))
    if name in ("agostino_test", "anscombe_test"):
        params["alternative"] = "less" if name == "agostino_test" else "greater"
    node = dict(id=name, operator=ref, inputs={"form": "read_table.form"}, params=params)
    for other in branches:
        if other["id"] in stats.ADJUSTMENTS:
            other["inputs"]["form"] = name + ".form"
    g["nodes"] = [reader, node, *branches]
    return g


def verify_output(record, name, version=stats.LIBRARY["version"]):
    g = graph(name, version)
    assert record["status"] == "succeeded" and record["retain_forms"]
    assert record["revision"] == analysis._digest(g) and not record.get("reused_steps")
    for node, step in zip(g["nodes"], record["steps"], strict=True):
        assert step["operator"] == node["operator"] and step["id"] == node["id"]
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
    outputs = {step["id"]: step["outputs"] for step in record["steps"]}
    evidence = _evidence(name)
    data, params = evidence.fixture(name), g["nodes"][1]["params"]
    loaded = outputs["read_table"]["form"]
    assert loaded["data"] == data["data"] and loaded["labels"] == data["labels"]
    assert loaded["axis_info"] == {"sample": data["axis_info"]["sample"]}
    assert loaded["info"] == dict(missing_code=None, **{k: data["info"][k] for k in loaded["axis_info"]["sample"]})
    ref, options, arms, sizes, target = evidence.reference(name, data, params)
    observed = observations.check_outputs(name, params, outputs[name], arms, sizes, statistic=evidence.METHODS[name][2])
    error = compare(target, observed)
    p = [row[1] for row in target]
    raw = outputs[name]["form"]
    checks = verify_adjustments(record, outputs, raw, p, FEATURES, name + "_p", ABS_TOL * len(p))
    checks[name] = dict(reference=ref, settings=options, expected=target, observed=observed,
                        max_abs=error, tolerance=ABS_TOL)
    return checks


def _save(ws, row, name, output, doc):
    output.mkdir(parents=True)
    cap, run = row["capsule_id"], row["run_id"]
    files = ws.export_capsule(cap, run, format="operonsi")["files"]
    payloads = {doc["filename"]: doc["document"].encode(),
                exchange.NAME: exchange.decode(files[exchange.NAME]["content"]),
                "record.json": files["record.json"]["content"].encode(),
                "measurements.csv": source(name).encode()}
    for k, text in row["result"].items():
        payloads[k+".csv"] = text.encode()
        assert sha256(text.encode()).hexdigest() == row["file_sha256"][k]
    for filename, payload in payloads.items():
        with (output / filename).open("xb") as stream:
            stream.write(payload)
    return _verify(row, output, name, graph(name), {"source": source(name)}, output / doc["filename"])


@pytest.fixture(scope="module")
def inference_wheel(tmp_path_factory):
    return stats.build(tmp_path_factory.mktemp("observations"))


@pytest.mark.parametrize("name", sorted(METHODS.keys() | normality.METHODS.keys()))
def test_frozen_observation_branches(workspace, inference_wheel, name, tmp_path, record_property):
    pytest.importorskip("statsmodels")
    pytest.importorskip("pandas")
    installed = install_library(workspace.data, inference_wheel)
    g = graph(name)
    doc = workspace.export_graph(json.dumps(g))
    cap = _build(workspace, g, source(name))
    path = workspace.capsules / cap / "plan.json"
    original = path.read_bytes()
    plan = json.loads(original)
    saved, _, selected = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == g and len(selected) == 7
    identity = analysis._identity(g["nodes"][1]["operator"])
    folder = frozen._operator_dir(identity)
    text = plan["files"][folder+"/operator.md"]
    assert all(k in text for k in ("output_key", "info.encoders", "info.representation", "info.missing_code"))
    validation.check(identity, selected[identity], plan["files"][folder+"/validation.json"].encode())
    failure = _build(workspace, g, source(name, invalid=True))
    uninstall_library(workspace.data, installed["name"], installed["version"])
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(failure, retain_forms=True)
    assert exc.value.code == "step_failed"
    failed = workspace.result(failure, exc.value.details["run_id"], include_failed=True)["record"]
    assert [s["id"] for s in failed["steps"]] == ["read_table", name]
    assert failed["steps"][-1]["status"] == "failed" and "result" not in failed
    first = workspace.run(cap, retain_forms=True)
    checks = verify_output(first, name)
    assert path.read_bytes() == original
    root = Path(os.getenv("OPERONSI_OBSERVATIONS_OUT", tmp_path / "out")) / name
    meta = _save(workspace, first, name, root, doc)
    row = dict(meta, acceptance=False, system=sys.platform, wheel=_hash(inference_wheel),
               failed_run=failed["run_id"], checks=checks)
    _write(root/"proof.json", row)
    record_property("observations", json.dumps(row, ensure_ascii=False, allow_nan=False))


@pytest.mark.skipif(not os.getenv("OPERONSI_OBSERVATIONS_PEER"), reason="Requires the other system's frozen series")
@pytest.mark.parametrize("name", sorted(METHODS.keys() | normality.METHODS.keys()))
def test_observation_recompute_on_new_root(tmp_path, name, record_property):
    peer = Path(os.environ["OPERONSI_OBSERVATIONS_PEER"]) / name
    ws = analysis.Workspace(tmp_path / "receiver", {"username": "bob", "created_at": "test"})
    before = {p.name: _hash(p) for p in peer.iterdir()}
    proof = json.loads((peer / "proof.json").read_bytes())
    assert {proof["system"], sys.platform} == {"win32", "linux"}
    original = json.loads((peer / "record.json").read_bytes())["record"]
    meta = _verify(original, peer, name, graph(name), {"source": source(name)}, peer / (name+".opgraph"))
    assert all(proof[k] == v for k, v in meta.items())
    archive = (peer / exchange.NAME).read_bytes()
    cap = ws.inspect_capsule(archive)["capsule_id"]
    assert cap == proof["capsule"]
    ws.import_capsule(archive, cap)
    replay = ws.run(cap, retain_forms=True)
    checks = verify_output(replay, name)
    report = ws.compare(cap, replay["run_id"], (peer/"record.json").read_text(encoding="utf8"))
    assert report["match"] and report["result_match"] and not report["port_differences"], report["port_differences"]
    assert report["reused_steps"] == report["reference_reused_steps"] == 0 and not report["remote"]
    assert replay == dict(original, run_id=replay["run_id"]) and replay["run_id"] != original["run_id"]
    root = Path(os.environ["OPERONSI_OBSERVATIONS_REPLAY"]) / name
    root.mkdir(parents=True)
    _write(root / "comparison.json", report)
    _write(root / "record.json", dict(record=replay, sha256=analysis._digest(replay)))
    assert {p.name: _hash(p) for p in peer.iterdir()} == before
    record_property("replay", json.dumps(dict(receiver=sys.platform, source=proof["system"], comparison=report,
                                            checks=checks, original_sha256=before), allow_nan=False))


@pytest.mark.parametrize("name", ["ttest_paired", *sorted(normality.METHODS)])
def test_cli_http_mcp_shuffled_pairs(analysts, tmp_path, official, inference_wheel, name, record_property):
    pytest.importorskip("statsmodels")
    pytest.importorskip("pandas")
    alice, _ = analysts
    for wheel in (official[0], inference_wheel):
        install_library(tmp_path/"data", wheel)
    g = graph(name)
    rev = alice.mcp("save", graph=json.dumps(g))["revision"]
    cap = alice.http("build", revision=rev, inputs=json.dumps({"source": source(name)}))["capsule_id"]
    records = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=cap, retain_forms=True)
        assert row == alice.http("result", capsule=cap, run=row["run_id"])
        records[call.__name__] = row
    assert len({v["run_id"] for v in records.values()}) == 3
    for row in records.values():
        assert row == dict(records["cli"], run_id=row["run_id"])
    checks = verify_output(row, name)
    record_property("surfaces", json.dumps(dict(operator=name, capsule=cap, revision=rev, checks=checks,
                                               runs={k: v["run_id"] for k, v in records.items()})))


@pytest.mark.parametrize("old,new,expected", [
    ("1.2.0", "1.3.0", "f6409106ae5b5bd4e6cec03c2564ad2e5c213efc269c1141ef3ee7e997454bf6"),
    ("1.3.0", "1.4.0", "f916ae7502a36b206926175ba2ebed3f5317f333e24189697f9e78e16f05c5c1"),
])
def test_upgrade_preserves_previous_graph_and_frozen_plan(workspace, tmp_path, old, new, expected, record_property):
    name = "ttest_one_sample"
    previous = stats.build(tmp_path / "old", version=old)
    assert _hash(previous) == expected
    install_library(workspace.data, previous)
    text = source(name)
    cap = _build(workspace, graph(name, old), text)
    path = workspace.capsules / cap / "plan.json"
    before = path.read_bytes()
    first = workspace.run(cap, retain_forms=True)
    verify_output(first, name, old)
    install_library(workspace.data, stats.build(tmp_path / "new", version=new))
    assert _build(workspace, graph(name, old), text) == cap
    other = _build(workspace, graph(name, new), text)
    assert other != cap
    current = workspace.run(other, retain_forms=True)
    verify_output(current, name, new)
    assert current["revision"] != first["revision"] and current["result"] == first["result"]
    uninstall_library(workspace.data, stats.LIBRARY["name"], old)
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.build(first["revision"], json.dumps({"source": text}))
    assert exc.value.code == "build_failed"
    replay = workspace.run(cap, retain_forms=True)
    assert replay["run_id"] != first["run_id"] and replay == dict(first, run_id=replay["run_id"])
    assert path.read_bytes() == before
    record_property("upgrade", json.dumps(dict(previous=cap, updated=other, plan_sha256=_hash(path),
                                               revisions=[first["revision"], current["revision"]],
                                               runs=[first["run_id"], current["run_id"], replay["run_id"]])))
