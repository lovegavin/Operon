"""Check alternate tabular branches with public data per docs/protocol/operator.md."""

from base64 import b64decode
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pytest

from operonsi import analysis
from operonsi.capsules import exchange, interpreter, python_runtime
from operonsi.capsules.validation import canonical
from operonsi.libraries import install_library
from runtime_assets import install
from scientific_observations import digest, identity, observed
from scripts.build_operator_runtime import SHA256
from scripts.check_form_info import check_output
from test_candidate_exchange import _catalog
from test_official_form_formats import _node
from test_packaged_scientific_replay import SEED, _packages, _write
from test_public_writer_boundaries import UNKNOWN, _guard, _pinned, _summarize
from test_scientific_invalid_inputs import _invalid_forms
from test_table_observations import SOURCES, _input


OUT = "OPERONSI_SEED_BOUNDARIES_OUT"
BAD_PARAMS = {
    "describe": [],
    "impute": [dict(dim="absent"), dict(method="unsupported")],
    "log_transform": [dict(base="1"), dict(pseudocount=0.)],
    "min_max_scale": [dict(dim="absent"), dict(feature_dim="sample")],
    "rank_transform": [dict(method="unsupported"), dict(sample_dim="feature")],
    "robust_scale": [dict(dim="absent"), dict(feature_dim="sample")],
    "scale_features": [dict(dim="absent"), dict(max_value=-1.)],
    "softmax": [dict(dim="absent"), dict(sample_dim="feature")],
    "transpose": [dict(order="sample,sample"), dict(order="feature,absent")],
    "winsorize": [dict(lower=90., upper=90.), dict(upper=100.5)],
    "zscore": [dict(dim="absent"), dict(feature_dim="sample")],
}
# Compare binary32 results to binary64 references. The relative term covers
# half a binary32 ULP, with a small absolute allowance near zero.
F32 = dict(atol=1e-12, rtol=6.1e-8)
DOUBLE = dict(atol=1e-12, rtol=1e-13)


