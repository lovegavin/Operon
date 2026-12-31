"""Direct numerical checks of original classes. See docs/protocol/operator.md for release evidence."""

from copy import deepcopy
from hashlib import sha256
from importlib import import_module
import inspect
import json
import math
from pathlib import Path
from statistics import variance

import pytest

from scripts.build_official_library import SEED
from test_seed_observation_statistics import ROOT, _Context


# Exact source entry, number of groups, external call, output order.
CASES = {
    "shapiro": ("ShapiroStep", 1, "shapiro", "W P"),
    "normaltest": ("NormaltestStep", 1, "normaltest", "K2 P"),
    "jarque_bera": ("JarqueBeraStep", 1, "jarque_bera", "JB P"),
    "ttest_one_sample": ("TTestOneSampleStep", 1, "ttest_1samp", "T P"),
    "anova": ("AnovaStep", 3, "f_oneway", "F P"),
    "bartlett": ("BartlettStep", 3, "bartlett", "T P"),
    "friedman": ("FriedmanStep", 3, "friedmanchisquare", "chi2 P"),
    "fligner_kruskal": ("FlignerKruskalStep", 3, "fligner", "W P"),
    "kruskal": ("KruskalStep", 3, "kruskal", "H P"),
    "levene": ("LeveneStep", 3, "levene", "W P"),
    "welch_anova": ("WelchAnovaStep", 3, "f_oneway", "F P"),
    "brunner_munzel": ("BrunnerMunzelStep", 2, "brunnermunzel", "W P"),
    "cramer_von_mises": ("CramerVonMisesStep", 2, "cramervonmises_2samp", "W P"),
    "ks_2samp": ("Ks2SampStep", 2, "ks_2samp", "KS P"),
    "mann_whitney": ("MannWhitneyStep", 2, "mannwhitneyu", "U P"),
    "mood_median": ("MoodMedianStep", 2, "mood", "Z p_value n_x n_y"),
    "sign_test": ("SignTestStep", 2, "binomtest", "POS NEG P"),
    "ttest_paired": ("TTestPairedStep", 2, "ttest_rel", "T P"),
    "var_test": ("VarTestStep", 2, "f", "F df1 df2 p_value ci_low ci_high"),
    "wilcoxon": ("WilcoxonStep", 2, "wilcoxon", "W P"),
}
GROUPED = sorted(k for k, v in CASES.items() if v[1] > 1)
FEATURES = ["001", "1", "宽度"]
SAMPLES = ["obs-%02d" % i for i in range(36)]
LAYOUTS = ("original", "transposed", "relabelled", "permuted", "missing")
DIRECTIONAL = {"ttest_one_sample", "brunner_munzel", "ks_2samp", "mann_whitney", "mood_median",
               "sign_test", "ttest_paired", "var_test", "wilcoxon"}


