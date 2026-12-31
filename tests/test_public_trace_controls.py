"""Known changes in public data and checked histories per docs/protocol/capsule-run.md."""

from collections import Counter
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
from random import Random

import pytest

from operonsi import analysis, analysis_trace
from operonsi.capsules import exchange
from test_public_case_matrix import TOLERANCE, _hash, _raw, _tree, _write
from test_spatial_capsule import installed
from test_spatial_factorial import _case, _inputs
from test_spatial_factorial_reference import _deviation

pytestmark = pytest.mark.skipif(not os.getenv("OPERONSI_CONTROL_OUT"), reason="Requires original public inputs")


def _save(ws, out, name, graph, inputs):
    directory = out / name
    directory.mkdir()
    revision = ws.save(json.dumps(graph))["revision"]
    cap = ws.build(revision, json.dumps(inputs))["capsule_id"]
    record = ws.run(cap, retain_forms=True)
    assert record["status"] == "succeeded" and not record.get("reused_steps")
    files = ws.export_capsule(cap, record["run_id"], format="operonsi")["files"]
    hashes = {}
    for file, entry in files.items():
        data = exchange.decode(entry["content"]) if file == exchange.NAME else entry["content"].encode()
        with (directory / file).open("xb") as stream:
            stream.write(data)
        hashes[file] = _hash(directory / file)
        assert hashes[file] == entry["sha256"]
    return record, dict(revision=revision, capsule=cap, run=record["run_id"], files=hashes,
                        inputs_sha256=analysis._digest(inputs), results=record["file_sha256"])


def _compare(ws, base, selected, **kwargs):
    return ws.trace(selected["capsule_id"], selected["run_id"], base["capsule_id"], base["run_id"], **kwargs)


def _tree_reference(raw, record, method, scale_ranks):
    import numpy as np
    import pandas as pd
    from scipy.stats import rankdata
    from sklearn.preprocessing import StandardScaler

    data = pd.read_csv(StringIO(raw), dtype={"rownames": str}, float_precision="round_trip")
    names = data.pop("rownames").tolist()
    values = data.to_numpy()
    filled = data.fillna(data.mean()).to_numpy()
    ranks = rankdata(filled, axis=0, method=method)
    scores = StandardScaler().fit_transform(ranks if scale_ranks else values)
    checks = {}
    steps = {s["id"]: s["outputs"] for s in record["steps"]}
    for node, reference, tol, writer in (("read_table", values, 0, None),
                                         ("rank_transform", ranks, TOLERANCE["rank"], "ranks"),
                                         ("scale_features", scores, TOLERANCE["scale"], "scaled")):
        form = steps[node]["form"]
        assert form["info"]["rownames"] == names and form["axis_info"] == {"sample": ["rownames"]}
        assert form["labels"]["feature"] == {k: i for i, k in enumerate(data.columns)}
        observed = np.asarray(form["data"], dtype=float)
        present = np.isfinite(reference)
        assert np.array_equal(np.isnan(observed), ~present)
        checks[node] = dict(_deviation(observed[present], reference[present], tol), missing=int((~present).sum()))
        if writer:
            restored = pd.read_csv(StringIO(record["result"][writer]), dtype={"rownames": str}, float_precision="round_trip")
            assert list(restored.columns) == list(data.columns) + ["rownames"] and restored.pop("rownames").tolist() == names
            assert np.array_equal(restored.to_numpy(), observed, equal_nan=True)
    return checks