def _case():
    import numpy as np
    import pandas as pd
    from scipy import special, stats
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import MinMaxScaler, RobustScaler, StandardScaler

    from field_observations import ID, observations
    from field_reference import Case, _statistics, form

    case = Case("seed_boundaries")
    _, air, numeric, _, detail = observations("huairou")
    fields, annotations = numeric[:6], [ID, "station", "wd"]
    assert fields == ["PM2.5", "PM10", "SO2", "NO2", "CO", "O3"]
    a = air[fields].to_numpy()
    assert a.shape == (168, 6) and np.isnan(a).sum() == 37 and not np.isnan(a).all(1).any()
    case.read("air", air[fields + annotations], fields, annotations)
    iris = pd.read_csv(StringIO(_input("iris")), float_precision="round_trip")
    features = SOURCES["iris"]["fields"][:4]
    x = iris[features].to_numpy()
    assert x.shape == (150, 4) and np.isfinite(x).all()
    case.read("iris", iris, features, ["species"])
    case.details = dict(air=detail, iris=SOURCES["iris"],
                        air_selection=fields + annotations,
                        scope="Arithmetic controls on table rows and columns. No suitability or inference claim.")

    def add(name, source, method, params, expected, summary, limits=F32):
        node = _node(name, source + ".form", **params)
        case.add(name, node, method, expected, summary, **limits)

    original = case.expected["air"]["form"]
    stats_a = {k: v for k, v in _statistics(a).items() if not k.startswith("q")}
    stats_a.update(n_valid=int(np.isfinite(a).sum()), n_missing=int(np.isnan(a).sum()))
    agg = form(pd.DataFrame([stats_a], index=["global"]), list(stats_a), [])
    summary = {k: v for k, v in original.items() if k != "data"}
    summary.update(shape=list(a.shape), **{"global": stats_a})
    add("describe", "air", "NumPy finite subset, min/max/mean/std ddof=0", {}, agg, summary, DOUBLE)
    add("transpose", "air", "pandas.DataFrame.T", dict(order="feature,sample"),
        form(air, fields, annotations, transpose=True),
        dict(input_dims=["sample", "feature"], output_dims=["feature", "sample"],
             input_shape=list(a.shape), output_shape=list(a.T.shape)), {})

    estimator = SimpleImputer(strategy="mean")
    inferred = estimator.fit_transform(a.T).T
    missing = int(np.isnan(a).sum())
    params = dict(dim="sample", method="mean")
    filled = air.copy()
    filled[fields] = inferred
    add("impute", "air", "sklearn.impute.SimpleImputer on transposed measurements", params,
        form(filled, fields, annotations, representation="impute"),
        dict(**params, n_total=a.size, n_missing_before=missing, n_imputed=missing, min_scale=None,
             fill_value=None, all_missing_features=[],
             per_feature_fill=dict(zip(air.index.astype(str), estimator.statistics_.tolist(), strict=True))), DOUBLE)

    logs = np.log10(a + 0.5)
    logged = air.copy()
    logged[fields] = logs
    add("log_transform", "air", "NumPy log10 with 0.5 offset, float32 for after-summary only",
        dict(base="10", pseudocount=0.5), form(logged, fields, annotations, representation="log_transform"),
        dict(base=10., base_input="10", pseudocount=0.5, formula="log_10(x + 0.5)",
             n_valid=int(np.isfinite(logs).sum()), n_missing=missing, before=_statistics(a),
             after=_statistics(logs.astype("float32").astype(float))))

    def iris_transform(name, reference, values, params, **props):
        frame = iris.copy()
        frame[features] = values
        summary = dict(n_samples=len(frame), n_features=len(features), **params)
        add(name, "iris", reference, params, form(frame, features, ["species"], **props), summary)

    rank = dict(method="max", normal_score=True)
    scores = stats.norm.ppf((stats.rankdata(x, method="max", axis=0) - 0.5) / len(x))
    iris_transform("rank_transform", "scipy.stats.rankdata max ties, norm.ppf((rank-.5)/n)",
                   scores, rank, transform="rank", **rank)
    cuts = dict(lower=12.5, upper=87.5)
    bounds = np.percentile(x, [cuts["lower"], cuts["upper"]], axis=0, method="linear")
    iris_transform("winsorize", "NumPy percentile linear and clip", np.clip(x, *bounds),
                   cuts, transform="winsorize", **cuts)
    dim = dict(dim="feature")
    for name, method, values in [
        ("min_max_scale", "sklearn.preprocessing.MinMaxScaler on X.T", MinMaxScaler().fit_transform(x.T).T),
        ("robust_scale", "sklearn.preprocessing.RobustScaler on X.T", RobustScaler().fit_transform(x.T).T),
        ("zscore", "scipy.stats.zscore ddof=1 axis=1", stats.zscore(x, axis=1, ddof=1)),
        ("softmax", "scipy.special.softmax axis=1", special.softmax(x, axis=1)),
    ]:
        iris_transform(name, method, values, dim, transform=name)
    z = StandardScaler().fit_transform(x.T).T
    params = dict(dim="feature", max_value=1.25)
    scaled = iris.copy()
    scaled[features] = np.clip(z, -1.25, 1.25)
    clipped = int((np.abs(z) > 1.25).sum())
    assert 0 < clipped < x.size
    add("scale_features", "iris", "sklearn.preprocessing.StandardScaler on X.T with symmetric clipping",
        params, form(scaled, features, ["species"], representation="scaled"),
        dict(**params, shape=list(x.shape), n_missing_in=0, n_values_clipped=clipped))
    case.write("rank_transform")
    case.write("impute")
    assert case.expected.keys() == set(BAD_PARAMS) | {"air", "iris"}
    return case


