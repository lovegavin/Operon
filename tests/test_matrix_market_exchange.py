"""Test three-file interchange, applicability, and replay per docs/protocol/{operator,graph,capsule-run}.md."""

from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi import analysis
from operonsi.libraries import uninstall_library
from scripts import build_matrix_library as matrix
from scripts.check_form_info import check_output
from test_count_format_branches import LIMIT, _write_bytes
from test_matrix_branches import _method, _replay_peer, paired
from test_matrix_market import CASES, TRIPLET, WRITE, _reference
from test_official_form_formats import _node, official, workspace
from test_public_case_matrix import _hash, _write
from test_public_trace_controls import _save

NAMES = dict(matrix="matrix.mtx", features="features.tsv", barcodes="barcodes.tsv")
PRIOR = "6fc006339f5f0cc3961868b1b8393e0a0e19ada862c57ce5a54a122a130f43a0"
MODES = {
    "complete": (CASES[0], True, True, None),
    "panel": (dict(representation="counts"), True, False, "total"),
    "copy": (CASES[1], True, False, "source counts"),
    "unknown": ({}, True, False, "source counts"),
    "conflict": (dict(representation="copy_number", complete_counts=True), False, False, "complete_counts"),
}


def _graph(params, features, samples, *, convert=True, write=True):
    nodes = [_method("read_mtx", {k: "input." + k for k in NAMES}, **params),
             _method("select", {"form": "read_mtx.form"}, **WRITE, features=json.dumps(features),
                     samples=json.dumps(samples))]
    outputs = {}
    if write:
        nodes.append(_method("to_mtx", {"form": "select.form"}, **WRITE))
        outputs.update({k:"to_mtx." + k for k in NAMES})
    if convert:
        nodes.extend([_method("cpm", {"form": "select.form"}, **WRITE), _node("to_csv", "cpm.form")])
        outputs["converted"] = "to_csv.csv"
    return dict(graph_id="sparse_counts", nodes=nodes, inputs={k:dict(type="text", file=v) for k,v in NAMES.items()},
                outputs=outputs)


def _build(ws, graph, files):
    revision = ws.save(json.dumps(graph))["revision"]
    return ws.build(revision, json.dumps(files, ensure_ascii=False, separators=(",", ":")))["capsule_id"]


def _files(ws, row):
    result = {}
    for port, name in NAMES.items():
        bundle = ws.export(row["capsule_id"], row["run_id"], output=port)
        assert list(bundle["files"]) == [name]
        item = bundle["files"][name]
        assert item["sha256"] == row["file_sha256"][port] == sha256(item["content"].encode()).hexdigest()
        assert item["content"] == row["result"][port]
        result[port] = item["content"]
    return result


