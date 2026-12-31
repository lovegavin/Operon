"""Check shared inputs, branch alignment and saved plans per docs/protocol/{graph,capsule-run}.md."""

from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from operonsi import analysis
from operonsi.capsules import exchange, frozen
from operonsi.libraries import install_library, uninstall_library
from runtime_assets import install as install_runtime
from scripts import build_matrix_library as matrix
from scripts.check_form_info import check_output
from test_analysis_checkpoints import _fail_at
from test_official_form_formats import _node, official, workspace
from test_public_case_matrix import _hash, _raw, _write
from test_public_trace_controls import _save
from test_spatial_factorial import _inputs

IDS = ["001", "1", "００１", "q,2"]
TEXT = 'id,a,b,c\n001,1,3,\n1,5,7,2\n００１,7,1,8\n"q,2",2,8,3\n'
MODES = {"sample_key": "id", "left_state": "scaled", "right_state": "zscore"}


def _method(name, inputs, **params):
    return dict(id=name, operator=dict(library_id=matrix.LIBRARY["name"], library_version=matrix.LIBRARY["version"],
                                       operator_id="matrix." + name), inputs=inputs, params=params)


def _graph(key="id", annotations="id", samples=IDS[::-1], features=("c", "a", "b")):
    selections = dict(sample_key=key, features=json.dumps(features, ensure_ascii=False))
    if samples is not None:
        selections["samples"] = json.dumps(samples, ensure_ascii=False)
    return dict(graph_id="paired_scores", inputs={"source": {"file": "source.csv", "type": "text"}},
                nodes=[_node("read_table", "input.source", format="csv_header", info_columns=annotations),
                       _node("scale_features", "read_table.form", dim="sample"),
                       _node("zscore", "read_table.form", dim="sample"),
                       _method("select", {"form": "zscore.form"}, **selections),
                       _method("score_difference", {"left": "scale_features.form", "right": "select.form"},
                               **dict(MODES, sample_key=key)),
                       _node("to_csv", "score_difference.form")],
                outputs={"difference": "to_csv.csv"})


@pytest.fixture
def paired(workspace, tmp_path):
    install_library(workspace.data, matrix.build(tmp_path / "matrix"))
    install_runtime(workspace.data)
    return workspace


def _build(ws, graph, source=TEXT):
    rev = ws.save(json.dumps(graph))["revision"]
    return ws.build(rev, json.dumps({"source": source}))["capsule_id"]


def _check(record, graph, text):
    import numpy as np
    import pandas as pd
    import scipy
    import sklearn
    from scipy.stats import zscore
    from sklearn.preprocessing import StandardScaler

    reader, _, _, order, delta, _ = graph["nodes"]
    annotations = reader["params"]["info_columns"].split(",")
    key = delta["params"]["sample_key"]
    raw = pd.read_csv(StringIO(text), dtype={k: str for k in annotations}, float_precision="round_trip")
    values = raw.drop(columns=annotations)
    values.index = raw[key]
    ids, names = list(values.index), list(values.columns)
    assert values.index.is_unique
    chosen = json.loads(order["params"]["samples"]) if "samples" in order["params"] else ids
    features = json.loads(order["params"]["features"])
    left = StandardScaler().fit_transform(values)
    right = np.nan_to_num(zscore(values.to_numpy(), axis=0, ddof=1, nan_policy="omit"), nan=0.)
    # Both original normalization operators round to binary32 before the join.
    scaled = pd.DataFrame(left.astype("float32").astype(float), index=ids, columns=names)
    scores = pd.DataFrame(right.astype("float32").astype(float), index=ids, columns=names)
    permuted = scores.loc[chosen, features]
    expected = scaled.sub(permuted).loc[ids, names]
    steps = {row["id"]: row["outputs"] for row in record["steps"]}
    checks = {}
    for name, frame in (("read_table", values), ("scale_features", scaled), ("zscore", scores),
                        ("select", permuted), ("score_difference", expected)):
        form = steps[name]["form"]
        check_output(form)
        assert form["labels"]["feature"] == {k: i for i, k in enumerate(frame.columns)}
        assert form["axis_info"] == {"sample": annotations}
        assert form["labels"]["sample"] == {str(i): j for j, i in enumerate(values.index.get_indexer(frame.index))}
        for column in annotations:
            assert form["info"][column] == raw.set_index(key, drop=False).loc[frame.index, column].tolist()
        array = np.asarray(form["data"], dtype=float)
        assert np.array_equal(array, frame.to_numpy(), equal_nan=True), name
        unrounded = {"scale_features": left, "zscore": right}.get(name, frame.to_numpy())
        observed = np.isfinite(unrounded)
        err = np.abs(array[observed] - unrounded[observed])
        checks[name] = dict(cells=array.size, missing=int(np.isnan(array).sum()), exact_after_declared_rounding=True,
                            max_abs_before_rounding=float(err.max()),
                            max_relative_before_rounding=float((err / np.maximum(np.abs(unrounded[observed]), 1e-12)).max()))
    assert steps["score_difference"]["summary"] == dict(samples=len(ids), features=len(names),
        samples_reordered=chosen != ids, features_reordered=features != names, missing=int(expected.isna().to_numpy().sum()))
    assert steps["score_difference"]["form"]["info"] == dict(
        missing_code=None, transform="score_difference", **{k: raw[k].tolist() for k in annotations})
    assert record["result"].keys() == {"difference"}
    restored = pd.read_csv(StringIO(record["result"]["difference"]), dtype={k:str for k in annotations},
                           float_precision="round_trip")
    assert restored.columns.tolist() == names + annotations and restored[annotations].equals(raw[annotations])
    assert np.array_equal(restored[names].to_numpy(), expected.to_numpy(), equal_nan=True)
    versions = {m.__name__: m.__version__ for m in (np, pd, scipy, sklearn)}
    return dict(steps=checks, versions=versions, relative_floor=1e-12, writer_reread=True)