def _capsule(ws, case, folder):
    from test_public_field_info import audit

    spec = json.dumps(case.graph)
    saved = ws.save(spec)
    assert ws.check(saved["revision"])["valid"]
    _write(folder / (folder.name + ".opgraph"), ws.export_graph(spec)["document"].encode())
    _write(folder / "inputs.json", canonical(case.raw))
    capsule = ws.build(saved["revision"], json.dumps(case.raw))["capsule_id"]
    try:
        run = ws.run(capsule, retain_forms=True)
    except analysis.AnalysisError as error:
        if run_id := error.details.get("run_id"):
            _write(folder / "failed.json", canonical(ws.result(capsule, run_id, include_failed=True)))
        raise
    files = ws.export_capsule(capsule, run["run_id"], format="operonsi")["files"]
    data = b64decode(files[exchange.NAME]["content"], validate=True)
    assert sha256(data).hexdigest() == files[exchange.NAME]["sha256"]
    _write(folder / exchange.NAME, data)
    _write(folder / "record.json", files["record.json"]["content"].encode())
    graph, inputs, ops, record = observed(folder)
    assert run == record and graph == saved["graph"] and inputs == case.raw
    assert record["status"] == "succeeded" and not run.get("reused_steps")
    case.graph = graph
    for key, value in run["result"].items():
        item, = ws.export(capsule, run["run_id"], output=key)["files"].values()
        assert item["content"] == value and item["sha256"] == run["file_sha256"][key]
        _write(folder / (key + ".csv"), value.encode())
    _write(folder / "comparison.json", canonical(dict(acceptance=False, capsule=capsule, run=run["run_id"],
                                                      steps=audit(case, run))))
    return ops, run


def _annotated(form):
    fields = form["labels"]["feature"]
    form["axis_info"]["feature"] = ["source_column"]
    form["info"].update(source_column=sorted(fields, key=fields.get),
                        encoders={"feature": {"source_column": fields.copy()}})


def _changes(name, form, params):
    for fault, value in _invalid_forms(form):
        yield fault, "structure", value, params
    for fault in ("missing_axis_info", "missing_annotation", "duplicate_binding", "object_annotation"):
        value = deepcopy(form)
        if fault == "missing_axis_info":
            del value["axis_info"]
        elif fault == "missing_annotation":
            del value["info"]["source_column"]
        elif fault == "duplicate_binding":
            value["axis_info"]["feature"].append("source_column")
        else:
            value["info"]["source_column"][0] = {"text": "nested"}
        yield fault, "structure", value, params
    for index, changes in enumerate(BAD_PARAMS[name]):
        yield f"invalid_parameter_{index + 1}", "parameter", form, {**params, **changes}
    # These operators do not promise to validate stale rank state on input.
    value = deepcopy(form)
    value["info"]["method"] = "average"
    yield "orphan_rank_method", "advisory", value, params


def _probe(name, pair, env, form, params):
    tests = []
    for fault, category, changed, options in _changes(name, form, params):
        inputs = {"form": changed}
        guard = _guard(interpreter._validate_form, changed)
        vocabulary = None if guard else _guard(check_output, changed)
        assert (guard is not None) == (category == "structure"), fault
        if category == "advisory":
            assert vocabulary
        item = dict(fault=fault, category=category, expected=UNKNOWN if category == "advisory" else "reject",
                    parameters=options, inputs_sha256=analysis._digest(inputs),
                    upstream_guard_error=guard, development_info_error=vocabulary)
        try:
            out = interpreter._run(env, pair, inputs, options)
        except ValueError as exc:
            message = str(exc)
            crash = (not message or "Traceback (most recent call last)" in message
                     or "operator exited with status" in message)
            item.update(outcome="worker_error" if crash else "rejected", error=message)
        else:
            assert out.keys() == pair[0]["outputs"].keys()
            returned = _guard(interpreter._validate_form, out["form"])
            item.update(outcome="accepted", outputs_sha256=analysis._digest(out),
                        output_guard_error=returned,
                        output_info_error=None if returned else _guard(check_output, out["form"]))
        item["conclusion"] = ("fail" if item["outcome"] == "worker_error" else UNKNOWN if category == "advisory"
                              else "pass" if item["outcome"] == "rejected" else "fail")
        tests.append(item)
    assert len(tests) == len({t["fault"] for t in tests})
    assert len(tests) == len({(t["inputs_sha256"], canonical(t["parameters"])) for t in tests})
    return tests


