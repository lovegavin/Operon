"""Exercise exact partition bindings and cross-system exchange under docs/protocol/capsule-run.md."""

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
from scripts import build_partition_library as partition
from test_analysis_surfaces import analysts
from test_official_form_formats import _node, official, workspace
from test_partition_evidence import IDS, LEFT, RIGHT, verify
from test_public_case_matrix import _hash, _verify, _write


@pytest.fixture(params=["pairs", "information"])
def group(request):
    return request.param


def graph(group, key="object_id"):
    operators = {"pairs": partition.PAIRS, "information": partition.INFORMATION}[group]
    sources = {side: {"type": "text", "file": side + ".csv"} for side in ("left", "right")}
    nodes = [dict(_node("read_table", "input." + side, format="csv_header",
                        columns="cluster", info_columns=key), id=side) for side in sources]
    writers, outputs = [], {}
    for name in sorted(operators):
        binding = dict(library_id="operonsi-partition", library_version=partition.LIBRARY["version"], operator_id="partition." + name)
        nodes.append(dict(id=name, operator=binding, inputs=dict(left="left.form", right="right.form"),
                          params=dict(sample_key=key)))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    return dict(graph_id="partition_" + group, inputs=sources, nodes=nodes + writers, outputs=outputs)


def raw(invalid=False):
    output = {}
    for side, values in (("left", LEFT), ("right", RIGHT)):
        stream = StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["object_id", "cluster"])
        pairs = list(zip(IDS, values, strict=True))
        if side == "right":
            pairs.reverse()
            if invalid:
                pairs[0] = ("unexpected", pairs[0][1])
        writer.writerows(pairs)
        output[side] = stream.getvalue()
    return output


