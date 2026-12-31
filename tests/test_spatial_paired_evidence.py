"""Verify all paired spatial records and comparisons under docs/protocol/capsule-run.md."""

from collections import defaultdict
from itertools import combinations
import json
import os
from pathlib import Path
from statistics import mean
from xml.etree import ElementTree

import pytest

from operonsi.capsules import exchange
from operonsi.operator_runtime_asset import SHA256
from test_delegation_evidence import _matching_comparison
from test_spatial_factorial import CONDITIONS, LIMITS, _case, _design, _hash, _inputs, _verify, _write
from test_spatial_factorial_reference import _match


def _read(path):
    return json.loads(path.read_bytes())


def _properties(path, key):
    suite, = ElementTree.parse(path).getroot().findall("testsuite")
    assert all(suite.get(k) == "0" for k in ("errors", "failures", "skipped"))
    return [p.attrib["value"] for p in suite.findall(f".//property[@name='{key}']")]


def _trials(root, system, phase, archive):
    name = system if phase == "baseline" else "replay-" + system
    folder = root / name
    assert _read(folder / "design.json") == _design()
    log = root / f"{phase}-{system}.xml"
    proofs = [json.loads(value) for value in _properties(log, "spatial_trial")]
    expected = [v["case"] for v in _design()["variants"][int((system == "windows") != (phase == "replay"))::2]]
    assert [p["case"] for p in proofs] == expected
    assert {p.name for p in folder.iterdir()} == {"design.json", *expected}
    package, = _properties(log, "initiator")
    package = json.loads(package)
    runtime, = _properties(log, "runtime_sha256")
    assert runtime == SHA256 and "runtime_sha256" not in package
    package["runtime_sha256"] = runtime
    assert package["mode"] == "portable" and package["archive_sha256"] == archive
    assert package["platform"] == ("win32" if system == "windows" else "linux")
    assert package["host_python_on_path"] is False and package["local_operators"] == 0
    for proof in proofs:
        path = folder / proof["case"]
        assert proof["package"] == package and proof == _read(path / "proof.json")
        required = {"record.json", "result.csv", exchange.NAME,
                    "spatial_domains.opgraph" if phase == "baseline" else "compare.json"}
        assert proof["files"] == {n: _hash(path / n) for n in required}
    return {p["case"]: p for p in proofs}


def _reference(root, system):
    folder = root / ("reference-" + system)
    checks = folder / "comparisons.json"
    assert _properties(root / f"reference-{system}.xml", "spatial_comparison_sha256") == [_hash(checks)]
    data = _read(checks)
    design = _design()
    for name in ("baseline", "input_sha256", "researcher_review", "acceptance"):
        assert data[name] == design[name]
    assert set(data["trials"]) == {v["case"] for v in design["variants"]}
    for key, trial in data["trials"].items():
        assert trial["reference_csv_sha256"] == _hash(folder / (key + ".csv"))
        assert trial["partition_ari"] == 1.0
        assert set(trial["errors"]) == set(LIMITS) - (set() if trial["rounds"] else {"smooth"})
        for name, delta in trial["errors"].items():
            assert 0 <= delta["max_abs"] <= delta["atol"] == LIMITS[name]
    return data, _hash(checks)


def _record(item, proof, folder, graph, raw, source):
    assert all(proof[k] == v for k, v in item.items())
    record = _read(folder / "record.json")["record"]
    _verify(record, graph, raw, folder, graph_source=source)
    assert proof["run"] == record["run_id"] and proof["capsule"] == record["capsule_id"]
    assert proof["ports"] == {s["id"]: s["port_sha256"] for s in record["steps"]}
    assert proof["result"] == record["result_sha256"]
    outputs = {s["id"]: s["outputs"] for s in record["steps"]}
    assert proof["agreement"] == outputs["evaluate"]["summary"]
    assert proof["partition"] == outputs["domains"]["summary"]
    return record, [v[0] for v in outputs["domains"]["assignments"]["data"]]


def _pairs(predictions):
    rows = []
    for a, b in combinations(CONDITIONS, 2):
        if a[0] == b[0] or a[1] == b[1]:
            rows.append(dict(a=a, b=b, fixed="rounds" if a[0] == b[0] else "seed",
                             **_match(predictions[a], predictions[b])))
    assert len(rows) == 70
    return json.loads(json.dumps(rows, allow_nan=False))


def _check_pair(original, replay, comparison, graph):
    assert replay == dict(original, run_id=replay["run_id"])
    assert comparison == _matching_comparison(graph, original, replay["run_id"], remote=False)


