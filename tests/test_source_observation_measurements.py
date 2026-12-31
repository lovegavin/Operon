"""Public table and scalar comparisons for source entries under docs/protocol/operator.md."""

from copy import deepcopy
from fractions import Fraction
import json
import math
import os
from pathlib import Path
from statistics import fmean, pstdev
import sys
import subprocess

import numpy as np
import pandas as pd
import pytest

from field_observations import ID, MASS, observations
from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from src.core.encoding import LabelEncoder
from test_seed_observation_statistics import _Context
from test_source_regression_diagnostics import isolated_runtime
from test_source_file_measurements import _labels, _sha, _source


GINI = "numeric_gini_coefficient"
SIMPSON = "diversity_simpson"
ATOL = {GINI: 5.1e-10, SIMPSON: 5.1e-10, "describe": 1e-11, "bin": 5e-13}
HELPERS = {"aggregate": ["_microbiome", "metadata"], "bin": ["_microbiome", "_axis_contracts", "metadata"],
           "missing": ["metadata"], GINI: ["_b81_common"], SIMPSON: ["_b81_common"]}
FIELDS = ["Culmen Length (mm)", "Culmen Depth (mm)", "Flipper Length (mm)"]


def _pack(x):
    if isinstance(x, np.generic):
        return _pack(x.item())
    if isinstance(x, np.ndarray):
        return _pack(x.tolist())
    if isinstance(x, LabelEncoder):
        return dict(name=x.name, mapping=x.mapping)
    if isinstance(x, dict):
        return {k: _pack(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_pack(v) for v in x]
    if type(x) is float and not math.isfinite(x):
        return None if math.isnan(x) else str(x)
    return x


def _snap(f):
    return _pack(dict(data=f.data, dims=f.dims, labels=f.labels, info=f.info,
                      axis_info=f.axis_info, dtype=str(f.data.dtype)))


def _compare(x, y):
    if isinstance(x, dict):
        assert x.keys() == y.keys()
        return max((_compare(x[k], y[k]) for k in x), default=0)
    if isinstance(x, list):
        assert len(x) == len(y)
        return max((_compare(a, b) for a, b in zip(x, y, strict=True)), default=0)
    if type(x) is float:
        assert type(y) in (float, int) and math.isfinite(y)
        return abs(x - y)
    assert x == y and type(x) == type(y)
    return 0


def _check(record, name, case, forms, p, source, ref=None, expected=None, reject=None, chunks=None):
    step, proof = _source(name)
    ctx = _Context(**p)
    folder = (SEED / proof["source"]).parent
    helpers = {k + ".py": _sha((Path("src/core/forms") if k == "metadata" else folder) / (k + ".py"))
               for k in ["_observed_values", *HELPERS.get(name, [])]}
    proof.update(parameters=deepcopy(p), case=case, inputs=list(map(_snap, forms)), provenance=source,
                 helper_sha256=helpers, test_sha256=_sha(Path(__file__)), reference=ref,
                 versions=dict(pandas=pd.__version__, numpy=np.__version__), tolerance=ATOL.get(name, 0),
                 metric="exact structure, dtype and metadata; max absolute numeric error after specified cast",
                 expected=_pack(expected), chunks=chunks,
                 limitations="Historical Python entry only. Form NaN encoded as null here. No capsule or domain claim.")
    if name == "aggregate":
        proof["comparison_cast"] = "float32 reference cells, raw float64 reductions retained in reference"
    if name == "describe":
        proof["limitations"] += "Report only. Population deviation, not a sample estimate."

    def execute():
        if chunks is None:
            step.run(ctx, forms)
        else:
            f, = forms
            blocks = [f.data.ravel()[i:i+chunks] for i in range(0, f.data.size, chunks)]
            if case == "truncated":
                blocks.pop()
            step.run_stream(ctx, dict(shape=list(f.data.shape), chunks=iter(blocks),
                                      metadata=dict(dims=f.dims, labels=f.labels, info=f.info, axis_info=f.axis_info)))

    try:
        if reject:
            with pytest.raises((StepError, ValidationError), match=reject) as err:
                execute()
            assert not ctx
            proof.update(conclusion="rejected", rejected=dict(pattern=reject, message=str(err.value)))
        else:
            execute()
            observed = {}
            if name != "describe":
                assert list(ctx) == ["result"]
                observed["form"] = _snap(ctx["result"])
                ctx["result"].validate()
            else:
                assert not ctx
            if name not in (GINI, SIMPSON):
                observed["log"] = _pack(step.export(ctx))
            proof["observed"] = observed
            deviation = _compare(proof["expected"], observed)
            proof.update(deviation=deviation)
            assert deviation <= proof["tolerance"]
            assert observed.get("form", {}).get("info") == proof["expected"].get("form", {}).get("info")
            if name == "aggregate":
                raw = np.asarray(ref["unrounded"], dtype=float)
                err = np.abs(np.asarray(observed["form"]["data"], dtype=float) - raw)
                proof["max_abs_before_cast"] = float(np.nanmax(err))
            proof["conclusion"] = "matched"
        assert proof["inputs"] == list(map(_snap, forms)) and p == ctx.step_params
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:800])
        raise
    finally:
        record("source_observation", json.dumps(proof, ensure_ascii=False, sort_keys=True, allow_nan=False))