def verify_run(record, g, *, key="object_id", columns=None):
    import pandas as pd

    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert len(record["steps"]) == 10 and record["revision"] == analysis._digest(g)
    assert record["result"].keys() == record["file_sha256"].keys() == g["outputs"].keys()
    outputs = {}
    for step, node in zip(record["steps"], g["nodes"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
        outputs[step["id"]] = step["outputs"]
    inputs = {side: outputs[side]["form"] for side in ("left", "right")}
    if columns is None:
        columns = dict(left=dict(zip(IDS, LEFT, strict=True)), right=dict(zip(IDS[::-1], RIGHT[::-1], strict=True)))
    for side, form in inputs.items():
        assert form["info"] == {key: list(columns[side]), "missing_code": None}
        assert form["axis_info"] == {"sample": [key]}
        assert form["data"] == [[v] for v in columns[side].values()]
    checks = {}
    for name in g["outputs"]:
        ref, expected, actual, error, limit = verify(name, inputs, outputs[name], key)
        text = record["result"][name]
        assert outputs["write_" + name]["csv"] == text
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
        frame = pd.read_csv(StringIO(text), float_precision="round_trip")
        assert list(frame.columns) == list(expected) and frame.values.tolist() == [actual]
        checks[name] = dict(reference=ref, expected=expected, observed=actual, error=error, tolerance=limit)
    return checks


def save(ws, folder, row, g, graph_bytes, *, inputs=None):
    if inputs is None:
        inputs = raw()
    folder.mkdir(parents=True)
    files = ws.export_capsule(row["capsule_id"], row["run_id"], format="operonsi")["files"]
    filename = g["graph_id"] + ".opgraph"
    items = {filename: graph_bytes, exchange.NAME: exchange.decode(files[exchange.NAME]["content"]),
             "record.json": files["record.json"]["content"].encode()}
    for key, value in {**inputs, **row["result"]}.items():
        items[key + ".csv"] = value.encode()
    for name, data in items.items():
        with (folder / name).open("xb") as f:
            f.write(data)
    return _verify(row, folder, g["graph_id"], g, inputs, folder / filename)


@pytest.fixture(scope="module")
def partition_wheel(tmp_path_factory):
    return partition.build(tmp_path_factory.mktemp("partition"))


def test_frozen_partitions_remain_independent(workspace, partition_wheel, tmp_path, record_property, group):
    pytest.importorskip("sklearn")
    pytest.importorskip("pandas")
    installed = install_library(workspace.data, partition_wheel)
    g = graph(group)
    doc = workspace.export_graph(json.dumps(g))
    assert doc["filename"] == g["graph_id"] + ".opgraph"
    revision = workspace.save(json.dumps(g))["revision"]
    cap, bad = [workspace.build(revision, json.dumps(raw(invalid)))["capsule_id"] for invalid in (False, True)]
    path = workspace.capsules / cap / "plan.json"
    original = path.read_bytes()
    plan = json.loads(original)
    saved, _, pairs = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == g and len(pairs) == 6
    for name in g["outputs"]:
        key = ("operonsi-partition", installed["version"], "partition." + name)
        prefix = frozen._operator_dir(key)
        doc_text = plan["files"][prefix + "/operator.md"]
        assert all(k in doc_text for k in ("sample_key", "info.missing_code", "info.encoders"))
        validation.check(key, pairs[key], plan["files"][prefix + "/validation.json"].encode())
    uninstall_library(workspace.data, installed["name"], installed["version"])
    with pytest.raises(analysis.AnalysisError) as error:
        workspace.run(bad, retain_forms=True)
    assert error.value.code == "step_failed"
    failed = workspace.result(bad, error.value.details["run_id"], include_failed=True)["record"]
    assert failed["status"] == "failed" and "result" not in failed
    assert [s["status"] for s in failed["steps"]] == ["succeeded", "succeeded", "failed"]
    row = workspace.run(cap, retain_forms=True)
    checks = verify_run(row, g)
    assert path.read_bytes() == original
    folder = Path(os.getenv("OPERONSI_PARTITION_OUT", tmp_path / "out")) / group
    proof = dict(save(workspace, folder, row, g, doc["document"].encode()), system=sys.platform, acceptance=False,
                 checks=checks, failed=failed["run_id"], wheel=_hash(partition_wheel))
    _write(folder / "failed.json", failed)
    _write(folder / "proof.json", proof)
    record_property("partition_graph", json.dumps(proof, allow_nan=False))


@pytest.mark.skipif(not os.getenv("OPERONSI_PARTITION_PEER"), reason="Requires the opposite system's frozen capsule")
def test_opposite_system_recomputes_from_inputs(tmp_path, record_property, group):
    peer = Path(os.environ["OPERONSI_PARTITION_PEER"]) / group
    g = graph(group)
    graph_file = peer / (g["graph_id"] + ".opgraph")
    ws = analysis.Workspace(tmp_path / "receiver", {"username": "bob", "created_at": "test"})
    assert list_libraries(ws.data) == []
    needed = {node["operator"]["library_id"] for node in g["nodes"]}
    assert needed.isdisjoint(op["library_id"] for op in analysis.discover(data=ws.data)["operators"])
    before = {p.name: _hash(p) for p in peer.iterdir()}
    proof = json.loads((peer / "proof.json").read_bytes())
    assert {proof["system"], sys.platform} == {"win32", "linux"}
    original = json.loads((peer / "record.json").read_bytes())["record"]
    meta = _verify(original, peer, g["graph_id"], g, raw(), graph_file)
    assert all(proof[k] == v for k, v in meta.items())
    archive = (peer / exchange.NAME).read_bytes()
    cap = ws.inspect_capsule(archive)["capsule_id"]
    assert cap == proof["capsule"]
    ws.import_capsule(archive, cap)
    replay = ws.run(cap, retain_forms=True)
    checks = verify_run(replay, g)
    report = ws.compare(cap, replay["run_id"], (peer / "record.json").read_text(encoding="utf8"))
    assert report["match"] and report["result_match"] and not report["port_differences"]
    assert report["reused_steps"] == report["reference_reused_steps"] == 0 and not report["remote"]
    assert replay == dict(original, run_id=replay["run_id"]) and replay["run_id"] != original["run_id"]
    # Preserve the verified sender graph. Exporting a new graph would require installed libraries.
    folder = Path(os.environ["OPERONSI_PARTITION_REPLAY"]) / group
    proof = dict(save(ws, folder, replay, g, graph_file.read_bytes()), system=sys.platform,
                 checks=checks, comparison=report, original_sha256=before, acceptance=False)
    assert proof["plan_sha256"] == meta["plan_sha256"]
    assert list_libraries(ws.data) == []
    assert before == {p.name: _hash(p) for p in peer.iterdir()}
    _write(folder / "proof.json", proof)
    record_property("partition_replay", json.dumps(proof, allow_nan=False))


def test_partition_comparison_on_each_interface(analysts, tmp_path, official, partition_wheel, record_property, group):
    pytest.importorskip("sklearn")
    pytest.importorskip("pandas")
    alice, _ = analysts
    for wheel in (official[0], partition_wheel):
        install_library(tmp_path / "data", wheel)
    g = graph(group)
    rev = alice.mcp("save", graph=json.dumps(g))["revision"]
    cap = alice.http("build", revision=rev, inputs=json.dumps(raw()))["capsule_id"]
    records = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=cap, retain_forms=True)
        assert row == alice.http("result", capsule=cap, run=row["run_id"])
        records[call.__name__] = row
    assert len({v["run_id"] for v in records.values()}) == 3
    for row in records.values():
        assert row == dict(records["cli"], run_id=row["run_id"])
    proof = dict(acceptance=False, capsule=cap, revision=rev, checks=verify_run(row, g), records=records)
    record_property("partition_interfaces", json.dumps(proof, allow_nan=False))
