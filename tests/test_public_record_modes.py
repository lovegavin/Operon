"""Paired run records and writer boundaries under docs/protocol/capsule-run.md."""

from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter

import pytest

from operonsi import analysis
from operonsi.capsules import exchange, frozen
from operonsi.graphs.bindings import writer_outputs
from test_analysis_exchange_flow import analysis_cli, check_reference
from test_codex_sync_recovery_live import _tables
from test_public_case_matrix import _graphs, _hash, _raw, _verify, _write
from test_research_graph_exchange import _receiver


def _pair(normal, audit, graph, declarations):
    """Reconstruct only the expected compact record from a separate, fully checked audit."""
    assert normal["run_id"] and audit["run_id"] and normal["run_id"] != audit["run_id"]
    assert audit["status"] == "succeeded" and audit["retain_forms"] is True
    assert not audit.get("reused_steps") and "resume_from" not in audit
    expected = deepcopy(audit)
    del expected["retain_forms"]
    expected["run_id"] = normal["run_id"]
    by_node = {}
    counts = Counter()
    for node, step in zip(graph["nodes"], expected["steps"], strict=True):
        assert node["id"] == step["id"] and step["status"] == "succeeded" and not step.get("reused")
        assert node["operator"] == step["operator"]
        declared = declarations[analysis._identity(node["operator"])]["outputs"]
        values = step["outputs"]
        assert values.keys() == declared.keys()
        assert step["outputs_sha256"] == analysis._digest(values)
        assert step["port_sha256"] == {key: analysis._digest(value) for key, value in values.items()}
        counts.update(declared.values())
        by_node[node["id"]] = values
        step["outputs"] = {key: value for key, value in values.items() if declared[key] != "form"}
    names = writer_outputs(graph, declarations)
    files = {name: by_node[node][port] for name, src in names.items() for node, port in [src.split(".")]}
    assert audit["result"] == files and audit["result_sha256"] == analysis._digest(files)
    assert audit["file_sha256"] == {name: sha256(value.encode()).hexdigest() for name, value in files.items()}
    assert analysis._encode(normal) == analysis._encode(expected)
    assert counts["form"] and len(files) == counts["text"]
    return dict(forms=counts["form"], logs=counts["json"], files=counts["text"],
                steps=len(normal["steps"]), file_sha256=normal["file_sha256"])


@pytest.mark.parametrize("fault", ["identity", "lost_json", "changed_json", "missing_form", "retained_form",
                                   "digest", "reused", "missing_file", "extra_file", "same_run", "mislabeled"])
def test_mode_pair_rejects_incomplete_or_unrelated_evidence(fault):
    graph = analysis._group_graph("x", "y")
    declarations = {key: pair[0] for key, pair in analysis._catalog().items()}
    steps = []
    files = {}
    for node in graph["nodes"]:
        outputs = {}
        for name, kind in declarations[analysis._identity(node["operator"])]["outputs"].items():
            outputs[name] = {"text": "data", "json": [{"count": 1}], "form": {"data": [[1]]}}[kind]
        steps.append(dict(id=node["id"], operator=node["operator"], status="succeeded", outputs=outputs,
                          outputs_sha256=analysis._digest(outputs),
                          port_sha256={key: analysis._digest(value) for key, value in outputs.items()}))
    for label in graph["outputs"]:
        files[label] = "data"
    audit = dict(run_id="a", capsule_id="cap", status="succeeded", retain_forms=True, steps=steps,
                 result=files, result_sha256=analysis._digest(files),
                 file_sha256={key: sha256(value.encode()).hexdigest() for key, value in files.items()})
    normal = deepcopy(audit)
    del normal["retain_forms"]
    normal["run_id"] = "b"
    reader = normal["steps"][0]
    form = reader["outputs"].pop("form")
    assert _pair(normal, audit, graph, declarations)["logs"] == 1
    if fault == "identity":
        normal["capsule_id"] = "other"
    elif fault == "lost_json":
        reader["outputs"].clear()
    elif fault == "changed_json":
        reader["outputs"]["groups"][0]["count"] = True
    elif fault == "missing_form":
        del audit["steps"][0]["outputs"]["form"]
    elif fault == "retained_form":
        reader["outputs"]["form"] = form
    elif fault == "digest":
        audit["steps"][0]["port_sha256"]["form"] = "0" * 64
    elif fault == "reused":
        reader["reused"] = True
    elif fault == "missing_file":
        audit["result"].clear()
    elif fault == "extra_file":
        normal["result"]["unexpected"] = "data"
    elif fault == "same_run":
        normal["run_id"] = "a"
    else:
        normal["retain_forms"] = True
    with pytest.raises(AssertionError):
        _pair(normal, audit, graph, declarations)


def _timed(app, action, *args, **kwargs):
    start = perf_counter()
    item = analysis_cli(app, action, *args, **kwargs)
    return item, perf_counter() - start


def _run_mode(app, home, dest, cap, audit):
    args = ("--capsule", cap)
    record, elapsed = _timed(app, "run", *args, *(("--retain-forms",) if audit else ()))
    run = record["run_id"]
    assert record["capsule_id"] == cap and record.get("retain_forms", False) is audit
    path = home / "runs" / (run + ".json")
    raw = path.read_bytes()
    check_reference(raw, record)
    dest.mkdir()
    with (dest / "record.json").open("xb") as stream:
        stream.write(raw)
    reported, read_seconds = _timed(app, "result", *args, "--run", run)
    assert reported == record
    assert not list(home.parent.parent.glob("cache/*"))
    return record, dict(run=run, audit=audit, cli_run_seconds=elapsed, cli_result_seconds=read_seconds,
                        stored_record_bytes=len(raw), sha256=_hash(path))


