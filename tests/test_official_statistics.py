"""Source-unit checks for docs/protocol/operator.md, independent of a root installation."""

from copy import deepcopy
import csv
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

import numpy as np
import pytest
import scipy
from scipy import stats

from operon.graphs.bindings import validate_declaration
from operon.libraries.manifest import operator_entries
from operon.libraries.package import read_library_wheel
from scripts.build_official_library import build, inspect_wheel


ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "library/official"
OBSERVATIONS = ROOT / "tests/fixtures/observations"
OPERATORS = ("describe", "scale_features", "zscore", "winsorize", "missing",
             "rank_transform", "robust_scale", "log_transform", "transpose")
MASK = [(0, 0), (49, 0), (49, 1), (50, 0), (50, 1), (50, 2), (149, 0)]
RUN_SOURCE = """
import json, runpy, sys
module = runpy.run_path(sys.argv[1])
inputs, params = json.loads(sys.stdin.buffer.read())
result = module["run"](inputs, params)
assert result.keys() == module["OUTPUTS"].keys()
sys.stdout.buffer.write(json.dumps(result, allow_nan=False).encode())
"""


def _form(data, features=None):
    features = features or [f"f{i}" for i in range(len(data[0]))]
    return {"dims": ["sample", "feature"], "data": data,
            "labels": {"sample": {str(i): i for i in range(len(data))},
                       "feature": {name: i for i, name in enumerate(features)}},
            "info": {"missing_code": None}, "axis_info": {}}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    wheel = build(tmp_path_factory.mktemp("official"))
    package = read_library_wheel(wheel)
    files = package["files"]
    declarations = {}
    for metadata, entry, _ in operator_entries(package["manifest"], files):
        name = metadata["operator_id"].removeprefix("operon-seed.")
        if name in OPERATORS:
            validate_declaration(metadata)
            assert metadata["inputs"] == {"form": "form"}
            expected = {"summary": "json"} if name == "describe" else {"form": "form", "summary": "json"}
            assert metadata["outputs"] == expected
            assert files[entry] == (SOURCES / (name + ".py")).read_text(encoding="utf-8").encode()
            declarations[name] = metadata
    assert declarations.keys() == set(OPERATORS)
    return wheel, inspect_wheel(wheel), declarations


def _iris(masked):
    spec = json.loads((OBSERVATIONS / "expected.json").read_bytes())["iris"]
    raw = (OBSERVATIONS / "bezdekIris.data").read_bytes()
    assert sha256(raw).hexdigest() == spec["sha256"] == (
        "36f668d1cbc29a8c2c1128c5d2f0d400fa04ed4dc62d12246f44ce9360360cc0"
    )
    assert sha256(raw + b"\n").hexdigest() == spec["member_sha256"]
    assert spec["doi"] == "10.24432/C56C76"
    rows = list(csv.reader(raw.decode("ascii").splitlines()))
    assert len(rows) == 150 and all(len(row) == 5 for row in rows)
    form = _form([list(map(float, row[:-1])) for row in rows], spec["fields"][:-1])
    form["info"].update(species=[row[-1] for row in rows], units=["cm"] * 4)
    form["axis_info"].update(sample=["species"], feature=["units"])
    if masked:
        for i, j in MASK:
            form["data"][i][j] = None
    return form, spec


def _run(name, form, params):
    module = runpy.run_path(str(SOURCES / (name + ".py")))
    original = deepcopy(form)
    result = module["run"]({"form": form}, params)
    assert form == original
    assert result.keys() == module["OUTPUTS"].keys()
    return json.loads(json.dumps(result, allow_nan=False))


def _global(values):
    valid = values[np.isfinite(values)]
    return {"min": valid.min(), "max": valid.max(), "mean": valid.mean(), "std": valid.std()}


def _log_stats(values):
    a, b, c = np.nanpercentile(values, [25, 50, 75])
    return dict(_global(values), q25=a, q50=b, q75=c)


def _check_filter(form, result, x, params):
    dim, threshold = params["dim"], params["threshold"]
    axis = form["dims"].index(dim)
    rates = np.isnan(x).mean(axis=1 - axis)
    keys = list(form["labels"][dim])
    indices = np.flatnonzero(rates <= threshold)
    kept = [keys[i] for i in indices]
    assert len(indices) < len(keys) and threshold in rates
    assert result["summary"] == {
        "dim": dim, "threshold": threshold, "n_before": len(keys), "n_after": len(kept),
        "n_removed": len(keys) - len(kept), "kept_labels": kept, "missing_rate_by_label": dict(zip(keys, rates)),
    }
    expected = deepcopy(form)
    expected["labels"][dim] = {k: i for i, k in enumerate(kept)}
    for field in form["axis_info"][dim]:
        expected["info"][field] = [form["info"][field][i] for i in indices]
    expected["data"] = np.take(np.array(form["data"], dtype=object), indices, axis=axis).tolist()
    assert result["form"] == expected
    return np.take(x, indices, axis=axis)