def test_aligned_scores_survive_uninstall_and_branch_reordering(paired, record_property):
    pytest.importorskip("sklearn")
    ws = paired
    graph = _graph()
    cap = _build(ws, graph)
    immutable = (ws.capsules / cap / "plan.json").read_bytes()
    graph0, _, ops = frozen.verify(json.loads(immutable))
    assert graph0 == graph and len(ops) == 6
    plan = json.loads(immutable)["files"]
    for key in ops:
        assert frozen._operator_dir(key) + "/validation.json" in plan
        if key[0] == "operonsi-matrix":
            description = plan[frozen._operator_dir(key) + "/operator.md"]
            assert "sample_key" in description and "info.encoders" in description and "unconfirmed" not in description
    base = ws.run(cap, retain_forms=True)
    check = _check(base, graph, TEXT)
    ordered = _graph(samples=IDS, features=["a", "b", "c"])
    cap2 = _build(ws, ordered)
    second = ws.run(cap2, retain_forms=True)
    assert second["result"] == base["result"]
    _check(second, ordered, TEXT)
    trace = ws.trace(cap2, second["run_id"], cap, base["run_id"], sample_key="id")
    assert trace["first_steps"] == ["select"] and trace["result_match"]
    assert [s["id"] for s in trace["steps"] if s["ports"]] == ["select", "score_difference"]
    change, = next(s["ports"] for s in trace["steps"] if s["id"] == "score_difference")
    assert change["port"] == "summary"
    uninstall_library(ws.data, matrix.LIBRARY["name"], matrix.LIBRARY["version"])
    with pytest.raises(analysis.AnalysisError):
        ws.build(base["revision"], json.dumps({"source": TEXT}))
    rerun = ws.run(cap, retain_forms=True)
    assert rerun["steps"] == base["steps"] and rerun["result"] == base["result"]
    assert len({x["run_id"] for x in (base, second, rerun)}) == 3
    assert ws.result(cap, base["run_id"]) == base and (ws.capsules / cap / "plan.json").read_bytes() == immutable
    record_property("aligned_difference", json.dumps(dict(trace=trace, reference=check, after_uninstall=rerun["run_id"])))


@pytest.mark.parametrize("problem", ["missing_port", "writer_input", "log_input", "wrong_type", "missing_state"])
def test_invalid_graph_rejected_before_build(paired, problem):
    graph = _graph()
    node = graph["nodes"][4]
    if problem == "missing_port":
        node["inputs"].pop("left")
    elif problem == "wrong_type":
        node["params"]["left_state"] = 1
    elif problem == "missing_state":
        node["params"].pop("right_state")
    else:
        node["inputs"]["right"] = "to_csv.csv" if problem == "writer_input" else "select.summary"
    with pytest.raises(analysis.AnalysisError) as error:
        paired.save(json.dumps(graph))
    assert error.value.code == "invalid_graph" and not paired.list()["capsules"]


@pytest.mark.parametrize("problem,reason", [("scope", "Sample ID sets"), ("features", "Feature sets"),
                                            ("state", "right score state"), ("raw", "right score state")])
