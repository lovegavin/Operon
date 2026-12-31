"""Validate the independent per-identity comparisons in docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from operonsi import analysis
from operonsi.assets.plan import finalize_plan
from operonsi.capsules import exchange, frozen, interpreter, validation
from operonsi.graphs.bindings import _identity
from operonsi.libraries import install_library, uninstall_library
from scripts import build_matrix_library, build_spatial_library, build_statistics_library
from scripts import build_classification_library, build_influence_library, build_partition_library
from scripts import build_agreement_library, build_association_library, build_calibration_library
from scripts import build_forecast_library, build_bivariate_library
from scripts import build_glm_library
from scripts import build_annotation_library
from scripts import build_alignment_library
from scripts import build_binomial_library, build_partial_library, build_posthoc_library, build_probability_library
from scripts import build_diagnostics_library, build_grayscale_library, build_similarity_library, build_twosample_library
from runtime_assets import install
from scripts.build_official_library import LIBRARY
from test_frozen import repack
from test_frozen_operator_documentation import _build
from test_official_form_formats import official, workspace


def test_every_current_operator_has_matching_scientific_evidence(workspace, tmp_path, record_property):
    for module in (build_partition_library, build_spatial_library, build_matrix_library,
                   build_statistics_library, build_classification_library, build_influence_library,
                   build_twosample_library, build_association_library, build_diagnostics_library,
                   build_agreement_library, build_calibration_library, build_grayscale_library,
                   build_similarity_library, build_partial_library, build_probability_library, build_posthoc_library,
                   build_binomial_library, build_alignment_library, build_annotation_library, build_glm_library,
                   build_forecast_library, build_bivariate_library):
        install_library(workspace.data, module.build(tmp_path / "wheels"))
    catalog, _, ambiguous = analysis._available(workspace.data, analysis._catalog())
    assert not ambiguous
    approved = {k for k in interpreter._APPROVED if k[:2] in validation.RELEASES}
    assert approved == validation._REVIEWED.keys()
    prior_matrix = {("operonsi-matrix", "1.3.1", name) for lib, version, name in catalog
                    if (lib, version) == ("operonsi-matrix", "1.3.2")}
    assert len(prior_matrix) == 5 and prior_matrix <= approved - catalog.keys()
    assert len(approved - catalog.keys() - prior_matrix) == 117 + 85 + 123 + 119
    assert catalog.keys() <= approved and len(catalog) == 123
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
    expected = {("operonsi-seed", "2.7.1"): (14, 14), ("tables", "1.4.2"): (4, 6),
                ("operonsi-spatial", "1.4.1"): (6, 8), ("operonsi-matrix", "1.3.2"): (5, 9),
                ("operonsi-statistics", "1.5.1"): (24, 53), ("operonsi-partition", "1.1.1"): (8, 24),
                ("operonsi-classification", "1.0.2"): (7, 35), ("operonsi-influence", "1.0.1"): (8, 32),
                ("operonsi-twosample", "1.0.1"): (4, 24), ("operonsi-association", "1.0.1"): (5, 40),
                ("operonsi-diagnostics", "1.0.0"): (4, 32), ("operonsi-agreement", "1.0.0"): (5, 40),
                ("operonsi-calibration", "1.0.0"): (3, 24), ("operonsi-grayscale", "1.0.0"): (1, 12),
                ("operonsi-similarity", "1.0.0"): (1, 30), ("operonsi-partial", "1.0.0"): (1, 17),
                ("operonsi-probability", "1.0.0"): (3, 61), ("operonsi-posthoc", "1.0.0"): (2, 72),
                ("operonsi-binomial", "1.0.0"): (1, 55), ("operonsi-alignment", "1.0.0"): (1, 54),
                ("operonsi-annotation", "1.0.0"): (1, 64),
                ("operonsi-glm", "1.0.0"): (4, 48),
                ("operonsi-forecast", "1.0.0"): (5, 60), ("operonsi-bivariate", "1.0.0"): (6, 48)}
    assert {key[:2] for key in catalog} == expected.keys()
    for pair, counts in expected.items():
        cases = [row["cases"] for row in rows if row["identity"][:2] == pair]
        assert (len(cases), sum(cases)) == counts
    current = rows
    assert len(current) == 123 and sum(row["cases"] for row in current) == 862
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
    assert not any(p.endswith("asset-plan.json") for p in plan["files"])
    from operonsi.assets.local_files import requirements
    assert json.loads(plan["files"][frozen.REQUIREMENTS]) == requirements(selected)
    assert len(json.loads(plan["files"][frozen.REQUIREMENTS])["requirements"]) == 1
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
    install(workspace.data)
    run = workspace.run(cap)
    assert run["status"] == "succeeded"
    assert workspace.export_capsule(cap)["files"][exchange.NAME] == exchange.attachment(data)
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
    path = paths["operonsi-seed.rank_transform"]
    doc = json.loads(files[path])
    case, = doc["cases"]
    if damage == "all":
        for filename in paths.values():
            del files[filename]
    elif damage == "partial":
        del files[path]
    elif damage == "swap":
        other = paths["operonsi-seed.to_csv"]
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
    mapping, = [e for e in doc["entries"] if e["id"] == "m49_regions"]
    mapping["sources"] = [{"kind": "https", "url": url}]
    files["asset-plan.json"] = validation.canonical(finalize_plan(doc))
    plan = frozen.freeze(graph, raw, catalog)
    assert url not in json.dumps(plan) and "asset-plan.json" not in plan["files"]
    entries = json.loads(plan["files"][frozen.REQUIREMENTS])["requirements"]
    assert len(entries) == 2 and all("sources" not in row for row in entries)
    entry, = [e for e in entries if e["id"] == "m49_regions"]
    assert entry["selector"]["sha256"] == mapping["sha256"]
    with pytest.raises(ValueError):
        frozen.verify(repack({**plan["files"], "asset-plan.json": files["asset-plan.json"].decode()}))
    checked = frozen.verify(plan)
    assert frozen.freeze(*checked) == plan
    for source in (catalog, checked[2]):
        with pytest.raises(ValueError, match="acquisition instructions"):
            frozen.freeze(graph, raw, source, sources={"m49_regions": mapping["sources"]})
    modified = deepcopy(checked)
    modified[1]["csv"] = "code,value\n142,11\n"
    with pytest.raises(ValueError):
        frozen.freeze(*modified)