def test_explicit_units_and_missing_or_conflicting_metadata_from_the_same_files(paired, record_property):
    ws = paired
    reference = []
    observed = {}
    for name, (params, selection, conversion, reason) in MODES.items():
        graph = _graph(params, ["NA", "01"], ["1", "001"], write=False)
        cap = _build(ws, graph, TRIPLET)
        if conversion:
            run = ws.run(cap, retain_forms=True)
            assert run["status"] == "succeeded"
            assert run["result"]["converted"].splitlines() == [
                "NA,01,barcode,total", "0.0,444444.44444444444,1,9", "222222.22222222222,777777.7777777778,001,9"]
        else:
            with pytest.raises(analysis.AnalysisError, match=reason) as exc:
                ws.run(cap, retain_forms=True)
            assert exc.value.code == "step_failed"
            run = ws.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
            assert run["steps"][-1]["id"] == ("cpm" if selection else "read_mtx") and "result" not in run
        steps = {s["id"]: s for s in run["steps"] if s["status"] == "succeeded"}
        assert ("select" in steps) == selection and ("cpm" in steps) == conversion
        if selection:
            read = steps["read_mtx"]["outputs"]["form"]
            selected = steps["select"]["outputs"]["form"]
            for form in (read, selected):
                check_output(form)
                assert form["info"].get("representation") == params.get("representation")
                assert ("total" in form["info"]) == conversion
            reference.append([(f["data"], f["dims"], f["labels"]) for f in (read, selected)])
            assert selected["data"] == [[0, 4], [2, 7]] and selected["info"]["barcode"] == ["1", "001"]
            assert selected["info"]["feature_name"] == ["甲", "A"]
        observed[name] = dict(run=run["run_id"], capsule=cap, selected="select" in steps, converted="cpm" in steps,
                              reason=run.get("error", {}).get("message"), params=params)
    assert len(reference) == 4 and all(item == reference[0] for item in reference)
    assert len({x["capsule"] for x in observed.values()}) == len(MODES)
    assert len({x["run"] for x in observed.values()}) == len(MODES)
    false_accepts = false_rejects = 0
    for name, case in observed.items():
        for key, expected in zip(("selected", "converted"), MODES[name][1:3], strict=True):
            false_accepts += case[key] and not expected
            false_rejects += expected and not case[key]
    assert false_accepts == false_rejects == 0
    record_property("mtx_modes", json.dumps(dict(observed=observed, false_accepts=false_accepts,
        false_rejects=false_rejects, input_sha256=analysis._digest(TRIPLET), source="synthetic",
        counts=dict(attempted_conversions=4, blocked_at_reader=1, attempted_selections=4))))


@pytest.mark.parametrize("mode", CASES, ids=["source-counts", "copy-number"])
def test_tsv_and_matrix_export_loss_and_prior_frozen_plan(paired, mode, record_property):
    ws = paired
    graph = _graph(mode, ["NA", "01"], ["1", "001"], convert=False)
    cap = _build(ws, graph, TRIPLET)
    record = ws.run(cap, retain_forms=True)
    files = _files(ws, record)
    assert _reference(files) == dict(samples_by_features=[[0, 4], [2, 7]], barcodes=[["1"], ["001"]],
                                     features=[["NA", "甲", "Gene Expression"], ["01", "A", "Gene Expression"]])
    prior = record["steps"][1]["outputs"]["form"]
    other = _graph({}, ["NA", "01"], ["1", "001"], convert=False, write=False)
    reread = ws.run(_build(ws, other, files), retain_forms=True)
    lost = reread["steps"][0]["outputs"]["form"]
    removed = {"representation", "total"} & set(prior["info"])
    assert lost == dict(prior, info={k:v for k,v in prior["info"].items() if k not in removed},
                        axis_info=dict(prior["axis_info"], sample=["barcode"]))
    assert not reread["result"]
    uninstall_library(ws.data, matrix.LIBRARY["name"], matrix.LIBRARY["version"])
    replay = ws.run(cap)
    assert not replay.get("reused_steps")
    assert _files(ws, replay) == files and replay["result"] == record["result"]
    assert ws.result(cap, record["run_id"]) == record
    record_property("mtx_loss", json.dumps(dict(params=mode, run=record["run_id"], reread=reread["run_id"],
        after_uninstall=replay["run_id"], lost=sorted(removed), files=record["file_sha256"])))


def test_missing_file_bad_types_and_previous_pin(paired, tmp_path, record_property):
    old = matrix.build(tmp_path / "counts", version="1.1.0")
    assert _hash(old) == PRIOR
    record_property("prior_matrix_110", PRIOR)
    graph = _graph(CASES[0], ["NA"], ["1"])
    ws = paired
    for name in NAMES:
        with pytest.raises(analysis.AnalysisError) as exc:
            _build(ws, graph, {k:v for k,v in TRIPLET.items() if k != name})
        assert exc.value.code == "build_failed"
    for key in (1, "true", None):
        graph["nodes"][0]["params"]["complete_counts"] = key
        with pytest.raises(analysis.AnalysisError) as exc:
            ws.save(json.dumps(graph))
        assert exc.value.code == "invalid_graph"
    assert not ws.list()["capsules"]