def _reference(name, params, form, result, x):
    summary = result["summary"]
    sizes = {"n_samples": 150, "n_features": 4}
    if name == "describe":
        assert summary["shape"] == [150, 4]
        for field in ("dims", "labels", "info", "axis_info"):
            assert summary[field] == form[field]
        expected = dict(_global(x), n_valid=np.isfinite(x).sum(), n_missing=np.isnan(x).sum())
        assert summary["global"] == pytest.approx(expected, rel=2e-15, abs=0)
        return None
    if name == "missing":
        return _check_filter(form, result, x, params)
    output = result["form"]
    assert output["labels"] == form["labels"]
    if name == "transpose":
        assert summary == {"input_dims": form["dims"], "output_dims": form["dims"][::-1],
                           "input_shape": [150, 4], "output_shape": [4, 150]}
        assert output["dims"] == form["dims"][::-1]
        assert output["info"] == form["info"] and output["axis_info"] == form["axis_info"]
        return x.T
    assert output["dims"] == form["dims"]
    assert output["axis_info"] == form["axis_info"]
    if name in ("scale_features", "log_transform"):
        representation = "scaled" if name == "scale_features" else "log_transform"
        assert output["info"] == dict(form["info"], representation=representation)
    if name in ("scale_features", "zscore", "robust_scale"):
        dim = params.get("dim", "feature" if name == "zscore" else "sample")
        axis = form["dims"].index(dim)
        if name == "scale_features":
            limit = params.get("max_value")
            scores = stats.zscore(x, axis=axis, ddof=0, nan_policy="omit")
            # SciPy returns NaN on a singleton. The seed maps its one observed
            # value to zero, while the original null entries remain missing.
            single = np.isfinite(x).sum(axis=axis, keepdims=True) == 1
            scores = np.where(single & np.isfinite(x), 0.0, scores)
            clipped = np.count_nonzero(np.abs(scores) > limit) if limit else 0
            assert summary == {"dim": dim, "shape": [150, 4], "max_value": limit,
                               "n_missing_in": np.isnan(x).sum(), "n_values_clipped": clipped}
            return np.clip(scores, -limit, limit) if limit else scores
        assert summary == dict(sizes, dim=dim)
        if name == "zscore":
            assert output["info"] == form["info"]
            return np.nan_to_num(stats.zscore(x, axis=axis, ddof=1, nan_policy="omit"))
        assert output["info"] == dict(form["info"], transform="robust_scale")
        a, b, c = np.nanpercentile(x, [25, 50, 75], axis=axis, keepdims=True)
        return np.nan_to_num((x - b) / np.where(c > a, c - a, 1))
    if name == "log_transform":
        base, offset = params.get("base", "2"), params.get("pseudocount", 1)
        expected = {"2": np.log2, "10": np.log10, "e": np.log}[base](x + offset)
        assert summary["base"] == (np.e if base == "e" else float(base))
        assert summary["base_input"] == base and summary["pseudocount"] == offset
        assert summary["n_valid"] == np.isfinite(x).sum() and summary["n_missing"] == np.isnan(x).sum()
        assert summary["before"] == pytest.approx(_log_stats(x), rel=2e-15, abs=0)
        assert summary["after"] == pytest.approx(_log_stats(expected.astype("f4").astype("f8")), rel=2e-15, abs=0)
        return expected
    filled = np.where(np.isfinite(x), x, np.nanmean(x, axis=0))
    if name == "winsorize":
        lo, hi = params.get("lower", 5), params.get("upper", 95)
        assert summary == dict(sizes, lower=lo, upper=hi)
        assert output["info"] == dict(form["info"], transform="winsorize", lower=lo, upper=hi)
        return np.clip(filled, *np.percentile(filled, [lo, hi], axis=0, method="linear"))
    assert name == "rank_transform"
    method, normal = params.get("method", "average"), params.get("normal_score", False)
    assert summary == dict(sizes, method=method, normal_score=normal)
    assert output["info"] == dict(form["info"], transform="rank", method=method, normal_score=normal)
    ranks = stats.rankdata(filled, axis=0, method=method)
    return stats.norm.ppf((ranks - 0.5) / len(x)) if normal else ranks


