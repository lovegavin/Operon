"""Bind reference checks back to local runs under docs/protocol/capsule-run.md."""

from collections import Counter
from hashlib import sha256
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from operonsi import analysis
from operonsi.capsules.validation import canonical
from scientific_observations import digest, folders, identity, observed, read
from scripts.build_operator_runtime import SHA256
from test_current_public_workflows import _sources, _workflow_checks
from test_matrix_market_exchange import NAMES
from test_packaged_scientific_replay import _write
from test_public_case_matrix import TASKS, _graphs, _raw, _verify
from test_public_case_reference import _check_output
from test_public_field_info import _compare, audit


def _field(path, graph, record, proof, expected):
    assert proof["capsule"] == record["capsule_id"] and proof["run"] == record["run_id"]
    methods = expected["methods"]
    if record["status"] == "failed":
        failure = expected["provenance"]["expected_failure"]
        assert proof["conclusion"] == "expected_rejection" and proof["expected"] == failure
        assert proof["error"] == record["error"] and proof["error"]["code"] == "step_failed"
        assert failure["node"] == record["steps"][-1]["id"] and failure["message"] in proof["error"]["message"]
        for step in record["steps"][:-1]:
            _compare(methods[step["id"]], step["outputs"])
        return "rejection"
    assert expected["acceptance"] is False and proof["same_physical_device"] is True
    assert proof["independent_physical_recomputations_added"] == 0
    checks = audit(SimpleNamespace(graph=graph, expected=methods), record)
    # Canonical JSON sorts reference object keys. Compare location lists by address,
    # retaining every occurrence. Never reorder Form cells, labels or annotations.
    for checked in (checks, proof["steps"]):
        for step in checked.values():
            if "errors_location_absolute_relative" in step:
                step["errors_location_absolute_relative"].sort(key=lambda item: item[0])
                step["missing"].sort()
    assert canonical(checks) == canonical(proof["steps"])
    for key, addr in graph["outputs"].items():
        name = NAMES[key] if addr.startswith("to_mtx.") else key + ".csv"
        assert digest(path / name) == record["file_sha256"][key]
        assert (path / name).read_bytes() == record["result"][key].encode()
    return "field"


def _workflow(path, graph, raw, record, proof, design, tmp_path):
    name = path.name
    assert graph == _graphs()[name] and raw == _raw(name)
    assert design["parameters"] == {n["id"]: n["params"] for n in graph["nodes"]}
    assert design["datasets"] == _sources(name, raw)
    assert proof["conclusion"] == "pass" and proof["independent_physical_recomputations_added"] == 0
    assert _verify(record, path, name, graph, raw, path / (name + ".opgraph")) == proof["metadata"]
    _check_output(path, record, graph)
    checks = _workflow_checks(name, graph, raw, record, path, tmp_path)
    assert canonical(proof["checks"]) == canonical(checks)
    if name == "spatial_domains":
        assert digest(path / "reference.csv") == checks["reference_csv_sha256"]
        return dict(partition_ari=checks["partition_ari"], reference_ari=checks["reference_ari"],
                    observed_ari=checks["observed_ari"], errors=checks["errors"])
    return {}


def _audit(path, tmp_path):
    graph, raw, _, record = observed(path)
    proof = read(path / "comparison.json")
    design = read(path / ("design.json" if path.name in TASKS else "expected.json"))
    assert design["runtime_sha256"] == SHA256 and design["acceptance"] is proof["acceptance"] is False
    fields = {}
    if path.name in TASKS:
        kind = "workflow"
        fields.update(datasets=sorted(design["datasets"]),
                      additional_checks=_workflow(path, graph, raw, record, proof, design, tmp_path))
    else:
        kind = _field(path, graph, record, proof, design)
    steps = []
    for step, node in zip(record["steps"], graph["nodes"]):
        assert step["operator"] == node["operator"] and step["id"] == node["id"]
        item = dict(identity=identity(node["operator"]), node=node["id"], status=step["status"],
                    source_sha256=step["source_sha256"], metadata_sha256=step["metadata_sha256"])
        if item["status"] == "succeeded":
            item["outputs_sha256"] = step["outputs_sha256"]
            item["form_metadata"] = {
                k: analysis._digest({a: v[a] for a in ("labels", "dims", "info", "axis_info")})
                for k, v in step["outputs"].items() if isinstance(v, dict) and "axis_info" in v
            }
        steps.append(item)
    return dict(folder=path.name, capsule=record["capsule_id"], run=record["run_id"], kind=kind,
                files={p.name: digest(p) for p in path.iterdir() if p.is_file()}, steps=steps, **fields)


@pytest.mark.skipif(not os.getenv("OPERONSI_OBSERVATION_OUT"), reason="Requires retained capsule evidence")
def test_reopen_all_local_runs(tmp_path, record_property):
    rows = [_audit(p, tmp_path) for p in folders()]
    assert len({r["run"] for r in rows}) == len(rows) == len({r["capsule"] for r in rows})
    tasks = [r for r in rows if r["kind"] == "workflow"]
    assert sorted(t["folder"] for t in tasks) == sorted(TASKS)
    datasets = sorted({k for task in tasks for k in task["datasets"]})
    assert len(datasets) >= 10
    successful = {step["identity"] for r in rows if r["kind"] != "rejection" for step in r["steps"]}
    summary = dict(runs=Counter(r["kind"] for r in rows), identities=len(successful), datasets=datasets,
                   acceptance=False, runtime_sha256=SHA256, independent_physical_recomputations_added=0)
    report = canonical(dict(summary, results=rows, scope="Local retained steps. Field outputs checked against "
                            "stored references. Five task references recomputed. Failure inspections expose "
                            "only checkpoint counts, not private resumption chains."))
    _write(Path(os.environ["OPERONSI_OBSERVATION_OUT"]), report)
    record_property("observations", canonical(dict(summary, sha256=sha256(report).hexdigest())).decode())