def _palmer():
    _, table, fields, _, details = observations("penguins")
    table = table.set_index(ID)
    return table[fields].copy(), table["Island"], dict(details["source"], key=details["key"])


def _matrix(frame, island, units, transpose=False, marker=np.nan, reverse=True):
    rows = _labels(frame.index)
    labels = dict(sample=dict(reversed(rows.items())) if reverse else rows, field=_labels(frame.columns))
    info = dict(missing_code=marker, representation="observations", input_unit=[units[c] for c in frame.columns],
                location=island.reindex(frame.index).tolist(), extra="preserve")
    data = frame.fillna(marker).to_numpy(dtype=float, copy=True) if marker is not None else frame.to_numpy(copy=True)
    return Form(data.T.copy() if transpose else data, list(labels)[::-1] if transpose else list(labels), labels,
                info, dict(sample=["location"], field=["input_unit"]))


@pytest.mark.parametrize("method", ["sum", "mean", "median", "min", "max", "count"])
@pytest.mark.parametrize("layout", ["separate", "shared", "embedded", "partial", "all_missing_column"])
def test_public_group_reductions(method, layout, record_property):
    frame, island, src = _palmer()
    group_dim = "group" if layout in ("separate", "partial") else "field"
    promoted = "Island" if group_dim == "field" else None
    out_dim = promoted or group_dim
    groups = island.iloc[::-1].copy()
    if layout == "partial":
        groups = groups.iloc[7:].copy()
        groups.iloc[9:13] = None
    if layout == "all_missing_column":
        frame.loc[island == "Biscoe", MASS] = np.nan
    src.update(variant=layout, group="Island", order="reverse group table, align by original composite ID")
    encoder = LabelEncoder()
    codes = encoder.fit_transform(groups.dropna().tolist())
    coded = groups.map(encoder.mapping)
    assert np.array_equal(codes, coded.dropna())
    meta = Form(coded.to_numpy()[:, None], ["sample", group_dim],
                {"sample": _labels(groups.index), group_dim: {"Island": 0}},
                dict(encoders={group_dim: {"Island": encoder}}, missing_code=np.nan))
    data = frame.copy()
    if layout == "embedded":
        data.insert(2, "Island", coded)
    f = _matrix(data, island, dict(src["units"], Island="code"), marker=None if layout == "partial" else np.nan,
                reverse=layout != "separate")
    if layout == "embedded":
        f.info["encoders"] = {"field": {"Island": encoder}}
    g = frame.groupby(groups.reindex(frame.index), sort=False, dropna=True)
    reduced = g.agg(method)
    labels = {out_dim: _labels(reduced.index), "field": _labels(frame.columns)}
    info = dict(missing_code=None, representation="aggregate", input_unit=list(src["units"].values()), extra="preserve")
    expected = dict(dims=list(labels), labels=labels, info=info, axis_info=dict(field=["input_unit"]),
                    dtype="float32", data=reduced.to_numpy(dtype=np.float32))
    params = dict(dim="sample", group_col="Island", method=method)
    log = dict(**params, group_dim=out_dim, other_dim="field", n_input_rows=len(groups), n_groups=len(reduced),
               n_other_features=len(frame.columns), groups=list(reduced.index), group_sizes=g.size().to_dict(),
               promoted_group_dim=promoted)
    ref = dict(implementation="pandas.DataFrame.groupby(...,sort=False,dropna=True).agg",
               unrounded=_pack(reduced.to_numpy(dtype=float)))
    _check(record_property, "aggregate", layout + "_" + method, [f, meta], dict(params, output="result"), src,
           ref, dict(form=expected, log=log))