@pytest.mark.parametrize("name,params,masked,reference", [
    ("describe", {}, False, "numpy.std, mean, min, max"),
    ("describe", {}, True, "numpy.std, mean, min, max"),
    ("scale_features", {}, False, "scipy.stats.zscore ddof=0"),
    ("scale_features", {"dim": "feature", "max_value": 1.1}, True,
     "scipy.stats.zscore ddof=0; singleton observed score=0; numpy.clip"),
    ("zscore", {}, False, "scipy.stats.zscore ddof=1"),
    ("zscore", {"dim": "sample"}, True, "scipy.stats.zscore ddof=1"),
    ("winsorize", {}, False, "numpy.percentile linear; numpy.clip"),
    ("winsorize", {"lower": 8.25, "upper": 90.1}, True, "numpy.nanmean, percentile linear, clip"),
    ("missing", {"dim": "sample", "threshold": 0.25}, True, "numpy.isnan, mean, take"),
    ("missing", {"dim": "feature", "threshold": 2 / 150}, True, "numpy.isnan, mean, take"),
    ("robust_scale", {}, False, "numpy.nanpercentile linear"),
    ("robust_scale", {"dim": "feature"}, True, "numpy.nanpercentile linear"),
    ("log_transform", {}, False, "numpy.log2"),
    ("log_transform", {"base": "10"}, True, "numpy.log10"),
    ("log_transform", {"base": "e", "pseudocount": 0.5}, False, "numpy.log"),
    ("transpose", {}, True, "numpy.transpose"),
    ("rank_transform", {}, False, "scipy.stats.rankdata"),
    *(("rank_transform", {"method": method, "normal_score": True}, True,
       "numpy.nanmean; scipy.stats.rankdata, norm.ppf")
      for method in ("average", "min", "max", "dense", "ordinal")),
])
def test_standalone_iris(tmp_path, record_property, built, name, params, masked, reference):
    form, spec = _iris(masked)
    source = SOURCES / (name + ".py")
    _, pins, declarations = built
    declaration = declarations[name]
    request = json.dumps([{"form": form}, params], allow_nan=False).encode()
    run = subprocess.run([sys.executable, "-B", "-S", "-I", "-c", RUN_SOURCE, str(source)],
                         input=request, cwd=tmp_path, capture_output=True, timeout=10)
    assert run.returncode == 0, run.stderr.decode()
    result = json.loads(run.stdout)
    assert set(result) == ({"summary"} if name == "describe" else {"form", "summary"})
    proof = dict(mode="isolated_source", capsule_execution=False, acceptance=False, declaration=declaration,
                 source_sha256=pins["operators"][declaration["operator_id"]][1], wheel_sha256=pins["sha256"],
                 doi=spec["doi"], data_sha256=spec["sha256"],
                 url=spec["url"], masked_cells=MASK if masked else [], parameters=params,
                 numpy=np.__version__, scipy=scipy.__version__, reference=reference,
                 request_sha256=sha256(request).hexdigest(), result_sha256=sha256(run.stdout).hexdigest(),
                 summary=result["summary"], passed=False)
    try:
        x = np.array(form["data"], dtype=float)
        expected = _reference(name, params, form, result, x)
        if expected is not None:
            actual = np.array(result["form"]["data"], dtype=float)
            rounded = expected if name in {"missing", "transpose"} else expected.astype("f4").astype("f8")
            proof.update(cells=expected.size, missing=int(np.isnan(expected).sum()),
                         max_abs_error=float(np.nanmax(np.abs(actual - expected))),
                         matches_rounded=bool(np.array_equal(actual, rounded, equal_nan=True)))
            np.testing.assert_array_equal(actual, rounded)
        proof["passed"] = True
    finally:
        record_property("official_iris", json.dumps(proof, allow_nan=False))


@pytest.mark.parametrize("name", OPERATORS)
def test_invalid_form_rejected(name):
    reference = _form([[1, 2], [3, 4]])
    invalid = [
        {"dims": ["sample", "sample"]},
        {"data": [[1], [2, 3]]},
        {"data": [[True, 2], [3, 4]]},
        {"data": [[float("inf"), 2], [3, 4]]},
        {"data": [[1, 2], [float("nan"), 4]]},
        {"data": [[1, 2], [10**400, 4]]},
        {"info": {"missing_code": -999}},
        {"labels": dict(reference["labels"], sample={"a": 0, "b": 0})},
        {"axis_info": {"sample": ["batch"]}, "info": {"batch": [1]}},
        {"axis_info": {"sample": ["batch"], "feature": ["batch"]}, "info": {"batch": [1, 2]}},
    ]
    for change in invalid:
        with pytest.raises(ValueError):
            _run(name, dict(reference, **change), {"dim": "sample"} if name == "missing" else {})