def test_inapplicable_forms_do_not_publish_partial_files(paired, problem, reason, record_property):
    graph = _graph()
    if problem == "state":
        graph["nodes"][4]["params"]["right_state"] = "scaled"
    elif problem == "raw":
        graph["nodes"][3]["inputs"]["form"] = "read_table.form"
    else:
        key = "samples" if problem == "scope" else "features"
        graph["nodes"][3]["params"][key] = json.dumps(IDS[1:] if key == "samples" else ["c", "b"])
    cap = _build(paired, graph)
    with pytest.raises(analysis.AnalysisError, match=reason) as exc:
        paired.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed" and exc.value.details["failed_step"] == "score_difference"
    run = exc.value.details["run_id"]
    rec = paired.result(cap, run, include_failed=True)["record"]
    assert rec["status"] == "failed" and "result" not in rec and not any(s["id"] == "to_csv" for s in rec["steps"])
    record_property("inapplicable_pair", json.dumps(dict(input=problem,run=run,failed_step=rec["steps"][-1]["id"])))


def test_resume_at_each_join_boundary_preserves_previous_records(paired, monkeypatch, record_property):
    cap = _build(paired, _graph())
    full = paired.run(cap, retain_forms=True)
    saved = {}
    for stop in (2, 3, 5):
        with monkeypatch.context() as patch:
            _fail_at(patch, stop)
            with pytest.raises(analysis.AnalysisError) as exc:
                paired.run(cap, retain_forms=True)
        assert exc.value.code == "step_failed"
        old = exc.value.details["run_id"]
        failure = paired.result(cap, old, include_failed=True)["record"]
        assert failure["steps"][:-1] == full["steps"][:stop-1]
        saved[old] = failure
    replays = []
    for old in reversed(saved):
        with monkeypatch.context() as patch:
            calls = _fail_at(patch, 100)
            current = paired.run(cap, resume_from=old, retain_forms=True)
        prefix = len(saved[old]["steps"]) - 1
        assert current["reused_steps"] == prefix and current["resume_from"] == old
        assert calls == [s["operator"]["operator_id"] for s in full["steps"][prefix:]]
        assert current["steps"] == full["steps"] and current["result"] == full["result"]
        replays.append(dict(source=old, resumed=current["run_id"], reused=prefix, executed=calls))
    assert all(paired.result(cap, old, include_failed=True)["record"] == failure for old, failure in saved.items())
    record_property("matrix_resume", json.dumps(dict(full=full["run_id"], resumes=replays)))


def test_reread_scaled_file_cannot_supply_unproven_state(paired, record_property):
    ws = paired
    graph = _graph()
    graph["nodes"] = graph["nodes"][:2] + [_node("to_csv", "scale_features.form")]
    graph["outputs"] = {"scaled": "to_csv.csv"}
    cap = _build(ws, graph)
    original = ws.run(cap, retain_forms=True)
    first = original["steps"][1]["outputs"]["form"]
    exported = ws.export(cap, original["run_id"], output="scaled")["files"]["result.csv"]
    assert first["info"]["representation"] == "scaled" and exported["content"] == original["result"]["scaled"]
    saved = ws.export_capsule(cap)
    changed = _graph()
    changed["inputs"]["copy"] = {"file": "scaled.csv", "type": "text"}
    changed["nodes"][2] = dict(_node("read_table", "input.copy", format="csv_header", info_columns="id"), id="copy")
    changed["nodes"][3]["inputs"]["form"] = "copy.form"
    changed["nodes"][4]["params"]["right_state"] = "scaled"
    rev = ws.save(json.dumps(changed))["revision"]
    second = ws.build(rev, json.dumps({"source": TEXT, "copy": exported["content"]}))["capsule_id"]
    with pytest.raises(analysis.AnalysisError, match="right score state") as error:
        ws.run(second, retain_forms=True)
    failed = error.value.details["run_id"]
    failure = ws.result(second, failed, include_failed=True)["record"]
    assert failure["status"] == "failed" and "result" not in failure
    steps = {row["id"]: row for row in failure["steps"]}
    reread = steps["copy"]["outputs"]["form"]
    assert first == dict(reread, info=dict(reread["info"], representation="scaled"))
    assert "representation" not in steps["select"]["outputs"]["form"]["info"]
    assert steps["score_difference"]["status"] == "failed" and "to_csv" not in steps
    assert ws.build(original["revision"], json.dumps({"source": TEXT}))["capsule_id"] == cap
    replay = ws.run(cap, retain_forms=True)
    assert replay["run_id"] != original["run_id"] and not replay.get("reused_steps")
    assert replay["steps"] == original["steps"] and replay["result"] == original["result"]
    assert ws.result(cap, original["run_id"]) == original and ws.export_capsule(cap) == saved
    record_property("matrix_reread_loss", json.dumps(dict(original=original["run_id"], failed=failed,
        prior_revision=original["revision"], changed_revision=rev, replay=replay["run_id"],
        lost="representation", file=exported["sha256"], failed_step="score_difference")))


