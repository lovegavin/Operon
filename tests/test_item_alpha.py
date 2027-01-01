"""Score and metadata checks under docs/protocol/operator.md."""

from copy import deepcopy
from itertools import combinations
from pathlib import Path
import json
import math
import os
import random
import subprocess

import pytest

from operonsi.capsules import documentation, interpreter
from scripts import build_item_analysis_library as library


TOLERANCE = 1e-12
NAMES = ["raw_alpha", "std_alpha", "average_r", "n_items", "n_subjects"]


def form(rows, axes=("sample", "item"), transpose=False, names=None):
    first, second = axes
    n, k = len(rows), len(rows[0])
    if names is None:
        names = [f"项目{i + 1}" for i in range(k)]
    subjects = [f"s{n - i}" for i in range(n)]
    return dict(
        dims=list(reversed(axes)) if transpose else list(axes),
        labels={first: {subjects[i]: i for i in reversed(range(n))},
                second: {names[i]: i for i in reversed(range(k))}},
        data=[list(col) for col in zip(*rows, strict=True)] if transpose else deepcopy(rows),
        axis_info={first: ["panel"], second: ["domain"]},
        info={"missing_code": None, "panel": [i % 2 for i in range(n)], "domain": ["Q"] * k,
              "encoders": {first: {"panel": {"north": 0, "south": 1}}}, "unused": "unchanged"})


def axes(f, options):
    subject = options.get("sample_dim", "sample")
    item = options.get("feature_dim", "item")
    names = sorted(f["labels"][item], key=f["labels"][item].get)
    ids = sorted(f["labels"][subject], key=f["labels"][subject].get)
    selected = json.loads(options.get("items", "[]")) or names
    idx = [names.index(x) for x in selected]
    data = f["data"] if f["dims"][0] == subject else list(zip(*f["data"], strict=True))
    return data, ids, idx, selected


def target(f, options, values, retained):
    _, ids, _, items = axes(f, options)
    return dict(
        form=dict(data=[[v] for v in values], dims=["statistic", "value"], info={"missing_code": None},
                  axis_info={}, labels={"statistic": dict(zip(NAMES, range(5), strict=True)), "value": {"value": 0}}),
        summary=dict(zip(NAMES, values, strict=True), method="cronbach_alpha", items=items,
                     retained_ids=[ids[i] for i in retained], dropped=len(ids) - len(retained)))


def analytic(f, options):
    # An independent pairwise calculation on the complete submatrix.
    from statistics import correlation, variance

    data, _, idx, _ = axes(f, options)
    keep = [i for i, r in enumerate(data) if all(r[j] is not None for j in idx)]
    rows = [[data[i][j] for j in idx] for i in keep]
    cols = list(zip(*rows, strict=True))
    k = len(idx)
    correlations = [correlation(a, b) for a, b in combinations(cols, 2)]
    mean = math.fsum(correlations) / len(correlations)
    raw = k / (k - 1) * (1 - math.fsum(map(variance, cols)) / variance([sum(r) for r in rows]))
    return target(f, options, [raw, k * mean / (1 + (k - 1) * mean), mean, k, len(keep)], keep)


def compare(actual, expected):
    reference = deepcopy(expected)
    for key, cell in zip(NAMES[:3], reference["form"]["data"][:3], strict=True):
        assert actual["summary"][key] == pytest.approx(cell[0], rel=0, abs=TOLERANCE)
        cell[0] = reference["summary"][key] = actual["summary"][key]
    assert actual == reference


def cases():
    rows = [[1, 2, 3], [2, 4, None], [4, 5, 4], [3, 3, 1], [None, 4, 5], [7, 9, 5], [6, 8, 9]]
    yield "listwise", form(rows), {}
    names = ["first", "A,2", 'B"3']
    yield "selected", form(rows, names=names), {"items": json.dumps([names[1], names[0]])}
    yield "negative", form([[1, 6], [3, 5], [1, 3], [4, 1], [4, 4], [6, 3], [3, 4]]), {"items": "[]"}
    rng = random.Random(20270101)
    for i in range(48):
        n, k = 15 + i % 16, 2 + i % 6
        x = []
        for j in range(n):
            u = rng.randrange(-9, 10)
            x.append([None if j > 10 and rng.random() < 0.17 else
                      (u * (c + 1) + rng.randrange(-14, 15)) / (1 + (c % 3)) for c in range(k)])
        labels = [f"q{j+1}" for j in range(k)]
        opts = {} if i % 3 else {"items": json.dumps(labels[::-1][:max(2, k - 1)])}
        yield f"sample_{i}", form(x, names=labels), opts