def _source(name):
    from src.core import Form
    from src.task.step.steps import _ext_common, _matrix_common

    module = "src.task.step.steps." + name
    cls = getattr(import_module(module), CASES[name][0])
    item, = [v for v in json.loads((SEED / "operator_index.json").read_bytes()) if v["id"] == name]
    assert item["entry_point"] == module + ":" + cls.__name__
    assert cls.definition["id"] == name and cls.definition["version"] == item["version"]
    assert cls.definition["inputs_arity"] == 1 + int(name in GROUPED)
    directory = SEED / "src/task/step/steps"
    files = [directory / cls.parameters_file, SEED / "src/reader/readers/_labels.py"]
    for obj, expected in ((cls, directory / (name + ".py")), (_matrix_common, directory / "_matrix_common.py"),
                          (_ext_common, directory / "_ext_common.py"), (Form, ROOT / "src/core/forms/form.py")):
        assert Path(inspect.getfile(obj)).resolve() == expected
        files.append(expected)
    pins = {f.relative_to(ROOT).as_posix(): sha256(f.read_bytes()).hexdigest() for f in files}
    return cls, dict(entry_point=item["entry_point"], version=item["version"], sha256=pins,
                     declaration_sha256=sha256(_encode(cls.definition)).hexdigest())


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _fixture(name, layout):
    groups = CASES[name][1]
    sample, feature = ("item", "measurement") if layout == "relabelled" else ("sample", "feature")
    params = dict(sample_dim=sample, feature_dim=feature, output="test_result")
    if groups > 1:
        params.update(group_dim=sample, group_label="arm")
    k = LAYOUTS.index(layout) % 3
    if name in DIRECTIONAL:
        params.update(alternative=("two-sided", "less", "greater")[k])
    if name == "ttest_one_sample":
        params.update(popmean=0.75)
    if name == "ks_2samp":
        params.update(method=("auto", "exact", "asymp")[k])
    if name == "wilcoxon":
        params.update(zero_method=("wilcox", "pratt", "zsplit")[k])
    if name in ("levene", "fligner_kruskal"):
        params.update(center=("median", "mean", "trimmed")[k])
    if name == "var_test":
        params.update(conf_level=0.9)
    if name == "brunner_munzel":
        params.update(distribution="t")
    rows = [[((11*i + 3) % 37 - 16) / 8, ((i*i + 5*i) % 41 - 12) / 4 + i / 128,
             ((17*i + 8) % 43 - 20) / 8 + (i % 3)/32] for i in range(len(SAMPLES))]
    if layout == "permuted":
        rows = [r[::-1] for r in rows]
    if layout == "missing":
        for i, j in [(0, 0), (7, 1), (28, 2)]:
            rows[i][j] = None
    order = list(range(len(rows)))
    if layout == "permuted":
        order.reverse()
    elif layout == "relabelled":
        order = order[::2] + order[1::2]
    info = [[SAMPLES[i], [91, 3, 42][i % groups]] for i in order] if groups > 1 else []
    return dict(observations=SAMPLES, features=FEATURES[::-1] if layout == "permuted" else FEATURES,
                rows=rows, metadata=info, transpose_data=layout in ("transposed", "permuted"),
                transpose_metadata=layout in ("transposed", "relabelled"), params=params)


def _inputs(data):
    import numpy as np
    from src.core import Form

    def form(rows, dims, names, transpose):
        # Insertion order is deliberately independent of position.
        labels = {axis: {v: i for i, v in reversed(list(enumerate(items)))}
                  for axis, items in zip(dims, names, strict=True)}
        array = np.asarray(rows, dtype=np.float64)
        f = Form(array.T if transpose else array, dims[::-1] if transpose else dims, labels,
                 info={"missing_code": np.nan})
        f.validate()
        return f

    p = data["params"]
    inputs = [form(data["rows"], [p["sample_dim"], p["feature_dim"]],
                   [data["observations"], data["features"]], data["transpose_data"])]
    if data["metadata"]:
        keys, codes = zip(*data["metadata"], strict=True)
        inputs.append(form([[code] for code in codes], [p["group_dim"], "column"],
                           [keys, ["arm"]], data["transpose_metadata"]))
    return inputs


