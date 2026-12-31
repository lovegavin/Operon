"""Compare filtering before and after scaling per docs/protocol/{operator,form-info,graph}.md."""

from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sys
from time import perf_counter_ns
import tracemalloc

import pytest

from operonsi import analysis
from operonsi.libraries import install_library, uninstall_library
from scripts import build_matrix_library as matrix
from scripts.check_form_info import check_output
from test_matrix_branches import TEXT, _build, _graph, _method, _replay_peer, paired
from test_official_form_formats import _node, official, workspace
from test_public_case_matrix import _hash, _write
from test_public_trace_controls import _save


FIELDS = ["spot", "row", "col", "x", "y", "total"]
LAYOUTS = ("csv_header", "tsv_header", "csv_no_header", "tsv_no_header", "json")
LIMIT = {"integer": 0, "absolute": 1e-10, "relative": 3e-16, "writer": 0}
PREVIOUS = "241b8bf4f0c9cac99b794a1ce9eb5a13a1db6b97f709fbcbef0217e52d632318"


def _branches(layout, columns, keep, features):
    params = dict(format=layout, info_columns=",".join(FIELDS), representation="counts")
    if layout.endswith("_no_header"):
        params["column_names"] = ",".join(columns)
    selected = dict(sample_key="spot", features=json.dumps(features), samples=json.dumps(keep))
    return dict(graph_id="count_branches", inputs={"source": {"type": "text", "file": "panel.txt"}},
                nodes=[_node("read_table", "input.source", **params),
                       _method("cpm", {"form": "read_table.form"}, sample_key="spot"),
                       _method("select", {"form": "read_table.form"}, **selected),
                       dict(_method("select", {"form": "cpm.form"}, **selected), id="after"),
                       dict(_method("cpm", {"form": "select.form"}, sample_key="spot"), id="before"),
                       dict(_node("to_csv", "after.form"), id="write_after"),
                       dict(_node("to_csv", "before.form"), id="write_before")],
                outputs={"scale_then_filter": "write_after.csv", "filter_then_scale": "write_before.csv"})


def test_previous_wheel_rebuild_and_explicit_upgrade_preserve_prior_runs(workspace, tmp_path, record_property):
    old = matrix.build(tmp_path / "old", version="1.0.0")
    assert _hash(old) == PREVIOUS
    graph = _graph()
    for node in graph["nodes"]:
        if node["operator"]["library_id"] == "operonsi-matrix":
            node["operator"]["library_version"] = "1.0.0"
    ws = workspace
    install_library(ws.data, old)
    cap = _build(ws, graph)
    historic = ws.run(cap, retain_forms=True)
    files = ws.export_capsule(cap, historic["run_id"], format="operonsi")
    install_library(ws.data, matrix.build(tmp_path / "current"))
    assert _build(ws, graph) == cap
    current = _build(ws, _graph())
    assert current != cap
    upgraded = ws.run(current, retain_forms=True)
    assert upgraded["revision"] != historic["revision"] and upgraded["result"] == historic["result"]
    assert [s["outputs"] for s in upgraded["steps"]] == [s["outputs"] for s in historic["steps"]]
    uninstall_library(ws.data, "operonsi-matrix", "1.0.0")
    with pytest.raises(analysis.AnalysisError):
        ws.build(historic["revision"], json.dumps({"source": TEXT}))
    again = ws.run(cap, retain_forms=True)
    assert again["steps"] == historic["steps"] and again["result"] == historic["result"]
    assert ws.export_capsule(cap, historic["run_id"], format="operonsi") == files
    record_property("matrix_upgrade", json.dumps(dict(previous=cap, current=current, original=historic["run_id"],
        updated=upgraded["run_id"], replay=again["run_id"], previous_wheel=PREVIOUS, result=again["result_sha256"])))