_PAUSE_BEFORE_JOIN = """
import sys, time
from pathlib import Path
from operonsi.analysis import Workspace
from operonsi.capsules import interpreter

data, capsule, audit = sys.argv[1:]
ws = Workspace(Path(data), {"username": "alice", "created_at": "test"})
execute = interpreter._run

def pause(*args):
    if args[1][0]["operator_id"] == "matrix.score_difference":
        (ws.data / "paused").touch()
        time.sleep(120)
    return execute(*args)

interpreter._run = pause
ws.run(capsule, retain_forms=audit == "True")
"""


@pytest.mark.parametrize("audit", [False, True])
def test_killed_worker_preserves_both_branches_until_join(paired, audit, monkeypatch, record_property):
    ws = paired
    cap = _build(ws, _graph())
    reference = ws.run(cap, retain_forms=audit)
    directory = ws.capsules / cap
    plan = (directory / "plan.json").read_bytes()
    command = [sys.executable, "-B", "-c", _PAUSE_BEFORE_JOIN, str(ws.data), cap, str(audit)]
    with subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1]) as worker:
        try:
            deadline = time.monotonic() + 30
            while not (ws.data / "paused").exists():
                assert worker.poll() is None and time.monotonic() < deadline
                time.sleep(.02)
            marker, = (ws.base / "running").glob("*.json")
            old = analysis._read(marker)["run_id"]
            path = directory / "runs" / (old + ".json")
            assert not path.exists() and not ws._recover_one()
        finally:
            worker.kill()
            worker.wait(timeout=15)
    assert worker.returncode != 0
    ws = analysis.Workspace(ws.data, {"username": "alice", "created_at": "test"})
    calls = _fail_at(monkeypatch, 100)
    assert ws._recover_one() and not ws._recover_one() and not calls
    before = path.read_bytes()
    failed = ws.result(cap, old, include_failed=True)["record"]
    assert failed["status"] == "failed" and "result" not in failed and failed["error"]["code"] == "worker_interrupted"
    assert failed["interrupted_step"]["id"] == "score_difference"
    assert failed["checkpoint"] == dict(completed=4, total=6, remote=False)
    stored = json.loads(before)["record"]
    assert stored["checkpoint_count"] == 4 and stored["steps"] == failed["steps"]
    kept = {s["id"] for s in failed["steps"] if "form" in s["outputs"]}
    assert kept == ({"read_table", "scale_features", "zscore", "select"} if audit else {"scale_features", "select"})
    if not audit:
        with pytest.raises(analysis.AnalysisError) as denied:
            ws.run(cap, resume_from=old, retain_forms=True)
        assert denied.value.code == "resume_unavailable" and not calls
    new = ws.run(cap, resume_from=old, retain_forms=audit)
    assert new["resume_from"] == old and new["reused_steps"] == 4
    assert calls == ["matrix.score_difference", "operonsi-seed.to_csv"]
    assert new["steps"] == reference["steps"] and new["result"] == reference["result"]
    assert len({old, new["run_id"], reference["run_id"]}) == 3
    assert path.read_bytes() == before and (directory / "plan.json").read_bytes() == plan
    assert not ws._progress(old).exists() and not list((ws.base / "cache").iterdir())
    record_property("matrix_process_resume", json.dumps(dict(reference=reference["run_id"], audit=audit,
        interrupted=old, resumed=new["run_id"], reused=new["reused_steps"], executed=calls, retained=sorted(kept),
        checkpoint=stored["checkpoint_sha256"], interrupted_record=_hash(path), result=new["result_sha256"])))


def _public(task):
    if task == "trees":
        text = _raw("tree_traits")["trees"]
        names = [row.split(",")[0] for row in text.splitlines()[1:]]
        return _graph("rownames", "rownames", names[::-1], ["Volume", "Height", "Girth"]), text
    text = _inputs()["counts"]
    fields = text.splitlines()[0].split(",")
    assert len(fields) == 38
    return _graph("spot", "spot,row,col,x,y,total", None, fields[6:][::-1]), text