def test_known_tree_edits_and_unaffected_branches(installed, record_property):
    import numpy
    import pandas
    import scipy
    import sklearn

    out = Path(os.environ["OPERONSI_CONTROL_OUT"]) / "trees"
    out.mkdir(parents=True)
    raw = _raw("tree_traits")["trees"]
    header, *rows = raw.splitlines(keepends=True)
    assert rows[0] == "1,8.3,70,10.3\n"
    param = _tree()
    param["nodes"][1]["params"]["method"] = "dense"
    edge = _tree()
    edge["nodes"][2]["inputs"]["form"] = "rank_transform.form"
    changed = {
        "measurement": raw.replace("1,8.3,", "1,8.4,"),
        "missing": raw.replace("1,8.3,", "1,,"),
        "order": header + "".join(reversed(rows)),
        "scope": header + "".join(rows[:-1]),
    }
    expected = {
        "measurement": ("read_table", ["read_table", "scale_features", "scaled"]),
        "missing": ("read_table", ["read_table", "rank_transform", "scale_features", "ranks", "scaled"]),
        "order": ("read_table", ["read_table", "rank_transform", "scale_features", "ranks", "scaled"]),
        "scope": ("read_table", ["read_table", "rank_transform", "scale_features", "ranks", "scaled"]),
        "tie_rule": ("rank_transform", ["rank_transform", "ranks"]),
        "step_input": ("scale_features", ["scale_features", "scaled"]),
    }
    specs = {name: ({"tie_rule": param, "step_input": edge}.get(name, _tree()), changed.get(name, raw))
             for name in ["baseline", *expected]}
    _write(out / "design.json", dict(expected=expected, inputs=specs, limits=TOLERANCE, key="rownames"))
    reports, records = {}, {}
    totals = Counter()
    for name, (graph, text) in specs.items():
        current, row = _save(installed, out, name, graph, {"trees": text})
        row["reference"] = _tree_reference(text, current, "dense" if name == "tie_rule" else "average", name == "step_input")
        records[name] = row
        if name == "baseline":
            base = current
            continue
        report = _compare(installed, base, current, sample_key="rownames")
        first, affected = expected[name]
        assert report["first_steps"] == [first]
        assert report["raw_input_changes"] == (["trees"] if name in changed else [])
        assert report["changed_results"] == sorted(set(affected) & {"ranks", "scaled"})
        for step in report["steps"]:
            actual, predicted = bool(step["ports"]), step["id"] in affected
            totals["tp" if predicted and actual else "fn" if predicted else "fp" if actual else "tn"] += 1
            assert actual == predicted
            for port in step["ports"]:
                if "audit" not in port:
                    continue
                audit = port["audit"]
                assert audit["annotation"] == "rownames"
                if name == "scope":
                    assert audit["state"] == "different_axes" and audit["samples_removed"] == 1
                    continue
                assert audit["state"] == "aligned" and audit["samples_reordered"] == (name == "order")
                if name == "order":
                    assert audit["different_values"] == audit["missingness_changes"] == 0 and not audit["metadata_changes"]
                if step["id"] == "read_table" and name == "measurement":
                    assert audit["different_values"] == 1 and audit["max_abs"] == pytest.approx(0.1)
                if name == "missing":
                    assert audit["missingness_changes"] == (0 if step["id"] == "rank_transform" else 1)
        reports[name] = report
    assert len({r["run"] for r in records.values()}) == len({r["capsule"] for r in records.values()}) == 7
    assert installed.result(base["capsule_id"], base["run_id"]) == base
    assert sum(totals.values()) == 30 and totals["fn"] == totals["fp"] == 0
    metrics = dict(expected_changed=totals["tp"], expected_unchanged=totals["tn"], false_positive=totals["fp"],
                   false_negative=totals["fn"], correct_first_steps=len(reports), comparisons=len(expected))
    versions = {m.__name__: m.__version__ for m in (numpy, pandas, scipy, sklearn)}
    _write(out / "control.json", dict(acceptance=False, metrics=metrics, versions=versions, records=records, reports=reports,
                                       design_sha256=_hash(out / "design.json")))
    record_property("tree_controls", json.dumps(metrics))


def _partition_probes(form):
    from sklearn.metrics import adjusted_rand_score, pair_confusion_matrix

    labels = {spot: value for spot, (value,) in zip(form["info"]["spot"], form["data"], strict=True)}
    n = len(labels)
    assert n == 3639 and set(labels.values()) == set(range(7))
    original = analysis._digest(form)
    probes = {}
    for variant in ("renumber", "reorder", "membership"):
        trial = deepcopy(form)
        if variant == "reorder":
            trial["data"].reverse()
            for k in trial["axis_info"]["sample"]:
                trial["info"][k].reverse()
        else:
            for cell in trial["data"][:n if variant == "renumber" else 3]:
                cell[0] = (cell[0] + 1) % 7
        other = {s: c for s, (c,) in zip(trial["info"]["spot"], trial["data"], strict=True)}
        left, right = list(labels.values()), [other[k] for k in labels]
        expected = adjusted_rand_score(left, right)
        confusion = pair_confusion_matrix(left, right)
        changed = int(confusion[0, 1] + confusion[1, 0]) // 2
        report = analysis_trace._audit(form, trial, partition=True)
        assert report["samples_reordered"] == (variant == "reorder") and not report["metadata_changes"]
        metric = report["partition"]
        assert metric["adjusted_rand_index"] == pytest.approx(expected, abs=1e-12, rel=0)
        assert (expected < 1) == (variant == "membership") == (changed > 0)
        assert metric["changed_pairs"] == changed
        assert metric["changed_labels"] == {"renumber": n, "reorder": 0, "membership": 3}[variant]
        probes[variant] = dict(form_sha256=analysis._digest(trial), reference_ari=expected,
                               reference_changed_pairs=changed, comparison=report)
    assert analysis._digest(form) == original
    return dict(original_form_sha256=original, detached_probes=probes, additional_runs=0)