def test_cpm_writer_reread_loses_state_even_for_whole_numbers(paired, record_property):
    ws = paired
    raw = "spot,row,col,x,y,total,A,B\ns1,0,0,7,4,1000000,10,20\ns2,0,2,8,4,2000000,14,16\n"
    graph = _branches("csv_header", None, ["s2", "s1"], ["B"])
    cap = _build(ws, graph, raw)
    base = ws.run(cap, retain_forms=True)
    text = base["result"]["filter_then_scale"]
    assert text == base["result"]["scale_then_filter"]
    assert text.splitlines() == ["B,spot,row,col,x,y,total", "8.0,s2,0,2,8,4,2000000", "20.0,s1,0,0,7,4,1000000"]
    graph["nodes"][0]["params"].pop("representation")
    other = _build(ws, graph, text)
    with pytest.raises(analysis.AnalysisError, match="source counts") as error:
        ws.run(other, retain_forms=True)
    failed = error.value.details["run_id"]
    missing = ws.result(other, failed, include_failed=True)["record"]
    reread = missing["steps"][0]["outputs"]["form"]
    prior = next(s for s in base["steps"] if s["id"] == "before")["outputs"]["form"]
    assert reread["data"] == prior["data"] and reread["info"] == {k:v for k,v in prior["info"].items() if k!="transform"}
    assert prior["info"]["transform"] == "cpm" and missing["steps"][-1]["id"] == "cpm" and "result" not in missing
    assert ws.result(cap, base["run_id"]) == base
    record_property("cpm_reread", json.dumps(dict(original=base["run_id"], failed=failed,
                                                  loss="transform", rejection=missing["error"]["message"])))


def _independent_panel():
    import h5py
    import numpy as np
    import pandas as pd
    from scripts.prepare_spatial_observations import DIGESTS, MATRIX, POSITIONS

    root = Path(os.environ["OPERONSI_SPATIAL_INPUTS"])
    matrix_bytes = (root.parent / "source" / MATRIX).read_bytes()
    positions = (root.parent / "source" / POSITIONS).read_bytes()
    assert sha256(matrix_bytes).hexdigest() == DIGESTS[MATRIX]
    assert sha256(positions).hexdigest() == DIGESTS[POSITIONS]
    source = root / "counts.csv"
    assert _hash(source) == "529a7d764865f0802c325c1293de0b54404f09be334bb124b9b7959dc9f1aa69"
    panel = pd.read_csv(source, dtype={key: str for key in FIELDS}).set_index("spot", drop=False)
    assert list(panel.columns[:6]) == FIELDS and panel.index.is_unique and panel.shape == (3639, 38)
    ids = pd.read_csv(BytesIO(positions), header=None, dtype=str, names=["spot", "tissue", "row", "col", "y", "x"])
    tissue = ids[ids.tissue == "1"].set_index("spot")
    assert tissue.index.is_unique and set(tissue.index) == set(panel.index)
    for name in ("row", "col", "x", "y"):
        assert tissue.loc[panel.index, name].tolist() == panel[name].tolist()
    features = list(panel.columns[6:])
    with h5py.File(BytesIO(matrix_bytes), "r") as f:
        group = f["matrix"]
        assert tuple(group["shape"][:]) == (33538, 4992)
        all_features = pd.Index(group["features/id"].asstr()[:])
        all_spots = pd.Index(group["barcodes"].asstr()[:])
        assert all_spots.is_unique and all_features.is_unique
        pointers = group["indptr"][:].astype(np.int64)
        rows = group["indices"][:]
        values = group["data"][:].astype(np.int64)
    chosen = all_spots.get_indexer(panel.index)
    indices = all_features.get_indexer(features)
    assert min(chosen) >= 0 and min(indices) >= 0 and len(set(indices)) == 32
    # Use integer prefix differences directly on the original compressed columns.
    sums = np.empty(len(values) + 1, dtype=np.int64)
    sums[0] = 0
    np.cumsum(values, out=sums[1:])
    totals = np.diff(sums[pointers])[chosen]
    assert np.array_equal(panel["total"].astype("int64"), totals)
    locations = np.full(len(all_features), -1, dtype=np.int32)
    locations[indices] = np.arange(len(indices))
    mask = np.flatnonzero(locations[rows] >= 0)
    objects = np.searchsorted(pointers[1:], mask, side="right")
    observed = np.zeros((len(all_spots), len(features)), dtype=np.int64)
    np.add.at(observed, (objects, locations[rows[mask]]), values[mask])
    assert np.array_equal(panel[features].to_numpy(), observed[chosen])
    assert (panel[features].sum(axis=1).to_numpy() < totals).all()
    return panel, totals, dict(source_sha256=DIGESTS[MATRIX], positions_sha256=DIGESTS[POSITIONS],
        panel_sha256=_hash(source), matrix_shape=[33538, 4992], totals=len(totals), cells=panel[features].size,
        total_sha256=analysis._digest(totals.tolist()), features=features, versions=dict(
            pandas=pd.__version__, numpy=np.__version__, h5py=h5py.__version__))