@pytest.mark.parametrize("name,params", [
    ("missing", {"dim": "absent"}), ("missing", {"dim": "sample", "threshold": 1.1}),
    ("missing", {"dim": "sample", "threshold": 0.0}),
    ("scale_features", {"dim": "absent"}), ("scale_features", {"max_value": 0}),
    ("scale_features", {"max_value": True}), ("winsorize", {"lower": 88, "upper": 88}),
    ("winsorize", {"upper": 100.1}), ("zscore", {"sample_dim": "feature"}),
    ("robust_scale", {"sample_dim": "absent"}), ("rank_transform", {"normal_score": 1}),
    ("rank_transform", {"method": "bad"}), ("transpose", {"order": "feature,feature"}),
    ("transpose", {"order": "feature"}), ("log_transform", {"base": "1"}),
    ("log_transform", {"pseudocount": 0}),
])
def test_invalid_parameters_or_empty_selection(name, params):
    with pytest.raises(ValueError):
        _run(name, _form([[1, None], [None, 4]]), params)


def test_degenerate_vectors():
    form = _form([[1, 1, None], [1, None, None], [1, None, None]])
    assert _run("scale_features", form, {})["form"]["data"] == [[0, 0, None], [0, None, None], [0, None, None]]
    for name in ("zscore", "robust_scale"):
        assert _run(name, form, {"dim": "sample"})["form"]["data"] == [[0, 0, 0]] * 3
    assert _run("winsorize", form, {})["form"]["data"] == [[1, 1, 0]] * 3
    assert _run("rank_transform", form, {})["form"]["data"] == [[2, 2, 2]] * 3
    assert _run("rank_transform", form, {"method": "ordinal"})["form"]["data"] == [[1] * 3, [2] * 3, [3] * 3]
    assert _run("log_transform", _form([[-3, -1, 0, None]]), {})["form"]["data"] == [[None, None, 0, None]]
    assert _run("describe", _form([[None]]), {})["summary"]["global"] == {
        "min": None, "max": None, "mean": None, "std": None, "n_valid": 0, "n_missing": 1,
    }


def test_subset_metadata_and_order():
    form = _form([[1, None, 3], [4, None, 6]])
    form["labels"]["feature"] = {"c": 2, "b": 1, "a": 0}
    form["axis_info"]["feature"] = ["identity"]
    form["info"].update(identity=[2, 3, 4], unbound=[8, 9, 10], alphabet="abc", ploidy=2,
                        encoders={"feature": {"a": {}, "b": {}, "identity": {}}})
    output = _run("missing", form, {"dim": "feature"})["form"]
    assert output["labels"]["feature"] == {"a": 0, "c": 1}
    assert output["info"]["identity"] == [2, 4]
    assert output["info"]["unbound"] == [8, 9, 10]
    assert output["info"]["encoders"] == {"feature": {"a": {}, "identity": {}}}
    for name in ("scale_features", "log_transform", "winsorize", "zscore", "robust_scale", "rank_transform"):
        info = _run(name, form, {})["form"]["info"]
        assert info["encoders"] == {"feature": {"identity": {}}}
        assert "alphabet" not in info and "ploidy" not in info


@pytest.mark.parametrize("name,field", [
    ("scale_features", "representation"), ("log_transform", "alphabet"), ("zscore", "ploidy"),
    ("winsorize", "transform"), ("winsorize", "upper"), ("rank_transform", "method"),
    ("rank_transform", "normal_score"), ("robust_scale", "transform"),
])
def test_reserved_metadata_must_not_overwrite_an_axis_annotation(name, field):
    form = _form([[1, 2], [3, 4]])
    form["axis_info"]["sample"] = [field]
    form["info"][field] = ["a", "b"]
    with pytest.raises(ValueError, match=field):
        _run(name, form, {})