def _measure(root, pair, row, node, case, steps):
    from test_public_field_info import _compare

    metadata, source = pair
    name = node["id"]
    params = node["params"]
    origin = node["inputs"]["form"].split(".")[0]
    inputs = deepcopy(steps[origin]["outputs"])
    original_hash = analysis._digest(inputs)
    expected = deepcopy(case.expected[name])
    baseline = steps[name]["outputs"]
    with TemporaryDirectory() as folder:
        work = Path(folder).resolve() / "operator"
        env = interpreter._prepare(work, metadata, root)
        python = interpreter._verify_environment(env, metadata, source, 30)
        binary = python_runtime.executable(work)
        assert not binary.samefile(sys.executable)
        execution = dict(python=python, executable_sha256=digest(binary), runtime=metadata["python_runtime"])
        assert canonical(interpreter._run(env, pair, inputs, params)) == canonical(baseline)
        assert analysis._digest(inputs) == original_hash
        _annotated(inputs["form"])
        _annotated(expected["summary"] if name == "describe" else expected["form"])
        interpreter._validate_form(inputs["form"])
        check_output(inputs["form"])
        annotated_hash = analysis._digest(inputs)
        actual = interpreter._run(env, pair, inputs, params)
        interpreter._validate_form(actual["form"])
        check_output(actual["form"])
        comparison = _compare(expected, actual)
        tests = _probe(name, pair, env, inputs["form"], params)
        assert analysis._digest(inputs) == annotated_hash
    return dict(identity=identity(metadata), base=identity(node["operator"]), role="computation",
                files=row["files"], execution=execution, parameters=params, inputs_sha256=annotated_hash,
                original_inputs_sha256=original_hash, outputs_sha256=analysis._digest(actual),
                source_sha256=sha256(source.encode()).hexdigest(), metadata_sha256=analysis._digest(metadata),
                node=name, input_node=origin, positive=comparison, negative=tests,
                counts=Counter(t["conclusion"] for t in tests))


def _catalogs(rows, packages, ops, historical, candidates):
    writers = {k for k in ops if rows[k]["role"] == "writer"}
    base = {k for k in ops if rows[k]["role"] == "computation"}
    assert all(key[:2] == SEED for key in ops) and len(writers) == 1
    prior = {tuple(r["identity"]): r for r in historical["results"]
             if tuple(r["identity"])[:2] == SEED and not r["all_rejected"] and tuple(r["identity"]) not in writers}
    assert base == prior.keys() and len(base) == len(BAD_PARAMS)
    assert {k[2].split(".", 1)[1] for k in base} == BAD_PARAMS.keys()
    bases = {tuple(r["base"]): r for r in candidates["results"] if tuple(r["base"]) in base}
    assert bases.keys() == base
    current, unchanged = _catalog(ops, {}, rows, packages)
    assert not unchanged and current == ops
    pending, changes = _catalog(ops, bases, rows, packages)
    assert changes.keys() == base
    return prior, bases, pending, changes