@pytest.mark.parametrize("dim,threshold", [("sample", 0), ("sample", 1/6), ("field", 2/344), ("field", 1)])
@pytest.mark.parametrize("variant", ["ordered", "transpose", "sentinel", "null"])
def test_public_missing_projection(dim, threshold, variant, record_property):
    frame, island, src = _palmer()
    marker = {"sentinel": -999, "null": None}.get(variant, np.nan)
    trans = variant == "transpose"
    f = _matrix(frame, island, src["units"], trans, marker)
    rates = frame.isna().mean(axis=1 if dim == "sample" else 0)
    keep = rates.index[rates <= threshold]
    selected = frame.loc[keep] if dim == "sample" else frame.loc[:, keep]
    vals = selected.to_numpy() if marker is None else selected.fillna(marker).to_numpy()
    labels = dict(sample=_labels(selected.index), field=_labels(selected.columns))
    info = dict(missing_code=marker, representation="observations", location=island.loc[selected.index].tolist(),
                input_unit=[src["units"][c] for c in selected.columns], extra="preserve")
    expected = dict(dims=f.dims, data=vals.T if trans else vals, info=info, labels=labels,
                    axis_info=dict(sample=["location"], field=["input_unit"]), dtype="float64")
    args = dict(dim=dim, threshold=float(threshold))
    log = dict(**args, n_before=len(rates), n_after=len(keep), n_removed=len(rates)-len(keep),
               kept_labels=keep.tolist(), missing_rate_by_label=rates.to_dict())
    _check(record_property, "missing", variant + "_" + dim, [f], dict(args, output="result"), src,
           "pandas.DataFrame.isna().mean() <= threshold and loc", dict(form=expected, log=log))


@pytest.mark.parametrize("method", ["quantile", "uniform"])
@pytest.mark.parametrize("stat", ["first", "mean", "median", "min", "max", "column", "one"])
@pytest.mark.parametrize("transpose", [False, True])
def test_public_bin_assignments(method, stat, transpose, record_property):
    frame, island, src = _palmer()
    frame = frame[FIELDS]
    f = _matrix(frame, island, src["units"], transpose, -999 if transpose else np.nan)
    k = 1 if stat == "one" else 4
    args = dict(dim="sample", bins=k, method=method)
    if stat in ("column", "one"):
        args["value_label"] = FIELDS[0]
        x = frame[FIELDS[0]]
    else:
        args["stat"] = stat
        x = frame.bfill(axis=1).iloc[:, 0] if stat == "first" else frame.agg(stat, axis=1)
    q = [i/k for i in range(k+1)]
    edges = (x.quantile(q, interpolation="linear").tolist() if method == "quantile"
             else [float(x.min() + (x.max()-x.min())*v) for v in q])
    coded = pd.cut(x, [-np.inf, *edges[1:-1], np.inf], labels=False, right=False)
    by_label = {key: None if pd.isna(value) else int(value) for key, value in coded.items()}
    counts = {}
    for i in range(k):
        members = coded.index[coded == i].tolist()
        counts[str(i)] = dict(n=len(members), lo=edges[i], hi=edges[i+1], members=members)
    log = dict(dim="sample", method=method, value_label=args.get("value_label"), stat=args.get("stat"),
               bins=k, n_positions=len(frame), n_valid=int(x.count()), n_unbinned=int(x.isna().sum()),
               edges=edges, bin_of_label=by_label, bin_counts=counts)
    info = dict(missing_code=None, representation="bins", location=island.tolist(), extra="preserve")
    expected = dict(dims=["sample", "bin"], data=coded.to_numpy(dtype=np.float32)[:, None], dtype="float32",
                    labels=dict(sample=_labels(frame.index), bin={"bin": 0}), info=info, axis_info=dict(sample=["location"]))
    ref = dict(implementation="pandas Series.quantile / linear intervals and cut(right=False)", summary=_pack(x.tolist()))
    _check(record_property, "bin", method + "_" + stat, [f], dict(args, output="result"), src,
           ref, dict(form=expected, log=log))