def _observe(app, root, task, cap, graph, raw, order, baseline):
    home, = (app.root / "data/analysis").glob("*/capsules/" + cap)
    package = (home / "plan.json").read_bytes()
    saved, inputs, operators = frozen.verify(json.loads(package))
    assert saved == graph and inputs == raw
    declarations = {k: pair[0] for k, pair in operators.items()}
    folder = root / task
    folder.mkdir()
    records, rows = {}, {}
    for mode in order:
        records[mode], rows[mode] = _run_mode(app, home, folder / mode, cap, mode == "audit")
    if baseline:
        assert baseline["run_id"] not in {rec["run_id"] for rec in records.values()}
        assert analysis._encode(records["audit"]) == analysis._encode(dict(baseline, run_id=rows["audit"]["run"]))
    result = _pair(records["normal"], records["audit"], graph, declarations)
    for mode, other in (("normal", "audit"), ("audit", "normal")):
        reference = (folder / other / "record.json").read_bytes()
        run = rows[mode]["run"]
        compare, elapsed = _timed(app, "compare", "--capsule", cap, "--run", run,
                                  "--reference-stdin", stdin=reference)
        assert compare["match"] and compare["result_match"] and not compare["port_differences"]
        assert compare["run_id"] == run and compare["reference_run_id"] == rows[other]["run"]
        assert compare["capsule_id"] == cap and len(compare["steps"]) == result["steps"]
        assert len(compare["outputs"]) == result["files"] and all(v["match"] for v in compare["outputs"])
        assert not compare["reused_steps"] and not compare["reference_reused_steps"]
        _write(folder / mode / "comparison.json", compare)
        rows[mode].update(cli_compare_seconds=elapsed, comparison_sha256=_hash(folder / mode / "comparison.json"))
        assert rows[mode]["sha256"] == _hash(home / "runs" / (run + ".json"))
    history = analysis_cli(app, "list")["capsules"]
    assert set(next(c for c in history if c["capsule_id"] == cap)["runs"]) == {r["run"] for r in rows.values()}
    assert package == (home / "plan.json").read_bytes()
    assert rows["audit"]["stored_record_bytes"] > rows["normal"]["stored_record_bytes"]
    item = dict(task=task, capsule=cap, order=order, plan_sha256=sha256(package).hexdigest(), runs=rows,
                revision=records["normal"]["revision"], inputs_sha256=analysis._digest(raw), **result)
    _write(folder / "proof.json", item)
    return item


@pytest.mark.skipif(not os.getenv("OPERONSI_RECORD_MODE_OUT"), reason="Requires a verified portable build and public capsules")
def test_public_capsules_and_log_only_runs(tmp_path, record_property):
    root = Path(os.environ["OPERONSI_RECORD_MODE_OUT"])
    source = Path(os.environ["OPERONSI_RECORD_MODE_SOURCE"])
    index = source / "proof-index.json"
    assert _hash(index) == os.environ["OPERONSI_RECORD_MODE_INDEX"]
    manifest = json.loads(index.read_bytes())
    root.mkdir()
    app = _receiver(tmp_path, record_property)
    results = []
    try:
        assert not analysis_cli(app, "discover")["operators"]
        order = ["normal", "audit"]
        if sys.platform == "win32":
            order.reverse()
        for task, g in _graphs().items():
            folder = source / task
            assert {f.name: _hash(f) for f in folder.iterdir()} == manifest[task]
            raw = _raw(task)
            baseline = json.loads((folder / "record.json").read_bytes())["record"]
            checked = _verify(baseline, folder, task, g, raw, folder / (task + ".opgraph"))
            cap = checked["capsule"]
            arg = ("--capsule-file", str(folder / exchange.NAME))
            assert analysis_cli(app, "inspect-capsule", *arg)["capsule_id"] == cap
            assert analysis_cli(app, "import-capsule", *arg, "--capsule", cap)["revision"] == checked["revision"]
            item = _observe(app, root, task, cap, g, raw, list(order), baseline)
            assert item["file_sha256"] == checked["results"] and item["files"]
            assert {f.name: _hash(f) for f in folder.iterdir()} == manifest[task]
            results.append(item)
            order.reverse()
        assert not analysis_cli(app, "discover")["operators"]
        app.call("logout")
        _tables(app, "install")
        app.login("alice", app.analyst)
        graph = analysis._group_graph("species", "petal_width")
        graph.update(nodes=graph["nodes"][:1], outputs={})
        raw = {"csv": _raw("iris")["iris"]}
        rev = analysis_cli(app, "save", "--graph-stdin", stdin=analysis._encode(graph))["revision"]
        cap = analysis_cli(app, "build", "--revision", rev, "--inputs-stdin", stdin=analysis._encode(raw))["capsule_id"]
        item = _observe(app, root, "log_only", cap, graph, raw, order, None)
        assert item["logs"] == 1 and item["files"] == 0
        results.append(item)
    finally:
        app.call("logout")
    assert len(results) == 6 and len({r["run"] for p in results for r in p["runs"].values()}) == 12
    report = dict(records=results, package=app.proof, platform=sys.platform, acceptance=False,
                  physical_delegations=0, independent_public_credit=0, source_sha256=_hash(index),
                  scope="One pair per task. CLI wall time includes process startup. Storage covers run JSON only.")
    _write(root / "results.json", report)
    record_property("record_modes", json.dumps(report))
