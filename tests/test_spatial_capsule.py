"""Spot alignment, blind assignment and replay per docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import platform
import random

import pytest

from operonsi import analysis
from runtime_assets import install
from operonsi.libraries import install_library, uninstall_library
from scripts import build_official_library as official, build_spatial_library as spatial
from scripts.check_form_info import check_writes


def graph(*, annotated, clusters=7, name="人脑皮层 · 空间分区 151673", writer=False):
    def node(name, op, inputs, **params):
        identity = official.LIBRARY if op.startswith("operonsi-seed.") else spatial.LIBRARY
        ref = dict(library_id=identity["name"], library_version=identity["version"], operator_id=op)
        return dict(id=name, operator=ref, inputs=inputs, params=params)

    inputs = {"counts": {"file": "counts.csv", "type": "text"}}
    nodes = [
        node("matrix", "operonsi-seed.read_table", {"text": "input.counts"},
             info_columns="spot,row,col,x,y,total", format="csv_header", representation="counts"),
        node("depth", "spatial.normalize", {"form": "matrix.form"}, target=10000),
        node("lattice", "spatial.neighbors", {"form": "matrix.form"}),
        node("scale", "operonsi-seed.scale_features", {"form": "depth.form"}, dim="sample", max_value=5),
        node("smooth", "spatial.smooth", {"form": "scale.form", "graph": "lattice.graph"}, rounds=4),
        node("domains", "spatial.partition", {"form": "smooth.form"}, clusters=clusters, seed=42, iterations=100),
    ]
    outputs = {}
    if annotated:
        inputs["reference"] = {"file": "reference.csv", "type": "text"}
        nodes.insert(0, node("labels", "spatial.read_reference", {"text": "input.reference"}))
        nodes.append(node("evaluate", "spatial.agreement",
                          {"assignments": "domains.assignments", "reference": "labels.form"}))
    if writer:
        nodes.append(node("write", "operonsi-seed.to_csv", {"form": "domains.assignments"}))
        outputs["domains_csv"] = "write.csv"
    return dict(graph_id="spatial_domains", name=name, inputs=inputs, nodes=nodes, outputs=outputs)


@pytest.fixture
def installed(tmp_path):
    ws = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    for lib in [official, spatial]:
        install_library(ws.data, lib.build(tmp_path / "wheel"))
    install(ws.data)
    return ws


def _run(ws, graph, inputs, *, audit=False):
    saved = ws.save(json.dumps(graph))
    revision = saved["revision"]
    ws.check(revision)
    capsule = ws.build(revision, json.dumps(inputs))["capsule_id"]
    preview = ws.preview(capsule, expanded=True, require_approved=True)
    assert preview["revision"] == revision and preview["graph"] == saved["graph"]
    result = ws.run(capsule, retain_forms=True) if audit else ws.run(capsule)
    assert result["status"] == "succeeded"
    assert result["file_sha256"] == {key: sha256(value.encode()).hexdigest() for key, value in result["result"].items()}
    assert "resume_from" not in result and not result.get("reused_steps")
    assert result["revision"] == revision and result["capsule_id"] == capsule
    assert result == ws.result(capsule, result["run_id"])
    return result


def _values(record):
    return {step["id"]: step["outputs"] for step in record["steps"]}


def _evidence(record):
    return dict(capsule=record["capsule_id"], revision=record["revision"], run=record["run_id"],
                result_sha256=record["result_sha256"], file_sha256=record["file_sha256"],
                audit=record.get("retain_forms", False), result_files=sorted(record["result"]),
                steps={s["id"]: s["outputs_sha256"] for s in record["steps"]},
                ports={s["id"]: s["port_sha256"] for s in record["steps"]})


def _shuffle(reference):
    header, *lines = reference.splitlines()
    ids, labels = zip(*(line.split(",") for line in lines), strict=True)
    shuffled = list(labels)
    random.Random(0).shuffle(shuffled)
    return header + "\n" + "".join(f"{key},{v}\n" for key, v in zip(ids, shuffled, strict=True))


def check_public_rows(raw, record):
    """Reconcile the matrix, four Form stages and plotted points with the two input files."""
    header, *rows = csv.reader(StringIO(raw["counts"], newline=""), strict=True)
    fields, features = header[:6], header[6:]
    assert fields == ["spot", "row", "col", "x", "y", "total"]
    assert len(rows) == 3639 and len(set(features)) == len(features) == 32
    annotations = {name: [row[i] for row in rows] for i, name in enumerate(fields)}
    spots = annotations["spot"]
    assert len(set(spots)) == len(rows)
    samples = {str(i): i for i in range(len(rows))}
    outputs = _values(record)
    assert outputs["matrix"]["form"]["data"] == [[int(value) for value in row[6:]] for row in rows]
    for stage in ("matrix", "depth", "scale", "smooth"):
        form = outputs[stage]["form"]
        assert form["dims"] == ["sample", "feature"] and form["axis_info"] == {"sample": fields}
        assert form["labels"] == {"sample": samples, "feature": {key: i for i, key in enumerate(features)}}
        assert {key: form["info"][key] for key in fields} == annotations
    names, *pairs = csv.reader(StringIO(raw["reference"], newline=""), strict=True)
    reference = dict(pairs)
    assert names == ["spot", "label"] and len(pairs) == len(reference) and reference.keys() == set(spots)
    labels = sorted(set(reference.values()) - {""})
    assert outputs["evaluate"]["summary"]["labels"] == labels
    domains = outputs["domains"]["assignments"]
    assert domains["labels"] == {"sample": samples, "feature": {"cluster": 0}}
    assert domains["info"]["spot"] == spots
    for key in ("x", "y"):
        assert domains["info"][key] == [int(value) for value in annotations[key]]
    comparison = outputs["evaluate"]["comparison"]
    if "labels" in outputs:
        source = outputs["labels"]["form"]
        assert source["info"]["spot"] == list(reference)
        encoding = {"feature": {"label": {value: i for i, value in enumerate(labels)}}}
        assert source["info"]["encoders"] == comparison["info"]["encoders"] == encoding
        assert source["data"] == [[labels.index(v) if v else None] for v in reference.values()]
        assert comparison["labels"] == {"sample": samples, "feature": {"cluster": 0, "label": 1}}
        assert comparison["axis_info"] == domains["axis_info"]
        assert comparison["info"] == dict(domains["info"], encoders=encoding)
        points = [[spot, x, y, cluster, label] for spot, x, y, (cluster, label) in zip(
            comparison["info"]["spot"], comparison["info"]["x"], comparison["info"]["y"],
            comparison["data"], strict=True)]
    else:
        points = comparison["points"]  # Historical archived records include the original JSON points.
    for row, (cluster,), point in zip(rows, domains["data"], points, strict=True):
        spot, _, _, x, y, *_ = row
        label = reference[spot]
        assert point == [spot, int(x), int(y), cluster, labels.index(label) if label else None]
    return dict(rows=len(rows), features=len(features), cells=len(rows) * len(features),
                ordered_spots_sha256=analysis._digest(spots), points_sha256=analysis._digest(points))


def check_domain_csv(record, data):
    assert data == record["result"]["domains_csv"].encode("utf-8")
    header, *rows = csv.reader(StringIO(data.decode("utf-8"), newline=""), strict=True)
    assert header == ["cluster", "spot", "x", "y"]
    steps = {s["id"]: s for s in record["steps"]}
    assert steps["write"]["outputs"]["csv"] == record["result"]["domains_csv"]
    if "port_sha256" in steps["write"]:
        assert record["file_sha256"] == {"domains_csv": sha256(data).hexdigest()}
    else:
        assert "file_sha256" not in record
    if "assignments" not in steps["domains"]["outputs"]:
        # Recover the writer's entire input for this fixed four-column format from the delivered bytes.
        form = dict(dims=["sample", "feature"], data=[[int(cluster)] for cluster, _, _, _ in rows],
                    labels={"sample": {str(i): i for i in range(len(rows))}, "feature": {"cluster": 0}},
                    info=dict(spot=[r[1] for r in rows], x=[int(r[2]) for r in rows],
                              y=[int(r[3]) for r in rows], missing_code=None),
                    axis_info={"sample": ["spot", "x", "y"]})
        assert analysis._digest(form) == steps["domains"]["port_sha256"]["assignments"]
    else:
        form = steps["domains"]["outputs"]["assignments"]
    info = form["info"]
    expected = [[str(cluster), spot, str(x), str(y)] for (cluster,), spot, x, y in
                zip(form["data"], info["spot"], info["x"], info["y"], strict=True)]
    assert rows == expected
    return dict(rows=len(rows), columns=header, bytes=len(data), sha256=sha256(data).hexdigest())


def _replay_without_libraries(ws, actual):
    capsule = actual["capsule_id"]
    plan = ws.export_capsule(capsule)
    for lib in [official, spatial]:
        uninstall_library(ws.data, lib.LIBRARY["name"], lib.LIBRARY["version"])
    replay = ws.run(capsule, retain_forms=True) if actual.get("retain_forms") else ws.run(capsule)
    assert replay["status"] == "succeeded" and replay["capsule_id"] == capsule
    assert replay["run_id"] != actual["run_id"] and "resume_from" not in replay
    assert not replay.get("reused_steps") and all(not s.get("reused") for s in replay["steps"])
    assert replay["steps"] == actual["steps"] and replay["result"] == actual["result"]
    assert replay["file_sha256"] == actual["file_sha256"]
    assert replay["result_sha256"] == actual["result_sha256"] == analysis._digest(actual["result"])
    assert ws.export_capsule(capsule) == plan and ws.result(capsule, actual["run_id"]) == actual
    return replay


def test_two_disconnected_pairs_and_a_missing_annotation(installed):
    counts = ("spot,row,col,x,y,total,a,b\n"
              "s0,0,0,10,2,100,8,0\ns1,0,2,13,2,200,16,0\n"
              "s2,1,9,20,4,100,0,8\ns3,1,11,24,4,100,0,8\n")
    inputs = dict(counts=counts, reference="spot,label\ns3,B\ns0,A\ns1,\ns2,B\n")
    blind = _run(installed, graph(annotated=False, clusters=2, name="pairs"), {"counts": counts}, audit=True)
    actual = _run(installed, graph(annotated=True, clusters=2, name="pairs"), inputs, audit=True)
    for step in actual["steps"]:
        for name in ("form", "assignments", "graph", "comparison"):
            if name in step["outputs"]:
                check_writes(step["outputs"][name])
    assert actual["steps"][1:-1] == blind["steps"]
    outputs = _values(actual)
    assert outputs["lattice"]["graph"]["data"] == [[i] + [None] * 5 for i in (1, 0, 3, 2)]
    assert actual["result"] == blind["result"] == {}
    stats = outputs["evaluate"]["summary"]
    assert (stats["total"], stats["evaluated"], stats["ari"], stats["matched"]) == (4, 3, 1, 3)
    ordinary = installed.run(actual["capsule_id"])
    assert ordinary["result"] == {} and not ordinary.get("retain_forms")
    for step, detail in zip(ordinary["steps"], actual["steps"], strict=True):
        assert step["outputs"] == {k: v for k, v in detail["outputs"].items() if k == "summary"}
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in detail["outputs"].items()}
    assert installed.result(actual["capsule_id"], actual["run_id"]) == actual
    _replay_without_libraries(installed, ordinary)


def test_resume_preserves_form_graph_and_summary_ports(installed, monkeypatch, record_property):
    """Check a data edge, an unconnected summary and an independent replay of the same capsule."""
    from test_analysis_checkpoints import _fail_at

    ws = installed
    counts = ("spot,row,col,x,y,total,a,b\n"
              "001,0,0,10,2,100,8,0\n1,0,2,13,2,200,16,0\n"
              "００１,1,9,20,4,100,0,8\ns3,1,11,24,4,100,0,8\n")
    saved = ws.save(json.dumps(graph(annotated=False, clusters=2, writer=True)))
    cap = ws.build(saved["revision"], json.dumps({"counts": counts}))["capsule_id"]
    ops = [node["operator"]["operator_id"] for node in saved["graph"]["nodes"]]
    records = {}
    for count in (4, 6):
        with monkeypatch.context() as patch:
            calls = _fail_at(patch, count + 1)
            with pytest.raises(analysis.AnalysisError) as stopped:
                ws.run(cap)
            assert stopped.value.code == "step_failed" and calls == ops[:count + 1]
        run = stopped.value.details["run_id"]
        records[count] = ws.result(cap, run, include_failed=True)["record"]
        assert records[count]["checkpoint"] == dict(completed=count, total=7, remote=False)
    rows = ws.list(capsule=cap)["runs"]
    assert {r["run_id"]: r["checkpoint"]["completed"] for r in rows} == {
        record["run_id"]: count for count, record in records.items()}
    lattice = records[4]["steps"][2]["outputs"]
    assert lattice["graph"]["data"] == [[i] + [None] * 5 for i in (1, 0, 3, 2)]
    for count, live in ((4, {"lattice.graph", "scale.form"}), (6, {"domains.assignments"})):
        assert {s["id"] + "." + port for s in records[count]["steps"][:count]
                for port in s["outputs"] if port != "summary"} == live
    assert lattice["summary"]["edges"] == 2
    domains = records[6]["steps"][5]["outputs"]
    assert domains["assignments"]["info"]["spot"] == ["001", "1", "００１", "s3"]
    assert set(domains["summary"]) == {"sizes", "iterations", "initial_indices", "inertia"}
    assert domains["summary"]["sizes"] == [2, 2]
    full = ws.run(cap)
    assert "resume_from" not in full and set(full["result"]) == {"domains_csv"}
    assert _values(full)["domains"] == {"summary": domains["summary"]}
    check_domain_csv(full, full["result"]["domains_csv"].encode("utf-8"))
    assert full["steps"][5]["port_sha256"]["assignments"] == analysis._digest(domains["assignments"])
    reference = ws.export_capsule(cap, full["run_id"])["files"]["record.json"]["content"]
    resumed = []
    for count, prior in records.items():
        with monkeypatch.context() as patch:
            calls = _fail_at(patch, 100)
            new = ws.run(cap, resume_from=prior["run_id"])
        assert calls == ops[count:] and new["resume_from"] == prior["run_id"] and new["reused_steps"] == count
        assert [s["port_sha256"] for s in new["steps"][:count]] == [
            s["port_sha256"] for s in prior["steps"][:count]]
        assert new["steps"] == full["steps"] and new["result"] == full["result"]
        report = ws.compare(cap, new["run_id"], reference)
        assert report["match"] and report["reused_steps"] == count and report["reference_reused_steps"] == 0
        assert report["port_differences"] == []
        assert ws.result(cap, prior["run_id"], include_failed=True)["record"] == prior
        resumed.append(dict(run=new["run_id"], source=prior["run_id"], reused=count, executed=calls))

    # Change only the iteration count in a detached comparison fixture, never a stored record.
    external = json.loads(reference)
    step = external["record"]["steps"][5]
    step["outputs"]["summary"]["iterations"] += 1
    step["port_sha256"]["summary"] = analysis._digest(step["outputs"]["summary"])
    step["outputs_sha256"] = analysis._digest(dict(step["outputs"], assignments=domains["assignments"]))
    external["sha256"] = analysis._digest(external["record"])
    report = ws.compare(cap, resumed[0]["run"], json.dumps(external))
    assert report["result_match"] and not report["match"] and not report["reference_authenticated"]
    assert [row["id"] for row in report["steps"] if not row["match"]] == ["domains"]
    assert all(row["match"] for row in report["outputs"])
    assert report["port_differences"] == [dict(
        source="domains.summary", type="json", sha256=analysis._digest(domains["summary"]),
        reference_sha256=analysis._digest(step["outputs"]["summary"]))]
    assert ws.result(cap, full["run_id"]) == full and len(ws.list(capsule=cap)["runs"]) == 5
    record_property("resume_ports", json.dumps(dict(
        independent=_evidence(full), resumed=resumed, lattice=lattice, domains=domains,
        simulated_summary_change=report), ensure_ascii=False))


def test_exact_spatial_catalog_and_bilingual_search(installed):
    def search(**args):
        listing = analysis.discover(data=installed.data, library_id="operonsi-spatial", **args)
        assert not listing.get("unsupported_operators")
        return {op["operator_id"] for op in listing["operators"]}

    assert search(library_version="1.4.1") == {"spatial." + name for name in spatial.TITLES}
    assert not search(library_version="1.3.0")
    assert not search(library_version="1.1.0")
    assert not search(library_version="1.0.2")
    assert not search(library_version="1.0.1")
    assert not search(library_version="1.0.0")
    assert search(query="六角网格") == search(query="hexagonal grid") == {"spatial.neighbors"}
    assert search(query="调整兰德") == search(query="adjusted Rand") == {"spatial.agreement"}


@pytest.mark.skipif(not os.getenv("OPERONSI_SPATIAL_INPUTS"), reason="Supply local 151673 inputs and provenance")
def test_public_spatial_replay(installed, record_property):
    path = Path(os.environ["OPERONSI_SPATIAL_INPUTS"])
    raw = {k: (path / (k + ".csv")).read_bytes().decode("utf-8") for k in ["counts", "reference"]}
    assert sha256(analysis._encode(raw)).hexdigest() == "53975f9c7b8e033e336adf820445f01a73b3eccfb3abfbad9147e5cfbd9bc37a"
    ws = installed
    blind = _run(ws, graph(annotated=False, writer=True), {"counts": raw["counts"]}, audit=True)
    actual = _run(ws, graph(annotated=True, writer=True), raw, audit=True)
    shuffled = {**raw, "reference": _shuffle(raw["reference"])}
    permuted = _run(ws, graph(annotated=True, writer=True), shuffled, audit=True)
    checked = check_public_rows(raw, actual)
    assert checked["ordered_spots_sha256"] == "0350faa365a70d09782968ce01d9f7c8abee9c486c3855ee1fbafe23153d400d"
    assert checked["points_sha256"] == "933a961bc7c9fde4fceea0cf836aee85649444d1c1dfb5f266b30e574c892e18"
    record_property("public_rows", json.dumps(checked))
    check_public_rows(shuffled, permuted)
    assert blind["steps"] == [s for s in actual["steps"] if s["id"] not in ("labels", "evaluate")]
    assert blind["steps"] == [s for s in permuted["steps"] if s["id"] not in ("labels", "evaluate")]
    assert blind["result"] == actual["result"] == permuted["result"]
    assert set(actual["result"]) == {"domains_csv"}
    metrics = _values(actual)["evaluate"]["summary"]
    assert (metrics["total"], metrics["evaluated"], metrics["unlabeled"]) == (3639, 3611, 28)
    assert metrics["ari"] == pytest.approx(0.3099148566994326, abs=1e-14, rel=0)
    shuffled_ari = _values(permuted)["evaluate"]["summary"]["ari"]
    assert shuffled_ari == pytest.approx(0.0006885694986050923, abs=1e-14, rel=0)
    delivery = ws.export(blind["capsule_id"], blind["run_id"], output="domains_csv")
    data = delivery["files"]["result.csv"]["content"].encode("utf-8")
    csv_info = check_domain_csv(blind, data)
    assert csv_info["rows"] == metrics["total"]
    assert csv_info["sha256"] == "915d09c45593e248713304037d4ac3cfd6e80ca11536dadd0561803d10af9cdf"
    record_property("blind_domain_csv", json.dumps(dict(**_evidence(blind), **csv_info)))
    ordinary = ws.run(actual["capsule_id"])
    assert not ordinary.get("retain_forms") and ordinary["result"] == actual["result"]
    assert check_domain_csv(ordinary, data) == csv_info
    for step, detail in zip(ordinary["steps"], actual["steps"], strict=True):
        assert step["outputs"] == {k: v for k, v in detail["outputs"].items() if k in {"summary", "csv"}}
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in detail["outputs"].items()}
        assert step["outputs_sha256"] == analysis._digest(detail["outputs"])
    receipt = ws.export_capsule(actual["capsule_id"], actual["run_id"])["files"]["record.json"]["content"]
    comparison = ws.compare(actual["capsule_id"], ordinary["run_id"], receipt)
    assert comparison["match"] and not comparison["port_differences"]
    replay = _replay_without_libraries(ws, ordinary)
    record_property("public_section", json.dumps(dict(
        platform=platform.platform(), python=platform.python_version(), library=spatial.LIBRARY,
        section="151673", features=32, acceptance=False, metrics=metrics, shuffled_ari=shuffled_ari,
        cases=list(map(_evidence, (blind, actual, permuted, ordinary, replay))))))
