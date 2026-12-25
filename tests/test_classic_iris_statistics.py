"""Independent Iris unit comparisons; no capsule run (docs/protocol/capsule-run.md)."""

from collections import Counter
from contextlib import closing, contextmanager
from decimal import Decimal
from hashlib import sha256
import inspect
import json
from pathlib import Path
from platform import python_version
from statistics import mean, pstdev, quantiles

import numpy as np
import pytest
import scipy
from scipy.linalg import eigh
from scipy.stats import zscore

from src.core import Form
from src.task.context import Context
from src.task.step.steps.describe import DescribeStep
from src.task.step.steps.missing import MissingStep
from src.task.step.steps.pca import PcaStep
from src.task.step.steps.pca_loadings import PcaLoadingsStep
from src.task.step.steps.scale_features import ScaleFeaturesStep
from src.task.step.steps.winsorize import WinsorizeStep
from src.task.step.steps.zscore import ZscoreStep


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/fixtures/observations/bezdekIris.data"
FIELDS = ["sepal_length", "sepal_width", "petal_length", "petal_width"]
GROUPS = ["Iris-setosa", "Iris-versicolor", "Iris-virginica"]
PCA_REFERENCE = "Decimal population z-scores; scipy.linalg.eigh of Z.T @ Z"
PCA_TOLERANCE = {"float32_ulp": 1, "variance_ratio_atol": 1e-14, "rtol": 0}


def _iris(raw):
    meta = json.loads(DATA.with_name("expected.json").read_bytes())["iris"]
    assert meta["url"] == "https://archive.ics.uci.edu/static/public/53/iris.zip"
    assert meta["doi"] == "10.24432/C56C76" and meta["file"] == DATA.name
    assert meta["archive_sha256"] == "d11fe30213d36434a0879aab7cb00ce3c812eb7ba2495874438abff7b7b762e9"
    assert meta["removed_final_lf"] == 1
    assert sha256(raw + b"\n").hexdigest() == meta["member_sha256"] == (
        "0fed2a99db77ec533a62dc66894d3ec6df3b58b6a8f3cf4a6b47e4086b7f97dc"
    )
    assert sha256(raw).hexdigest() == meta["sha256"] == (
        "36f668d1cbc29a8c2c1128c5d2f0d400fa04ed4dc62d12246f44ce9360360cc0"
    )
    assert meta["fields"] == [*FIELDS, "species"] and meta["units"] == "cm"
    rows = [line.split(",") for line in raw.decode("ascii").splitlines()]
    assert len(rows) == 150 and all(len(row) == 5 for row in rows)
    species = [row[-1] for row in rows]
    assert meta["groups"] == GROUPS and meta["counts"] == [50, 50, 50]
    assert Counter(species) == dict.fromkeys(GROUPS, 50)
    values = [[Decimal(x) for x in row[:-1]] for row in rows]
    for j, field in enumerate(FIELDS):
        totals = [sum(row[j] for row, name in zip(values, species, strict=True) if name == group)
                  for group in GROUPS]
        assert totals == list(map(Decimal, meta["sums"][field]))
    form = Form(
        data=np.asarray(values, dtype=np.float64), dims=["sample", "feature"],
        labels={"sample": {str(i): i for i in range(150)},
                "feature": {name: i for i, name in enumerate(FIELDS)}},
        info={"missing_code": np.nan, "species": species}, axis_info={"sample": ["species"]},
    )
    form.validate()
    form.data.flags.writeable = False
    return form, values


