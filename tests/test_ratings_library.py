"""Counter-check nominal coefficients and Forms under docs/protocol/operator.md."""

from collections import defaultdict
from copy import deepcopy
from fractions import Fraction
from itertools import combinations
from pathlib import Path
import os
import random
import subprocess

import pytest

from operonsi.capsules import documentation, interpreter
from scripts import build_ratings_library as ratings


REFERENCE = Path(__file__).with_name("ratings_reference.R")
TOLERANCE = 1e-13
# irrCAC 1.4 rounds the raw-data estimate to five decimals. Its distribution
# function returns full precision and is compared separately.
RAW_TOLERANCE = 5.000001e-6


def example(rows, *, axes=("subject", "rater"), transposed=False):
    subject, rater = axes
    size, count = len(rows), len(rows[0])
    labels = {
        subject: {f"s{size - i}": i for i in reversed(range(size))},
        rater: {f"人{count - i}": i for i in reversed(range(count))},
    }
    return {
        "dims": [rater, subject] if transposed else [subject, rater],
        "labels": labels,
        "data": [list(row) for row in zip(*rows, strict=True)] if transposed else deepcopy(rows),
        "axis_info": {subject: ["site"], rater: ["team"]},
        "info": {"missing_code": None, "site": [i % 2 for i in range(size)], "team": ["A"] * count,
                 "encoders": {subject: {"site": {"east": 0, "west": 1}}}, "unrelated": "not a category"},
    }


def inputs():
    yield "balanced", [[1, 1], [0, 1], [1, 0], [0, 0]]
    yield "unanimous", [[1, 1, 1], [2, 2, 2], [2, 2, 2]]
    yield "disagree", [[1, 2], [2, 1]]
    yield "sparse", [[1, 1, None, None], [2, 1, 2, None], [2, 2, 1, 3]]
    yield "unequal", [[0, 0, None, None], [0, 1, 1, 1], [1, None, 1, 1]]
    yield "fractional", [[-2.5, 0.5, None], [-2.5, 0.5, -2.5], [0.5, 0.5, -2.5]]
    rng = random.Random(20270101)
    for j in range(60):
        n, r, categories = 3 + j % 13, 2 + j % 6, 2 + j % 7
        x = [[rng.randrange(categories) if k < 2 or rng.random() > 0.3 else None
              for k in range(r)] for _ in range(n)]
        x[0][:2] = [0, 1]
        yield f"seed_{j}", x