def _prepare():
    import h5py
    import numpy as np
    import pandas as pd
    import scipy.io
    from scipy.sparse import csc_matrix
    from scripts.prepare_spatial_observations import DIGESTS, MATRIX

    panel = Path(os.environ["OPERONSI_SPATIAL_INPUTS"]) / "counts.csv"
    assert _hash(panel) == "529a7d764865f0802c325c1293de0b54404f09be334bb124b9b7959dc9f1aa69"
    source = panel.parent.parent / "source" / MATRIX
    assert _hash(source) == DIGESTS[MATRIX]
    counts = pd.read_csv(panel, index_col="spot")
    # Select five disjoint order statistics before inspecting the sparse values.
    ids = counts.sort_values(["total", "spot"]).iloc[[0, 909, 1819, 2729, 3638]].index.tolist()
    with h5py.File(source) as archive:
        group = archive["matrix"]
        genes = group["features/id"].asstr()[:].tolist()
        barcodes = group["barcodes"].asstr()[:].tolist()
        assert len(set(genes)) == 33538 and len(set(barcodes)) == 4992
        data = np.zeros((len(genes), len(ids)), dtype=np.int64)
        for j, key in enumerate(ids):
            col = barcodes.index(key)
            start, stop = group["indptr"][col:col+2]
            positions = group["indices"][start:stop]
            assert len(np.unique(positions)) == len(positions)
            data[positions, j] = group["data"][start:stop]
    totals = counts.loc[ids, "total"].tolist()
    assert data.sum(axis=0).tolist() == totals
    features = counts.columns[5:][::-1].tolist()
    assert len(features) == 32
    assert np.array_equal(counts.loc[ids, features].values, data[[genes.index(k) for k in features]].T)
    matrix_file = BytesIO()
    scipy.io.mmwrite(matrix_file, csc_matrix(data), field="integer", symmetry="general")
    files = dict(matrix=matrix_file.getvalue().decode("ascii"), features="\n".join(genes) + "\n",
                 barcodes="\n".join(ids) + "\n")
    decoded = _reference(files)
    assert np.array_equal(data.T, decoded["samples_by_features"])
    assert decoded["features"] == [[k] for k in genes] and decoded["barcodes"] == [[k] for k in ids]
    selected = ids[::-1]
    design = dict(samples=ids, features=features, totals=totals, selected=selected, matrix_shape=list(data.shape),
                  input_files={k:sha256(v.encode()).hexdigest() for k,v in files.items()}, panel=_hash(panel),
                  input_bytes=len(json.dumps(files).encode()), source=DIGESTS[MATRIX], limits=LIMIT,
                  versions=dict(scipy=scipy.__version__, numpy=np.__version__, pandas=pd.__version__, h5py=h5py.__version__),
                  acceptance=False, sample_rule="ascending (total, spot) indices 0,909,1819,2729,3638")
    assert design["input_bytes"] <= 1 << 20
    return counts, files, design, decoded