def direct(r_program, data):
    script = Path(__file__).with_name("item_alpha_reference.R")

    def call(args, stdin):
        result = subprocess.run([r_program, "--vanilla", "--slave", "-f", str(script), "--args", *args],
                                input=stdin, text=True, capture_output=True, timeout=120)
        if result.returncode:
            raise RuntimeError(result.stderr)
        return result.stdout.splitlines(), result.stderr

    extra = {group: [] for group in "ANC"}
    for line in call(["data"], "")[0]:
        key, *nums = line.split("\t")
        extra[key].append([int(v) if v != "NA" else None for v in nums])
    for group, rows in extra.items():
        assert len(rows) == 72
        data["bfi_" + group] = form(rows, names=[group + str(i) for i in range(1, 6)]), {}
    lines = []
    for label, (f, opts) in data.items():
        rows, ids, idx, _ = axes(f, opts)
        fields = [label, str(len(ids)), str(len(rows[0])), ",".join(str(i + 1) for i in idx)]
        lines.append("\t".join(fields + ["NA" if x is None else str(x) for row in rows for x in row]))
    records, messages = call([], "\n".join(lines) + "\n")
    version = records.pop(0).strip().split("\t")
    results = {}
    for record in records:
        name, kept, *numbers = record.split("\t")
        assert name not in results and len(numbers) == 5
        values = [*map(float, numbers[:3]), *map(int, numbers[3:])]
        results[name] = target(*data[name], values, [int(i) - 1 for i in kept.split(",")])
    assert results.keys() == data.keys()
    return version, results, messages


def negatives():
    rows = [[1, 2, 1], [2, 3, 4], [3, 7, 1], [6, 7, 0]]
    f = form(rows)
    for name, x in [
        ("one_item", [[1], [2], [3]]), ("few_complete", [[1, 2], [2, 4], [3, None]]),
        ("constant", [[1, 3], [1, 4], [1, 6]]), ("constant_total", [[0, 3], [1, 2], [3, 0]]),
        ("standardized_constant", [[0, 6], [1, 4], [3, 0]]), ("boolean", [[True, 3], [2, 4], [3, 6]]),
        ("string", [["1", 3], [2, 4], [3, 6]]),
    ]:
        yield name, form(x), {}
    yield "ragged", {**f, "data": [*rows[:3], [2, 3]]}, {}
    yield "dimensions", {**f, "dims": ["sample", "item", "other"]}, {}
    yield "duplicate", {**f, "labels": {**f["labels"], "item": {"a": 0, "b": 1, "c": 1}}}, {}
    yield "blank", {**f, "labels": {**f["labels"], "item": {"": 0, "b": 1, "c": 2}}}, {}
    yield "annotation", {**f, "axis_info": {"item": ["missing"]}}, {}
    yield "axis_conflict", {**f, "axis_info": {"item": ["method"]},
                            "info": {"missing_code": None, "method": ["A", "B", "C"]}}, {}
    yield "marker_absent", {**f, "info": {k: v for k, v in f["info"].items() if k != "missing_code"}}, {}
    for name, update in [
        ("marker", {"missing_code": -1}), ("legacy_method", {"method": "cronbach_alpha"}),
        ("bad_rank", {"transform": "rank", "method": "dense"}),
        ("limits", {"transform": "winsorize", "lower": 60, "upper": 60}),
        ("empty_scale", {"representation": ""}), ("wrong_length", {"panel": [1, 2]}),
        ("dangling_encoding", {"encoders": {"sample": {"ghost": {"a": 0}}}}),
        ("encoded_scores", {"encoders": {"item": {"项目1": {"blue": 0, "green": 1}}}}),
    ]:
        yield name, {**f, "info": {**f["info"], **update}}, {}
    for name, value in [
        ("identical_axes", {"feature_dim": "sample"}), ("no_axis", {"sample_dim": "absent"}),
        ("non_string", {"items": ["项目1", "项目2"]}), ("scalar", {"items": "1"}),
        ("bad_json", {"items": "[no]"}), ("unknown", {"items": '["项目1","absent"]'}),
        ("single", {"items": '["项目2"]'}), ("repeated", {"items": '["项目1","项目1"]'}),
        ("old_output", {"output": "score"}),
    ]:
        yield name, f, value


def implementation():
    ns = {}
    exec(compile(library.source(), library.NAME, "exec"), ns)
    return ns["run"]