@pytest.mark.skipif(not os.getenv("OPERONSI_SPATIAL_PAIRED"), reason="Requires both complete series and both audits")
def test_spatial_paired_runs(record_property):
    root = Path(os.environ["OPERONSI_SPATIAL_PAIRED"])
    systems = ("linux", "windows")
    archives = {s: os.environ["OPERONSI_SPATIAL_" + s.upper() + "_SHA256"] for s in systems}
    series = {(s, phase): _trials(root, s, phase, archives[s]) for s in systems for phase in ("baseline", "replay")}
    references, digests, versions = {}, {}, {}
    for system in systems:
        data, digests[system] = _reference(root, system)
        versions[system] = {lib: data["methods"].pop(lib) for lib in ("numpy", "scipy", "pandas", "sklearn")}
        references[system] = data
    assert references["linux"] == references["windows"]
    audit = references["linux"]
    raw, seen, predictions, rows = _inputs(), set(), {}, []
    accuracy = defaultdict(list)
    for i, item in enumerate(_design()["variants"]):
        source, receiver = systems[i % 2], systems[1 - i % 2]
        case = item["case"]
        pair = item["rounds"], item["seed"]
        graph = _case(*pair)
        baseline, received = series[source, "baseline"][case], series[receiver, "replay"][case]
        folder = root / source / case
        dest = root / ("replay-" + receiver) / case
        original, labels = _record(item, baseline, folder, graph, raw, folder)
        replay, actual = _record(item, received, dest, graph, raw, folder)
        _check_pair(original, replay, _read(dest / "compare.json"), graph)
        plan = exchange.unpack((folder / exchange.NAME).read_bytes())
        assert exchange.unpack((dest / exchange.NAME).read_bytes()) == plan and labels == actual
        trial = audit["trials"][case]
        for key in (*item, "run", "capsule"):
            assert baseline[key] == trial[key]
        assert trial["observed_ari"] == baseline["agreement"]["ari"]
        assert abs(trial["observed_ari"] - trial["reference_ari"]) <= LIMITS["ari"]
        accuracy[item["rounds"]].append(trial["observed_ari"])
        predictions[pair] = labels
        seen.update((baseline["run"], received["run"]))
        rows.append(dict(case=case, rounds=pair[0], seed=pair[1], source=source, receiver=receiver,
                         baseline=baseline["run"], replay=received["run"], capsule=baseline["capsule"],
                         original_sha256=_hash(folder / "proof.json"), replay_sha256=_hash(dest / "proof.json"),
                         result_sha256=baseline["files"]["result.csv"], observed_ari=trial["observed_ari"]))
    assert len(seen) == 40 and len({r["capsule"] for r in rows}) == len(predictions) == 20
    assert audit["paired"] == _pairs(predictions)
    metrics = {r: dict(mean=mean(scores), minimum=min(scores), maximum=max(scores)) for r, scores in accuracy.items()}
    result = dict(acceptance=False, researcher_review=None, archive_sha256=archives, reference_sha256=digests,
                  reference_versions=versions, input_sha256=audit["input_sha256"], observations=3639, labeled=3611,
                  application_runs=len(rows), additional_replays=len(rows), comparisons=len(audit["paired"]),
                  observed_ari_by_rounds=metrics, trials=rows)
    path = Path(os.environ["OPERONSI_SPATIAL_PAIRED_REPORT"])
    _write(path, result)
    record_property("spatial_paired_sha256", _hash(path))


@pytest.mark.parametrize("fault", ["duplicate", "reused_steps", "remote", "reference", "digest", "operator"])
def test_replay_requires_the_entire_comparison(fault):
    graph = {"outputs": {"result": "write.csv"}}
    original = dict(capsule_id="cap", revision="rev", run_id="one", result_sha256="1"*64,
                    result={"result": "csv"}, steps=[dict(id="write", operator={"operator_id": "to_csv"},
                                                          outputs_sha256="2"*64)])
    replay = dict(original, run_id="two")
    report = _matching_comparison(graph, original, "two", remote=False)
    _check_pair(original, replay, report, graph)
    if fault == "duplicate":
        replay["run_id"] = report["run_id"] = "one"
    elif fault == "reused_steps":
        report["reference_reused_steps"] = 1
    elif fault == "remote":
        report["remote"] = True
    elif fault == "reference":
        report["reference_run_id"] = "other"
    elif fault == "digest":
        report["outputs"][0]["reference_sha256"] = "3"*64
    else:
        report["steps"][0]["operator"] = {"operator_id": "other"}
    with pytest.raises(AssertionError):
        _check_pair(original, replay, report, graph)