def _reference(name, data):
    from scipy import stats

    p = data["params"]
    options = {k: v for k, v in p.items() if k in
               {"alternative", "center", "popmean", "zero_method", "method", "distribution"}}
    if name == "welch_anova":
        options["equal_var"] = False
    mapping = dict(data["metadata"])
    order = list(dict.fromkeys(mapping.values()))
    result = []
    for col in zip(*data["rows"], strict=True):
        groups = [[v for key, v in zip(data["observations"], col, strict=True) if mapping[key] == group]
                  for group in order] if mapping else [list(col)]
        if name in ("sign_test", "ttest_paired", "wilcoxon", "friedman"):
            complete = [row for row in zip(*groups, strict=True) if None not in row]
            groups = list(zip(*complete, strict=True))
        else:
            groups = [[v for v in group if v is not None] for group in groups]
        if name == "sign_test":
            pairs = list(zip(*groups, strict=True))
            pos = sum(a > b for a, b in pairs)
            neg = sum(a < b for a, b in pairs)
            probability = stats.binomtest(pos, pos + neg, p=0.5, **options).pvalue
            row = [pos, neg, probability]
        elif name == "var_test":
            a, b = groups
            ratio = variance(a) / variance(b)
            df1, df2 = len(a) - 1, len(b) - 1
            f = stats.f(df1, df2)
            lower, upper = f.cdf(ratio), f.sf(ratio)
            prob = {"less": lower, "greater": upper, "two-sided": 2 * min(lower, upper)}[p["alternative"]]
            lo, hi = f.interval(p["conf_level"])
            row = [ratio, df1, df2, prob, ratio / hi, ratio / lo]
        else:
            result_pair = getattr(stats, CASES[name][2])(*groups, **options)
            row = [result_pair.statistic, result_pair.pvalue]
            if name == "mood_median":
                row.extend(map(len, groups))
        result.append([float(v) for v in row])
    return result, order

def _export(name, params, groups, fields):
    expected = dict(n_features=len(fields))
    if name in ("shapiro", "normaltest"):
        expected.update(n_samples=len(SAMPLES))
    if name == "ttest_one_sample":
        expected.update(popmean=params["popmean"])
    if name not in ("shapiro", "mann_whitney"):
        expected.update(method={"ttest_one_sample": "one_sample_t_test", "ttest_paired": "paired_t_test"}.get(name, name))
    if groups and name not in ("mann_whitney", "mood_median", "var_test"):
        expected.update(n_groups=len(groups))
    if groups and name not in ("welch_anova", "cramer_von_mises"):
        expected.update(groups=list(range(len(groups))))
    if name in ("var_test", "mood_median"):
        expected.update(features=fields)
    if name == "var_test":
        expected.pop("n_features")
        expected.update(conf_level=params["conf_level"])
    return expected