def _encode(frame, layout):
    # Limit this memory sample to Python allocations made during format conversion.
    already_tracing = tracemalloc.is_tracing()
    if not already_tracing:
        tracemalloc.start()
    start = perf_counter_ns()
    try:
        if layout == "json":
            text = json.dumps(frame.to_dict(orient="list"), separators=(",", ":"))
        else:
            text = frame.to_csv(index=False, sep="\t" if layout.startswith("tsv") else ",",
                                header="_no_" not in layout, lineterminator="\n")
        timing = dict(encode_ns=perf_counter_ns() - start, encoded_bytes=len(text.encode()),
                      encode_python_peak_bytes=None if already_tracing else tracemalloc.get_traced_memory()[1])
    finally:
        if not already_tracing:
            tracemalloc.stop()
    return text, timing


def _compare_record(record, table, selected, original, indices):
    import numpy as np
    import pandas as pd

    values = table.drop(columns=FIELDS)
    full = original.loc[table.index, values.columns]
    subset = original.loc[indices, selected]
    expected = {"read_table": values, "cpm": full, "select": values.loc[indices, selected],
                "before": subset, "after": subset}
    outputs = {step["id"]: step["outputs"] for step in record["steps"]}
    assert outputs["before"]["form"] == outputs["after"]["form"]
    results = {}
    for step, frame in expected.items():
        form = outputs[step]["form"]
        check_output(form)
        assert form["dims"] == ["sample", "feature"] and form["axis_info"] == {"sample": FIELDS}
        assert form["labels"]["sample"] == {str(i): j for j,i in enumerate(table.index.get_indexer(frame.index))}
        assert form["labels"]["feature"] == {k:i for i,k in enumerate(frame.columns)}
        state = {"representation":"counts"} if step in ("read_table", "select") else {"transform":"cpm"}
        assert form["info"] == dict(missing_code=None, **state, **{
            name:table.loc[frame.index, name].tolist() for name in FIELDS})
        actual = np.asarray(form["data"])
        error = np.abs(actual - frame.to_numpy())
        relative = np.divide(error, np.abs(frame.to_numpy()), out=np.zeros_like(error, dtype=float), where=frame.to_numpy()!=0)
        assert not np.any(actual[frame.to_numpy() == 0])
        assert error.max() <= LIMIT["integer" if step in ("read_table","select") else "absolute"]
        assert relative.max() <= LIMIT["relative"]
        results[step] = dict(shape=list(frame.shape), cells=frame.size, first=form["info"]["spot"][0],
                             max_abs=float(error.max()), max_relative=float(relative.max()),
                             exact_zeros=int((actual==0).sum()))
    a = record["result"]["filter_then_scale"]
    b = record["result"]["scale_then_filter"]
    assert a == b and len(record["result"]) == 2
    read = pd.read_csv(StringIO(b), dtype={key:str for key in FIELDS}, float_precision="round_trip")
    assert list(read.columns) == selected + FIELDS and read["spot"].tolist() == list(indices)
    assert np.array_equal(read[selected].to_numpy(), np.asarray(outputs["after"]["form"]["data"]))
    assert read[FIELDS].to_dict("list") == table.loc[indices,FIELDS].to_dict("list")
    assert not set(read.columns) & {"transform","representation"}
    return results