@pytest.mark.parametrize("name", ["scale_features", "robust_scale", "rank_transform", "winsorize", "zscore"])
def test_axis_names_survive_transposition(name):
    form = _form([[1, None, 3], [4, 5, 6], [1, 0, 1], [1, 8, 4]])
    baseline = _run(name, form, {})["form"]
    swapped = _run("transpose", form, {"order": "feature, sample"})["form"]
    alternate = _run(name, swapped, {})["form"]
    assert _run("transpose", alternate, {})["form"] == baseline
    assert _run("transpose", form, {"order": "sample,feature"})["form"] == form


@pytest.mark.parametrize("name", ["winsorize", "rank_transform", "zscore"])
def test_single_sample_error(name):
    with pytest.raises(ValueError):
        _run(name, _form([[2, 3]]), {"dim": "sample"} if name == "zscore" else {})


def test_transpose_preserves_every_iris_value_and_json_number_type():
    iris, _ = _iris(True)
    for form in (iris, _form([[1e300, -0.0, None], [2**60 + 1, 1e-100, 0]])):
        identity = _run("transpose", form, {"order": "sample,feature"})["form"]
        swapped = _run("transpose", form, {})["form"]
        restored = _run("transpose", swapped, {})["form"]
        assert json.dumps(identity) == json.dumps(restored) == json.dumps(form)


@pytest.mark.parametrize("dim,axis", [("sample", 0), ("feature", 1)])
def test_standardization_of_small_nonconstant_iris_measurements(dim, axis):
    form, _ = _iris(False)
    values = np.array(form["data"]) * 1e-13
    form["data"] = values.tolist()
    actual = _run("scale_features", form, {"dim": dim})
    expected = stats.zscore(values, axis=axis, ddof=0)
    np.testing.assert_array_equal(actual["form"]["data"], expected.astype("f4"))


@pytest.mark.parametrize("limit,count", [(1e-10, 2), (1.0, 0), (1.0000000001, 0), (0.9999999999, 2)])
def test_clip_counts_only_scores_outside_the_limits(limit, count):
    form = _form([[0, 1, None], [2, 1, 3]])
    result = _run("scale_features", form, {"max_value": limit})
    assert result["summary"]["n_values_clipped"] == count
    assert result["summary"]["n_missing_in"] == 1
    assert result["form"]["data"][0][2] is None


@pytest.mark.parametrize("base", ["e", "2", "10"])
def test_log_preserves_tiny_nonzero_iris_measurements(base):
    form, _ = _iris(False)
    values = np.array(form["data"]) * 1e-18
    form["data"] = values.tolist()
    result = _run("log_transform", form, {"base": base})
    expected = np.log1p(values) / (1 if base == "e" else np.log(float(base)))
    np.testing.assert_array_equal(result["form"]["data"], expected.astype("f4"))


def test_overflow_cannot_produce_nonfinite_json():
    with pytest.raises(ValueError, match="finite"):
        _run("zscore", _form([[-1.5e308, 1.5e308]]), {})


@pytest.mark.parametrize("dim", ["sample", "feature"])
@pytest.mark.parametrize("name", ["scale_features", "robust_scale", "zscore"])
def test_adjacent_values_keep_their_center_across_scales(name, dim):
    # Every observed pair must yield the same scores as [0, 2]. Use pairs
    # where rounding the midpoint, or even the spread, loses information.
    tiny = float.fromhex("0x0.0000000000001p-1022")
    peak = sys.float_info.max
    pairs = [(0, 2), (float(2**53), float(2**53 + 2)), (-2**60 - 1, -2**60),
             (0.0, tiny), (np.nextafter(peak, 0).item(), peak)]
    vectors = [[a, None, b] for a, b in pairs]
    rows = vectors if dim == "feature" else [list(r) for r in zip(*vectors)]
    score = np.float32(1 / np.sqrt(2) if name == "zscore" else 1).item()
    expected = [[-score, None if name == "scale_features" else 0, score]] * len(pairs)
    result = _run(name, _form(rows), {"dim": dim})["form"]["data"]
    assert (result if dim == "feature" else [list(r) for r in zip(*result)]) == expected


@pytest.mark.parametrize("dim", ["sample", "feature"])
@pytest.mark.parametrize("name", ["scale_features", "robust_scale", "zscore"])
def test_asymmetric_scaling_survives_exact_translation_and_rescaling(name, dim):
    # Use an independent small-scale reference. All transformed measurements
    # remain exactly representable even when their mean or quartiles do not.
    raw = [11, 1, 7, 0, 1, 18]
    vectors = []
    for offset, factor in [(0, 1), (2**53, 2), (-2**60, 256), (0, 2.0**-1074)]:
        vector = [float(offset + factor * x) for x in raw]
        vector.insert(2, None)
        vectors.append(vector)
    if name == "robust_scale":
        expected = (np.asarray(raw) - np.median(raw)) / stats.iqr(raw)
    else:
        expected = stats.zscore(raw, ddof=int(name == "zscore"))
    scores = expected.astype("f4").tolist()
    scores.insert(2, None if name == "scale_features" else 0)
    rows = vectors if dim == "feature" else [list(r) for r in zip(*vectors)]
    result = _run(name, _form(rows), {"dim": dim})["form"]["data"]
    assert (result if dim == "feature" else [list(r) for r in zip(*result)]) == [scores] * len(vectors)