@pytest.mark.parametrize("name", sorted(CASES))
@pytest.mark.parametrize("layout", LAYOUTS)
def test_original_inference_against_external_call(name, layout, record_property):
    np = pytest.importorskip("numpy")
    scipy = pytest.importorskip("scipy")
    if name == "welch_anova":
        pytest.importorskip("statsmodels")
        from scipy.stats import f_oneway
        if "equal_var" not in inspect.signature(f_oneway).parameters:
            pytest.skip("Independent Welch comparison needs scipy.stats.f_oneway(equal_var=False)")
    cls, binding = _source(name)
    fixture = _fixture(name, layout)
    fields, params = fixture["features"], fixture["params"]
    columns = CASES[name][3].split()
    target, order = _reference(name, fixture)
    expected = np.asarray(target, dtype=np.float64)
    assert np.isfinite(expected).all()
    rounded = expected.astype(np.float32)
    metadata = dict(implementation="scipy.stats." + CASES[name][2], scipy=scipy.__version__, numpy=np.__version__)
    if name == "var_test":
        metadata["variance"] = "statistics.variance"
        metadata["interval"] = "central F interval, both endpoints reported for all alternatives"
    if name == "welch_anova":
        import statsmodels
        metadata["wrapped_statsmodels"] = statsmodels.__version__
    proof = dict(acceptance=False, protocol_identity=None, operator=name, implementation=binding,
                 test_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                 case=layout, input=fixture, provenance="Fixed arithmetic fixture in " + Path(__file__).name,
                 reference=metadata, expected=target, metric="exact_binary32", tolerance_after_rounding=0,
                 reference_group_order=order, output_columns=columns,
                 scope="Historical matrix call only. Groups follow metadata appearance. Pairing follows row order. "
                       "Use observed values or complete pairs and blocks for each feature.",
                 limitations="No inference about suitability, group assignment, missing-data policy or other options.",
                 conclusion="incomplete")
    try:
        inputs = _inputs(fixture)
        originals = deepcopy(inputs)
        ctx = _Context(**params)
        step = cls()
        step.run(ctx, inputs)
        assert set(ctx) == {"test_result"} and ctx.step_params == params
        out = ctx["test_result"]
        out.validate()
        labels = {params["feature_dim"]: {f: i for i, f in enumerate(fields)},
                  "statistic": {f: i for i, f in enumerate(columns)}}
        actual = out.data
        assert actual.shape == expected.shape and actual.dtype == np.float32 and np.isfinite(actual).all()
        observed = actual.astype(np.float64)
        delta = np.abs(observed - expected)
        relative = np.divide(delta, np.abs(expected), out=np.zeros_like(delta), where=expected != 0)
        summary = step.export(ctx)
        proof.update(observed=observed.tolist(), expected_binary32=rounded.tolist(), absolute_error=delta.tolist(),
                     relative_error=[[float(r) if t else None for r, t in zip(a, b, strict=True)]
                                     for a, b in zip(relative, target, strict=True)],
                     max_abs=float(delta.max()), labels=out.labels, dims=out.dims, summary=summary,
                     info={k: None if k == "missing_code" else v for k, v in out.info.items()})
        assert out.dims == [params["feature_dim"], "statistic"] and out.labels == labels
        assert not out.axis_info and math.isnan(out.info["missing_code"])
        info = {"missing_code": None}
        assert proof["info"] == info
        expected_export = _export(name, params, order, fields)
        if layout == "missing" and name in ("shapiro", "normaltest"):
            expected_export["n_used"] = [len(SAMPLES)-1] * len(fields)
        assert summary == expected_export
        for original, used in zip(originals, inputs, strict=True):
            assert original.labels == used.labels and original.dims == used.dims
            assert original.info.keys() == used.info.keys() == {"missing_code"} and math.isnan(used.info["missing_code"])
            assert np.array_equal(original.data, used.data, equal_nan=True)
        assert np.array_equal(actual, rounded)
        assert _source(name)[1] == binding
        proof["conclusion"] = "matched"
    finally:
        record_property("seed_inference", _encode(proof).decode())


@pytest.mark.parametrize("name", sorted(CASES))
def test_original_inference_invalid_inputs(name, record_property):
    pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    from src.core import StepError, ValidationError

    cls, binding = _source(name)
    rejected = {}
    for fault in ["duplicate_position", "unknown_dimension"] + (
            ["unknown_column", "no_overlap", "one_group"] if name in GROUPED else ["one_row"]):
        fixture = _fixture(name, "original")
        params = fixture["params"]
        if fault == "one_row":
            fixture.update(observations=SAMPLES[:1], rows=fixture["rows"][:1])
        elif fault == "no_overlap":
            fixture["metadata"] = [["other-" + key, code] for key, code in fixture["metadata"]]
        elif fault == "one_group":
            fixture["metadata"] = [[key, 7] for key, _ in fixture["metadata"]]
        inputs = _inputs(fixture)
        if fault == "duplicate_position":
            inputs[0].labels["sample"]["also-first"] = 0
            with pytest.raises(ValidationError, match="multiple labels") as error:
                inputs[0].validate()
            rejected[fault] = dict(stage="form", reason=str(error.value))
            continue
        if fault == "unknown_dimension":
            params["feature_dim"] = "absent"
        if fault == "unknown_column":
            params["group_label"] = "absent"
        ctx = _Context(**params)
        with pytest.raises(StepError) as error:
            cls().run(ctx, inputs)
        assert not ctx
        rejected[fault] = dict(stage="step", reason=str(error.value))
    record_property("seed_inference_rejections", _encode(dict(operator=name, implementation=binding,
                    acceptance=False, protocol_identity=None, rejected=rejected)).decode())