def test_form_outputs_and_failures():
    run = implementation()
    meta = library.metadata()
    documentation.check(library.KEY, meta, library.describe(meta), {})
    for _, f, params in cases():
        before = deepcopy((f, params))
        result = run({"form": f}, params)
        assert before == (f, params)
        interpreter._validate_form(result["form"])
        compare(result, analytic(f, params))
        rotated = {**f, "dims": f["dims"][::-1], "data": list(map(list, zip(*f["data"], strict=True)))}
        assert run({"form": rotated}, params) == result
    for name, f, params in negatives():
        with pytest.raises(ValueError):
            run({"form": f}, params)
    for x in (float("inf"), float("-inf"), float("nan")):
        with pytest.raises(ValueError, match="finite"):
            run({"form": form([[1, 2], [2, 3], [3, x]])}, {})


def test_scale_and_translation_limits():
    run = implementation()
    rows = [[1, 5], [3, 4], [5, 9], [7, 6]]
    control = run({"form": form(rows)}, {})
    for shift, scale in [(2**60, 1), (0, 5e-324), (0, 2.0**1018), (0, -8)]:
        assert run({"form": form([[shift + scale * v for v in r] for r in rows])}, {}) == control


@pytest.mark.skipif(not os.getenv("OPERONSI_PSYCH_R"), reason="Requires R with psych")
def test_direct_psych_reference():
    run = implementation()
    data = {k: (f, opts) for k, f, opts in cases()}
    _, results, _ = direct(os.environ["OPERONSI_PSYCH_R"], data)
    for k, (f, opts) in data.items():
        compare(run({"form": f}, opts), results[k])


def test_bound_item_measurements(tmp_path):
    from operonsi.capsules import validation
    from operonsi.libraries.package import read_library_wheel

    wheel = library.build(tmp_path / "release")
    assert wheel.read_bytes() == library.build(tmp_path / "rebuilt").read_bytes()
    pkg = read_library_wheel(wheel)
    assert pkg["manifest"]["library"] == library.LIBRARY
    assert set(pkg["files"]) == {"LICENSE", "NOTICE"} | {
        library.NAME + "/" + f for f in (*validation.REQUIRED, "operator.py")
    }
    parts = {k.split("/")[1]: v for k, v in pkg["files"].items() if "/" in k}
    assert parts["operator.py"] == library.source()
    validation.check_files(library.KEY, (library.metadata(), library.source().decode()), parts)
    rows = json.loads(parts["validation.json"])["cases"]
    assert len(rows) == len(list(cases())) == 51
    reference_inputs = {validation.canonical([f, opts]) for _, f, opts in cases()}
    for row in rows:
        site = row["input"]
        reference_inputs.remove(validation.canonical([site["form"], row["parameters"]]))
        assert row["metric"] == "max_abs" and row["tolerance"] == TOLERANCE
        assert row["conclusion"] == "pass"
        assert [r[0] for r in site["observed_form"]["data"]] == row["observed"]
        assert [r[0] for r in site["expected_form"]["data"]] == row["expected"]
        actual = {"summary": site["observed_summary"], "form": site["observed_form"]}
        compare(actual, analytic(site["form"], row["parameters"]))
        compare(actual, {"summary": site["expected_summary"], "form": site["expected_form"]})
        assert site["retained"] == actual["summary"]["retained_ids"]
        assert site["selected"] == actual["summary"]["items"]
    assert not reference_inputs


def test_named_axes_missing_excluded_items_and_rank_properties():
    run = implementation()
    rows = [[1, 1, None], [2, 3, None], [3, None, 10], [4, 2, 0], [5, 4, None]]
    opts = {"sample_dim": "person", "feature_dim": "question",
            "items": json.dumps(["q 2", "q,1"])}
    for transposed in (True, False):
        f = form(rows, ("person", "question"), transpose=transposed, names=["q,1", "q 2", "skip"])
        f["info"].update(transform="rank", method="average", normal_score=False, representation="rank")
        before = deepcopy(f)
        actual = run({"form": f}, opts)
        compare(actual, analytic(f, opts))
        assert actual["summary"]["retained_ids"] == ["s5", "s4", "s2", "s1"]
        assert actual["summary"]["items"] == ["q 2", "q,1"]
        assert actual["form"]["info"] == {"missing_code": None}
        assert f == before


def test_complete_small_binary_panels():
    from itertools import product

    run = implementation()
    valid = 0
    for cells in product((0, 1, None), repeat=8):
        rows = [list(cells[i:i + 2]) for i in range(0, 8, 2)]
        kept = [pair for pair in rows if None not in pair]
        f = form(rows)
        if (len(kept) < 3 or any(len(set(col)) < 2 for col in zip(*kept, strict=True))
                or len({sum(r) for r in kept}) < 2):
            with pytest.raises(ValueError):
                run({"form": f}, {})
        else:
            compare(run({"form": f}, {}), analytic(f, {}))
            valid += 1
    assert valid == 182 + 30 * 4 * 5  # All complete, or one missing pair among four subjects.
