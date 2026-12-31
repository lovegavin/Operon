"""Local audited public tasks, separate from cross-device runs in docs/protocol/capsule-run.md."""

from base64 import b64decode
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path

import pytest

from operonsi import analysis
from operonsi.capsules import exchange, frozen, interpreter
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_spatial_library
from scripts.build_operator_runtime import SHA256
from test_iris_table_capsule import DATA
from test_official_form_formats import official, workspace
from test_public_case_matrix import DATA_COMMIT, FILES, GROUPS, TASKS, TOLERANCE, _graphs, _raw, _verify
from test_public_case_reference import _check_output, _ref_groups, _ref_trees
from test_spatial_capsule import check_domain_csv, check_public_rows
from test_spatial_factorial import LIMITS
from test_spatial_factorial_reference import _check_trial, _independent_inputs


def _save(path, value):
    with path.open("xb") as stream:
        stream.write(value if isinstance(value, bytes) else analysis._encode(value))


def _sources(task, raw):
    if task == "iris":
        return {"iris": json.loads((DATA / "expected.json").read_bytes())["iris"]}
    if task == "spatial_domains":
        root = Path(os.environ["OPERONSI_SPATIAL_INPUTS"])
        metadata = json.loads((root / "provenance.json").read_bytes())
        for key, text in raw.items():
            assert sha256(text.encode()).hexdigest() == metadata["outputs"][key + ".csv"]["sha256"]
        return {"DLPFC151673": metadata}
    datasets = ["trees"] if task == "tree_traits" else [spec[0] for spec in GROUPS[task]]
    return {name: dict(rows=FILES[name][0], sha256=FILES[name][1],
                       url=f"https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/{DATA_COMMIT}/csv/datasets/{name}.csv")
            for name in datasets}


def _workflow_checks(task, graph, raw, record, out, scratch):
    if task in GROUPS or task == "iris":
        checks = _ref_groups(graph, raw, record)
    elif task == "tree_traits":
        checks = _ref_trees(raw, record)
    else:
        _, checks = _check_trial(_independent_inputs(raw), dict(case="reference", rounds=2, seed=1), record, scratch)
        checks["annotations"] = check_public_rows(raw, record)
        checks["csv"] = check_domain_csv(record, (out / "domains_csv.csv").read_bytes())
    return checks


@pytest.mark.parametrize("task", TASKS)
def test_local_public_comparison(task, workspace, tmp_path, record_property):
    if task == "spatial_domains" and not os.getenv("OPERONSI_SPATIAL_INPUTS"):
        pytest.skip("Requires the pinned DLPFC 151673 inputs")
    if task not in ("iris", "spatial_domains") and not os.getenv("OPERONSI_PUBLIC_INPUTS"):
        pytest.skip("Requires the pinned Rdatasets files")
    graph, raw = _graphs()[task], _raw(task)
    out = Path(os.getenv("OPERONSI_WORKFLOW_OUT", tmp_path)) / task
    out.mkdir(parents=True)
    methods = {
        "groups": "pandas groupby with Decimal, XML bar labels and widths, parsed report",
        "tree_traits": "pandas, scipy.stats.rankdata, sklearn.preprocessing.StandardScaler and CSV reread",
        "spatial_domains": "pandas, scipy cKDTree and CSR, sklearn StandardScaler, KMeans and adjusted_rand_score",
    }
    _save(out / "design.json", dict(
        datasets=_sources(task, raw), parameters={n["id"]: n["params"] for n in graph["nodes"]},
        limits=LIMITS if task == "spatial_domains" else TOLERANCE,
        method=methods.get(task, methods["groups"]), runtime_sha256=SHA256,
        versions={k: version(k) for k in ("pandas", "numpy", "scipy", "scikit-learn")},
        scope="Single local audited run. Reference labels do not establish clustering correctness.",
        acceptance=False))
    _save(out / "inputs.json", raw)
    install(workspace.data)
    if task == "spatial_domains":
        install_library(workspace.data, build_spatial_library.build(tmp_path / "wheels"))
    spec = json.dumps(graph)
    saved = workspace.save(spec)
    assert saved["graph"] == graph
    graph_file = out / (task + ".opgraph")
    _save(graph_file, workspace.export_graph(spec)["document"].encode())
    capsule = workspace.build(saved["revision"], json.dumps(raw))["capsule_id"]
    package = workspace.export_capsule(capsule, format="operonsi")["files"][exchange.NAME]
    archive = b64decode(package["content"], validate=True)
    _save(out / exchange.NAME, archive)
    assert sha256(archive).hexdigest() == package["sha256"]
    plan = json.loads(exchange.unpack(archive))
    bound, inputs, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert bound == graph and inputs == raw
    try:
        record = workspace.run(capsule, retain_forms=True)
    except analysis.AnalysisError as error:
        if run := error.details.get("run_id"):
            _save(out / "failed.json", workspace.result(capsule, run, include_failed=True))
        raise
    exported = workspace.export_capsule(capsule, record["run_id"], format="operonsi")["files"]
    _save(out / "record.json", exported["record.json"]["content"].encode())
    assert exported[exchange.NAME] == package
    interpreter.verify_record(record, graph, ops)
    meta = _verify(record, out, task, graph, raw, graph_file)
    for key, address in graph["outputs"].items():
        _save(out / (key + "." + address.rsplit(".", 1)[1]), record["result"][key].encode())
    _check_output(out, record, graph)
    checks = _workflow_checks(task, graph, raw, record, out, out)
    proof = dict(metadata=meta, checks=checks, acceptance=False, conclusion="pass",
                 independent_physical_recomputations_added=0)
    _save(out / "comparison.json", proof)
    record_property("workflow", json.dumps(dict(task=task, run=meta["run"], comparison=analysis._digest(proof))))