def test_frozen_iris_statistics(tmp_path, record_property, built):
    from operon import analysis
    from operon.libraries import install_library, uninstall_library

    wheel, pins, _ = built
    ws = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    install_library(ws.data, wheel)
    form, spec = _iris(True)
    form["axis_info"].pop("feature")
    form["info"].pop("units")
    lines = [",".join(spec["fields"])]
    for row, species in zip(form["data"], form["info"]["species"], strict=True):
        lines.append(",".join([*("" if x is None else str(x) for x in row), species]))
    csv_text = "\n".join(lines) + "\n"

    def ref(name):
        return {"library_id": "operon-seed", "library_version": "2.1.0", "operator_id": "operon-seed." + name}

    opts = {"missing": {"dim": "sample", "threshold": 0.25}, "scale_features": {"max_value": 1.2},
            "rank_transform": {"normal_score": True}, "zscore": {"dim": "sample"}}
    nodes = [dict(id="reader", operator=ref("read_table"), inputs={"text": "input.csv"},
                  params={"format": "csv_header", "info_columns": "species"})]
    outputs = {}
    for name in OPERATORS:
        nodes.append(dict(id=name, operator=ref(name), inputs={"form": "reader.form"}, params=opts.get(name, {})))
        outputs[name] = f"{name}.summary" if name == "describe" else f"{name}.form"
    graph = dict(graph_id="iris_stats", inputs={"csv": {"file": "iris.csv", "type": "text"}},
                 nodes=nodes, outputs=outputs)
    saved = ws.save(json.dumps(graph))
    cap = ws.build(saved["revision"], json.dumps({"csv": csv_text}))["capsule_id"]
    plan = ws.capsules / cap / "plan.json"
    plan_hash = sha256(plan.read_bytes()).hexdigest()
    first = ws.run(cap, "installed")
    assert first["status"] == "succeeded"
    uninstall_library(ws.data, "operon-seed", "2.1.0")
    repeat = ws.run(cap, "replay")
    assert first["run_id"] != repeat["run_id"]
    assert first["steps"] == repeat["steps"] and first["result"] == repeat["result"]
    assert first["result_sha256"] == repeat["result_sha256"]
    assert sha256(plan.read_bytes()).hexdigest() == plan_hash
    steps = {step["id"]: step for step in first["steps"]}
    assert steps["reader"]["outputs"] == {"form": form}
    assert set(steps) == {"reader", *OPERATORS} and first["result"].keys() == outputs.keys()
    metrics = {}
    for name in OPERATORS:
        step = steps[name]
        assert step["operator"] == ref(name)
        hashes = [step["metadata_sha256"], step["source_sha256"]]
        assert hashes == pins["operators"][ref(name)["operator_id"]]
        result = step["outputs"]
        assert first["result"][name] == result[outputs[name].split(".")[1]]
        expected = _reference(name, opts.get(name, {}), form, result, np.array(form["data"], dtype=float))
        metrics[name] = {"outputs_sha256": step["outputs_sha256"]}
        if expected is not None:
            actual = np.asarray(result["form"]["data"], dtype=float)
            rounded = expected if name in {"missing", "transpose"} else expected.astype("f4").astype("f8")
            np.testing.assert_array_equal(actual, rounded)
            metrics[name].update(cells=expected.size, max_abs_error=float(np.nanmax(np.abs(actual - expected))))
    record_property("official_frozen", json.dumps(dict(
        acceptance=False, mode="frozen_after_uninstall", wheel=pins, graph=graph,
        capsule_id=cap, plan_sha256=plan_hash, runs=[first["run_id"], repeat["run_id"]],
        result_sha256=first["result_sha256"], doi=spec["doi"], data_sha256=spec["sha256"],
        masked_cells=MASK, csv_sha256=sha256(csv_text.encode()).hexdigest(), metrics=metrics,
        numpy=np.__version__, scipy=scipy.__version__), allow_nan=False))
