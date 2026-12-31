"""Independent numeric and object comparisons under docs/protocol/operator.md."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
from itertools import product
import json

import numpy as np
import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_similarity_library as library
from scripts.check_form_info import check_writes
from test_source_pairwise_measurements import DATA, FEATURES, IDS


NAME = "sample_matrix"
METRICS = ("pearson", "spearman", "cosine")
CASES = ("unscaled", "tiny", "large", "transpose", "reverse", "missing", "constant", "labels", "minimum",
         "subnormal")
ATOL = 2e-14
COUNTS = ["samples", "features", "min_valid", "valid_pairs", "undefined_pairs"]


def fixture(name, case, *, seed=None):
    assert name == NAME
    metric, kind = case.split("_", 1)
    a = np.array(DATA, dtype=float)
    ids, fields = IDS.copy(), FEATURES.copy()
    params = {"metric": metric, "id_column": "sid", "min_valid": 3}
    if seed is not None:
        rng = np.random.default_rng(seed)
        a = np.ldexp(rng.integers(-11, 12, a.shape).astype(float), [-900, -52, 0, 900][seed % 4])
        a[rng.random(a.shape) < .16] = np.nan
    if kind == "labels":
        params = {"metric": metric}
        a -= 3
    if kind == "minimum":
        params["min_valid"] = 2
        a[0, 2:] = np.nan
    if kind == "missing":
        a[1, 2:] = np.nan
        a[2, 0] = a[4, 3] = np.nan
        a[5] = np.nan
    if kind == "constant":
        a[0] = 3
        a[1] = 0
    if kind in ("tiny", "large", "subnormal"):
        a = np.ldexp(a, {"tiny": -52, "large": 1019, "subnormal": -1074}[kind])
    if kind == "reverse":
        a, ids, fields = a[::-1, ::-1], ids[::-1], fields[::-1]
    dims = ["sample", "feature"]
    if kind == "transpose":
        dims, a = dims[::-1], a.T
    labels = dict(sample={str(i): i for i in range(len(ids))},
                  feature={key: i for i, key in reversed(list(enumerate(fields)))})
    form = dict(dims=dims, labels=labels, data=np.where(np.isnan(a), None, a).tolist(),
                axis_info={"sample": ["sid", "site"], "feature": ["field_id"]},
                info=dict(missing_code=None, sid=ids, site=["lab"]*len(ids), field_id=fields, unused="omit",
                          transform="rank", method="average", normal_score=False,
                          encoders={"sample": {"site": {"lab": 0}}, "feature": {"field_id": {}}}))
    return {"form": form}, params


def _reference(x, y, metric, minimum):
    from scipy import stats
    from scipy.spatial.distance import cosine

    valid = np.isfinite(x) & np.isfinite(y)
    if valid.sum() < minimum:
        return None
    x, y = x[valid], y[valid]
    if metric == "spearman":
        if min(np.unique(x).size, np.unique(y).size) < 2:
            return None
        return float(stats.spearmanr(x, y).statistic)

    def normalize(row):
        # Keep the reference finite even for subnormals or a large common offset.
        values = [Fraction(v) for v in row.tolist()]
        offset = min(values) if metric == "pearson" else 0
        span = max(abs(v - offset) for v in values)
        if span:
            return np.array([float((v - offset) / span) for v in values])
        return None

    u, v = normalize(x), normalize(y)
    if u is None or v is None:
        return None
    if metric == "pearson":
        return float(stats.pearsonr(u, v).statistic)
    assert metric == "cosine"
    return float(1 - cosine(u, v))


def verify(name, case, inputs, params, result):
    assert name == NAME
    form = inputs["form"]
    data = np.asarray(form["data"], dtype=float)
    if form["dims"][0] == "feature":
        data = data.T
    metric = params["metric"]
    minimum = params.get("min_valid", 3)
    ids = (form["info"][params["id_column"]] if "id_column" in params else
           sorted(form["labels"]["sample"], key=form["labels"]["sample"].get))
    n = len(ids)
    expected = [[_reference(x, y, metric, minimum) for y in data] for x in data]
    count = sum(expected[i][j] is not None for i in range(n) for j in range(i))
    summary = dict(samples=n, features=data.shape[1], metric=metric, min_valid=minimum,
                   valid_pairs=count, undefined_pairs=n*(n-1)//2 - count)
    assert result.keys() == {"summary", "form"} and result["summary"] == summary
    original = form["info"]
    axes = {"sample": form["axis_info"]["sample"]}
    info = {field: original[field] for field in axes["sample"]}
    info.update(missing_code=None, representation="similarity." + metric)
    if "encoders" in original:
        info.update(encoders={"sample": original["encoders"]["sample"]})
    labels = {dim: {k: j for j, k in enumerate(ids)} for dim in ("sample", "feature")}
    output = result["form"]
    assert output == dict(data=output["data"], labels=labels, info=info, axis_info=axes, dims=["sample", "feature"])
    check_writes(output, inherited=axes["sample"])
    observed = output["data"]
    assert len(observed) == n and all(len(r) == n for r in observed)
    assert all(observed[j][i] == observed[i][j] for i in range(n) for j in range(n))

    def numeric(matrix, log):
        mask = [[int(v is None) for v in row] for row in matrix]
        values = [[0 if v is None else v for v in row] for row in matrix]
        return [values, mask, [log[k] for k in COUNTS]]

    left, right = numeric(expected, summary), numeric(observed, result["summary"])
    assert left[1:] == right[1:]
    assert all(v is None or -1 <= v <= 1 for row in observed for v in row)
    delta = validation._difference(left, right)
    assert delta <= ATOL, (case, delta)
    return dict(input=dict(source="Synthetic sample rows with ties, " + case, form=form, output_axes=axes,
                           output_info=info, output_labels=labels, summary_fields=COUNTS),
                parameters=params, expected=left, observed=right, metric="max_abs", tolerance=ATOL,
                deviation=delta, conclusion="pass",
                reference=dict(implementation="scipy.stats.pearsonr, scipy.stats.spearmanr or 1 minus "
                               "scipy.spatial.distance.cosine on pairwise complete rows. For numerical range, "
                               "rescale Pearson after subtracting the minimum and cosine about zero using fractions.",
                               version="scipy " + version("scipy") + ", numpy " + version("numpy")),
                scope="All ordered sample pairs. The first matrix uses zero placeholders for missing entries. "
                      "The second matrix is the exact null mask (1 means missing). Then the exact summary counts "
                      "in summary_fields order. Compare labels, sample annotations and retained encoders exactly.",
                limitations="Small synthetic matrices. No weighting, inference or assessment of missing-data bias. "
                            "An insufficient overlap, zero norm or undefined correlation yields null even on the "
                            "diagonal. Counts exclude the diagonal and count each unordered pair once.")


def measurement(name, source, run):
    cases = []
    for metric, kind in product(METRICS, CASES):
        case = metric + "_" + kind
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == before
        cases.append(verify(name, case, inputs, params, result))
    for start in range(0, len(cases), len(CASES)):
        base = cases[start]["observed"]
        assert base[2] == [9, 5, 3, 36, 0]
        for i in (1, 2, 3, 9):
            assert base == cases[start+i]["observed"]
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    rejected = {}

    def reject(key, message, change):
        inputs, params = fixture(name, "pearson_unscaled")
        f = inputs["form"]
        change(f, f["info"], f["data"], params)
        with pytest.raises(ValueError, match=message) as exc:
            run(inputs, params)
        rejected[key] = str(exc.value)

    reject("shape", "rectangular", lambda f, i, d, p: d[1].pop())
    reject("empty", "rectangular", lambda f, i, d, p: d.clear())
    reject("dimension", "axes", lambda f, i, d, p: f.update(dims=["feature", "feature"]))
    reject("labels", "positions", lambda f, i, d, p: f["labels"]["sample"].update({"1": 0}))
    reject("bad_mapping", "mappings", lambda f, i, d, p: f["labels"].pop("feature"))
    reject("bad_axis", "annotation", lambda f, i, d, p: i["sid"].pop())
    reject("duplicate_binding", "annotation", lambda f, i, d, p: f["axis_info"]["sample"].append("sid"))
    reject("missing_marker", "missing_code", lambda f, i, d, p: i.pop("missing_code"))
    reject("wrong_marker", "missing_code", lambda f, i, d, p: i.update(missing_code=0))
    reject("duplicate", "distinct", lambda f, i, d, p: i["sid"].__setitem__(1, "001"))
    reject("blank", "distinct", lambda f, i, d, p: i["sid"].__setitem__(1, "  "))
    reject("numeric", "distinct", lambda f, i, d, p: i["sid"].__setitem__(1, 123))
    reject("collision", "collide", lambda f, i, d, p: i["sid"].__setitem__(1, "site"))
    reject("invalid_column", "unencoded", lambda f, i, d, p: p.update(id_column="absent"))
    reject("encoded_id", "unencoded", lambda f, i, d, p: p.update(id_column="site"))
    reject("wrong_binding", "unencoded", lambda f, i, d, p: p.update(id_column="field_id"))
    reject("empty_column", "ID column", lambda f, i, d, p: p.update(id_column=""))
    reject("encoded_data", "encoders", lambda f, i, d, p: i["encoders"]["feature"].update(A={}))
    reject("obsolete_encoder", "encoders", lambda f, i, d, p: i["encoders"]["sample"].update(other={}))
    reject("reserved_key", "annotation", lambda f, i, d, p: f["axis_info"]["sample"].append("method"))
    reject("boolean", "finite", lambda f, i, d, p: d[0].__setitem__(1, False))
    reject("string", "finite", lambda f, i, d, p: d[1].__setitem__(1, "3"))
    reject("integer", "finite", lambda f, i, d, p: d[0].__setitem__(1, 2**53))
    reject("metric", "select", lambda f, i, d, p: p.update(metric="other"))
    reject("undeclared", "select", lambda f, i, d, p: p.update(method="cosine"))
    reject("no_parameters", "select", lambda f, i, d, p: p.clear())
    for key, value in [("few", 1), ("many", 6), ("fraction", 2.5), ("flag", True)]:
        reject(key, "min_valid", lambda f, i, d, p: p.update(min_valid=value))
    return rejected


@pytest.fixture
def isolated(tmp_path):
    stage, data = tmp_path / "stage", tmp_path / "data"
    stage.mkdir()
    data.mkdir()
    meta = operator_declaration(library.declaration(NAME, stage), library.LIBRARY)
    source = (stage / NAME / "operator.py").read_bytes()
    assert source == library.source(NAME)
    pair = meta, source.decode()
    interpreter.check_trusted({("operonsi-similarity", "1.0.0", "similarity.sample_matrix"): pair})
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(tmp_path / "cache", meta, data)
    assert tuple(interpreter._verify_environment(env, meta, pair[1], 30)) == (3, 12, 16)
    return meta, source, lambda inputs, params: interpreter._run(env, pair, inputs, params)


def test_similarity_reference(isolated, record_property):
    meta, source, run = isolated
    check = measurement(NAME, source, run)
    saved = json.loads((library.SOURCES / (NAME + ".validation.json")).read_bytes())
    assert check["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], check["cases"], strict=True):
        validation._case(new, meta)
        assert validation.canonical(dict(old, reference=new["reference"])) == validation.canonical(new)
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
    record_property("similarity", validation.canonical(check).decode())


def test_similarity_rejects_invalid_inputs(isolated, record_property):
    _, _, run = isolated
    record_property("similarity_rejections", json.dumps(invalid_inputs(NAME, run), sort_keys=True))


def test_similarity_scales_and_missing(isolated, record_property):
    _, source, run = isolated
    checks = []
    for seed in range(1720, 1744):
        case = METRICS[seed % len(METRICS)] + ("_reverse" if seed < 1732 else "_transpose")
        inputs, params = fixture(NAME, case, seed=seed)
        values = np.asarray(inputs["form"]["data"], dtype=float)
        assert np.isfinite(values[~np.isnan(values)]).all()
        checks.append(verify(NAME, f"{case} seed {seed}", inputs, params, run(inputs, params)))
    assert len({validation.canonical(c["input"]["form"]["data"]) for c in checks}) == len(checks) == 24
    record_property("similarity_additional", validation.canonical(dict(
        source_sha256=sha256(source).hexdigest(), cases=checks, acceptance=False)).decode())
