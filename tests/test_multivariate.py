"""Check multivariate statistics under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
import math
import os
from pathlib import Path
import random
import subprocess

import pytest

from operonsi.capsules import documentation, interpreter, validation
from scripts import build_multivariate_library as lib
from scripts.verify_operator_assets import operators
from test_factorability import negatives as invalid_matrix, orient, table


MAUCHLY, MARDIA = "mauchly_test", "mardia_test"
FIELDS = {
    MAUCHLY: "W chi2 df p n_features n".split(),
    MARDIA: "b1p b2p skew small_skew p_skew p_small kurtosis p_kurt chi_df n_samples n_features".split(),
}
TAILS = {MAUCHLY: (3,), MARDIA: (4, 5, 7)}
LIMITS = {MAUCHLY: 2e-9, MARDIA: 2e-10}
TAIL_RTOL = 1e-8


def cases(name):
    x = [[1, 2, 3], [2, 4, 5], [4, 5, 4], [3, 3, 1], [7, 9, 5], [6, 8, 9]]
    yield "plain", table(x), {}
    yield "transpose", table(x, transpose=True), {}
    yield "dimensions", table(x, ("row", "variable"), True, ["A,2", 'B"3', "X\t4"]), dict(
        sample_dim="row", feature_dim="variable")
    yield "small", table(x[:4] if name == MAUCHLY else [r[:2] for r in x[:4]]), {}
    yield "reordered", table([r[::-1] for r in x[::-1]], names=["z", "y", "x"]), {}
    yield "rescaled", table([[a*0.25, b, c*2] for a, b, c in x]), {}
    yield "shifted", table([[a+200, b-100, c+4] for a, b, c in x]), {}
    cube = [list(r) for r in product((-1, 1), repeat=3)]
    yield "cube", table(cube), {}
    yield "orthogonal", table([[2*a, b, 3*c] for a, b, c in cube]), {}
    f = table(x)
    f["info"].update(representation="scaled", transform="zscore")
    yield "properties", f, {}
    if name == MARDIA:
        x = [[1, None, 2], *x, [None, None, None]]
        yield "missing", table(x), {}
        yield "transposed_missing", table(x, transpose=True), {}
    for i in range(4):
        rows = [[j % 5, (j % 7)*2 + j % 3, (j % 4)*(1 + i) + j % 9] for j in range(29 + i*13)]
        yield f"periodic_{i}", table(rows, transpose=bool(i % 2)), {}
    if name == MAUCHLY:
        yield "identity_four", table([list(r) for r in product((-1, 1), repeat=4)]), {}
        yield "near_parity", table([[a, b, c + a/1000] for a, b, c in cube]), {}
    rng = random.Random(127035)
    for i in range(48):
        n, p = 19+i % 18, 3+i % 6
        sample = []
        for j in range(n):
            common = rng.randrange(-11, 12)
            sample.append([None if name == MARDIA and i % 3 and j >= 14 and rng.random() < 0.09 else
                           (common*((k % 3)-1) + rng.randrange(-30, 31))/(1+k % 3) for k in range(p)])
        axes = ("subject", "item") if i % 3 == 0 else ("sample", "feature")
        opts = dict(sample_dim=axes[0], feature_dim=axes[1]) if i % 3 == 0 else {}
        yield f"panel_{i}", table(sample, axes, i % 2 == 1), opts


def negatives(name):
    yield from invalid_matrix(name)
    x = [[1, 2, 3], [2, 4, 5], [4, 5, 4], [3, 3, 1], [7, 9, 5], [6, 8, 9]]
    yield "dependent", table([[a, b, a-b] for a, b, c in x]), {}
    yield "constant_three", table([[2, b, c] for a, b, c in x]), {}
    if name == MAUCHLY:
        yield "missing_valid_rest", table([*x, [1, 4, None]]), {}
        yield "two", table([r[:2] for r in x]), {}
    else:
        yield "too_few_complete", table([*x[:4], [1, 4, None]]), {}
        yield "singular_after_drop", table([[a, b, a+b] for a, b, _ in x] + [[1, None, 4]]), {}
    yield "zero_variance", table([[0, 0, 0] for _ in range(8)]), {}
    yield "repeated_measure", table([[a, b, a] for a, b, _ in x]), {}
    yield "no_units", {**table(x), "info": {"missing_code": None, "panel": [0]*len(x)}}, {}
    yield "malformed_encoder", {**table(x), "info": {**table(x)["info"], "encoders": {"other": {}}}}, {}
    yield "duplicate_sample", {**table(x), "labels": {"sample": {"s": 0}, "feature": table(x)["labels"]["feature"]}}, {}


def target(name, f, opts, values, keep):
    rows, ids, columns = orient(f, opts)
    fields = FIELDS[name]
    n, p = len(keep), len(columns)
    assert len(values) == len(fields)
    if name == MAUCHLY:
        assert values[2] == p*(p+1)//2 - 1 and values[-2:] == [p, n]
    else:
        assert values[-3:] == [p*(p+1)*(p+2)//6, n, p]
    return dict(form=dict(dims=["statistic", "value"], info={"missing_code": None}, axis_info={},
                          data=[[x] for x in values],
                          labels={"statistic": dict(zip(fields, range(len(fields)))), "value": {"value": 0}}),
                summary=dict(method=name, retained_ids=[ids[i] for i in keep],
                             dropped_ids=[k for i, k in enumerate(ids) if i not in keep],
                             variables=columns, statistics=dict(zip(fields, values, strict=True))))


def numbers(name, result):
    return [row[0] for row in result["form"]["data"]]


def compare(name, actual, expected, f, opts):
    rows, ids, _ = orient(f, opts)
    keep = [i for i, r in enumerate(rows) if None not in r]
    left, right = numbers(name, actual), numbers(name, expected)
    assert actual == target(name, f, opts, left, keep)
    assert expected == target(name, f, opts, right, keep)
    assert validation._difference(left, right) <= LIMITS[name]
    for index in TAILS[name]:
        assert 0 <= left[index] <= 1
        assert math.isclose(left[index], right[index], abs_tol=0, rel_tol=TAIL_RTOL), (index, left, right)


def independent(name, f, opts):
    import numpy as np
    from scipy.stats import chi2, norm

    rows, _, variables = orient(f, opts)
    a = np.asarray(rows, dtype=np.float64)
    indices = np.where(np.isfinite(a).all(axis=1))[0].tolist()
    x = a[indices]
    n, p = x.shape
    x = x - x.mean(axis=0)
    u, s, _ = np.linalg.svd(x, full_matrices=False)
    if name == MAUCHLY:
        eigenvalues = s**2
        logw = float(np.log(eigenvalues / eigenvalues.mean()).sum())
        z = -(n-1-(2*p*p+p+2)/(6*p))*min(0., logw)
        rho = 1-(2*p*p+p+2)/(6*p*(n-1))
        w2 = (p+2)*(p-1)*(p-2)*(2*p**3+6*p*p+3*p+2)/(288*((n-1)*p*rho)**2)
        df = p*(p+1)//2-1
        tail = (1-w2)*chi2.sf(z, df)+w2*chi2.sf(z, df+4)
        values = [math.exp(logw), z, df, float(tail), p, n]
    else:
        d = (n-1)*(u @ u.T)
        b1, b2 = float((d**3).sum()/n**2), float(np.mean(np.diag(d)**2))
        df = p*(p+1)*(p+2)//6
        large = n*b1/6
        small = b1*(p+1)*(n+1)*(n+3)/(6*((n+1)*(p+1)-6))
        z = (b2-p*(p+2))*math.sqrt(n/(8*p*(p+2)))
        values = [b1, b2, large, small, float(chi2.sf(large, df)), float(chi2.sf(small, df)),
                  z, float(2*norm.sf(abs(z))), df, n, p]
    return target(name, f, opts, values, indices)


def direct(program, data):
    script = Path(__file__).with_name("multivariate_reference.R")

    def call(args, text):
        proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script), "--args", *args],
                              input=text, capture_output=True, text=True, timeout=120)
        assert not proc.returncode and not proc.stderr, proc.stderr
        return proc.stdout.splitlines()

    panels = {}
    for line in call(["data"], ""):
        name, *row = line.split("\t")
        panels.setdefault(name, []).append(list(map(float, row)))
    assert {name: len(rows) for name, rows in panels.items()} == dict(iris=150, first=50, middle=50, last=50, cars=32)
    lines = []
    for name, inputs in data.items():
        for panel, rows in panels.items():
            labels = ["mpg", "wt", "qsec", "drat"] if panel == "cars" else [
                "Sepal.Length", "Sepal.Width", "Petal.Length", "Petal.Width"]
            inputs["source_"+panel] = (table(rows, names=labels), {})
        for k, (f, opts) in inputs.items():
            rows, ids, names = orient(f, opts)
            lines.append("\t".join([name, k, str(len(ids)), str(len(names)),
                                   *["NA" if v is None else str(v) for r in rows for v in r]]))
    output = call([], "\n".join(lines)+"\n")
    version = output.pop(0).split("\t")
    results = {name: {} for name in data}
    for line in output:
        name, k, keep, *vals = line.split("\t")
        assert k not in results[name]
        results[name][k] = target(name, *data[name][k], list(map(float, vals)), [int(i)-1 for i in keep.split(",")])
    assert all(items.keys() == results[name].keys() for name, items in data.items())
    return version, results


def implementation(name):
    ns = {}
    exec(compile(lib.source(name), name, "exec"), ns)
    return ns["run"]


@pytest.mark.parametrize("name", lib.METHODS)
def test_independent_cases_and_invalid_inputs(name):
    pytest.importorskip("scipy")
    run = implementation(name)
    for k, f, opts in cases(name):
        before = deepcopy([f, opts])
        interpreter._validate_form(f)
        result = run({"form": f}, opts)
        assert [f, opts] == before
        interpreter._validate_form(result["form"])
        compare(name, result, independent(name, f, opts), f, opts)
    for key, bad, opts in negatives(name):
        with pytest.raises(ValueError):
            run({"form": bad}, opts)


def test_identity_scale_and_complete_rows():
    cube = [list(r) for r in product((-1, 1), repeat=3)]
    for name in lib.METHODS:
        run = implementation(name)
        base = run({"form": table(cube)}, {})
        shifted = table([[2**60+a, 2**70+b, 2**65+c] for a, b, c in cube])
        assert run({"form": shifted}, {}) == base
        scaled = run({"form": table([[2*a, b, c] for a, b, c in cube])}, {})
        if name == MAUCHLY:
            assert numbers(name, base) == [1, 0, 5, 1, 3, 8]
            assert numbers(name, scaled)[0] == 0.5
        else:
            assert base == scaled and numbers(name, base)[:2] == [0, 441/64]
            missing = run({"form": table([*cube, [None, 0, 1]])}, {})
            assert missing["form"] == base["form"] and missing["summary"]["dropped_ids"] == ["s009"]


@pytest.mark.skipif(not os.getenv("OPERONSI_MULTIVARIATE_R"), reason="Needs R stats and psych")
def test_direct_r():
    data = {name: {k: (f, opts) for k, f, opts in cases(name)} for name in lib.METHODS}
    version, records = direct(os.environ["OPERONSI_MULTIVARIATE_R"], data)
    assert version == ["4.3.3", "4.3.3", "2.6.9"]
    for name in lib.METHODS:
        run = implementation(name)
        for k, (f, opts) in data[name].items():
            compare(name, run({"form": f}, opts), records[name][k], f, opts)


def test_w_and_chi_square_resolution():
    run = implementation(MAUCHLY)
    cube = [list(r) for r in product((-1, 1), repeat=3)]
    for m in [2**85, 2**120, 2**180]:
        nearly = table([[a*m, b*(m+1), c*m] for a, b, c in cube])
        ans = run({"form": nearly}, {})["summary"]["statistics"]
        assert ans["W"] == 1 and ans["chi2"] > 0
        assert math.isclose(ans["chi2"]*m*m, (7-23/18)*4/3, rel_tol=1e-14)
    for m in (10**185, 10**250):
        below = table([[m*a, (m+1)*b, m*c] for a, b, c in cube])
        with pytest.raises(ValueError, match="below the finite output range"):
            run({"form": below}, {})
    with pytest.raises(ValueError, match="below the finite output range"):
        run({"form": table([[a, b, c*1e-180] for a, b, c in cube])}, {})


def test_wheel_integrity_and_reproducibility(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path / "other").read_bytes()
    seen = set()
    for meta, files in operators(wheel):
        name = meta["operator_id"].split(".")[-1]
        assert name not in seen
        seen.add(name)
        assert meta == lib.metadata(name) and files["operator.py"] == lib.source(name)
        assert sha256(files["validation.json"]).hexdigest() == lib.MEASUREMENTS[name]
        identity = meta["library_id"], meta["library_version"], meta["operator_id"]
        validation.check_files(identity, (meta, files["operator.py"].decode()), files)
        documentation.check(identity, meta, files["operator.md"].decode(), {})
        pending = {k: (f, p) for k, f, p in cases(name)}
        assert len(pending) == 64
        run = implementation(name)
        for comparison in json.loads(files["validation.json"])["cases"]:
            source = comparison["input"]
            f, opts = pending.pop(source["key"])
            assert f == source["form"] and opts == comparison["parameters"]
            out = run({"form": f}, opts)
            assert out == source["observed_outputs"]
            compare(name, out, source["reference_outputs"], f, opts)
            assert comparison["tolerance"] == LIMITS[name] and comparison["conclusion"] == "pass"
            assert source["tail_relative_limit"] == TAIL_RTOL
            assert comparison["expected"] == numbers(name, source["reference_outputs"])
            assert comparison["observed"] == numbers(name, out)
        assert not pending
    assert seen == lib.METHODS.keys()
