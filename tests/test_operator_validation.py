"""Validate the independent per-identity comparisons in docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from operon import analysis
from operon.assets.plan import finalize_plan
from operon.capsules import exchange, frozen, interpreter, validation
from operon.graphs.bindings import _identity
from operon.libraries import install_library, uninstall_library
from scripts import build_matrix_library, build_spatial_library, build_statistics_library
from scripts import build_partition_library
from scripts.build_official_library import LIBRARY
from test_frozen import repack
from test_frozen_operator_documentation import _build
from test_official_form_formats import official, workspace


def test_every_current_operator_has_matching_scientific_evidence(workspace, tmp_path, record_property):
    install_library(workspace.data, build_partition_library.build(tmp_path / "wheels"))
    install_library(workspace.data, build_spatial_library.build(tmp_path / "wheels"))
    install_library(workspace.data, build_matrix_library.build(tmp_path / "wheels", version="1.0.0"))
    install_library(workspace.data, build_matrix_library.build(tmp_path / "wheels", version="1.1.0"))
    install_library(workspace.data, build_matrix_library.build(tmp_path / "wheels"))
    install_library(workspace.data, build_statistics_library.build(tmp_path / "wheels", version="1.0.0"))
    install_library(workspace.data, build_statistics_library.build(tmp_path / "wheels", version="1.1.0"))
    install_library(workspace.data, build_statistics_library.build(tmp_path / "wheels", version="1.2.0"))
    install_library(workspace.data, build_statistics_library.build(tmp_path / "wheels", version="1.3.0"))
    install_library(workspace.data, build_statistics_library.build(tmp_path / "wheels"))
    catalog, _, ambiguous = analysis._available(workspace.data, analysis._catalog())
    assert not ambiguous
    approved = {k for k in interpreter._APPROVED if k[:2] in validation.RELEASES}
    assert catalog.keys() == approved == validation._REVIEWED.keys()
    rows = []
    for key, pair in sorted(catalog.items()):
        files = catalog.companions[key]
        assert files.keys() == set(validation.COMPANIONS)
        validation.check_files(key, pair, files)
        raw = files["validation.json"]
        result = json.loads(raw)
        assert _identity(result["operator"]) == key
        assert [result["metadata_sha256"], result["source_sha256"]] == list(interpreter._APPROVED[key])
        assert all(case["conclusion"] == "pass" and case["deviation"] <= case["tolerance"]
                   for case in result["cases"])
        rows.append(dict(identity=key, sha256=sha256(raw).hexdigest(), cases=len(result["cases"])))
    mvp = [row for row in rows if row["identity"][0] in {"operon-seed", "operon-spatial", "tables"}]
    assert len(mvp) == 24 and sum(row["cases"] for row in mvp) == 28
    current = mvp + [row for row in rows if row["identity"][:2] == ("operon-matrix", "1.2.0")]
    assert len(current) == 29 and sum(row["cases"] for row in current) == 35
    previous = current + [row for row in rows if row["identity"][:2] == ("operon-statistics", "1.0.0")]
    assert len(previous) == 33 and sum(row["cases"] for row in previous) == 45
    exact = current + [row for row in rows if row["identity"][:2] == ("operon-statistics", "1.1.0")]
    assert len(exact) == 36 and sum(row["cases"] for row in exact) == 52
    current += [row for row in rows if row["identity"][:2] == ("operon-statistics", "1.2.0")]
    assert len(current) == 47 and sum(row["cases"] for row in current) == 77
    current += [row for row in rows if row["identity"][:2] == ("operon-partition", "1.0.0")]
    assert len(current) == 55 and sum(row["cases"] for row in current) == 101
    updated = [row for row in rows if row["identity"][:2] == ("operon-statistics", "1.3.0")]
    latest = [row for row in rows if row["identity"][:2] == ("operon-statistics", "1.4.0")]
    assert len(rows) == 117 and len(latest) == 24 and len(rows)-len(latest) == 93
    assert len(updated) == 22 and len(rows)-len(updated)-len(latest) == 71
    current = [row for row in current if row["identity"][0] != "operon-statistics"] + updated
    assert len(current) == 59 and sum(row["cases"] for row in current) == 109
    current = [row for row in current if row["identity"][0] != "operon-statistics"] + latest
    assert len(current) == 61 and sum(row["cases"] for row in current) == 112
    record_property("scientific_evidence", json.dumps(current))


def test_frozen_evidence_is_the_original_file_even_after_uninstall(workspace, official, monkeypatch, record_property):
    plan = _build(workspace)
    graph, _, selected = frozen.verify(plan)
    assert len(graph["nodes"]) == 5 and len(selected) == 4
    with ZipFile(official[0]) as wheel:
        raw = [wheel.read(p) for p in wheel.namelist() if p.endswith("/validation.json")]
    by_key = {_identity(json.loads(data)["operator"]): data for data in raw}
    originals = {frozen._operator_dir(k) + "/validation.json": by_key[k] for k in selected}
    assert {p: v.encode() for p, v in plan["files"].items() if p.endswith("/validation.json")} == originals
    assert [p for p in plan["files"] if p.endswith("asset-plan.json")] == ["asset-plan.json"]
    assert len(json.loads(plan["files"]["asset-plan.json"])["operators"]) == len(selected)
    cap = plan["capsule_id"]
    data = analysis._encode(plan)
    package = exchange.pack(data)
    uninstall_library(workspace.data, LIBRARY["name"], LIBRARY["version"])

    def forbidden(*args, **kwargs):
        pytest.fail("Frozen evidence should require no installed catalog or reference measurements")

    monkeypatch.setattr(analysis, "_catalog", forbidden)
    monkeypatch.setattr(validation, "bind", forbidden)
    monkeypatch.setattr(validation, "check_release", forbidden)
    preview = workspace.inspect_capsule(package)
    assert "operator_validation" in workspace.preview(cap)["includes"]
    for op in preview["operators"]:
        proof = op["validation"]
        path = proof["path"]
        assert proof["json"].encode() == originals[path]
        assert proof["sha256"] == plan["manifest"][path] == sha256(originals[path]).hexdigest()
        assert proof["bytes"] == len(originals[path])
    run = workspace.run(cap)
    assert run["status"] == "succeeded"
    assert workspace.export_capsule(cap)["files"]["plan.json"]["content"].encode() == data
    assert frozen.freeze(*frozen.verify(plan)) == plan
    record_property("frozen_validation", json.dumps(dict(
        capsule=cap, run=run["run_id"], result=run["result_sha256"],
        files={p: plan["manifest"][p] for p in originals})))


@pytest.mark.parametrize("damage", [
    "all", "partial", "swap", "extra", "alias", "duplicate", "nonfinite", "identity",
    "declaration", "source", "conditions", "version", "conclusion", "deviation", "metric",
    "observed", "shape", "empty", "tolerance", "parameter", "input", "both", "scope", "depth",
])
def test_recalculated_manifest_cannot_cover_rewritten_comparisons(workspace, damage):
    plan = _build(workspace)
    files = plan["files"].copy()
    paths = {json.loads(v)["operator"]["operator_id"]: p for p, v in files.items() if p.endswith("/validation.json")}
    path = paths["operon-seed.rank_transform"]
    doc = json.loads(files[path])
    case, = doc["cases"]
    if damage == "all":
        for filename in paths.values():
            del files[filename]
    elif damage == "partial":
        del files[path]
    elif damage == "swap":
        other = paths["operon-seed.to_csv"]
        files[path], files[other] = files[other], files[path]
    elif damage in ("extra", "alias"):
        dest = "operators/other/validation.json" if damage == "extra" else path.replace("/validation", "/./validation")
        files[dest] = files[path]
    elif damage == "duplicate":
        files[path] = files[path].replace('"metric":', '"metric":"max_abs","metric":')
    elif damage == "depth":
        files[path] = '{"x":' + "[" * 2000 + "]" * 2000 + "}"
    else:
        if damage == "nonfinite":
            case["tolerance"] = float("inf")
        elif damage == "identity":
            doc["operator"]["library_version"] = "2.5.0"
        elif damage in ("source", "declaration"):
            doc["source_sha256" if damage == "source" else "metadata_sha256"] = "1" * 64
        elif damage == "conditions":
            del case["limitations"]
        elif damage == "version":
            case["reference"]["version"] = "\t"
        elif damage == "conclusion":
            case["conclusion"] = "fail"
        elif damage == "deviation":
            case["deviation"] = False
        elif damage == "metric":
            case["metric"] = "other"
        elif damage == "observed":
            case["observed"][0][0] += 1
        elif damage == "shape":
            case["observed"][0].pop()
        elif damage == "empty":
            doc["cases"] = []
        elif damage == "tolerance":
            case["tolerance"] = -1
        elif damage == "parameter":
            case["parameters"]["normal_score"] = 1
        elif damage == "input":
            case["input"]["inputs"]["form"]["data"].pop()
        elif damage == "both":
            case["expected"][0][0] = case["observed"][0][0] = 100
        elif damage == "scope":
            case["scope"] = "All possible input matrices"
        files[path] = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert files != plan["files"]
    damaged = repack(files)
    with pytest.raises(ValueError):
        frozen.verify(damaged)
    with pytest.raises(analysis.AnalysisError) as rejected:
        workspace.inspect_capsule(exchange.pack(analysis._encode(damaged)))
    assert rejected.value.code == "invalid_plan"
    assert [f.name for f in workspace.capsules.iterdir()] == [plan["capsule_id"]]


def test_exact_and_numeric_claims_recompute_deviation_without_rounding_large_integers():
    catalog = analysis._catalog()
    key = analysis._table_key("table.group")
    meta = catalog[key][0]
    case = json.loads(catalog.companions[key]["validation.json"])["cases"][0]
    case.update(metric="exact", expected=[0], observed=[False], tolerance=0, deviation=1, conclusion="fail")
    validation._case(case, meta)
    case.update(metric="max_abs", expected=[2**53 + 1], observed=[float(2**53)])
    validation._case(case, meta)
    validation._case(dict(case, tolerance=1, conclusion="pass"), meta)
    for fields in (dict(deviation=0, conclusion="pass"), dict(observed=[False]), dict(expected=[[1]]),
                   dict(expected=[10**400]), dict(observed=[float("nan")]), dict(tolerance=True),
                   dict(deviation=True), dict(parameters={}), dict(input={"source": "data", "inputs": {}})):
        with pytest.raises(ValueError):
            validation._case(dict(case, **fields), meta)


@pytest.mark.parametrize("change", ["destination", "host", "foreign", "mixed", "omitted"])
def test_operator_plan_rejects_placement_and_conflicting_acquisition(change):
    catalog = analysis._catalog()
    key = analysis._table_key("table.m49_region")
    files = catalog.companions[key].copy()
    doc = json.loads(files["asset-plan.json"])
    if change == "destination":
        doc["destination"] = "local/target"
    elif change == "host":
        doc["platform"] = "linux-x64"
    elif change == "foreign":
        doc["source"]["operator"] = "other"
    elif change == "mixed":
        doc["entries"].append(dict(doc["entries"][0], platform="linux-x64"))
        del doc["bytes_total"]
    else:
        doc["entries"] = []
        del doc["bytes_total"]
    files["asset-plan.json"] = validation.canonical(finalize_plan(doc))
    with pytest.raises(ValueError):
        validation.check_files(key, catalog[key], files)


def test_freeze_cannot_replace_the_acquisition_in_verified_operator_files():
    catalog = analysis._catalog()
    graph = analysis._region_graph("code", "value")
    raw = {"csv": "code,value\n142,12\n"}
    key = analysis._table_key("table.m49_region")
    files = catalog.companions[key]
    doc = json.loads(files["asset-plan.json"])
    url = "https://example.invalid/regions.csv"
    doc["entries"][0]["sources"] = [{"kind": "https", "url": url}]
    files["asset-plan.json"] = validation.canonical(finalize_plan(doc))
    plan = frozen.freeze(graph, raw, catalog)
    entry, = json.loads(plan["files"]["asset-plan.json"])["entries"]
    assert entry["sources"] == [{"kind": "https", "url": url}]
    checked = frozen.verify(plan)
    assert frozen.freeze(*checked) == plan
    for source in (catalog, checked[2]):
        with pytest.raises(ValueError, match="asset sources"):
            frozen.freeze(graph, raw, source, sources={})
    modified = deepcopy(checked)
    modified[1]["csv"] = "code,value\n142,11\n"
    with pytest.raises(ValueError):
        frozen.freeze(*modified)
