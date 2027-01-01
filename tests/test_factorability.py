"""Sampling adequacy and identity correlation tests under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
import subprocess

import pytest

from operonsi.capsules import interpreter, validation, documentation
from scripts import build_factorability_library as lib
from scripts.verify_operator_assets import operators

KMO = "kmo_test"
BARTLETT = "bartlett_sphericity"
LIMITS = {KMO: 1e-12, BARTLETT: 2e-10}
TAIL_RTOL = 1e-9


def table(rows, axes=("sample", "feature"), transpose=False, names=None):
    n, p = len(rows), len(rows[0])
    a, b = axes
    labels = names or [f"变量{i+1}" for i in range(p)]
    return dict(dims=list(axes[::-1] if transpose else axes),
                labels={a: {f"s{i+1:03d}": i for i in reversed(range(n))},
                        b: {labels[i]: i for i in reversed(range(p))}},
                data=[list(col) for col in zip(*rows, strict=True)] if transpose else deepcopy(rows),
                info={"missing_code": None, "unit": ["score"]*p, "panel": [i % 2 for i in range(n)],
                      "encoders": {a: {"panel": {"first": 0, "second": 1}}}, "other": 17},
                axis_info={a: ["panel"], b: ["unit"]})


def orient(f, params):
    a, b = params.get("sample_dim", "sample"), params.get("feature_dim", "feature")
    ids, names = (sorted(f["labels"][k], key=f["labels"][k].get) for k in (a, b))
    rows = f["data"] if f["dims"][0] == a else [list(t) for t in zip(*f["data"], strict=True)]
    return rows, ids, names


def cases():
    rows = [[1, 2, 3], [2, 4, None], [4, 5, 4], [3, 3, 1], [None, 4, 5], [7, 9, 5], [6, 8, 9]]
    yield "listwise", table(rows), {}
    yield "transpose", table(rows, transpose=True), {}
    yield "small", table([[0, 1], [2, -1], [1, -1]]), {}
    yield "escaped", table(rows, ("id", "question"), True, ["A,2", 'B"3', "X\t4"]), dict(
        sample_dim="id", feature_dim="question")
    yield "scale", table([[x*1e-90, y*1e90, z] for x, y, z in rows if None not in (x, y, z)]), {}
    yield "reordered", table([r[::-1] for r in rows[::-1]], names=["z", "y", "x"]), {}
    f = table(rows)
    f["info"].update(representation="scaled", transform="zscore")
    yield "properties", f, {}
    for i in range(4):
        count = 96 * (i+1)
        panel = [[(j % 7) - 3, (j % 7) - 3 + (j % 5) - 2, j % 3 + (j % 7) - 3]
                 for j in range(count)]
        yield f"tail_{i}", table(panel, transpose=i % 2 == 1), {}
    values = [[4, 7, 3], [9, 0, 2], [2, 8, 3], [6, 4, 5], [3, 9, 7], [4, 3, 9]]
    ranked = table([[3.5, 4, 2.5], [6, 1, 1], [1, 5, 2.5], [5, 3, 4], [2, 6, 5], [3.5, 2, 6]])
    ranked["info"].update(transform="rank", method="average", normal_score=False)
    yield "ranked", ranked, {}
    # Linear sample quantiles at 20 and 80 percent for six ordered observations.
    limits = [(sorted(col)[1], sorted(col)[4]) for col in zip(*values, strict=True)]
    clipped = table([[max(lo, min(hi, value)) for value, (lo, hi) in zip(row, limits, strict=True)]
                     for row in values])
    clipped["info"].update(transform="winsorize", lower=20, upper=80)
    yield "winsorized", clipped, {}
    rng = random.Random(20270102)
    for i in range(48):
        n, p = 20 + i % 17, 2 + i % 8
        sample = []
        for j in range(n):
            g = rng.randrange(-15, 16)
            sample.append([None if j > 12 and rng.random() < 0.12 else
                           ((-1)**k*g*(k % 4 + 1) + rng.randrange(-23, 24)) / (k % 3 + 1) for k in range(p)])
        axes = ("subject", "item") if i % 3 == 0 else ("sample", "feature")
        opts = dict(sample_dim=axes[0], feature_dim=axes[1]) if i % 3 == 0 else {}
        yield f"panel_{i}", table(sample, axes, i % 2 == 1), opts


def negatives(name):
    x = [[1, 4, 7], [2, 3, 8], [2, 5, 0], [7, 0, 2], [1, 5, 2]]
    f = table(x)
    for key, rows in [
        ("one", [[0], [1], [4]]), ("few", x[:3]), ("incomplete", [[1, 2], [3, None], [4, 9]]),
        ("constant", [[1, 2], [2, 2], [3, 2]]), ("all_null", [[1, None], [2, None], [3, None]]),
        ("duplicate_columns", [[1, 1], [3, 3], [5, 5]]),
        ("linear_dependence", [[a, b, a+b] for a, b, _ in x]),
        ("boolean", [[True, 4, 2], *x[1:]]), ("str", [["8", 1, 5], *x[1:]]),
        ("invalid_dropped", [[None, [], 2], *x[1:]]),
    ]:
        yield key, table(rows), {}
    if name == KMO:
        yield "identity", table([[-1, -1], [1, -1], [-1, 1], [1, 1]]), {}
        yield "one_orthogonal", table([[-1, -1, 0], [1, -1, -1], [-1, 1, 0], [1, 1, 1]]), {}
    for key, value in [("ragged", [*x, [1, 2]]), ("empty", []), ("no_cells", [[]])]:
        yield key, {**f, "data": value}, {}
    for key, dims in [("same", ["sample", "sample"]), ("extra", ["sample", "feature", "a"]), ("short", ["sample"])]:
        yield key, {**f, "dims": dims}, {}
    for key, labels in [("duplicate", {"a": 0, "b": 0, "c": 1}), ("blank", {"": 0, "b": 1, "c": 2}),
                        ("gap", {"a": 0, "b": 1, "c": 3}), ("wrong_type", {"a": False, "b": 1, "c": 2})]:
        yield key, {**f, "labels": {**f["labels"], "feature": labels}}, {}
    for key, axes in [("absent", {"feature": ["no"]}), ("twice", {"sample": ["panel", "panel"]}),
                      ("conflict", {"feature": ["missing_code"]}), ("axis", {"other": []})]:
        yield key, {**f, "axis_info": axes}, {}
    yield "missing_marker", {**f, "info": {}}, {}
    for key, changes in [
        ("marker", dict(missing_code=0)), ("unit", dict(unit=["x"])), ("coded", dict(encoders={"feature": {"变量1": {"a": 1}}})),
        ("invalid_map", dict(encoders={"sample": {"panel": {"A": 1, "B": 1}}})),
        ("sequence", dict(alphabet="abcd")), ("chromosomes", dict(ploidy=2)),
        ("representation", dict(representation="")), ("rank", dict(transform="rank")),
        ("percentiles", dict(transform="winsorize", lower=70, upper=60)), ("stray", dict(method="dense")),
    ]:
        yield key, {**f, "info": {**f["info"], **changes}}, {}
    for key, opts in [("params", {"output": "file"}), ("unbound", {"sample_dim": "a"}),
                      ("same_axes", {"sample_dim": "feature"}), ("type", {"feature_dim": 1})]:
        yield key, f, opts


def target(name, f, options, values, keep):
    rows, ids, names = orient(f, options)
    n, p = len(keep), len(names)
    meta = dict(method=name, retained_ids=[ids[i] for i in keep], dropped=len(rows)-n,
                variables=names, n_subjects=n, n_variables=p)
    if name == KMO:
        labels = ["MSA_overall"] + ["MSA:"+x for x in names]
        meta.update(msa_overall=values[0], msa=dict(zip(names, values[1:], strict=True)))
        cells = values
    else:
        labels = ["chisq", "df", "p", "n", "n_variables"]
        cells = [values[0], int(values[1]), values[2], int(values[3]), int(values[4])]
        assert cells[1] == p*(p-1)//2 and cells[3:] == [n, p]
        meta.update(dict(zip(labels, cells, strict=True)), log_determinant=values[5])
    return dict(form=dict(dims=["statistic", "value"], labels={"statistic": dict(zip(labels, range(len(labels)))),
                     "value": {"value": 0}}, info={"missing_code": None}, axis_info={}, data=[[x] for x in cells]),
                summary=meta)


def numbers(name, result):
    cells = [row[0] for row in result["form"]["data"]]
    return cells if name == KMO else cells + [result["summary"]["log_determinant"]]


def compare(name, actual, expected, f, opts):
    matrix, ids, _ = orient(f, opts)
    keep = [i for i, row in enumerate(matrix) if None not in row]
    assert actual["summary"]["retained_ids"] == expected["summary"]["retained_ids"] == [ids[i] for i in keep]
    left, right = numbers(name, actual), numbers(name, expected)
    assert actual == target(name, f, opts, left, keep)
    assert expected == target(name, f, opts, right, keep)
    assert validation._difference(left, right) <= LIMITS[name]
    if name == BARTLETT:
        assert math.isclose(left[2], right[2], abs_tol=0, rel_tol=TAIL_RTOL)
    else:
        assert all(0 <= v <= 1 for v in left)


def direct(program, data):
    script = Path(__file__).with_name("factorability_reference.R")

    def call(args, records):
        proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script), "--args", *args],
                              input=records, text=True, capture_output=True, timeout=90)
        assert not proc.returncode and not proc.stderr, proc.stderr
        return proc.stdout.splitlines()

    extra = {k: [] for k in "ACENO"}
    for line in call(["data"], ""):
        group, *row = line.split("\t")
        extra[group].append([None if x == "NA" else int(x) for x in row])
    for group, rows in extra.items():
        assert len(rows) == 96 and all(len(r) == 5 for r in rows)
        data["bfi_"+group] = table(rows, names=[group+str(i+1) for i in range(5)]), {}
    lines = []
    for key, (f, opts) in data.items():
        raw, ids, names = orient(f, opts)
        fields = [key, str(len(ids)), str(len(names))]
        lines.append("\t".join(fields + ["NA" if v is None else str(v) for r in raw for v in r]))
    records = call([], "\n".join(lines)+"\n")
    version = records.pop(0).strip().split("\t")
    results = {}
    for line in records:
        key, kept, *nums = line.split("\t")
        indices = [int(i)-1 for i in kept.split(",")]
        vals = list(map(float, nums))
        assert key not in results
        results[key] = {name: target(name, *data[key], values, indices)
                        for name, values in [(KMO, vals[:-6]), (BARTLETT, vals[-6:])]}
    assert data.keys() == results.keys()
    return version, results


def independent(name, f, opts):
    import numpy as np
    from scipy.stats import chi2

    rows, _, names = orient(f, opts)
    matrix = np.asarray(rows, dtype=np.float64)
    indices = np.where(np.isfinite(matrix).all(axis=1))[0].tolist()
    n, p = len(indices), len(names)
    z = matrix[indices]
    z = (z-z.mean(axis=0))/z.std(axis=0)
    r = (z.T @ z)/n
    if name == KMO:
        # Partial correlations from residuals, without using an inverse correlation matrix.
        a, b = np.zeros(p), np.zeros(p)
        for i in range(p):
            for j in range(i+1, p):
                others = np.delete(z, [i, j], axis=1)
                pair = z[:, [i, j]]
                residual = pair - others @ np.linalg.lstsq(others, pair, rcond=None)[0] if p > 2 else pair
                a[[i, j]] += r[i, j]**2
                b[[i, j]] += np.corrcoef(residual.T)[0, 1]**2
        values = [float(a.sum()/(a+b).sum()), *(a/(a+b)).tolist()]
    else:
        logdet = float(np.log(np.linalg.eigvalsh(r)).sum())
        stat = -(n-1-(2*p+5)/6)*logdet
        df = p*(p-1)//2
        values = [stat, df, float(chi2.sf(stat, df)), n, p, logdet]
    return target(name, f, opts, values, indices)


def implementation(name):
    ns = {}
    exec(compile(lib.source(name), name, "exec"), ns)
    return ns["run"]


@pytest.mark.parametrize("name", lib.METHODS)
def test_scores_and_rejected_inputs(name):
    pytest.importorskip("scipy")
    run = implementation(name)
    for _, f, opts in cases():
        interpreter._validate_form(f)
        before = deepcopy([f, opts])
        result = run(dict(form=f), opts)
        assert [f, opts] == before
        interpreter._validate_form(result["form"])
        compare(name, result, independent(name, f, opts), f, opts)
    for _, f, opts in negatives(name):
        with pytest.raises(ValueError):
            run(dict(form=f), opts)
    for bad in [math.inf, -math.inf, math.nan, 10**309]:
        with pytest.raises(ValueError):
            run(dict(form=table([[1, 2], [3, 4], [bad, 2]])), {})
    for bad in [{}, {"form": {}, "unknown": 0}]:
        with pytest.raises(ValueError):
            run(bad, {})


def test_near_identity_and_near_collinearity():
    # These perturbations require more precision than an inverse rounded to binary64.
    m = 10**32
    almost_orthogonal = table([[-m, -1], [m, -1], [-m, 1], [m+1, 1]])
    result = implementation(BARTLETT)({"form": almost_orthogonal}, {})
    assert 0 < result["summary"]["chisq"] < 1e-60
    assert result["summary"]["log_determinant"] < 0
    close = table([[1, 1], [2, 2], [3, 3], [4, 4+2**-46]])
    answer = implementation(BARTLETT)({"form": close}, {})
    assert math.isfinite(answer["summary"]["log_determinant"]) and answer["summary"]["chisq"] > 50
    assert numbers(KMO, implementation(KMO)({"form": close}, {})) == [0.5]*3
    with pytest.raises(ValueError, match="below the finite output range"):
        implementation(BARTLETT)({"form": table([[-10**250, -1], [10**250, -1], [-10**250, 1], [10**250+1, 1]])}, {})


def test_identity_and_exact_integer_centering():
    identity = table([[-1, -1], [1, -1], [-1, 1], [1, 1]])
    assert numbers(BARTLETT, implementation(BARTLETT)(dict(form=identity), {})) == [0, 1, 1, 4, 2, 0]
    shifted = [[2**60+i, x] for i, x in enumerate([2, 3, 5, 9, 7])]
    for name in lib.METHODS:
        run = implementation(name)
        assert run(dict(form=table(shifted)), {}) == run(dict(form=table([[i-2**60, x] for i, x in shifted])), {})


@pytest.mark.skipif(not os.environ.get("OPERONSI_FACTOR_R"), reason="Needs R with psych")
def test_psych_and_sample_panels():
    data = {k: (f, opts) for k, f, opts in cases()}
    version, records = direct(os.environ["OPERONSI_FACTOR_R"], data)
    assert len(version) == 2 and len(records) == 66
    for name in lib.METHODS:
        run = implementation(name)
        for key, (f, opts) in data.items():
            compare(name, run(dict(form=f), opts), records[key][name], f, opts)


def test_bindings_and_scientific_evidence(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path / "second").read_bytes()
    saved = {k: (f, opts) for k, f, opts in cases()}
    seen = set()
    for meta, files in operators(wheel):
        name = meta["operator_id"].split(".")[-1]
        assert meta == lib.metadata(name) and files["operator.py"] == lib.source(name)
        assert sha256(files["validation.json"]).hexdigest() == lib.MEASUREMENTS[name]
        key = meta["library_id"], meta["library_version"], meta["operator_id"]
        documentation.check(key, meta, files["operator.md"].decode(), {})
        validation.check_files(key, (meta, files["operator.py"].decode()), files)
        frozen = json.loads(files["validation.json"])["cases"]
        assert len(frozen) == len(saved) == 61 and {r["input"]["key"] for r in frozen} == saved.keys()
        run = implementation(name)
        for row in frozen:
            req = row["input"]
            f, opts = saved[req["key"]]
            assert req["form"] == f and row["parameters"] == opts
            expected, observed = req["reference_outputs"], req["observed_outputs"]
            assert observed == run({"form": f}, opts)
            assert row["expected"] == numbers(name, expected) and row["observed"] == numbers(name, observed)
            compare(name, observed, expected, f, opts)
            assert row["conclusion"] == "pass" and row["tolerance"] == LIMITS[name]
        seen.add(name)
    assert seen == set(lib.METHODS)
