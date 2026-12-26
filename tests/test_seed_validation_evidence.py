"""Replay the seed library's scientific evidence under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import runpy

import numpy as np
import pytest


SOURCES = Path(__file__).resolve().parents[1] / "library" / "official"
# Bind tolerances to the fixtures, before running the operators. For binary32
# transforms compare with the unrounded reference within half a unit in the
# last place at the upper end of the tested output range.
CASES = {
    "describe": ({}, 1e-14,
                 "Global min, max, mean, population standard deviation, valid and missing counts, in that order.",
                 "A partly observed matrix only. No all-missing or extreme-value case."),
    "impute": ({"dim": "feature", "method": "median"}, 0,
               "All cells after column median imputation with three missing cells.",
               "No empty column, mean imputation or minimum imputation."),
    "log_transform": ({"base": "2", "pseudocount": 1}, 2**-23,
                      "Elementwise log2(x + 1) on positive measurements.",
                      "No alternate base, missing value or nonpositive argument."),
    "min_max_scale": ({"dim": "sample"}, 2**-25,
                      "Each column scaled to the unit interval over samples.",
                      "No missing value or constant column."),
    "missing": ({"dim": "sample", "threshold": 1 / 3}, None,
                "Row selection including equality at one third missing, with retained labels, IDs and cells.",
                "Sample filtering only. No removal of all rows or encoded metadata."),
    "rank_transform": ({"method": "average", "normal_score": False}, 0,
                       "Column ranks including average ranks for tied measurements.",
                       "No normal scores, other tie rules or missing values."),
    "read_table": ({"format": "csv_no_header", "column_names": "id,x,y", "columns": "x,y", "info_columns": "id"},
                   None, "Full Form from a headerless CSV including row zero, duplicate text IDs, a quoted comma and a blank cell.",
                   "No header, TSV, JSON or integer outside the binary64 exact range."),
    "robust_scale": ({"dim": "sample"}, 2**-24,
                     "Each column centered on its median and scaled by its interquartile range.",
                     "No missing value or zero interquartile range."),
    "scale_features": ({"dim": "sample"}, 2**-24,
                       "Column standardization with population standard deviation (ddof=0).",
                       "No clipping, missing value or constant column."),
    "softmax": ({"dim": "feature"}, 2**-25,
                "Per-row probabilities over three features including ties.",
                "No missing value or extreme logits."),
    "to_csv": ({}, None,
               "CSV header, CRLF and quoting. Read back integer measurements, missing cells and text IDs.",
               "Sample labels, feature annotations and the counts property are absent from CSV. No embedded newline."),
    "transpose": ({"order": "feature,sample"}, None,
                  "Full transposed rectangular Form including missing cells, labels and sample annotations.",
                  "Two axes, one permutation and one annotation per axis."),
    "winsorize": ({"lower": 25, "upper": 75}, 0,
                  "Column clipping at linearly interpolated 25th and 75th percentiles.",
                  "Complete input with exactly representable bounds. No missing values."),
    "zscore": ({"dim": "sample"}, 2**-24,
               "Column standardization with sample standard deviation (ddof=1).",
               "No missing value, singleton or constant column."),
}


# Fixture expectations for metadata are checked separately from the numerical references.
PROPERTIES = {
    "impute": {"representation": "impute"},
    "log_transform": {"representation": "log_transform"},
    "min_max_scale": {"transform": "min_max_scale"},
    "rank_transform": {"transform": "rank", "method": "average", "normal_score": False},
    "robust_scale": {"transform": "robust_scale"},
    "scale_features": {"representation": "scaled"},
    "softmax": {"transform": "softmax"},
    "winsorize": {"transform": "winsorize", "lower": 25, "upper": 75},
    "zscore": {"transform": "zscore"},
}


def _inputs(name):
    if name == "read_table":
        return {"text": '001,1.5,4\n1,,3\n００１,2,5\n"q,2",1,9\n001,7,8\n'}
    data = [[1, 7, 2], [3, 1, 4], [4, 5, 4], [8, 9, 6]]
    if name in {"describe", "impute", "missing", "to_csv", "transpose"}:
        data[0][1] = data[2][0] = data[2][2] = None
    return {"form": {
        "dims": ["sample", "feature"], "data": data,
        "labels": {"sample": {"s0": 0, "s1": 1, "s2": 2, "s3": 3}, "feature": {"x": 0, "y": 1, "z": 2}},
        "info": {"missing_code": None, "representation": "counts", "id": ["001", "1", "００１", "q,2"],
                 "channel": ["blue", "red", "green"]},
        "axis_info": {"sample": ["id"], "feature": ["channel"]},
    }}


def _reference(name, inputs):
    if name in {"read_table", "to_csv", "missing"}:
        pd = pytest.importorskip("pandas")
    if name == "read_table":
        frame = pd.read_csv(StringIO(inputs["text"]), names=["id", "x", "y"], header=None,
                            dtype={"id": str, "x": float, "y": float})
        numeric = frame[["x", "y"]]
        expected = {
            "dims": ["sample", "feature"], "data": numeric.astype(object).where(numeric.notna(), None).values.tolist(),
            "labels": {"sample": {str(i): i for i in frame.index},
                       "feature": {key: i for i, key in enumerate(numeric.columns)}},
            "info": {"missing_code": None, "id": frame.id.tolist()}, "axis_info": {"sample": ["id"]},
        }
        return "pandas.read_csv", pd.__version__, expected

    form = inputs["form"]
    if name in {"missing", "to_csv"}:
        frame = pd.DataFrame(form["data"], columns=["x", "y", "z"], index=["s0", "s1", "s2", "s3"], dtype=object)
        frame["id"] = form["info"]["id"]
        if name == "to_csv":
            expected = {"csv": frame.to_csv(index=False, lineterminator="\r\n"),
                        "columns": frame.columns.tolist(), "rows": frame.values.tolist()}
            return "pandas.DataFrame.to_csv, pandas.read_csv", pd.__version__, expected
        kept = frame.dropna(subset=["x", "y", "z"], thresh=2)
        expected = deepcopy(form)
        expected["data"] = kept[["x", "y", "z"]].values.tolist()
        expected["labels"]["sample"] = {item: i for i, item in enumerate(kept.index)}
        expected["info"]["id"] = kept.id.tolist()
        return "pandas.DataFrame.dropna", pd.__version__, expected
    if name == "transpose":
        values = np.transpose(np.asarray(form["data"], dtype=object)).tolist()
        return "numpy.transpose", np.__version__, dict(form, dims=["feature", "sample"], data=values)

    x = np.asarray(form["data"], dtype=float)
    if name == "describe":
        row = [np.nanmin(x), np.nanmax(x), np.nanmean(x), np.nanstd(x, ddof=0), np.isfinite(x).sum(), np.isnan(x).sum()]
        return "numpy.nanmin, nanmax, nanmean, nanstd, isfinite, isnan", np.__version__, np.asarray([row]).tolist()
    if name == "winsorize":
        cutoffs = np.percentile(x, [25, 75], axis=0, method="linear")
        return "numpy.percentile, numpy.clip", np.__version__, np.clip(x, *cutoffs).tolist()
    if name == "log_transform":
        return "numpy.log2", np.__version__, np.log2(x + 1).tolist()
    if name in {"rank_transform", "scale_features", "zscore", "softmax"}:
        scipy = pytest.importorskip("scipy")
        from scipy import special, stats
    if name == "rank_transform":
        return "scipy.stats.rankdata", scipy.__version__, stats.rankdata(x, axis=0, method="average").tolist()
    if name in {"scale_features", "zscore"}:
        values = stats.zscore(x, axis=0, ddof=1 if name == "zscore" else 0)
        return "scipy.stats.zscore", scipy.__version__, values.tolist()
    if name == "softmax":
        return "scipy.special.softmax", scipy.__version__, special.softmax(x, axis=1).tolist()

    sklearn = pytest.importorskip("sklearn")
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import MinMaxScaler, RobustScaler

    estimator = {"impute": SimpleImputer(strategy="median"), "min_max_scale": MinMaxScaler(),
                 "robust_scale": RobustScaler(quantile_range=(25, 75))}[name]
    group = "impute" if name == "impute" else "preprocessing"
    method = f"sklearn.{group}.{type(estimator).__name__}.fit_transform"
    return method, sklearn.__version__, estimator.fit_transform(x).tolist()


def _observe(name, source, inputs, params):
    module = runpy.run_path(str(source))
    payload = deepcopy(inputs)
    result = module["run"](payload, deepcopy(params))
    assert payload == inputs and result.keys() == module["OUTPUTS"].keys()
    if name == "to_csv":
        pd = pytest.importorskip("pandas")
        frame = pd.read_csv(StringIO(result["csv"], newline=""),
                            dtype={"id": str, "x": "Int64", "y": "Int64", "z": "Int64"})
        return {"csv": result["csv"], "columns": frame.columns.tolist(),
                "rows": frame.astype(object).where(frame.notna(), None).values.tolist()}
    form = result["form"]
    if name in {"read_table", "missing", "transpose"}:
        return form
    if name == "describe":
        names = ["min", "max", "mean", "std", "n_valid", "n_missing"]
        assert form["labels"] == {"sample": {"global": 0}, "feature": {k: i for i, k in enumerate(names)}}
        assert form["dims"] == ["sample", "feature"] and form["axis_info"] == {}
        assert form["info"] == {"missing_code": None}
        assert form["data"] == [[result["summary"]["global"][key] for key in names]]
        for field in ("dims", "labels", "axis_info", "info"):
            assert result["summary"][field] == inputs["form"][field]
    else:
        for field in ("dims", "labels", "axis_info"):
            assert form[field] == inputs["form"][field]
        retained = {k: inputs["form"]["info"][k] for k in ("id", "channel", "missing_code")}
        assert form["info"] == {**retained, **PROPERTIES[name]}
    return form["data"]


def _deviation(expected, observed, metric):
    if metric == "exact":
        canonical = json.dumps(expected, sort_keys=True, allow_nan=False)
        assert canonical == json.dumps(observed, sort_keys=True, allow_nan=False)
        return 0
    assert metric == "max_abs"
    a, b = np.asarray(expected, dtype=float), np.asarray(observed, dtype=float)
    assert a.shape == b.shape and np.isfinite(a).all() and np.isfinite(b).all()
    return float(np.max(np.abs(a - b)))


def _evidence(name):
    source = SOURCES / f"{name}.py"
    parameters, tolerance, scope, limitations = CASES[name]
    inputs = _inputs(name)
    method, version, expected = _reference(name, inputs)
    observed = _observe(name, source, inputs, parameters)
    metric = "exact" if tolerance is None else "max_abs"
    deviation = _deviation(expected, observed, metric)
    assert deviation <= (tolerance or 0)
    fixture = "Synthetic five-row headerless CSV" if name == "read_table" else "Synthetic four-row count matrix"
    if name in PROPERTIES:
        scope += " Separate fixture checks cover axis order, IDs, channels and the replacement of counts metadata."
    elif name == "describe":
        scope += " Separate fixture checks cover global labels and the removal of per-axis annotations."
    case = {"reference": {"implementation": method, "version": version},
            "input": {"source": fixture, "inputs": inputs}, "parameters": parameters,
            "expected": expected, "observed": observed, "metric": metric, "tolerance": tolerance or 0,
            "deviation": deviation, "scope": scope, "limitations": limitations}
    return {"source_sha256": sha256(source.read_text(encoding="utf-8").encode()).hexdigest(), "cases": [case]}


def test_seed_evidence_coverage():
    assert {src.stem for src in SOURCES.glob("*.py")} == CASES.keys()
    assert {p.name for p in SOURCES.glob("*.validation.json")} == {f"{name}.validation.json" for name in CASES}


@pytest.mark.parametrize("name", CASES)
def test_replay_seed_evidence(name, record_property):
    saved = json.loads((SOURCES / f"{name}.validation.json").read_bytes())
    case, = saved["cases"]
    metric, tolerance = case["metric"], case["tolerance"]
    assert _deviation(case["expected"], case["observed"], metric) == case["deviation"] <= tolerance
    current = _evidence(name)
    live, = current["cases"]
    assert saved["source_sha256"] == current["source_sha256"]
    for key in ("input", "parameters", "scope", "limitations", "metric", "tolerance"):
        assert case[key] == live[key]
    assert case["reference"]["implementation"] == live["reference"]["implementation"]
    assert case["reference"]["version"].strip()
    # Keep the original measurement and version even when the replay uses a newer reference.
    for field in ("expected", "observed"):
        assert _deviation(case[field], live[field], metric) <= tolerance
    record_property("seed_reference", json.dumps(current, allow_nan=False))


def test_read_table_headerless_tsv_reference(record_property):
    """Compare TSV parsing independently across identifier and row-boundary cases."""
    pd = pytest.importorskip("pandas")
    text = (
        '001\t1.5\t4\t001\r\n'
        '9007199254740993\t\t3\t1\r\n'
        '００１\t2\t5\t9007199254740993\r\n'
        '"sample\t""β""\r\nline2"\t1\t9\t01\r\n'
        '1\t7\t\t1\r\n'
        'NA\t3\t2\t001\r\n'
    )
    parameters = {
        "format": "tsv_no_header",
        "column_names": "id,x,y,batch",
        "columns": "y,x",
        "info_columns": "batch,id",
    }
    options = {
        "engine": "c", "sep": "\t", "header": None, "names": ["id", "x", "y", "batch"],
        "dtype": {"id": "str", "x": "float64", "y": "float64", "batch": "str"},
        "keep_default_na": False, "na_values": {"x": [""], "y": [""]},
    }
    frame = pd.read_csv(StringIO(text, newline=""), **options)
    numeric = frame[["y", "x"]]
    expected = {
        "dims": ["sample", "feature"],
        "data": numeric.astype(object).where(numeric.notna(), None).values.tolist(),
        "labels": {
            "sample": {str(i): i for i in frame.index},
            "feature": {key: i for i, key in enumerate(numeric.columns)},
        },
        "info": {"missing_code": None, "id": frame["id"].tolist(), "batch": frame["batch"].tolist()},
        "axis_info": {"sample": ["batch", "id"]},
    }
    inputs = {"text": text}
    source = SOURCES / "read_table.py"
    observed = _observe("read_table", source, inputs, parameters)
    deviation = _deviation(expected, observed, "exact")
    assert deviation == 0
    assert observed["info"]["id"] == ["001", "9007199254740993", "００１", 'sample\t"β"\r\nline2', "1", "NA"]
    assert observed["info"]["batch"] == ["001", "1", "9007199254740993", "01", "1", "001"]
    assert observed["data"] == [[4.0, 1.5], [3.0, None], [5.0, 2.0], [9.0, 1.0], [None, 7.0], [2.0, 3.0]]
    assert observed["labels"]["sample"] == {str(i): i for i in range(6)}
    record_property("reader_tsv_reference", json.dumps({
        "reference": {"implementation": "pandas.read_csv", "version": pd.__version__, "options": options},
        "input": {"source": "Synthetic six-row headerless TSV", "inputs": inputs},
        "parameters": parameters,
        "expected": expected,
        "observed": observed,
        "metric": "exact",
        "tolerance": 0,
        "deviation": deviation,
        "conclusion": "pass",
        "scope": ("Complete Form comparison including row zero, reordered measurements and annotations, "
                  "missing cells, numeric-looking IDs, Unicode, quoted tab, double quote and CRLF."),
        "limitations": "Synthetic TSV only. No malformed records, size limits or non-UTF-8 encoding.",
        "source_sha256": sha256(source.read_text(encoding="utf-8").encode()).hexdigest(),
    }, ensure_ascii=False, allow_nan=False))


@pytest.mark.parametrize("name", sorted(CASES.keys() - {"read_table"}))
@pytest.mark.parametrize("defect", ["axis_length", "duplicate_position", "wrong_dimensions", "missing_code"])
def test_reject_conflicting_form(name, defect):
    inputs = _inputs(name)
    form = inputs["form"]
    if defect == "axis_length":
        form["info"]["id"].pop()
    elif defect == "duplicate_position":
        form["labels"]["feature"]["y"] = 0
    elif defect == "wrong_dimensions":
        form["dims"] = ["sample", "sample"]
    else:
        form["info"]["missing_code"] = -1
    with pytest.raises(ValueError):
        runpy.run_path(str(SOURCES / f"{name}.py"))["run"](inputs, CASES[name][0])


@pytest.mark.parametrize("columns,info", [("id,x,x", "id"), ("representation,x,y", "representation"), ("id,x,y", "x")])
def test_reject_conflicting_csv_columns(columns, info):
    parameters = dict(CASES["read_table"][0], column_names=columns, info_columns=info)
    with pytest.raises(ValueError):
        runpy.run_path(str(SOURCES / "read_table.py"))["run"](_inputs("read_table"), parameters)