@pytest.fixture
def compare(record_property, tmp_path):
    @contextmanager
    def run(step, params, reference, reference_version, tolerance, *, masked=(), missing_code=np.nan):
        source = Path(inspect.getfile(type(step))).resolve()
        operator = step.definition["id"]
        raw = DATA.read_bytes()
        metrics = {}
        catalog = json.loads((ROOT / "library/seed/library.json").read_bytes())
        entry, = [item for item in catalog["operators"] if item["entry"] == f"src.task.step.steps.{operator}.{type(step).__name__}"]
        proof = dict(
            operator=dict(library_id=catalog["library"]["name"], library_version=catalog["library"]["version"],
                          operator_id=entry["id"]), mode="source_unit", capsule_execution=False,
            source=source.relative_to(ROOT).as_posix(), source_sha256=sha256(source.read_bytes()).hexdigest(),
            data=DATA.relative_to(ROOT).as_posix(), data_sha256=sha256(raw).hexdigest(),
            doi="10.24432/C56C76", member_sha256=sha256(raw + b"\n").hexdigest(),
            reference=reference, reference_version=reference_version, parameters=params,
            tolerance=tolerance, metrics=metrics, passed=False,
        )
        try:
            assert source == ROOT / f"library/seed/src/task/step/steps/{operator}.py"
            form, values = _iris(raw)
            if masked:
                data = form.data.copy()
                for row, column in masked:
                    data[row, column] = missing_code
                    values[row][column] = Decimal("NaN")
                data.flags.writeable = False
                form.data = data
                form.info["missing_code"] = missing_code
                proof["perturbation"] = {"masked_cells_zero_based": masked,
                                         "missing_code": "NaN" if np.isnan(missing_code) else missing_code}
                form.validate()
            metrics["input_shape"] = list(form.data.shape)
            ctx = Context(tmp_path, {})
            with closing(ctx.run_log):
                ctx.step_params = dict(params)
                step.run(ctx, [form])
                output = ctx[params["output"]] if "output" in params else None
                yield form, values, output, step.export(ctx), metrics
            proof["passed"] = True
        finally:
            record_property("classic_comparison", json.dumps(proof, allow_nan=False, sort_keys=True))

    return run


def _standardized(values):
    columns = []
    for column in zip(*values, strict=True):
        center, sigma = mean(column), pstdev(column)
        columns.append([(x - center) / sigma for x in column])
    return np.asarray(columns, dtype=np.float64).T


def _check_values(metrics, name, actual, expected, ulp):
    assert actual.shape == expected.shape and actual.dtype == np.float32
    assert np.isfinite(actual).all()
    errors = np.abs(actual.astype(np.float64) - expected)
    spacing = np.spacing(np.abs(expected.astype(np.float32)))
    metrics[name] = dict(count=actual.size, max_abs_error=float(errors.max()),
                         max_ulp_error=float((errors / spacing).max()))
    assert metrics[name]["max_ulp_error"] <= ulp, metrics[name]


def _check_pca(values, form, output, report, metrics, *, axis, k):
    z = _standardized(values)
    eigenvalues, vectors = eigh(z.T @ z)
    # eigh returns ascending eigenvalues; only column-wise sign is ambiguous.
    roots = eigenvalues[::-1]
    vectors = vectors[:, ::-1][:, :k]
    expected = z @ vectors if axis == "sample" else vectors
    assert output.dims == [axis, "component"]
    assert output.labels == {axis: form.labels[axis], "component": {f"PC{i + 1}": i for i in range(k)}}
    assert output.data.shape == expected.shape
    signs = np.sign((output.data * expected).sum(axis=0))
    assert (np.abs(signs) == 1).all()
    metrics["component_signs"] = signs.tolist()
    _check_values(metrics, "scores" if axis == "sample" else "loadings",
                  output.data, expected * signs, PCA_TOLERANCE["float32_ulp"])
    assert report["n_components"] == k
    ratio = np.asarray(report["explained_variance_ratio"])
    reference = roots[:k] / roots.sum()
    assert ratio.shape == reference.shape and np.isfinite(ratio).all()
    metrics["variance_ratio"] = dict(actual=ratio.tolist(), expected=reference.tolist(),
                                     max_abs_error=float(np.abs(ratio - reference).max()))
    assert metrics["variance_ratio"]["max_abs_error"] <= PCA_TOLERANCE["variance_ratio_atol"]
    return np.sqrt(roots[:k])