@pytest.mark.skipif(not os.getenv("OPERONSI_MTX_OUT"), reason="Requires the original 151673 HDF5 matrix")
def test_five_complete_columns_to_mtx_and_cpm(paired, record_property):
    import numpy as np
    import pandas as pd

    dest = Path(os.environ["OPERONSI_MTX_OUT"])
    dest.mkdir()
    ws = paired
    counts, files, design, decoded = _prepare()
    features, samples = design["features"], design["selected"]
    graph = _graph(CASES[0], features, samples)
    document = ws.export_graph(json.dumps(graph))
    assert not ws.import_graph(document["document"])["inputs"]
    _write_bytes(dest / document["filename"], document["document"].encode())
    _write(dest / "design.json", design)
    row, proof = _save(ws, dest, "baseline", graph, files)
    steps = {step["id"]:step["outputs"] for step in row["steps"]}
    initial, chosen, normalized = [steps[name]["form"] for name in ("read_mtx", "select", "cpm")]
    for form in (initial, chosen, normalized):
        check_output(form)
        assert form["dims"] == ["sample", "feature"] and form["axis_info"] == {"sample":["barcode", "total"]}
    assert initial["data"] == decoded["samples_by_features"]
    assert initial["labels"] == {"feature": {f[0]:i for i,f in enumerate(decoded["features"])},
                                 "sample": {s:i for i,s in enumerate(design["samples"])}}
    assert initial["info"] == dict(missing_code=None, representation="counts", barcode=design["samples"],
                                   total=design["totals"])
    totals = design["totals"][::-1]
    raw = counts.loc[samples, features]
    assert chosen["data"] == raw.values.tolist()
    assert chosen["labels"] == normalized["labels"] == dict(feature={k:i for i,k in enumerate(features)},
                                                            sample={s:i for i,s in enumerate(samples)})
    info = dict(missing_code=None, barcode=samples, total=totals)
    assert chosen["info"] == dict(info, representation="counts") and normalized["info"] == dict(info, transform="cpm")
    expected = raw.div(counts.loc[samples, "total"], axis="index").values * 1e6
    actual = np.asarray(normalized["data"])
    delta = abs(expected - actual)
    relative = np.divide(delta, abs(expected), where=expected!=0, out=np.zeros_like(delta))
    assert delta.max() <= LIMIT["absolute"] and relative.max() <= LIMIT["relative"]
    assert (actual[expected==0]==0).all()
    output = _files(ws, row)
    assert _reference(output) == dict(samples_by_features=raw.values.tolist(),
                                      features=[[k] for k in features], barcodes=[[s] for s in samples])
    single = ws.export(proof["capsule"], proof["run"], output="converted")["files"]["result.csv"]
    assert single["content"] == row["result"]["converted"]
    exported = pd.read_csv(StringIO(single["content"]), float_precision="round_trip")
    assert list(exported.columns) == features + ["barcode", "total"]
    assert exported["barcode"].tolist() == samples and exported["total"].tolist() == totals
    assert np.array_equal(exported[features].values, actual)
    for key, filename in dict(NAMES, converted="converted.csv").items():
        _write_bytes(dest / filename, row["result"][key].encode())
        assert _hash(dest / filename) == proof["results"][key]
    assert (raw.sum(axis=1).to_numpy() < totals).all()
    proof.update(design=_hash(dest / "design.json"), graph_sha256=_hash(dest / document["filename"]),
                 cells=5*33538, selected_cells=raw.size, totals=totals, platform=sys.platform, acceptance=False,
                 zero_count=int(np.count_nonzero(actual==0)), maximum_abs=float(delta.max()),
                 maximum_relative=float(relative.max()), writer_reread=True)
    _write(dest / "proof.json", proof)
    record_property("mtx_source", json.dumps(proof))


@pytest.mark.skipif(not os.getenv("OPERONSI_MTX_PEER"), reason="Requires a frozen exchange from the other system")
def test_peer_complete_columns_without_libraries(tmp_path, record_property):
    peer = Path(os.environ["OPERONSI_MTX_PEER"])
    proof = json.loads((peer / "proof.json").read_bytes())
    assert {proof["platform"], sys.platform} == {"win32", "linux"}
    assert _hash(peer / "design.json") == proof["design"]
    filenames = dict(NAMES, converted="converted.csv")
    assert proof["results"].keys() == filenames.keys()
    replay = _replay_peer(tmp_path, peer / "baseline", peer, proof, Path(os.environ["OPERONSI_MTX_REPLAY"]),
                          filenames=filenames)
    assert len(replay["steps"]) == 5 and len(replay["outputs"]) == 4
    record_property("mtx_replay", json.dumps(replay))
