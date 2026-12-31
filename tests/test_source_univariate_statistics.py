"""Scoped controls for original source files. See docs/protocol/operator.md for identity evidence."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_ordered_statistics import _scalar, records
from test_source_partition_measurements import _indexed, _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


CI, G, CHI, SF = "proportion_ci", "grubbs_test", "chisq_out_test", "shapiro_francia"
INTERVALS = {"wilson": "wilson", "clopper_pearson": "beta", "agresti_coull": "agresti_coull",
             "jeffreys": "jeffreys", "wald": "normal"}
COMMON = ("regular", "transposed", "reversed", "incomplete", "renamed", "smallest")
ERRORS = {"absent_axis": "expected dims", "absent_label": "not found", "constant": "variance",
          "short": "observations|sample size", "empty": "finite observations", "no_trials": "positive",
          "negative": "successes", "over": "successes", "fraction": "integers", "fraction_n": "integers",
          "low_level": "confidence", "high_level": "confidence", "unknown": "unknown method",
          "negative_var": "variance", "zero_var": "variance", "long": "sample size"}
SCALAR = {
    G: (*COMMON, "skew", "low", "ties", "three", "two_high", "two_low", "two_flat", "two_distinct"),
    CHI: (*COMMON, "skew", "low", "ties", "three", "opposite", "known", "known_opposite", "symmetric"),
    SF: (*COMMON, "ties", "low", "skew", "balanced", "n100", "n101", "upper"),
}
INVALID = ("absent_axis", "absent_label", "constant", "short")
CASES = [(name, case) for name in SCALAR for case in (*SCALAR[name], *INVALID)]
CASES += [(CHI, "negative_var"), (CHI, "zero_var"), (SF, "long")]
CASES += [(CI, m+"_"+c) for m in INTERVALS for c in (*COMMON, "narrow", "extreme")]
CASES += [(CI, c) for c in ("absent_axis", "absent_label", "empty", "no_trials", "negative", "over",
                             "fraction", "fraction_n", "low_level", "high_level", "unknown")]
TOL = dict(float32=4e-6, relative32=1e-7, float64=5e-11, relative64=2e-9, near_zero=1e-8, counts=0)
SCRIPT = Path(__file__).with_name("univariate_reference.R")
FIXTURE = SCRIPT.parent / "fixtures/univariate_controls.json"
OUTLIERS = "cc31d7f2faefd2c3a27f8ce78c7e67d3b321dcd6690292fad2468125e5e635fb"


def scalar_values(case):
    if case in ("upper", "long"):
        return [(i*193 % 5003)/1024 for i in range(5000+int(case == "long"))]
    if case == "constant":
        return [3.0]*9
    if case == "short":
        return [1., 2.]
    if case == "three":
        return [0., 1., 7.]
    if case in ("two_flat", "symmetric"):
        return [float(i) for i in range(1, 21)]
    if case == "two_distinct":
        return [(-1.)**i+i/1024 for i in range(1, 21)]
    if case in ("low", "two_low", "two_high", "opposite", "known", "known_opposite"):
        return [0., 2., 1., -2., 4., -3., 1., 3., -13. if case in ("low", "two_low") else 13.]
    return [None if row[1] is None else float(row[1]) for row in records(case)[1]]


def settings(name, case):
    values = [x for x in scalar_values(case) if x is not None]
    flag = case.startswith("two_") if name == G else case in ("opposite", "known_opposite")
    var = 15.25 if case in ("known", "known_opposite") else None
    return dict(values=values, flag=flag, variance=var)


def r_controls():
    archive = Path(os.environ["OPERONSI_OUTLIERS_SOURCE"])
    assert _sha(archive) == OUTLIERS
    spec, lines = {}, []
    for name, cases in SCALAR.items():
        for case in cases:
            item = settings(name, case)
            spec[name+"/"+case] = item
            line = [name, int(item["flag"]), item["variance"] or "-", *item["values"]]
            lines.append(",".join(map(str, line))+"\n")
    sources = {}
    with tempfile.TemporaryDirectory() as work:
        with tarfile.open(archive, mode="r:gz") as package:
            for key in ("grubbs.test.R", "pgrubbs.R", "qgrubbs.R", "chisq.out.test.R"):
                data = package.extractfile("outliers/R/"+key).read()
                sources[key] = sha256(data).hexdigest()
                (Path(work)/key).write_bytes(data)
        cmd = [os.environ["OPERONSI_UNIVARIATE_R"], "--vanilla", "--slave", "-f", str(SCRIPT)]
        proc = subprocess.run(cmd, env=dict(os.environ, OPERONSI_R_SOURCE_DIR=work), check=True,
                              input="".join(lines), text=True, capture_output=True, timeout=60)
    first, *rows = proc.stdout.splitlines()
    r, nortest = first.split()
    for (key, item), row in zip(spec.items(), rows, strict=True):
        item["result"] = list(map(float, row.split(",")))
    return dict(R=r, nortest=nortest, outliers="0.15", archive=OUTLIERS, sources=sources, script=_sha(SCRIPT), cases=spec)


def _fixture(name, case):
    params = dict(output="measured")
    mode = case
    if name == CI:
        method, mode = case.rsplit("_", 1) if case not in ERRORS else ("wilson", case)
        data = [[0, 7], [1, 7], [6, 7], [7, 7], [1, 1], [19, 50], [400, 1000]]
        if mode == "smallest":
            data = [[0, 1]]
        if mode == "incomplete":
            data[1][0], data[3][1] = None, None
        if mode == "empty":
            data = [[None, 17], [1, None]]
        if mode in ("no_trials", "negative", "over", "fraction", "fraction_n"):
            data[0] = {"no_trials": [0, 0], "negative": [-1, 7], "over": [8, 7],
                       "fraction": [0.25, 2], "fraction_n": [1, 2.5]}[mode]
        params["method"] = "bad" if mode == "unknown" else method
        if mode in ("extreme", "low_level", "high_level", "narrow", "renamed"):
            params["confidence"] = {"extreme": math.nextafter(1., 0.), "low_level": 0., "high_level": 1.,
                                    "narrow": 0.5, "renamed": 0.9}[mode]
        columns = ["成功数", "总数"] if mode == "renamed" else ["001", "1"]
        params.update(successes_label=columns[0], trials_label=columns[1])
    else:
        data = [[v] for v in scalar_values(case)]
        columns = ["读数,一" if mode == "renamed" else "001"]
        params.update(value_label=columns[0])
        if name == G and case.startswith("two_"):
            params.update(two_sided=True)
        if name == CHI and case in ("opposite", "known_opposite"):
            params.update(opposite=True)
        if name == CHI and case in ("known", "known_opposite", "zero_var", "negative_var"):
            params.update(variance={"zero_var": 0., "negative_var": -1.}.get(case, 15.25))
    if mode == "absent_axis":
        params.update(sample_dim="absent")
    if mode == "absent_label":
        params["trials_label" if name == CI else "value_label"] = "absent"
    axis = "measurement" if mode == "renamed" else "feature"
    if mode == "renamed":
        params.update(feature_dim=axis)
    ids = (["001", "1", "s,3", "甲"]+[f"id{i:04d}" for i in range(4, len(data))])[:len(data)]
    if mode == "reversed" and name == CI:
        ids.reverse()
        data.reverse()
    matrix = [[i+11, *row] for i, row in enumerate(data)]
    form = _matrix(matrix, ids, axis, ["unused", *columns], mode == "transposed")
    return form, params, ids, data


def _intervals(ids, data, params):
    from scipy import special, stats
    from statsmodels.stats.proportion import proportion_confint

    method = params["method"]
    level = params.get("confidence", 0.95)
    alpha = 1-level
    names, rows = [], []
    for label, (x, n) in zip(ids, data, strict=True):
        if x is None or n is None:
            continue
        p = x/n
        lo, hi = proportion_confint(x, n, alpha=alpha, method=INTERVALS[method])
        if method == "clopper_pearson":
            a = special.betaincinv(x, n-x+1, alpha/2) if x else 0.
            b = special.betainccinv(x+1, n-x, alpha/2) if x < n else 1.
            assert max(abs(lo-a), abs(hi-b)) < 1e-10
        if method == "jeffreys":
            # Use the survival quantile for the upper endpoint, even if 1-alpha/2 rounds to 1.
            a = stats.beta.ppf(alpha/2, x+0.5, n-x+0.5)
            b = stats.beta.isf(alpha/2, x+0.5, n-x+0.5)
            if level != math.nextafter(1., 0.):
                assert max(abs(lo-a), abs(hi-b)) < 1e-10
            lo, hi = a, b
        names.append(f"{len(rows)}:{label}")
        rows.append([p, float(lo), float(hi)])
    fields = ["p_hat", "ci_low", "ci_high"]
    logs = {k: [row[j] for row in rows] for j, k in enumerate(fields)}
    logs.update(confidence=level, method=method)
    assert all(0 <= a <= b <= 1 for _, a, b in rows)
    form = dict(data=rows, dims=["observation", "statistic"], dtype="float32", axis_info={},
                labels=dict(observation=_indexed(names), statistic=_indexed(fields)),
                info=dict(missing_code=None, method=method, confidence=level, n_observations=len(names)))
    return dict(form=form, log=logs)


def _reference(name, case, params, ids, data):
    from scipy import stats

    if name == CI:
        return _intervals(ids, data, params), None
    ref = json.loads(FIXTURE.read_bytes())["cases"][name+"/"+case]
    values = [x for x, in data if x is not None]
    assert ref["values"] == values
    assert ref["flag"] == params.get("opposite", params.get("two_sided", False))
    assert ref["variance"] == params.get("variance")
    n = len(values)
    if name == SF:
        w, p = ref["result"]
        scores = stats.norm.ppf((np.arange(n)+0.625)/(n+0.25))
        assert abs(stats.pearsonr(scores, sorted(values)).statistic**2 - w) <= TOL["float64"]
        fields = dict(W=w, z=float(stats.norm.isf(p)), p=p, n=n)
        return _scalar("shapiro-francia", fields, ppoints_a=0.375), None

    distances = [abs(n*x-math.fsum(values)) for x in (min(values), max(values))]
    low = (distances[0] > distances[1]) != params.get("opposite", False)
    direction = "low" if low else "high"
    x = min(values) if low else max(values)
    if name == G:
        g, u, p, critical = ref["result"]
        two = params.get("two_sided", False)
        fields = dict(G=g, U=u, p=p, outlier=x, n=n)
        expected = _scalar("Grubbs extreme studentized deviate", fields, dict(fields, direction=direction, two_sided=two),
                           direction=direction, two_sided=two)
        decision = None
        if two:
            # NIST/SEMATECH e-Handbook, section 1.3.5.17.1. Compare rejection regions separately.
            t = stats.t.isf(0.05/(2*n), n-2)
            cutoff = (n-1)/math.sqrt(n) * math.sqrt(t*t/(n-2+t*t))
            assert abs(critical-cutoff) < 1e-9
            # Invert the two-sided critical region using U and the equivalent beta distribution.
            tail = min(1., n * float(stats.beta.cdf(u, (n-2)/2, 0.5)))
            decision = dict(alpha=0.05, r_qgrubbs=critical, scipy_cutoff=cutoff, reject_by_statistic=g > critical,
                            reject_by_r_probability=p < 0.05, r_probability=p, capped_two_sided=tail)
            assert (tail < 0.05) == decision["reject_by_statistic"]
        return expected, decision
    statistic, p, variance = ref["result"]
    fields = dict(statistic=statistic, p=p, outlier=x, n=n)
    assert abs(math.erfc(math.sqrt(statistic/2))-p) < TOL["float64"]
    return _scalar(name, fields, dict(fields, direction=direction, variance=variance),
                   direction=direction, variance=variance, variance_source="user" if "variance" in params else "sample"), None


def _safe(value):
    if isinstance(value, list):
        return [_safe(item) for item in value]
    if isinstance(value, dict):
        return {k: _safe(v) for k, v in value.items()}
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else str(value)
    return value


def _compare(expected, actual):
    errors = []

    def compare(left, right, path):
        if isinstance(left, dict):
            assert right.keys() == left.keys()
            for k, v in left.items():
                compare(v, right[k], [*path, k])
        elif isinstance(left, list):
            for i, (x, y) in enumerate(zip(left, right, strict=True)):
                compare(x, y, [*path, i])
        elif type(left) in (int, float):
            single, exact = path[0] == "form", type(left) is int
            limit = TOL["counts" if exact else "float32" if single else "float64"]
            rel = TOL["relative32" if single else "relative64"]
            if exact:
                assert type(right) in (int, float) and right == left
            finite = type(right) in (int, float) and math.isfinite(right)
            if not finite:
                assert right in (None, "NaN", "inf", "-inf")
            ab = abs(left-right) if finite else None
            ratio = ab/abs(left) if finite and left else None
            ok = finite and ab <= limit and (abs(left) <= TOL["near_zero"] or ratio <= rel)
            errors.append(dict(path=path, expected=left, observed=right, absolute=ab, relative=ratio,
                               absolute_limit=limit, relative_limit=rel, exact=exact, within=ok))
        else:
            assert type(left) is type(right) and left == right

    a, b = expected["form"], actual["form"]
    for k in ("dims", "labels", "dtype", "axis_info"):
        assert a[k] == b[k]
    assert a["info"].keys() == b["info"].keys()
    for k in a["info"]:
        if k == "variance":
            compare(a["info"][k], b["info"][k], ["metadata", k])
        else:
            assert a["info"][k] == b["info"][k]
    compare(a["data"], b["data"], ["form", "data"])
    compare(expected["log"], actual["log"], ["log"])
    return errors


REFERENCE = {
    CI: "statsmodels proportion_confint, scipy.special inverse beta tails for Clopper-Pearson, "
        "scipy.stats.beta lower and survival quantiles for Jeffreys",
    G: "R outliers grubbs.test type 10, qgrubbs(0.975, n) and independent two-sided scipy.stats.t critical value",
    CHI: "R outliers chisq.out.test with selected variance and opposite flag, checked with math.erfc",
    SF: "R nortest sf.test, scipy.stats.pearsonr on normal scores, scipy.stats.norm.isf for z",
}


@pytest.mark.parametrize("name,case", CASES)
def test_archived_univariate(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    form, params, ids, data = _fixture(name, case)
    before = _snapshot(form)
    ctx = _Context(**deepcopy(params))
    helpers = ["_stats21_common.py"]
    if name != CI:
        helpers.extend(["_stats20_common.py", "_ext_common.py"])
    versions = {k: version(k) for k in ("numpy", "scipy", "statsmodels", "pandas")}
    if name != CI:
        ref = json.loads(FIXTURE.read_bytes())
        package = "nortest" if name == SF else "outliers"
        versions.update(R=ref["R"], **{package: ref[package]})
        proof.update(reference_fixture=_sha(FIXTURE), reference_script=_sha(SCRIPT))
    proof.update(case=case, input=before, parameters=params, environment=isolated_runtime, versions=versions,
                 test_sha256=_sha(Path(__file__)), helpers={k: _sha(SEED / "src/task/step/steps" / k) for k in helpers},
                 reference=REFERENCE[name], tolerance=TOL, provenance="Synthetic samples, IDs and unused numeric column",
                 metric="Numeric Form, log and variance errors. Exact IDs, dimensions, counts and annotations. "
                        "Check two-sided Grubbs decisions independently of agreement with R probabilities.",
                 limitations="Source only. The examples do not establish coverage, distribution fit, independent "
                             "sampling or a valid choice of tail after observing an extreme.")
    errors, decision = [], None
    if case in ERRORS:
        with pytest.raises(StepError, match=ERRORS[case]) as exc:
            step.run(ctx, [form])
        assert not ctx
        expected, actual, state = "reject", str(exc.value), "rejected"
    else:
        expected, decision = _reference(name, case, params, ids, data)
        with np.errstate(invalid="ignore", divide="ignore"):
            step.run(ctx, [form])
        assert list(ctx) == ["measured"]
        actual = dict(form=_snapshot(ctx["measured"]), log=_safe(step.export(ctx)))
        if name == CI and case.endswith("_extreme"):
            actual["form"]["data"] = _safe(ctx["measured"].data.tolist())
        if name == CHI:
            # Standalone source calls have no descriptor binding. Exercise the name separately.
            assert step.name == "unnamed"
            named, _ = _source(name)
            named.name = name
            other = _Context(**deepcopy(params))
            named.run(other, [form])
            bound = dict(form=_snapshot(other["measured"]), log=named.export(other))
            assert bound["form"]["info"]["method"] == name and list(other) == ["measured"]
            unbound = deepcopy(bound)
            unbound["form"]["info"]["method"] = step.name
            assert unbound == actual
            proof.update(standalone_name=step.name, explicitly_named=bound)
            expected["form"]["info"]["method"] = step.name
        errors = _compare(expected, actual)
        assert errors
        conflict = False
        if decision:
            decision["reject_by_reported_p"] = actual["log"]["p"] < decision["alpha"]
            conflict = decision["reject_by_statistic"] != decision["reject_by_reported_p"]
            decision["tail_error"] = abs(actual["log"]["p"] - decision["capped_two_sided"])
            assert not conflict and decision["tail_error"] <= TOL["float64"]
            assert abs(actual["form"]["data"][2][0] - decision["capped_two_sided"]) <= TOL["float32"]
        state = "pass" if not conflict and all(row["within"] for row in errors) else "discrepancy"
    assert _snapshot(form) == before and ctx.step_params == params
    if decision and decision["reject_by_r_probability"] != decision["reject_by_statistic"]:
        proof.update(issue="R outliers p disagrees with qgrubbs and the inverted two-sided critical region")
    proof.update(expected=expected, observed=actual, errors=errors, decision=decision, conclusion=state)
    record_property("source_univariate", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
    if case in ERRORS:
        assert state == "rejected"
    elif case in ("two_flat", "two_distinct"):
        assert state == "discrepancy" and decision["reject_by_r_probability"] and not decision["reject_by_statistic"]
        assert decision["r_probability"] == 0 and decision["capped_two_sided"] == actual["log"]["p"] == 1
        assert {tuple(e["path"]) for e in errors if not e["within"]} == {("form", "data", 2, 0), ("log", "p")}
    else:
        assert state == "pass", [e for e in errors if not e["within"]]


def test_univariate_controls(record_property):
    doc = json.loads(FIXTURE.read_bytes())
    assert doc["archive"] == OUTLIERS and doc["script"] == _sha(SCRIPT)
    assert set(doc["cases"]) == {name+"/"+case for name in SCALAR for case in SCALAR[name]}
    for k, row in doc["cases"].items():
        assert settings(*k.split("/")).items() <= row.items()
    live = bool(os.getenv("OPERONSI_UNIVARIATE_R"))
    if live:
        assert r_controls() == doc
    record_property("univariate_controls", json.dumps(dict(
        live_R=live, cases=len(doc["cases"]), fixture=_sha(FIXTURE), source=doc["script"], archive=OUTLIERS)))