def test_fixed_missing_locations_and_partition_controls(installed, record_property):
    import pandas as pd
    import sklearn
    from sklearn.metrics import adjusted_rand_score

    out = Path(os.environ["OPERONSI_CONTROL_OUT"]) / "spatial"
    out.mkdir(parents=True)
    raw = _inputs()
    table = pd.read_csv(StringIO(raw["reference"]), dtype=str, keep_default_na=False)
    original = table.set_index("spot").label.to_dict()
    assert len(original) == len(table) == 3639
    mask = table.label != ""
    labels = table.label[mask].tolist()
    seed = 0
    Random(seed).shuffle(labels)
    table.loc[mask, "label"] = labels
    shuffled = table.set_index("spot").label.to_dict()
    assert list(original) == list(shuffled) and Counter(original.values()) == Counter(shuffled.values())
    assert {k for k in original if not original[k]} == {k for k in shuffled if not shuffled[k]}
    assert sum(not v for v in original.values()) == 28
    changed = dict(raw, reference=table.to_csv(index=False, lineterminator="\n"))
    graph = _case(2, 1)
    _write(out / "design.json", dict(graph=graph, seed=seed, changed_steps=["labels", "evaluate"],
                                     inputs=[analysis._digest(x) for x in (raw, changed)],
                                     detached_variations=["rotate IDs by 1 modulo 7", "reverse rows", "rotate first 3 IDs"]))
    runs, evidence = [], {}
    for name, inputs, ref in (("baseline", raw, original), ("shuffled", changed, shuffled)):
        current, entry = _save(installed, out, name, graph, inputs)
        steps = {r["id"]: r["outputs"] for r in current["steps"]}
        assignment = steps["domains"]["assignments"]
        prediction = pd.read_csv(StringIO(current["result"]["domains_csv"]), dtype={"spot": str})
        assert prediction.spot.tolist() == assignment["info"]["spot"]
        assert prediction.cluster.tolist() == [i for i, in assignment["data"]]
        assert len(prediction) == prediction.spot.nunique() == len(ref)
        truth = prediction.spot.map(ref)
        valid = truth.ne("")
        assert valid.sum() == 3611
        entry["reference_ari"] = adjusted_rand_score(truth[valid], prediction.cluster[valid])
        entry["observed_ari"] = steps["evaluate"]["summary"]["ari"]
        assert entry["reference_ari"] == pytest.approx(entry["observed_ari"], abs=1e-12, rel=0)
        evidence[name] = entry
        runs.append(current)
    report = _compare(installed, *runs)
    assert report["raw_input_changes"] == ["reference"] and report["first_steps"] == ["labels"]
    assert not report["changes"] and report["result_match"] and not report["changed_results"]
    assert [s["id"] for s in report["steps"] if s["ports"]] == ["labels", "evaluate"]
    assert next(s for s in report["steps"] if s["id"] == "evaluate")["upstream"] == ["labels.form"]
    assert evidence["baseline"]["observed_ari"] != evidence["shuffled"]["observed_ari"]
    assert runs[0]["result"] == runs[1]["result"]
    probes = _partition_probes(assignment)
    assert all(installed.result(r["capsule_id"], r["run_id"]) == r for r in runs)
    _write(out / "control.json", dict(acceptance=False, records=evidence, report=report, labeled=3611, missing=28,
                                       sklearn=sklearn.__version__, pandas=pd.__version__, probes=probes,
                                       design_sha256=_hash(out / "design.json")))
    record_property("spatial_controls", json.dumps(evidence))