@pytest.mark.parametrize("chunks", [None, 1, 83, 1000])
@pytest.mark.parametrize("variant", ["observed", "sentinel", "float32", "empty"])
def test_public_describe_streams(chunks, variant, record_property):
    frame, island, src = _palmer()
    frame = frame[FIELDS]
    if variant == "empty":
        frame[:] = np.nan
    f = _matrix(frame, island, src["units"], marker=-999 if variant == "sentinel" else np.nan)
    if variant == "float32":
        f.data = f.data.astype(np.float32)
    values = [float(v) for v in f.data.flat if math.isfinite(v) and v != -999]
    stats = dict(min=min(values, default=None), max=max(values, default=None),
                 mean=fmean(values) if values else None, std=pstdev(values) if values else None,
                 n_valid=len(values), n_missing=int(f.data.size)-len(values))
    expected = dict(dims=["sample", "field"], labels=dict(sample=_labels(frame.index), field=_labels(FIELDS)),
                    info=dict(_pack(f.info)), axis_info=dict(sample=["location"], field=["input_unit"]),
                    shape=list(frame.shape))
    expected["global"] = stats
    src.update(variant=variant, columns=FIELDS)
    ref = dict(implementation="Python statistics.fmean, pstdev and builtins extrema", python=sys.version)
    _check(record_property, "describe", variant, [f], {}, src, ref, dict(log=expected), chunks=chunks)


def _ineq(name, values):
    runtime = os.environ.get("OPERONSI_CLASSICAL_R")
    if not runtime:
        pytest.skip("Set OPERONSI_CLASSICAL_R and install CRAN ineq 0.2-13 in R_LIBS_USER")
    expression = ("ans <- c(ineq::Gini(x,corr=FALSE),length(x),sum(x),mean(x))" if name == GINI else
                  "d <- ineq::Herfindahl(x,parameter=1); n <- sum(x>0); ans <- c(1-d,1/d,1/(d*n),n)")
    code = ('x <- na.omit(scan(file="stdin", quiet=TRUE))\n' + expression +
            '\ncat(as.character(getRversion()),as.character(packageVersion("ineq")),sprintf("%.17g", ans))')
    out = subprocess.run([runtime, "--vanilla", "--slave", "-e", code], check=True, capture_output=True,
                         text=True, input=" ".join("NA" if np.isnan(v) else str(v) for v in values)+"\n", timeout=30)
    rv, pv, *raw = out.stdout.split()
    assert pv == "0.2.13"  # R normalizes the CRAN suffix in packageVersion().
    counts = [int(v) for v in values if np.isfinite(v)]
    assert all(int(v) == v for v in values if np.isfinite(v))
    total, n = sum(counts), len(counts)
    if name == GINI:
        gaps = sum(abs(a-b) for a in counts for b in counts)
        exact = [Fraction(gaps, 2*n*total), n, total, Fraction(total, n)]
    else:
        d = Fraction(sum(v*v for v in counts), total**2)
        n = sum(v > 0 for v in counts)
        exact = [1-d, 1/d, 1/d/n, n]
    row = list(map(float, raw))
    np.testing.assert_allclose(row, list(map(float, exact)), rtol=1e-14, atol=1e-14)
    return row, dict(implementation="CRAN ineq", R=rv, version=pv, expression=code, stderr=out.stderr,
                     runtime_sha256=_sha(Path(runtime)), exact_rational=list(map(str, exact)), raw_output=row)


@pytest.mark.parametrize("name", [GINI, SIMPSON])
@pytest.mark.parametrize("variant", ["all", "first_half", "reverse", "sentinel", "extra_zero"])
def test_public_category_frequencies(name, variant, record_property):
    _, table, _, _, details = observations("huairou")
    wd = table["wd"]
    if variant == "first_half":
        wd = wd.iloc[:84]
    counts = wd[wd != "NA"].value_counts(sort=False)
    if variant == "reverse":
        counts = counts.iloc[::-1]
    if variant == "extra_zero":
        counts.loc["unobserved"] = 0
    if variant == "sentinel":
        counts.loc["unknown"] = -999
    marker = -999 if variant == "sentinel" else np.nan
    x = counts.to_numpy(dtype=float)
    f = Form(x, ["direction"], dict(direction=_labels(counts.index)), dict(missing_code=marker, representation="counts"))
    row, ref = _ineq(name, np.where(x == marker, np.nan, x))
    args = {"value_dim" if name == GINI else "abundance_dim": "direction", "output": "result"}
    names = ["gini", "n", "total", "mean"] if name == GINI else ["simpson", "inverse_simpson", "evenness", "richness"]
    expected = dict(data=[row], dims=["entry", "statistic"], labels=dict(entry={names[0]: 0}, statistic=_labels(names)),
                    dtype="float64", info=dict(format="table", missing_code=None), axis_info={})
    src = dict(details["source"], field="wd", variant=variant, projection="value_counts excluding literal NA")
    _check(record_property, name, variant, [f], args, src, ref, dict(form=expected))