@pytest.mark.skipif(not os.getenv("OPERONSI_CPM_OUT"), reason="Needs original 151673 matrix and positions")
def test_panel_formats_and_commuting_branches(paired, record_property):
    import numpy as np
    import pandas as pd

    folder = Path(os.environ["OPERONSI_CPM_OUT"])
    folder.mkdir()
    panel, totals, source = _independent_panel()
    names = source["features"]
    keep = panel.index[::13][::-1].tolist()
    selected = names[::-3]
    expected = pd.DataFrame((panel[names].to_numpy(dtype=float) / totals[:, None]) * 1e6,
                            index=panel.index, columns=names)
    design = dict(source=source, keep=keep, selected=selected, limits=LIMIT, layouts=LAYOUTS,
                  expected_sha256=analysis._digest(expected.to_numpy().tolist()), acceptance=False)
    _write(folder / "design.json", design)
    cases = []
    for i, layout in enumerate(LAYOUTS):
        shift = i * 5
        order = names[shift:] + names[:shift]
        if i % 2:
            order.reverse()
        positions = np.roll(np.arange(len(panel)), i * 11)
        if i % 2:
            positions = positions[::-1]
        frame = panel.iloc[positions][order + FIELDS if i % 2 else FIELDS + order]
        text, timing = _encode(frame, layout)
        if layout == "json":
            decoded = pd.DataFrame(json.loads(text))
        else:
            decoded = pd.read_csv(StringIO(text), sep="\t" if layout.startswith("tsv") else ",",
                                  names=list(frame.columns) if "_no_" in layout else None,
                                  dtype={name:str for name in FIELDS})
        assert decoded.equals(frame.reset_index(drop=True))
        graph = _branches(layout, list(frame.columns), keep, selected)
        if not cases:
            fixed = graph["nodes"][1:]
        assert fixed == graph["nodes"][1:]
        start = perf_counter_ns()
        record, proof = _save(paired, folder, layout, graph, {"source": text})
        timing["build_run_export_ns"] = perf_counter_ns() - start
        directory = folder / layout
        doc = paired.export_graph(json.dumps(graph))
        assert not paired.import_graph(doc["document"])["inputs"]
        _write_bytes(directory / doc["filename"], doc["document"].encode())
        checked = _compare_record(record, frame, selected, expected, keep)
        for name, value in record["result"].items():
            path = directory / (name + ".csv")
            _write_bytes(path, value.encode())
            assert _hash(path) == proof["results"][name]
        if cases:
            assert proof["results"] == cases[0]["results"]
        case = dict(proof, layout=layout, checks=checked, timing=timing, graph_sha256=_hash(directory / doc["filename"]),
                    first_spot=frame.index[0], input_bytes=timing["encoded_bytes"], cpm_marker_in_csv=False)
        _write(directory / "proof.json", case)
        cases.append(case)
    assert len({case["run"] for case in cases}) == len({case["capsule"] for case in cases}) == len(LAYOUTS)
    assert len({case["first_spot"] for case in cases}) == len(cases)
    proof = dict(platform=sys.platform, design=_hash(folder / "design.json"), cases=cases,
                 wheel_version=matrix.LIBRARY["version"], acceptance=False, physical_delegations=0,
                 independent_replays=0, full_source_totals=len(totals))
    _write(folder / "proof.json", proof)
    record_property("cpm_panel", json.dumps(proof))


def _write_bytes(file, data):
    with file.open("xb") as out:
        out.write(data)


def _peer(layout):
    root = Path(os.environ["OPERONSI_CPM_PEER"])
    report = json.loads((root / "proof.json").read_bytes())
    assert {sys.platform, report["platform"]} == {"win32", "linux"}
    assert _hash(root / "design.json") == report["design"]
    assert [item["layout"] for item in report["cases"]] == list(LAYOUTS)
    folder = root / layout
    case = json.loads((folder / "proof.json").read_bytes())
    assert case == report["cases"][LAYOUTS.index(layout)]
    assert set(case["results"]) == {"scale_then_filter", "filter_then_scale"}
    assert _hash(folder / "count_branches.opgraph") == case["graph_sha256"]
    return folder, case


