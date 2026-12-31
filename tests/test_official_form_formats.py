"""Cross-format Form identity with the external wheel (docs/protocol/capsule-run.md)."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from statistics import pstdev
from zipfile import ZipFile

import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from operonsi.libraries import LibraryError, install_library, uninstall_library
from scripts.build_official_library import LIBRARY, build, inspect_wheel


# Same four observations: include a true zero, blanks, numeric-looking labels,
# and annotations requiring delimiter, quote and newline handling.
ROWS = [
    {"x": 1, "y": 2, "label": '甲,"A"', "batch": "001"},
    {"y": None, "batch": "001", "x": 3, "label": None},
    {"label": "乙\tB\n2", "x": -1, "y": 4, "batch": "002"},
    {"x": None, "y": 0, "batch": "002", "label": "末"},
]


def _inputs():
    for kind, delimiter, fields in (("csv", ",", ["label", "y", "x", "batch"]),
                                    ("tsv", "\t", ["batch", "label", "x", "y"])):
        stream = StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(ROWS)
        yield kind, kind + "_header", ("\ufeff" if kind == "csv" else "") + stream.getvalue()
    yield "records", "json", json.dumps(ROWS, ensure_ascii=False)
    columns = {field: [row[field] for row in ROWS] for field in ("y", "batch", "label", "x")}
    yield "columns", "json", json.dumps(columns)


def _node(name, source, **params):
    ref = {"library_id": LIBRARY["name"], "library_version": LIBRARY["version"], "operator_id": "operonsi-seed." + name}
    port = "text" if name == "read_table" else "form"
    return dict(id=name, operator=ref, inputs={port: source}, params=params)


def _graph(kind):
    return dict(graph_id="tabular_formats", inputs={"table": {"type": "text", "file": "matrix.txt"}},
                nodes=[_node("read_table", "input.table", format=kind, columns="x,y", info_columns="label,batch"),
                       _node("describe", "read_table.form"),
                       _node("missing", "read_table.form", dim="sample", threshold=0),
                       _node("scale_features", "missing.form", dim="sample"),
                       _node("to_csv", "scale_features.form")],
                outputs={"text": "to_csv.csv"})


@pytest.fixture(scope="module")
def official(tmp_path_factory):
    wheel = build(tmp_path_factory.mktemp("official"))
    return wheel, inspect_wheel(wheel)


@pytest.fixture
def workspace(tmp_path, official):
    wheel, pins = official
    ws = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    from runtime_assets import install
    install(ws.data)
    installed = install_library(ws.data, wheel)
    assert installed["digest"] == pins["sha256"]
    return ws


def _check_result(record):
    outputs = {step["id"]: step["outputs"] for step in record["steps"]}
    form = outputs["read_table"]["form"]
    assert form == {
        "dims": ["sample", "feature"],
        "labels": {"sample": {"0": 0, "1": 1, "2": 2, "3": 3}, "feature": {"x": 0, "y": 1}},
        "data": [[1.0, 2.0], [3.0, None], [-1.0, 4.0], [None, 0.0]],
        "info": {"missing_code": None, "label": ['甲,"A"', "", "乙\tB\n2", "末"],
                 "batch": ["001", "001", "002", "002"]},
        "axis_info": {"sample": ["label", "batch"]},
    }
    assert outputs["missing"]["summary"]["kept_labels"] == ["0", "2"]
    assert outputs["missing"]["form"]["data"] == [[1.0, 2.0], [-1.0, 4.0]]
    result = record["result"]
    assert result == {"text": outputs["to_csv"]["csv"]}
    scores = outputs["scale_features"]["form"]
    assert outputs["describe"]["summary"]["global"] == {
        "min": -1, "max": 4, "mean": 1.5, "std": pstdev([-1, 0, 1, 2, 3, 4]), "n_valid": 6, "n_missing": 2,
    }
    assert scores["labels"]["sample"] == {"0": 0, "2": 1}
    assert scores["data"] == [[1.0, -1.0], [-1.0, 1.0]]
    assert scores["info"] == {"missing_code": None, "representation": "scaled",
                              "label": ['甲,"A"', "乙\tB\n2"], "batch": ["001", "002"]}
    assert list(csv.reader(StringIO(result["text"], newline=""))) == [
        ["x", "y", "label", "batch"], ["1.0", "-1.0", '甲,"A"', "001"], ["-1.0", "1.0", "乙\tB\n2", "002"],
    ]


def test_frozen_adjacent_measurements_after_uninstall(workspace, record_property):
    names = ("scale_features", "robust_scale", "zscore")
    graph = dict(graph_id="offset", inputs={"table": {"type": "text", "file": "offset.csv"}},
                 nodes=[_node("read_table", "input.table", format="csv_header"),
                        *[_node(name, "read_table.form", dim="sample") for name in names]],
                 outputs={})
    text = f"x\n{2**53}\n{2**53 + 2}\n"
    revision = workspace.save(json.dumps(graph))["revision"]
    capsule = workspace.build(revision, json.dumps({"table": text}))["capsule_id"]
    frozen = workspace.export_capsule(capsule)
    uninstall_library(workspace.data, LIBRARY["name"], LIBRARY["version"])
    run = workspace.run(capsule, retain_forms=True)
    assert run["status"] == "succeeded" and not run.get("reused_steps")
    assert run["steps"][0]["outputs"]["form"]["data"] == [[2**53], [2**53 + 2]]
    assert run["result"] == {}
    steps = {s["id"]: s["outputs"] for s in run["steps"]}
    for name in names:
        score = 0.7071067690849304 if name == "zscore" else 1.0
        assert steps[name]["form"]["data"] == [[-score], [score]]
    assert workspace.export_capsule(capsule) == frozen
    record_property("offset", json.dumps(dict(capsule=capsule, revision=revision, run=run["run_id"],
                                               result_sha256=run["result_sha256"])))


def test_reader_computation_writer_round_trip(workspace, record_property):
    """Use ordinary ports for all three roles under docs/protocol/operator.md."""
    raw = '001,2,"甲,乙"\r\n1,6,"丙""丁"\r\n009,,"换\n行"\r\n'
    expected = 'value,id,note\r\n-1.0,001,"甲,乙"\r\n1.0,1,"丙""丁"\r\n,009,"换\n行"\r\n'
    graph = dict(graph_id="writer_round_trip", inputs={"table": {"type": "text", "file": "input.csv"}},
                 nodes=[_node("read_table", "input.table", format="csv_no_header",
                              column_names="id,value,note", info_columns="id,note"),
                        _node("scale_features", "read_table.form", dim="sample"),
                        _node("to_csv", "scale_features.form")],
                 outputs={"table_csv": "to_csv.csv"})
    revision = workspace.save(json.dumps(graph))["revision"]
    capsule = workspace.build(revision, json.dumps({"table": raw}))["capsule_id"]
    plan = workspace.export_capsule(capsule)
    record = workspace.run(capsule, retain_forms=True)
    reader, scale, writer = record["steps"]
    assert [step["operator"] for step in record["steps"]] == [node["operator"] for node in graph["nodes"]]
    assert reader["outputs"]["form"]["data"] == [[2], [6], [None]]
    assert writer["outputs"] == {"csv": expected}
    assert record["result"] == {"table_csv": expected}
    exported = workspace.export(capsule, record["run_id"], output="table_csv")["files"]["result.csv"]
    assert exported["content"] == expected and exported["sha256"] == sha256(expected.encode()).hexdigest()
    second = dict(graph_id="read_export", inputs={"file": {"type": "text", "file": "result.csv"}},
                  nodes=[_node("read_table", "input.file", format="csv_header", info_columns="id,note")], outputs={})
    second_revision = workspace.save(json.dumps(second))["revision"]
    again = workspace.build(second_revision, json.dumps({"file": exported["content"]}))["capsule_id"]
    reread = workspace.run(again, retain_forms=True)
    assert reread["result"] == {} and workspace.result(again, reread["run_id"]) == reread
    restored = reread["steps"][0]["outputs"]["form"]
    scaled = scale["outputs"]["form"]
    assert restored["data"] == scaled["data"] == [[-1], [1], [None]]
    assert restored["info"]["id"] == ["001", "1", "009"]
    # CSV carries the cells and annotations, not the transformation history.
    assert scaled == {**restored, "info": {**restored["info"], "representation": "scaled"}}
    assert workspace.result(capsule, record["run_id"]) == record
    assert workspace.export_capsule(capsule) == plan
    record_property("writer_round_trip", json.dumps(dict(
        capsule=capsule, run=record["run_id"], revision=revision, result_sha256=record["result_sha256"],
        csv_sha256=exported["sha256"], read_capsule=again, read_run=reread["run_id"],
        rows=len(restored["data"]), acceptance=False)))


def test_identical_form_and_results_across_formats(workspace, official, record_property):
    _, pins = official
    cases = {}
    baseline = None
    previous = None
    for layout, kind, text in _inputs():
        saved = workspace.save(json.dumps(_graph(kind)), base_revision=previous)
        previous = saved["revision"]
        capsule = workspace.build(saved["revision"], json.dumps({"table": text}))["capsule_id"]
        record = workspace.run(capsule, retain_forms=True)
        assert record["status"] == "succeeded" and record["revision"] == saved["revision"]
        assert workspace.result(capsule, record["run_id"]) == record
        for step in record["steps"]:
            name = step["operator"]["operator_id"]
            assert [step["metadata_sha256"], step["source_sha256"]] == pins["operators"][name]
        _check_result(record)
        if baseline is None:
            baseline = record
        assert record["steps"] == baseline["steps"]
        assert record["result"] == baseline["result"]
        assert record["result_sha256"] == baseline["result_sha256"]
        cases[layout] = dict(format=kind, source=text, input_sha256=sha256(text.encode()).hexdigest(),
                             revision=record["revision"], capsule=capsule, run=record["run_id"],
                             outputs={s["id"]: s["outputs_sha256"] for s in record["steps"]},
                             result_sha256=record["result_sha256"])
    for key in ("input_sha256", "capsule", "run"):
        assert len({case[key] for case in cases.values()}) == 4
    assert len({case["revision"] for case in cases.values()}) == 3
    assert cases["columns"]["revision"] == cases["records"]["revision"]
    record_property("official_formats", json.dumps(dict(
        acceptance=False, source="synthetic", wheel=pins["sha256"], cases=cases,
        steps=baseline["steps"], result=baseline["result"]), allow_nan=False, ensure_ascii=False))


@pytest.mark.parametrize("kind,text", [
    ("csv_header", "x,y,label,batch\n1,2,A\n"),
    ("tsv_header", "x\ty\tlabel\tbatch\n1\tbad\tA\t1\n"),
    ("json", '[{"x":1,"y":2,"y":3,"label":"A","batch":"1"}]'),
    ("json", '{"x":[1],"y":[2,3],"label":["A"],"batch":["1"]}'),
])
def test_invalid_input_stops_at_reader(workspace, kind, text, record_property):
    saved = workspace.save(json.dumps(_graph(kind)))
    capsule = workspace.build(saved["revision"], json.dumps({"table": text}))["capsule_id"]
    with pytest.raises(analysis.AnalysisError) as caught:
        workspace.run(capsule)
    assert caught.value.code == "step_failed"
    path = workspace.capsules / capsule / "runs" / (caught.value.details["run_id"] + ".json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "failed" and "result" not in record
    step, = record["steps"]
    assert step["id"] == "read_table" and step["status"] == "failed" and "outputs" not in step
    record_property("official_invalid_format", json.dumps(dict(
        acceptance=False, format=kind, input_sha256=sha256(text.encode()).hexdigest(),
        capsule=capsule, run=record["run_id"], step=step, error=record["error"]), allow_nan=False))


def test_abalone_all_rows_and_layouts(workspace, record_property):
    # Nash et al., UCI Abalone (10.24432/C55C7W).
    if path := os.getenv("OPERONSI_ABALONE_ARCHIVE"):
        with ZipFile(path) as archive:
            raw = archive.read("abalone.data")
    else:
        raw = (Path(__file__).resolve().parent / "fixtures/observations/abalone.data").read_bytes()
    checksum = sha256(raw).hexdigest()
    assert checksum == "de37cdcdcaaa50c309d514f248f7c2302a5f1f88c168905eba23fe2fbc78449f"
    text = raw.decode("ascii")
    rows = [line.split(",") for line in text.splitlines()]
    assert len(rows) == 4177 and all(len(row) == 9 for row in rows)
    names = "category,length,diameter,height,whole,shucked,viscera,shell,rings"
    values = [[float(item) for item in row[1:]] for row in rows]
    groups = [row[0] for row in rows]
    assert [groups.count(key) for key in ("F", "I", "M")] == [1307, 1342, 1528]
    cases = {}
    revision = None
    for label, source, options in [
        ("numeric", "".join(",".join(row[1:]) + "\n" for row in rows), {"format": "csv_no_header"}),
        ("original", text, {"format": "csv_no_header", "column_names": names}),
        ("csv", names + "\n" + text, {"format": "csv_header"}),
        ("tsv", text.replace(",", "\t"), {"format": "tsv_no_header", "column_names": names}),
        ("json", json.dumps(dict(zip(names.split(","), zip(*rows), strict=True))), {"format": "json"}),
    ]:
        if label != "numeric":
            options["info_columns"] = "category"
        graph = dict(graph_id="abalone", inputs={"table": {"type": "text", "file": "abalone.txt"}},
                     nodes=[_node("read_table", "input.table", **options),
                            _node("to_csv", "read_table.form")],
                     outputs={"export": "to_csv.csv"})
        revision = workspace.save(json.dumps(graph), base_revision=revision)["revision"]
        capsule = workspace.build(revision, json.dumps({"table": source}))["capsule_id"]
        run = workspace.run(capsule, retain_forms=True)
        assert run["status"] == "succeeded" and not run.get("reused_steps")
        assert set(run["result"]) == {"export"}
        form = run["steps"][0]["outputs"]["form"]
        assert form["data"] == values
        exported = list(csv.reader(StringIO(run["result"]["export"])))
        assert len(exported) == 4178
        assert [[float(v) for v in row[:8]] for row in exported[1:]] == values
        if label != "numeric":
            assert form["info"]["category"] == groups == [row[-1] for row in exported[1:]]
        cases[label] = dict(revision=revision, capsule=capsule, run=run["run_id"],
                            rows=len(form["data"]), result=run["result_sha256"])
    assert len({case["result"] for key, case in cases.items() if key != "numeric"}) == 1
    record_property("abalone", json.dumps(dict(source_sha256=checksum, cases=cases, acceptance=False)))


@pytest.mark.parametrize("variable,version,digest", [
    ("OPERONSI_PREVIOUS_SEED", "2.0.3", "b761f3ecbfca2d977f09dcd6f586c5fbd60d5a3105d530eeb5864a409abbfbbf"),
    ("OPERONSI_SEED_210", "2.1.0", "923873eee08787d4c4094212512aeaf4793c87092c2a2858fbd56ca519380978"),
])
def test_old_mixed_library_is_rejected_without_rebinding_reader(workspace, record_property, variable, version, digest):
    if not os.getenv(variable):
        pytest.skip(f"Local {version} release wheel required")
    wheel = Path(os.environ[variable])
    assert sha256(wheel.read_bytes()).hexdigest() == digest
    before = analysis.discover(data=workspace.data)
    with ZipFile(wheel) as old:
        assert "operon_library/operon-seed/library.json" in old.namelist()
        assert not any(name.startswith("operonsi_library/") for name in old.namelist())
    with pytest.raises(LibraryError, match="exactly one operonsi_library/") as rejected:
        install_library(workspace.data, wheel)
    assert rejected.value.code == "library_wheel_invalid" and rejected.value.field == "wheel"
    assert before == analysis.discover(data=workspace.data)
    node = _node("read_table", "input.table", format="csv" if version == "2.0.3" else "csv_header",
                 info_columns="batch")
    node["operator"]["library_version"] = version
    graph = dict(graph_id="historical", inputs={"table": {"type": "text", "file": "data.csv"}},
                 nodes=[node], outputs={})
    with pytest.raises(analysis.AnalysisError, match="unavailable operator") as caught:
        workspace.save(json.dumps(graph))
    assert caught.value.code == "invalid_graph" and version in str(caught.value)
    assert sha256(wheel.read_bytes()).hexdigest() == digest
    record_property("prior_seed", json.dumps(dict(acceptance=False, version=version, sha256=digest,
                                                  install=rejected.value.as_dict(), save=caught.value.code)))


def test_reader_example_and_writer_export_keep_the_exact_release(workspace, record_property):
    from runtime_assets import install
    install(workspace.data)
    version = LIBRARY["version"]
    name = LIBRARY["name"]
    binding = dict(library_id=name, library_version=version, operator_id="operonsi-seed.read_table")
    listing = analysis.discover(data=workspace.data, **binding)
    assert analysis.discover(data=workspace.data, query=f"{name}@{version} 无表头 csv_no_header") == listing
    op, = listing["operators"]
    desc, = listing["operator_descriptions"]
    assert all(op[k] == desc[k] == v for k, v in binding.items())
    hints = desc["parameter_help"]
    assert hints.keys() == op["parameters"].keys()
    assert {c["value"] for c in hints["format"]["choices"]} == {
        "csv_header", "csv_no_header", "tsv_header", "tsv_no_header", "json"}
    assert all("001" in hints["info_columns"][lang] for lang in ("zh", "en"))
    example = listing["example"]
    spec = example["graph"]
    node, = spec["nodes"]
    assert node["operator"] == binding and node["params"]["format"] == "csv_no_header"
    assert spec["outputs"] == {}
    spec["nodes"].append(_node("to_csv", "reader.form"))
    spec["outputs"]["table"] = "to_csv.csv"
    inputs = json.dumps(example["inputs"])
    spec["inputs"]["source"]["file"] = "private-measurements.csv"
    portable = dict(spec, inputs={"source": {"type": "text"}})
    saved = workspace.save(json.dumps(spec))
    revision = saved["revision"]
    assert saved["graph"] == portable
    assert json.loads(workspace.export_graph(json.dumps(spec))["document"]) == portable
    assert workspace.save(json.dumps(portable)) == saved
    cap = workspace.build(revision, inputs)["capsule_id"]
    plan = workspace.export_capsule(cap)
    first = workspace.run(cap, retain_forms=True)
    expected = "value,batch\r\n2.0,001\r\n4.0,1\r\n6.0,001\r\n"
    assert first["steps"][0]["outputs"]["form"]["info"]["batch"] == ["001", "1", "001"]
    assert first["result"] == {"table": expected}
    assert [step["operator"] for step in first["steps"]] == [n["operator"] for n in spec["nodes"]]
    assert workspace.build(revision, inputs)["capsule_id"] == cap
    uninstall_library(workspace.data, name, version)
    assert workspace.show(revision)["graph"] == portable
    with pytest.raises(analysis.AnalysisError, match="unavailable operator") as caught:
        workspace.build(revision, inputs)
    assert caught.value.code == "build_failed" and version in str(caught.value)
    replay = workspace.run(cap, retain_forms=True)
    assert replay["run_id"] != first["run_id"] and not replay.get("reused_steps")
    assert replay["steps"] == first["steps"] and replay["result_sha256"] == first["result_sha256"]
    bundle = workspace.export(cap, replay["run_id"], output="table")
    assert bundle["files"] == {"result.csv": dict(content=expected, bytes=len(expected.encode()),
                                                  sha256=sha256(expected.encode()).hexdigest(), media_type="text/csv")}
    assert workspace.export_capsule(cap) == plan and workspace.result(cap, first["run_id"]) == first
    record_property("seed_versions", json.dumps(dict(
        acceptance=False, version=version, revision=revision, capsule=cap, runs=[first["run_id"], replay["run_id"]],
        plan_sha256=sha256(exchange.unpack(exchange.decode(plan["files"][exchange.NAME]["content"]))).hexdigest(),
        result=first["result_sha256"],
        csv_sha256=bundle["files"]["result.csv"]["sha256"], rejected=caught.value.code)))