FAULTS = {
    "aggregate": ["unknown", "disjoint", "unmapped", "fractional_code", "missing_groups"],
    "missing": ["no_marker", "high", "low", "boolean", "not_numeric", "none_kept"],
    "bin": ["unknown", "fractional_bins", "zero_bins", "string_bins", "bad_stat", "no_valid", "three_axes"],
    "describe": ["truncated"],
    GINI: ["negative", "wrong_axis"],
    SIMPSON: ["negative", "wrong_axis"],
}


@pytest.mark.parametrize("name,fault", [(name, fault) for name, faults in FAULTS.items()
                                        for fault in [*faults, "infinity", "duplicate_position", "wrong_length"]])
def test_observation_preconditions(name, fault, record_property):
    frame, island, src = _palmer()
    f = _matrix(frame[FIELDS], island, src["units"])
    args = dict(dim="sample", output="result")
    forms = [f]
    reason = {"infinity": "finite", "duplicate_position": "multiple labels", "wrong_length": "length"}.get(fault)
    if name == "aggregate":
        encoder = LabelEncoder()
        codes = encoder.fit_transform(island.tolist())
        second = Form(codes[:, None], ["sample", "group"], dict(sample=_labels(frame.index), group={"Island": 0}),
                      info=dict(missing_code=np.nan, encoders={"group": {"Island": encoder}}))
        forms.append(second)
        args["group_col"] = "other" if fault == "unknown" else "Island"
        if fault == "disjoint":
            second.labels["sample"] = _labels(range(len(frame)))
        if fault in ("unmapped", "fractional_code", "missing_groups"):
            codes[:] = {"unmapped": 99, "fractional_code": .5, "missing_groups": np.nan}[fault]
            if fault != "missing_groups":
                codes[1:] = 0
        reason = reason or {"unknown": "group_col", "disjoint": "no common", "missing_groups": "valid group"}.get(
            fault, "group code")
    if name == "bin":
        args["bins"] = {"fractional_bins": 2.5, "zero_bins": 0, "string_bins": "4"}.get(fault, 2)
        args["value_label"] = "no" if fault == "unknown" else FIELDS[0]
        if fault == "bad_stat":
            args["stat"] = "nonexistent"
        if fault == "no_valid":
            f.data[:] = np.nan
        if fault == "three_axes":
            f.data = f.data[:, :, None]
            f.dims.append("other")
            f.labels["other"] = {"x": 0}
        reason = reason or {"bad_stat": "stat", "unknown": "value_label", "no_valid": "fewer",
                            "three_axes": "two dims"}.get(fault, "bins")
    if name == "missing":
        if fault == "no_marker":
            del f.info["missing_code"]
        args["threshold"] = {"high": 1.01, "low": -.1, "boolean": True, "not_numeric": "0.1"}.get(fault, .1)
        if fault == "none_kept":
            f.data[:] = np.nan
        reason = reason or {"no_marker": "missing_code", "none_kept": "every position"}.get(fault, "threshold")
    if name in (GINI, SIMPSON):
        f.data = f.data[:, 0]
        f.dims.pop()
        del f.labels["field"], f.axis_info["field"], f.info["input_unit"]
        args = {"value_dim" if name == GINI else "abundance_dim": "unknown" if fault == "wrong_axis" else "sample",
                "output": "result"}
        if fault == "negative":
            f.data[0] = -1
        reason = reason or ("non-negative" if fault == "negative" else "dims")
    if name == "describe":
        args = {}
        reason = reason or "shape"
    if fault == "infinity":
        f.data.flat[0] = np.inf
    if fault == "duplicate_position":
        f.labels["sample"]["alias"] = 0
    if fault == "wrong_length":
        f.info["location"].pop()
    _check(record_property, name, fault, forms, args, src, reject=reason, chunks=59 if fault == "truncated" else None)