@pytest.mark.skipif(not os.getenv("OPERONSI_CPM_PEER"), reason="Needs panel exchange from the other system")
@pytest.mark.parametrize("layout", LAYOUTS)
def test_independent_count_replay_without_libraries(tmp_path, layout, record_property):
    folder, proof = _peer(layout)
    output = Path(os.environ["OPERONSI_CPM_REPLAY"]) / layout
    compared = _replay_peer(tmp_path, folder, folder, proof, output)
    assert [step["id"] for step in compared["steps"]] == [
        "read_table", "cpm", "select", "after", "before", "write_after", "write_before"]
    assert len(compared["outputs"]) == 2
    record_property("cpm_replay", json.dumps(dict(platform=sys.platform, layout=layout, **compared)))


@pytest.mark.skipif(not os.getenv("OPERONSI_CPM_PEER"), reason="Needs peer graph and local unaltered panel")
def test_rebind_panel_graph_and_isolate_subsequent_revisions(paired, record_property):
    from copy import deepcopy
    import pandas as pd

    ws = paired
    folder, proof = _peer("csv_header")
    portable = (folder / "count_branches.opgraph").read_bytes()
    assert json.loads(portable)["inputs"] == {"source": {"type": "text"}}
    imported = ws.import_graph(portable)
    assert not imported["inputs"] and not ws.list()["capsules"]
    graph = imported["graph"]
    draft = ws.save(json.dumps(graph))
    with pytest.raises(analysis.AnalysisError) as exc:
        ws.build(draft["revision"], "{}")
    assert exc.value.code == "build_failed" and not ws.list()["capsules"]

    source = Path(os.environ["OPERONSI_SPATIAL_INPUTS"]) / "counts.csv"
    original = source.read_bytes().decode()
    assert analysis._digest({"source": original}) == proof["inputs_sha256"]
    graph["inputs"]["source"]["file"] = "panel.txt"
    saved = ws.save(json.dumps(graph), base_revision=draft["revision"])
    assert saved["revision"] == proof["revision"]
    assert ws.export_graph(json.dumps(saved["graph"]))["document"].encode() == portable
    binding = ws.show(saved["revision"], base_revision=draft["revision"])["changes"]
    assert binding == [dict(kind="input", key="source", before=draft["graph"]["inputs"]["source"],
                            after=graph["inputs"]["source"])]
    modified = deepcopy(graph)
    params = next(n for n in modified["nodes"] if n["id"] == "after")["params"]
    spot, feature = json.loads(params["samples"])[0], json.loads(params["features"])[0]
    order = json.loads(params["features"])
    change = dict(kind="parameter", node="after", key="features",
                  before=params["features"], after=json.dumps(order[::-1]))
    params["features"] = change["after"]

    # One synthetic count replaces an omitted count, leaving the original total fixed.
    data = pd.read_csv(StringIO(original), dtype={k: str for k in FIELDS}).set_index("spot", drop=False)
    before = int(data.at[spot, feature])
    data.at[spot, feature] = before + 1
    total = int(data.at[spot, "total"])
    assert data.drop(columns=FIELDS).loc[spot].sum() <= total
    replaced = data.to_csv(index=False, lineterminator="\n")
    assert sum(a != b for a, b in zip(original.splitlines(), replaced.splitlines(), strict=True)) == 1
    out = Path(os.environ["OPERONSI_CPM_REPLAY"]) / "graph"
    out.mkdir(parents=True)
    _write(out / "design.json", dict(revision=proof["revision"], graph_sha256=proof["graph_sha256"],
        binding=binding, peer_run=proof["run"], parameter=change, synthetic_input=dict(
            spot=spot, feature=feature, before=before, after=before + 1, total=total),
        first_steps={"input": "read_table", "parameter": "after"}, parameter_affected=["after", "write_after"]))
    base, baseline = _save(ws, out, "baseline", graph, {"source": original})
    assert baseline["capsule"] == proof["capsule"] and baseline["results"] == proof["results"]
    peer_record = folder / "record.json"
    assert _hash(peer_record) == proof["files"]["record.json"]
    peer = ws.compare(proof["capsule"], baseline["run"], peer_record.read_bytes().decode())
    assert peer["match"] and peer["reference_run_id"] == proof["run"]
    old = ws.export_capsule(proof["capsule"], baseline["run"], format="operonsi")

    alternate, changed_input = _save(ws, out, "input", graph, {"source": replaced})
    assert alternate["revision"] == baseline["revision"]
    raw = ws.trace(changed_input["capsule"], changed_input["run"], baseline["capsule"], baseline["run"])
    assert raw["raw_input_changes"] == ["source"] and not raw["changes"]
    assert raw["first_steps"] == ["read_table"] and raw["changed_results"] == sorted(proof["results"])
    assert len(raw["steps"]) == 7 and all(s["ports"] for s in raw["steps"])
    audits = {s["id"]: p["audit"] for s in raw["steps"] for p in s["ports"] if "audit" in p}
    assert set(audits) == {"read_table", "select", "cpm", "after", "before"}
    for name, audit in audits.items():
        assert audit["different_values"] == 1 and not audit["metadata_changes"] and not audit["missingness_changes"]
        assert audit["max_abs"] == pytest.approx(1. if name in ("read_table", "select") else 1e6 / total)
    for text in alternate["result"].values():
        reloaded = pd.read_csv(StringIO(text), float_precision="round_trip")
        assert reloaded.loc[0, "spot"] == spot and reloaded.loc[0, feature] == (before + 1) * 1_000_000 / total

    selected = ws.save(json.dumps(modified), base_revision=baseline["revision"])
    assert ws.show(selected["revision"], base_revision=baseline["revision"])["changes"] == [change]
    edited, changed_param = _save(ws, out, "parameter", modified, {"source": original})
    assert edited["revision"] == selected["revision"] and changed_param["inputs_sha256"] == baseline["inputs_sha256"]
    diff = ws.trace(changed_param["capsule"], changed_param["run"], baseline["capsule"], baseline["run"])
    assert not diff["raw_input_changes"] and diff["changes"] == [change] and diff["first_steps"] == ["after"]
    assert [s["id"] for s in diff["steps"] if s["ports"]] == ["after", "write_after"]
    assert diff["changed_results"] == ["scale_then_filter"]
    audit, = [port["audit"] for s in diff["steps"] for port in s["ports"] if "audit" in port]
    assert audit["features_reordered"] and audit["different_values"] == 0 and not audit["metadata_changes"]

    def reread(record):
        return pd.read_csv(StringIO(record["result"]["scale_then_filter"]), dtype=str)

    assert reread(edited).columns.tolist() == order[::-1] + FIELDS
    assert reread(edited)[order + FIELDS].equals(reread(base))
    repeated = ws.run(baseline["capsule"], retain_forms=True)
    assert not repeated.get("reused_steps") and "resume_from" not in repeated
    assert repeated["steps"] == base["steps"] and repeated["result"] == base["result"]
    assert ws.export_capsule(baseline["capsule"], baseline["run"], format="operonsi") == old
    assert _hash(folder / "count_branches.opgraph") == proof["graph_sha256"]
    assert source.read_bytes() == original.encode() and _hash(peer_record) == proof["files"]["record.json"]
    assert len({r["capsule"] for r in (baseline, changed_input, changed_param)}) == 3
    assert len({r["run_id"] for r in (base, alternate, edited, repeated)} | {proof["run"]}) == 5
    local = ws.export_capsule(baseline["capsule"], repeated["run_id"], format="operonsi")["files"]["record.json"]
    _write_bytes(out / "repeated.json", local["content"].encode())
    assert _hash(out / "repeated.json") == local["sha256"]
    report = dict(platform=sys.platform, design=_hash(out / "design.json"), baseline=baseline, peer=peer,
                  input=changed_input, parameter=changed_param, input_trace=raw, parameter_trace=diff,
                  replay=repeated["run_id"], repeated_sha256=local["sha256"], acceptance=False)
    _write(out / "proof.json", report)
    record_property("cpm_graph", json.dumps(report))