def test_iris_pca(compare):
    params = {"dim": "feature", "n_components": 4, "output": "scores"}
    tolerance = dict(PCA_TOLERANCE, singular_values_atol=1e-12)
    with compare(PcaStep(), params, PCA_REFERENCE, scipy.__version__, tolerance) as result:
        form, values, output, report, metrics = result
        singular = _check_pca(values, form, output, report, metrics, axis="sample", k=4)
        assert report["n_observations"] == 150 and report["dim"] == "feature"
        assert output.info["species"] == form.info["species"]
        actual = np.asarray(report["singular_values"])
        assert actual.shape == singular.shape and np.isfinite(actual).all()
        metrics["singular_values"] = dict(actual=actual.tolist(), expected=singular.tolist(),
                                          max_abs_error=float(np.abs(actual - singular).max()))
        assert metrics["singular_values"]["max_abs_error"] <= tolerance["singular_values_atol"]


def test_iris_pca_loadings(compare):
    params = dict(sample_dim="sample", feature_dim="feature", n_components=2, scale=True, output="loadings")
    with compare(PcaLoadingsStep(), params, PCA_REFERENCE, scipy.__version__, PCA_TOLERANCE) as result:
        form, values, output, report, metrics = result
        _check_pca(values, form, output, report, metrics, axis="feature", k=2)
        assert report["scale"] is True and report["features"] == FIELDS


def test_iris_scale_features(compare):
    params = dict(dim="sample", max_value=None, output="scaled")
    reference = "Python statistics.mean/pstdev on Decimal columns"
    tolerance = {"float32_ulp": 1, "counts": 0}
    with compare(ScaleFeaturesStep(), params, reference, python_version(), tolerance) as result:
        form, values, output, report, metrics = result
        _check_values(metrics, "z_scores", output.data, _standardized(values), tolerance["float32_ulp"])
        assert output.dims == form.dims and output.labels == form.labels
        assert output.info["species"] == form.info["species"]
        assert report["shape"] == [150, 4] and report["dim"] == "sample"
        assert report["n_missing_in"] == report["n_values_clipped"] == 0


def test_iris_missing(compare):
    params = dict(dim="sample", threshold=0.0, output="kept")
    reference = "Python Decimal.is_finite per row and exact zero-threshold filter"
    with compare(MissingStep(), params, reference, python_version(), {"atol": 0, "rtol": 0}) as result:
        form, values, output, report, metrics = result
        rates = {str(i): sum(not x.is_finite() for x in row) / len(row) for i, row in enumerate(values)}
        kept = [label for label, rate in rates.items() if rate <= params["threshold"]]
        expected = np.asarray([values[int(i)] for i in kept], dtype=np.float64)
        metrics.update(rows_checked=len(rates), rows_retained=report["n_after"],
                       rows_removed=report["n_removed"], cells_checked=int(expected.size),
                       rate_mismatches=sum(report["missing_rate_by_label"].get(k) != v for k, v in rates.items()))
        assert report["missing_rate_by_label"] == rates and report["kept_labels"] == kept
        assert report["n_before"] == report["n_after"] == len(kept) == 150 and report["n_removed"] == 0
        assert output.labels == form.labels and output.dims == form.dims
        assert output.info["species"] == form.info["species"]
        np.testing.assert_array_equal(output.data, expected, strict=True)