@pytest.fixture(scope="module")
def seed_measurements(tmp_path_factory):
    if not os.getenv(OUT):
        pytest.skip("Set OPERONSI_SEED_BOUNDARIES_OUT and the same pinned manifests as the writer checks")
    out = Path(os.environ[OUT])
    out.mkdir(parents=True)
    scratch = tmp_path_factory.mktemp("seed-controls")
    manifest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    historical, history_pin = _pinned("OPERONSI_WRITER_INVALID")
    candidates, candidate_pin = _pinned("OPERONSI_WRITER_CANDIDATES")
    assert historical["sums_sha256"] == candidates["base_sums_sha256"] == manifest
    assert candidates["registered"] is False and not historical["acceptance"]
    copies = scratch / "wheels"
    rows, packages, _ = _packages(Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]), manifest, copies)
    case = _case()
    design = dict(acceptance=False, sums_sha256=manifest, previous_invalid_sha256=history_pin,
                  previous_candidate_sha256=candidate_pin, sources=case.details, expected=case.expected,
                  scope="Pinned public data on a single host. Reference and additional encoder comparisons "
                        "run with the frozen inputs, and direct candidate probes are outside capsule admission.",
                  metric="abs <= atol + rtol * abs(reference), relative denominator floor 1e-12. "
                         "Exact annotations, metadata, labels, missing positions and counts.",
                  limitations=["No network or physical peer test", "One context per method",
                               "Advisory rank metadata without a declared input requirement is excluded",
                               "Invalid parameter and Form probes run directly outside normal graph execution"],
                  platform=sys.platform, python=sys.version, runtime_sha256=SHA256,
                  versions={n: version(n) for n in ("scipy", "scikit-learn", "pandas", "numpy")},
                  test_sha256=digest(Path(__file__)))
    _write(out / "design.json", canonical(design))
    ws = analysis.Workspace(scratch / "data", {"username": "alice", "created_at": "test"})
    install(ws.data)
    wheel, = {r["wheel"] for k, r in rows.items() if k[:2] == SEED}
    pin, = {r["wheel_sha256"] for k, r in rows.items() if k[:2] == SEED}
    assert install_library(ws.data, copies / wheel)["digest"] == pin
    path = out / case.graph["graph_id"]
    ops, run = _capsule(ws, case, path)
    prior, bases, pending, changes = _catalogs(rows, packages, ops, historical, candidates)
    nodes = {identity(n["operator"]): n for n in case.graph["nodes"] if n["id"] in BAD_PARAMS}
    steps = {s["id"]: s for s in run["steps"]}
    results = {"current": [], "candidate": []}
    for base, past in sorted(prior.items()):
        assert rows[base]["files"]["operator.py"] == past["baseline"]["source_sha256"]
        assert analysis._digest(ops[base][0]) == past["baseline"]["metadata_sha256"]
        candidate = changes[base]
        assert not interpreter.has_approved_identity(candidate)
        entry = _measure(ws.data, ops[base], rows[base], nodes[base], case, steps)
        previous = {t["fault"] for t in past["tests"] if t["outcome"] == "accepted"}
        failed = {t["fault"] for t in entry["negative"] if t["conclusion"] == "fail"}
        entry.update(previous_failures=sorted(previous), previous_faults_reproduced=sorted(failed & previous))
        compared = _measure(ws.data, pending[candidate], bases[base], nodes[base], case, steps)
        assert compared["inputs_sha256"] == entry["inputs_sha256"]
        assert [(t["fault"], t["inputs_sha256"], t["parameters"], t["expected"]) for t in compared["negative"]] == [
            (t["fault"], t["inputs_sha256"], t["parameters"], t["expected"]) for t in entry["negative"]]
        compared.update(registered=False, capsule_run=False)
        for scope, item in [("current", entry), ("candidate", compared)]:
            results[scope].append(item)
    summary = {scope: _summarize(items) for scope, items in results.items()}
    receipt = dict(acceptance=False, design_sha256=digest(out / "design.json"), summary=summary, results=results,
                   wheel=wheel, wheel_sha256=pin, capsule=run["capsule_id"], run=run["run_id"],
                   file_sha256=run["file_sha256"], archive={p.name: digest(p) for p in path.iterdir()})
    _write(out / "results.json", canonical(receipt))
    return receipt


@pytest.mark.parametrize("scope", ["current", "candidate"])
@pytest.mark.parametrize("name", BAD_PARAMS)
def test_public_computation_boundaries(scope, name, seed_measurements, record_property):
    entry, = [r for r in seed_measurements["results"][scope] if r["node"] == name]
    record_property("computation_probe", canonical(dict(scope=scope, identity=entry["identity"],
                                                       counts=entry["counts"], acceptance=False)).decode())
    failures = [t["fault"] for t in entry["negative"] if t["conclusion"] == "fail"]
    assert not failures, (entry["identity"], failures)


def test_parameter_probes_keep_the_matrix_and_separate_unrelated_metadata():
    form = dict(dims=["sample", "feature"], labels=dict(sample={"1": 0, "2": 1}, feature={"x": 0, "y": 1}),
                data=[[1., 2.], [2., 3.]], info=dict(missing_code=None), axis_info={})
    _annotated(form)
    before = canonical(form)
    for name, invalid in BAD_PARAMS.items():
        probes = list(_changes(name, form, {}))
        assert [item[3] for item in probes if item[1] == "parameter"] == invalid
        for fault, category, value, _ in probes:
            if category == "parameter":
                assert canonical(value) == before
            elif category == "advisory":
                assert fault == "orphan_rank_method"
                interpreter._validate_form(value)
                with pytest.raises(ValueError):
                    check_output(value)
            else:
                with pytest.raises(ValueError):
                    interpreter._validate_form(value)
    assert canonical(form) == before