@pytest.mark.skipif(not os.getenv("OPERONSI_MATRIX_PUBLIC"), reason="Requires both public data sets")
@pytest.mark.parametrize("task", ["trees", "spatial"])
def test_public_matrix_source_reference(paired, task, record_property):
    dest = Path(os.environ["OPERONSI_MATRIX_PUBLIC"]) / task
    dest.mkdir(parents=True)
    graph, source = _public(task)
    doc = paired.export_graph(json.dumps(graph))
    with (dest / doc["filename"]).open("xb") as stream:
        stream.write(doc["document"].encode())
    assert not paired.import_graph(doc["document"])["inputs"]
    record, evidence = _save(paired, dest, "baseline", graph, {"source": source})
    check = _check(record, graph, source)
    evidence.update(platform=sys.platform, reference=check, acceptance=False,
                    graph_sha256=_hash(dest / doc["filename"]), release="development")
    with (dest / "difference.csv").open("xb") as stream:
        stream.write(record["result"]["difference"].encode())
    assert _hash(dest / "difference.csv") == evidence["results"]["difference"]
    _write(dest / "proof.json", evidence)
    record_property("paired_reference", json.dumps(evidence))


@pytest.mark.skipif(not os.getenv("OPERONSI_MATRIX_PEER"), reason="Requires exchanges from the other system")
@pytest.mark.parametrize("task", ["trees", "spatial"])
def test_new_workspace_replays_frozen_matrix_without_libraries(tmp_path, task, record_property):
    folder = Path(os.environ["OPERONSI_MATRIX_PEER"]) / task
    proof = json.loads((folder / "proof.json").read_bytes())
    assert {sys.platform, proof["platform"]} == {"win32", "linux"}
    out = Path(os.environ["OPERONSI_MATRIX_REPLAY"]) / task
    assert set(proof["results"]) == {"difference"}
    comparison = _replay_peer(tmp_path, folder / "baseline", folder, proof, out)
    record_property("paired_replay", json.dumps(comparison))


def _replay_peer(tmp_path, source, results, proof, out, *, filenames=None):
    archive = source / exchange.NAME
    assert _hash(archive) == proof["files"][exchange.NAME]
    assert _hash(source / "record.json") == proof["files"]["record.json"]
    workspace = analysis.Workspace(tmp_path / "data", {"username": "receiver", "created_at": "test"})
    for library in (matrix.LIBRARY["name"], "operonsi-seed"):
        assert not analysis.discover(data=workspace.data, library_id=library)["operators"]
    raw = archive.read_bytes()
    cap = proof["capsule"]
    assert workspace.inspect_capsule(raw)["capsule_id"] == cap and not workspace.list()["capsules"]
    assert workspace.import_capsule(raw, cap)["revision"] == proof["revision"]
    install_runtime(workspace.data)
    replay = workspace.run(cap, retain_forms=True)
    assert not replay.get("reused_steps") and "resume_from" not in replay
    assert replay["run_id"] != proof["run"] and replay["file_sha256"] == proof["results"]
    assert replay["retain_forms"] is True and replay["status"] == "succeeded"
    assert replay["revision"] == proof["revision"]
    for name in proof["results"]:
        filename = name + ".csv" if filenames is None else filenames[name]
        assert replay["result"][name].encode() == (results / filename).read_bytes()
    reference = (source / "record.json").read_bytes().decode()
    comparison = workspace.compare(cap, replay["run_id"], reference)
    assert comparison["match"] and comparison["result_match"] and not comparison["port_differences"]
    assert comparison["reference_run_id"] == proof["run"] and comparison["reference_reused_steps"] == 0
    assert analysis._digest(json.loads(reference)["record"]["steps"]) == analysis._digest(replay["steps"])
    assert _hash(archive) == proof["files"][exchange.NAME]
    assert _hash(source / "record.json") == proof["files"]["record.json"]
    assert not comparison["remote"] and comparison["reused_steps"] == 0
    assert all(row["match"] for row in comparison["steps"] + comparison["outputs"])
    assert workspace.list()["capsules"] and not (workspace.capsules / cap / "runs" / (proof["run"] + ".json")).exists()
    out.mkdir(parents=True)
    local = workspace.export_capsule(cap, replay["run_id"], format="operonsi")["files"]
    with (out / "record.json").open("xb") as stream:
        stream.write(local["record.json"]["content"].encode())
    assert _hash(out / "record.json") == local["record.json"]["sha256"]
    assert exchange.unpack(exchange.decode(local[exchange.NAME]["content"])) == exchange.unpack(raw)
    _write(out / "comparison.json", comparison)
    return comparison