def reference(r_program, args=(), stdin=""):
    proc = subprocess.run([r_program, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", *args],
                          capture_output=True, text=True, input=stdin, timeout=120)
    if proc.returncode:
        raise RuntimeError(proc.stderr)
    return proc.stdout.splitlines()


def author_data(r_program):
    result = defaultdict(list)
    for line in reference(r_program, ["datasets"]):
        name, *row = line.split("\t")
        result[name].append([None if v == "NA" else int(v) for v in row])
    assert {k: (len(v), len(v[0])) for k, v in result.items()} == {
        "cac.raw4raters": (12, 4), "cac.raw5obser": (15, 5), "x.raw10x4": (10, 4),
    }
    return dict(result)


def complete_cases(datasets):
    for name, rows in datasets.items():
        valid = [row for row in rows if sum(x is not None for x in row) >= 2]
        yield name + ("_eligible" if len(valid) != len(rows) else ""), valid


def direct_estimates(r_program, fixtures):
    lines = []
    for key, rows in fixtures.items():
        fields = [key, str(len(rows)), str(len(rows[0]))]
        fields += ["NA" if v is None else str(v) for row in rows for v in row]
        lines.append("\t".join(fields) + "\n")
    version, *results = reference(r_program, stdin="".join(lines))
    r_version, package_version = version.strip().split("\t")
    values = {}
    for line in results:
        key, method, *numbers = line.split("\t")
        assert len(numbers) == 9 and (key, method) not in values
        values[key, method] = list(map(float, numbers))
    assert set(values) == {(key, method) for key in fixtures for method in ratings.METHODS}
    return r_version, package_version, values


def enumeration(rows, method):
    # Pair enumeration and subject-by-category marginals are independent of the operator.
    observed = [[x for x in row if x is not None] for row in rows]
    categories = {x for row in observed for x in row}
    pair_rates = []
    for row in observed:
        pairs = list(combinations(row, 2))
        pair_rates.append(Fraction(sum(x == y for x, y in pairs), len(pairs)))
    pa = sum(pair_rates) / len(rows)
    k = len(categories)
    pe = Fraction(1, k)
    if method == "gwet_ac1":
        p = [sum(Fraction(row.count(x), len(row)) for row in observed) / len(rows) for x in categories]
        pe = (1 - sum(v * v for v in p)) / (k - 1)
    return [float((pa - pe) / (1 - pe)), float(pa), float(pe), len(rows), len(rows[0]), k]


def expected(method, values):
    names = ["ac1" if method == "gwet_ac1" else method, "pa", "pe", "n_subjects", "n_raters", "n_categories"]
    return {
        "form": {"dims": ["metric", "statistic"],
                 "labels": {"metric": {method: 0}, "statistic": {v: i for i, v in enumerate(names)}},
                 "axis_info": {}, "info": {"missing_code": None}, "data": [values]},
        "summary": {**dict(zip([method, *names[1:]], values, strict=True)), "weights": "unweighted"},
    }


def rejected():
    base = example([[1, 2, 1], [0, 1, 1]])
    yield "one_subject", example([[1, 2]]), {}
    yield "one_rater", example([[1], [2]]), {}
    yield "one_category", example([[1, 1], [1, 1]]), {}
    yield "one_rating", example([[1, None], [1, 2]]), {}
    yield "no_rating", example([[None, None], [1, 2]]), {}
    yield "ragged", {**base, "data": [[1], [1, 0, 1]]}, {}
    yield "bool", example([[True, 0], [1, 2]]), {}
    yield "repeat_position", {**base, "labels": {**base["labels"], "subject": {"a": 0, "b": 0}}}, {}
    yield "blank_name", {**base, "labels": {**base["labels"], "subject": {" ": 0, "b": 1}}}, {}
    yield "misaligned", {**base, "info": {**base["info"], "team": ["A"]}}, {}
    yield "wrong_axis", {**base, "axis_info": {"item": ["site"]}}, {}
    yield "repeated_binding", {**base, "axis_info": {"subject": ["site", "site"]}}, {}
    yield "reserved", {**base, "axis_info": {"subject": ["representation"]},
                       "info": {"missing_code": None, "representation": ["A", "B"]}}, {}
    yield "unknown_missing", {**base, "info": {"team": ["a"] * 3, "site": [0, 1]}}, {}
    for name, change in (
        ("rescaled", {"representation": " scaled "}), ("ranked", {"representation": "rank"}),
        ("sentinel", {"missing_code": -1}), ("transformed", {"transform": "scaled"}),
        ("stale_rank", {"method": "min"}), ("invalid_scale", {"representation": ""}),
        ("unknown_target", {"encoders": {"subject": {"unbound": {"a": 1}}}}),
        ("mixed_codes", {"encoders": {"rater": {"人1": {"yes": 1, "no": 0}}}}),
        ("duplicate_code", {"encoders": {"subject": {"site": {"A": 0, "B": 0}}}}),
    ):
        yield name, {**base, "info": {**base["info"], **change}}, {}
    for name, options in (
        ("identical_axes", {"subject_dim": "rater"}), ("absent_axis", {"rater_dim": "voter"}),
        ("bad_type", {"subject_dim": 1}), ("legacy_output", {"output": "result"}),
    ):
        yield name, base, options


@pytest.fixture(params=ratings.METHODS)
def operator(request):
    method = request.param
    code = ratings.source(method)
    meta = ratings.metadata(method)
    key = (meta["library_id"], meta["library_version"], meta["operator_id"])
    documentation.check(key, meta, ratings.description(method, meta), {})
    namespace = {}
    exec(compile(code, method, "exec"), namespace)
    return method, namespace["run"]


def test_unweighted_agreement(operator):
    method, run = operator
    for key, rows in inputs():
        target = expected(method, enumeration(rows, method))
        for axes, transpose in [(("subject", "rater"), False), (("sample", "feature"), True)]:
            form = example(rows, axes=axes, transposed=transpose)
            before = deepcopy(form)
            params = {} if not transpose else dict(subject_dim=axes[0], rater_dim=axes[1])
            actual = run({"form": form}, params)
            assert before == form and actual == target, key
            interpreter._validate_form(actual["form"])


def test_category_codes_do_not_collapse(operator):
    method, run = operator
    for a, b in ((2**53, 2**53 + 1), (0.0, 5e-324), (-1e300, 1e300)):
        rows = [[a, b, a], [b, b, None]]
        assert run({"form": example(rows)}, {}) == expected(method, enumeration(rows, method))


def test_invalid_ratings(operator):
    _, run = operator
    for name, form, opts in rejected():
        with pytest.raises(ValueError):
            run({"form": form}, opts)
    for bad in [float("inf"), float("nan"), -float("inf")]:
        with pytest.raises(ValueError, match="finite"):
            run({"form": example([[1, 0], [1, bad]])}, {})


@pytest.mark.skipif(not os.getenv("OPERONSI_IRRCAC_R"), reason="Requires R with irrCAC")
def test_author_reference(operator):
    method, run = operator
    program = os.environ["OPERONSI_IRRCAC_R"]
    datasets = author_data(program)
    fixtures = dict([*inputs(), *complete_cases(datasets)])
    _, _, estimates = direct_estimates(program, fixtures)
    for name, rows in fixtures.items():
        vals = run({"form": example(rows)}, {})["form"]["data"][0]
        direct = estimates[name, method]
        assert vals == pytest.approx(direct[:6], abs=TOLERANCE, rel=0), name
        assert vals[0] == pytest.approx(direct[6], abs=RAW_TOLERANCE, rel=0), name
        assert vals[1:3] == pytest.approx(direct[7:], abs=TOLERANCE, rel=0), name
    with pytest.raises(ValueError, match="Each subject"):
        run({"form": example(datasets["cac.raw4raters"])}, {})