@pytest.mark.parametrize("dim,threshold", [("sample", 0.25), ("feature", 2 / 150)])
@pytest.mark.parametrize("missing_code", [np.nan, -999.0])
def test_iris_masked_missing(compare, dim, threshold, missing_code):
    # Include rates below, exactly on and above the threshold, on both axes.
    masked = [(0, 0), (49, 0), (49, 1), (50, 0), (50, 1), (50, 2), (149, 0)]
    params = dict(dim=dim, threshold=threshold, output="kept")
    reference = "Decimal.is_finite; independent per-axis filter inclusive of the threshold"
    with compare(MissingStep(), params, reference, python_version(), {"atol": 0, "rtol": 0},
                 masked=masked, missing_code=missing_code) as result:
        form, values, output, report, metrics = result
        vectors = values if dim == "sample" else list(zip(*values, strict=True))
        labels = [str(i) for i in range(150)] if dim == "sample" else FIELDS
        rates = {label: sum(not x.is_finite() for x in row) / len(row)
                 for label, row in zip(labels, vectors, strict=True)}
        kept = [label for label, rate in rates.items() if rate <= threshold]
        indices = [labels.index(label) for label in kept]
        assert threshold in rates.values() and 0 < len(kept) < len(labels)
        assert report["missing_rate_by_label"] == rates and report["kept_labels"] == kept
        assert (report["n_before"], report["n_after"], report["n_removed"]) == (
            len(labels), len(kept), len(labels) - len(kept))
        matrix = [[float(x) if x.is_finite() else missing_code for x in row] for row in values]
        expected = np.asarray(matrix)[indices, :] if dim == "sample" else np.asarray(matrix)[:, indices]
        assert output.dims == form.dims
        assert output.labels == {**form.labels, dim: {label: i for i, label in enumerate(kept)}}
        species = form.info["species"]
        assert list(output.info["species"]) == ([species[i] for i in indices] if dim == "sample" else species)
        np.testing.assert_array_equal(output.data, expected, strict=True)
        metrics.update(positions_checked=len(labels), retained=len(kept), removed=len(labels) - len(kept),
                       cells_checked=int(expected.size), boundary_kept=[k for k in kept if rates[k] == threshold])


@pytest.mark.parametrize("dim", ["sample", "feature"])
def test_iris_zscore(compare, dim):
    params = dict(dim=dim, output="scaled")
    with compare(ZscoreStep(), params, "scipy.stats.zscore(ddof=1)", scipy.__version__,
                 {"float32_ulp": 1}) as result:
        form, values, output, report, metrics = result
        expected = zscore(np.asarray(values, dtype=np.float64), axis=form.dims.index(dim), ddof=1)
        _check_values(metrics, "z_scores", output.data, expected, 1)
        assert output.labels == form.labels and output.dims == form.dims
        assert report == dict(dim=dim, n_samples=150, n_features=4)


def test_iris_winsorize(compare):
    params = dict(lower=5, upper=95, output="bounded")
    with compare(WinsorizeStep(), params, "statistics.quantiles, inclusive interpolation on Decimal",
                 python_version(), {"float32_ulp": 1}) as result:
        form, values, output, report, metrics = result
        columns = []
        for column in zip(*values, strict=True):
            bounds = quantiles(column, n=100, method="inclusive")
            columns.append([min(max(x, bounds[4]), bounds[94]) for x in column])
        expected = np.asarray(columns, dtype=np.float64).T
        _check_values(metrics, "winsorized", output.data, expected, 1)
        metrics["clipped"] = int(np.count_nonzero(form.data != expected))
        assert metrics["clipped"] > 0
        assert output.dims == form.dims and output.labels == form.labels
        assert report == dict(lower=5, upper=95, n_samples=150, n_features=4)


def test_iris_describe(compare):
    tolerance = {"mean_std_ulp": 4, "counts_min_max": 0}
    reference = "Python statistics.mean/pstdev on all finite Decimal cells"
    with compare(DescribeStep(), {}, reference, python_version(), tolerance) as result:
        form, values, _, report, metrics = result
        finite = [x for row in values for x in row if x.is_finite()]
        expected = dict(n_valid=len(finite), n_missing=form.data.size - len(finite),
                        min=float(min(finite)), max=float(max(finite)),
                        mean=float(mean(finite)), std=float(pstdev(finite)))
        actual = report["global"]
        assert report["shape"] == [150, 4] and report["dims"] == form.dims and report["labels"] == form.labels
        assert actual.keys() == expected.keys() and all(np.isfinite(v) for v in actual.values())
        metrics.update(actual=actual, expected=expected)
        for name in ("min", "max", "n_valid", "n_missing"):
            assert actual[name] == expected[name]
        for name in ("mean", "std"):
            error = abs(actual[name] - expected[name]) / np.spacing(expected[name])
            metrics[name + "_ulp_error"] = float(error)
            assert error <= tolerance["mean_std_ulp"]
