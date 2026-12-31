"""Compare 151673 partitions as new, independent runs under docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
from itertools import combinations
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from operonsi.libraries import install_library
from operonsi.libraries.package import wheel_filename
from scripts.build_partition_library import TITLES
from test_packaged_scientific_replay import _packages, PARTITION, SEED
from test_partition_evidence import PAIR, TOLERANCE
from test_partition_graph import graph, save, verify_run
from test_spatial_factorial import CONDITIONS, _case, _design, _hash, _verify, _write
from test_spatial_factorial_reference import _match


def _as_csv(column):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["spot", "cluster"])
    writer.writerows(column.items())
    return stream.getvalue()


def _pairs(items):
    expected = {(a, b) for a, b in combinations(CONDITIONS, 2) if a[0] == b[0] or a[1] == b[1]}
    pairs = {}
    for item in items:
        a, b = tuple(item["a"]), tuple(item["b"])
        assert (a, b) in expected and (a, b) not in pairs
        assert item["fixed"] == ("rounds" if a[0] == b[0] else "seed")
        pairs[a, b] = item
    assert pairs.keys() == expected and len(pairs) == 70
    return pairs


def _labeled(truth, prediction):
    assert truth.keys() == prediction.keys()
    return ({s: label for s, label in truth.items() if label is not None},
            {s: value for s, value in prediction.items() if truth[s] is not None})


def test_controls_are_complete_and_mask_by_spot():
    items = [dict(a=a, b=b, fixed="rounds" if a[0] == b[0] else "seed")
             for a, b in combinations(CONDITIONS, 2) if a[0] == b[0] or a[1] == b[1]]
    assert len(_pairs(items)) == 70
    for wrong in (items[:-1], items + items[:1], [dict(items[0], b=(2, 2)), *items[1:]],
                  [dict(items[0], fixed="seed"), *items[1:]]):
        with pytest.raises(AssertionError):
            _pairs(wrong)
    assert _labeled({"a": 0, "b": None, "c": 1}, {"c": 2, "a": 1, "b": 0}) == (
        {"a": 0, "c": 1}, {"c": 2, "a": 1})
    with pytest.raises(AssertionError):
        _labeled({"a": 0}, {"b": 0})


def _reference(root, pins, path):
    name = path.relative_to(root.parent).as_posix()
    data = path.read_bytes()
    assert sha256(data).hexdigest() == pins[name], name
    return data


def _sources(root, index):
    import pandas as pd

    design = _design()
    pins = index["proof_sha256"]
    refs, sources, predictions = [], {}, {}
    for system in ("linux", "windows"):
        ref = root / ("reference-" + system) / "comparisons.json"
        stored = json.loads(_reference(root, pins, ref))
        assert stored["baseline"] == design["baseline"] and stored["input_sha256"] == design["input_sha256"]
        assert set(stored["trials"]) == {item["case"] for item in design["variants"]}
        refs.append(stored)
    assert refs[0]["paired"] == refs[1]["paired"]
    expected = _pairs(refs[0]["paired"])
    for i, trial in enumerate(design["variants"]):
        system = ("linux", "windows")[i % 2]
        case = trial["case"]
        folder = root / ("spatial-series-" + system + "-a") / case
        proof = json.loads(_reference(root, pins, folder / "proof.json"))
        assert all(proof[k] == v for k, v in trial.items())
        assert set(proof["files"]) == {"spatial_domains.opgraph", "record.json", exchange.NAME, "result.csv"}
        files = {name: _reference(root, pins, folder / name) for name in proof["files"]}
        assert {k: sha256(v).hexdigest() for k, v in files.items()} == proof["files"]
        plan = json.loads(exchange.unpack(files[exchange.NAME]))
        g, raw, operators = analysis.Workspace._verify_plan(proof["capsule"], plan, history=True)
        record = analysis.Workspace._verify_record(proof["capsule"], proof["run"], g, operators,
                                                   json.loads(files["record.json"]))
        key = trial["rounds"], trial["seed"]
        assert g == _case(*key) and analysis._digest(raw) == design["input_sha256"]
        _verify(record, g, raw, folder)
        frame = pd.read_csv(StringIO(files["result.csv"].decode()), dtype={"spot": str})
        assert len(frame) == frame.spot.nunique() == 3639
        assert set(frame.cluster) == set(range(7))
        by_spot = dict(zip(frame.spot, frame.cluster, strict=True))
        for side, ref in zip(("linux", "windows"), refs, strict=True):
            info = ref["trials"][case]
            assert (info["run"], info["capsule"]) == (proof["run"], proof["capsule"])
            path = root / ("reference-" + side) / (case + ".csv")
            reference = _reference(root, pins, path)
            assert info["reference_csv_sha256"] == sha256(reference).hexdigest()
            pd.testing.assert_frame_equal(frame, pd.read_csv(StringIO(reference.decode()), dtype={"spot": str}),
                                          check_exact=True)
        if not i:
            truth = pd.read_csv(StringIO(raw["reference"]), dtype=str, keep_default_na=False)
            assert truth.spot.is_unique and len(truth) == 3639
            encoding = {k: j for j, k in enumerate(sorted(set(truth.label) - {""}))}
            annotated = dict(zip(truth.spot, (encoding.get(k) for k in truth.label), strict=True))
            assert len(encoding) == 7 and list(annotated.values()).count(None) == 28
        assert annotated.keys() == by_spot.keys()
        predictions[key] = by_spot
        sources[key] = dict(case=case, run=proof["run"], capsule=proof["capsule"], files=proof["files"],
                            system=system, ari=refs[0]["trials"][case]["reference_ari"])
    assert len(sources) == len({v["run"] for v in sources.values()}) == 20
    return sources, predictions, annotated, encoding, expected


def _jobs(sources, predictions, truth, pairs):
    for (a, b), ref in pairs.items():
        left, right = predictions[a], predictions[b]
        assert left.keys() == right.keys()
        compared = _match(list(left.values()), [right[k] for k in left])
        assert all(ref[k] == json.loads(json.dumps(v)) for k, v in compared.items())
        name = sources[a]["case"] + "-" + sources[b]["case"]
        yield name, dict(kind="stability", fixed=ref["fixed"], a=a, b=b, **compared), left, right
    for a, row in sources.items():
        left, right = _labeled(truth, predictions[a])
        assert len(left) == len(right) == 3611
        yield row["case"] + "-tissue", dict(kind="annotation", a=a, ari=row["ari"]), left, right


@pytest.mark.skipif(not os.getenv("OPERONSI_SPATIAL_PARTITIONS_OUT"), reason="Needs pinned 151673 series and wheels")
def test_spatial_partition_runs(tmp_path, record_property):
    root = Path(os.environ["OPERONSI_PARTITION_SPATIAL_ROOT"])
    out = Path(os.environ["OPERONSI_SPATIAL_PARTITIONS_OUT"])
    index_path = root / "verified-2708.json"
    pin = os.environ["OPERONSI_SPATIAL_INDEX_SHA256"]
    assert _hash(index_path) == pin
    sources, predictions, truth, encoding, pairs = _sources(root, json.loads(index_path.read_bytes()))
    ws = analysis.Workspace(tmp_path / "data", {"username": "analyst", "created_at": "test"})
    libs = Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"])
    manifest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    wheels = tmp_path / "wheels"
    rows, _, _ = _packages(libs, manifest, wheels)
    pins = {}
    for pair in (SEED, PARTITION):
        wheel = wheels / wheel_filename(*pair)
        pins[wheel.name] = install_library(ws.data, wheel)["digest"]
        assert pins[wheel.name] == _hash(wheel)
    assert {k[2] for k in rows if k[:2] == PARTITION} == {"partition." + k for k in TITLES}
    graphs = {}
    for group in ("pairs", "information"):
        g = graph(group, key="spot")
        doc = ws.export_graph(json.dumps(g))["document"].encode()
        revision = ws.save(json.dumps(g))["revision"]
        assert revision == analysis._digest(g)
        graphs[group] = g, doc, revision
    out.mkdir()
    design = dict(index_sha256=pin, input_sha256=_design()["input_sha256"], manifest=manifest, wheels=pins,
                  sources=[dict(condition=k, **v) for k, v in sources.items()], encoding=encoding,
                  excluded=[k for k, v in truth.items() if v is None], reverse_right_order=True,
                  n_stability=70, n_annotation=20, tolerances={k: 0 if k == PAIR else TOLERANCE for k in TITLES})
    _write(out / "inputs.json", design)
    trials = {}
    seen, capsules = set(), set()
    for name, spec, left, right in _jobs(sources, predictions, truth, pairs):
        cols = dict(left=left, right=dict(reversed(right.items())))
        inputs = {k: _as_csv(v) for k, v in cols.items()}
        reports, checks = {}, {}
        for group, (g, doc, revision) in graphs.items():
            cap = ws.build(revision, json.dumps(inputs))["capsule_id"]
            row = ws.run(cap, retain_forms=True)
            checked = verify_run(row, g, key="spot", columns=cols)
            assert checks.keys().isdisjoint(checked)
            checks.update(checked)
            folder = out / name / group
            reports[group] = save(ws, folder, row, g, doc, inputs=inputs)
            assert row["run_id"] not in seen and cap not in capsules
            seen.add(row["run_id"])
            capsules.add(cap)
        assert checks.keys() == TITLES.keys()
        assert checks["adjusted_rand_index"]["observed"][0] == pytest.approx(spec["ari"], abs=1e-12, rel=0)
        proof = dict(case=name, spec=spec, samples=len(left), runs=reports, checks=checks)
        _write(out / name / "proof.json", proof)
        trials[name] = dict(sha256=_hash(out / name / "proof.json"), runs=[r["run"] for r in reports.values()],
                            metrics={k: v["observed"] for k, v in checks.items()})
    assert len(seen) == len(capsules) == 180 and len(trials) == 90
    assert _hash(index_path) == pin
    summary = dict(acceptance=False, platform=sys.platform, source_trials=len(sources), stability=len(pairs),
                   annotation=len(sources), runs=len(seen), comparisons=sum(len(v["metrics"]) for v in trials.values()),
                   formal_cross_os_credit=0, physical_delegations=0, researcher_review=None,
                   inputs_sha256=_hash(out / "inputs.json"))
    _write(out / "summary.json", dict(summary, trials=trials))
    record_property("spatial_partition_graphs", json.dumps(dict(summary, sha256=_hash(out / "summary.json"))))
