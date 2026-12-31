"""Compare shipped matrix operators separately from source checks per docs/protocol/operator.md."""

from copy import deepcopy
from decimal import Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pytest

from operonsi.capsules import interpreter, python_runtime, validation
from operonsi.libraries.package import read_library_wheel, wheel_filename
from runtime_assets import install
from test_source_axis_projection import _compare
from test_source_matrix_statistics import CASES, STANDARD, _fixture, _options
from test_source_regression_diagnostics import isolated_runtime
from test_source_table_combinations import _dump


INVALID = {
    "log_transform": {"zero": "pseudocount must be positive", "bad_text": "base must be"},
    "zscore": {"unknown": "scaling dimension", "axis": "distinct sample"},
    "describe": {},
    "cpm": {"unknown": "separate text", "absent": "full source totals", "duplicate": "unique nonempty",
            "incomplete": "complete nonnegative", "understated": "within the full sample total",
            "prior": "conflict with a transformation", "wrong": "Confirm source counts"},
}
SHARED = {"marker": "null", "positions": "labels", "short": "annotation", "ragged": "rectangular"}
ROWS = {
    "log_transform": [(mode, case) for mode, cases in CASES["log_transform"].items() for case in cases],
    "zscore": [(axis, case) for axis in ("sample", "feature")
               for case in [*STANDARD, "prior", "small", "constant", "empty_record", "all_null"]],
    "describe": [("global", case) for case in [*STANDARD, "prior", "integer", "empty_record", "all_null"]],
    "cpm": [("full", case) for case in ("base", "reversed", "reverse_map", "subset", "text_total", "upper")],
}
PROBES = [(name, mode, case) for name, modes in ROWS.items()
          for mode, case in modes + [("invalid", case) for case in SHARED | INVALID[name]]]
REFERENCES = {
    "log_transform": "Python Decimal.ln at 85 digits, NumPy linear quantiles and population SD",
    "zscore": "scipy.stats.zscore, sample standard deviation (ddof 1), missing or constant scores filled with zero",
    "describe": "NumPy global min, max, mean and population SD on complete cells",
    "cpm": "Python Fraction with declared source totals, rounded once to binary64",
}
# Match integer and metadata fields exactly. For binary32 result cells,
# use relative error with a small absolute bound for the tiny log inputs.
TOLERANCE = dict(exact=(0, 0), binary32=(1e-28, 2e-6), score=(2e-7, 2e-6), double=(0, 5e-13))


@pytest.fixture(scope="module")
def packaged(isolated_runtime):
    if not os.getenv("OPERONSI_TEST_LIBRARY_DIR"):
        pytest.skip("Requires independently supplied release wheels")
    folder = Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"])
    with TemporaryDirectory() as cache:
        root = Path(cache).resolve()
        data = root / "data"
        data.mkdir()
        runtime = install(data)
        entries = {}
        for name in ROWS:
            cpm = name == "cpm"
            library = ("operonsi-matrix", "1.3.0") if cpm else ("operonsi-seed", "2.7.0")
            key = (*library, "matrix.cpm" if cpm else "operonsi-seed." + name)
            path = folder / wheel_filename(*library)
            files = read_library_wheel(path)["files"]
            parts = {k: files[name + "/" + k] for k in ("operator.py", "operator.json", "operator.md",
                                                          "asset-plan.json", "validation.json")}
            meta = json.loads(parts["operator.json"])
            pair = meta, parts["operator.py"].decode()
            interpreter.check_trusted({key: pair})
            validation.check_files(key, pair, parts, definitions={})
            assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
            assert runtime["sha256"] == meta["assets"][0]["selector"]["sha256"] == isolated_runtime["asset_sha256"]
            assert meta["python_runtime"]["version"] == isolated_runtime["python"]
            directory = root / name
            env = interpreter._prepare(directory, meta, data)
            version = interpreter._verify_environment(env, meta, pair[1], 30)
            assert ".".join(map(str, version)) == meta["python_runtime"]["version"]
            assert not python_runtime.executable(directory).samefile(sys.executable)
            proof = dict(identity=key, wheel=path.name, wheel_sha256=sha256(path.read_bytes()).hexdigest(),
                         files={k: sha256(v).hexdigest() for k, v in parts.items()}, runtime=meta["python_runtime"],
                         runtime_sha256=runtime["sha256"], distinct_binary=True, reference_assets=isolated_runtime)
            entries[name] = env, pair, proof
        yield entries
    assert not root.exists()


def _input(name, mode, case):
    source = {"log_transform": name, "zscore": "normalize", "describe": "reduce_axis", "cpm": "normalize"}[name]
    params = {}
    source_mode = mode
    if name == "log_transform":
        params = _options(name, mode, case)
        del params["output"]
        params["base"] = str(params["base"])
    if name == "zscore":
        source_mode = "zscore"
        params["dim"] = "other" if case == "unknown" else "feature" if mode == "invalid" else mode
        if case == "axis":
            params["sample_dim"] = "feature"
    template, _ = _fixture(source, source_mode, case)
    form = _dump(template)
    info, rows = form["info"], form["data"]
    if case == "missing_code":
        assert info["missing_code"] == -999
        form["data"] = [[None if x == -999 else x for x in row] for row in rows]
        info["missing_code"] = None
    if name == "cpm":
        params["sample_key"] = "bad" if case == "unknown" else "source_id"
        info["representation"] = "measured" if case == "wrong" else "counts"
        if case == "upper":
            rows[1] = [2**53 - 7, 0, 6, 0]
        info["total"] = [int(sum(row)) + (51 if case == "subset" else 0) for row in rows]
        form["axis_info"]["sample"].append("total")
        if case == "text_total":
            info["total"] = ["00" + str(v) for v in info["total"]]
        if case == "absent":
            del info["total"]
            form["axis_info"]["sample"].remove("total")
        if case == "duplicate":
            info["source_id"][1] = info["source_id"][0]
        if case == "incomplete":
            rows[0][1] = None
        if case == "understated":
            info["total"][0] -= 1
    if case == "marker":
        info["missing_code"] = -999
    if case == "positions":
        form["labels"]["sample"]["001"] = 1
    if case == "short":
        info["batch"].pop()
    if case == "ragged":
        rows[1].pop()
    return dict(form=form), params


def _statistics(values, quantiles):
    complete = values[np.isfinite(values)]
    names = ["min", "max", "mean", "std"]
    summary = dict.fromkeys(names)
    if len(complete):
        summary = {name: float(getattr(np, name)(complete)) for name in names}
    if quantiles:
        for q in (25, 50, 75):
            summary["q" + str(q)] = float(np.percentile(complete, q)) if len(complete) else None
    else:
        summary.update(n_valid=len(complete), n_missing=values.size - len(complete))
    return summary


def _reference(name, inputs, params):
    from scipy.stats import zscore

    form = deepcopy(inputs["form"])
    data = np.asarray(form["data"], dtype=float)
    if name == "describe":
        stats = _statistics(data, False)
        labels = dict(sample={"global": 0}, feature={k: i for i, k in enumerate(stats)})
        result = dict(dims=["sample", "feature"], data=[list(stats.values())], labels=labels,
                      info=dict(missing_code=None), axis_info={})
        summary = {k: form[k] for k in ("dims", "labels", "info", "axis_info")}
        summary.update(shape=list(data.shape))
        summary["global"] = stats
        return dict(form=result, summary=summary)
    info = form["info"]
    for key in ("transform", "method", "normal_score", "representation"):
        info.pop(key, None)
    if name == "log_transform":
        raw_base = params["base"]
        base = math.e if raw_base == "e" else float(raw_base)
        shift = params.get("pseudocount", 1)
        with localcontext() as precision:
            precision.prec = 85
            divisor = 1 if raw_base == "e" else Decimal(raw_base).ln()
            form["data"] = [[float((Decimal(x) + Decimal(shift)).ln() / divisor) if x is not None else None
                             for x in row] for row in form["data"]]
        after = np.array(form["data"], dtype=float)
        missing = int(np.isnan(data).sum())
        summary = dict(before=_statistics(data, True), after=_statistics(after, True), base=base, base_input=raw_base,
                       pseudocount=shift, formula=f"log_{base:g}(x + {shift:g})", n_valid=data.size - missing,
                       n_missing=missing)
        info["representation"] = "log_transform"
    elif name == "zscore":
        dim = params["dim"]
        axis = form["dims"].index(dim)
        moved = np.moveaxis(data.copy(), axis, -1)
        for row in moved:
            valid = row[np.isfinite(row)]
            if len(valid) < 2 or np.ptp(valid) == 0:
                row[:] = 0
            else:
                row[:] = np.nan_to_num(zscore(row, nan_policy="omit", ddof=1))
        form["data"] = np.moveaxis(moved, -1, axis).tolist()
        summary = dict(dim=dim, n_samples=len(form["labels"]["sample"]), n_features=len(form["labels"]["feature"]))
        info["transform"] = "zscore"
    else:
        totals = list(map(int, info["total"]))
        form["data"] = [[float(Fraction(int(x) * 1_000_000, total)) for x in row]
                        for row, total in zip(form["data"], totals, strict=True)]
        summary = dict(samples=len(totals), features=data.shape[1], min_total=min(totals), max_total=max(totals))
        info["transform"] = "cpm"
    return dict(form=form, summary=summary)


def _measure(name, expected, observed):
    errors, differences = [], []
    for item in _compare(expected, observed):
        if "absolute" in item:
            path = item["path"]
            rule = "exact"
            if name in ("zscore", "log_transform") and path[:2] == ["form", "data"]:
                rule = "score" if name == "zscore" else "binary32"
            if name == "log_transform" and path[:2] == ["summary", "after"]:
                rule = "binary32"
            if name == "log_transform" and path[:2] == ["summary", "before"]:
                rule = "double"
            if name == "describe" and path in (["form", "data", 0, 2], ["form", "data", 0, 3],
                                               ["summary", "global", "mean"], ["summary", "global", "std"]):
                rule = "double"
            atol, rtol = TOLERANCE[rule]
            item.update(rule=rule, limit=atol + rtol * abs(item["expected"]))
            differences.append(item)
            if item["absolute"] <= item["limit"]:
                continue
        errors.append(item)
    return errors, differences


@pytest.mark.parametrize("name,mode,case", PROBES)
def test_packaged_matrix_statistics(name, mode, case, packaged, record_property):
    import scipy

    env, pair, proof = packaged[name]
    inputs, params = _input(name, mode, case)
    before = deepcopy((inputs, params))
    errors, differences = [], []
    if mode == "invalid":
        message = (SHARED | INVALID[name])[case]
        if case == "short" and name != "cpm":
            message = "axis field"
        expected = dict(reject=message)
        with pytest.raises(ValueError) as exc:
            interpreter._run(env, pair, inputs, params)
        observed = dict(exception=type(exc.value).__name__, reason=str(exc.value).splitlines()[-1])
        assert message in observed["reason"]
        state = "rejected"
    else:
        expected = _reference(name, inputs, params)
        observed = interpreter._run(env, pair, inputs, params)
        assert observed.keys() == pair[0]["outputs"].keys()
        errors, differences = _measure(name, expected, observed)
        state = "discrepancy" if errors else "pass"
    assert (inputs, params) == before
    result = dict(**proof, operator=name, case=case, mode=mode, parameters=params, inputs=inputs,
                  scope="Supplementary computation checks on released wheels. Synthetic 2D matrices.",
                  limitations="No equivalence between a historical source and a packaged identity. "
                              "Z-scores use sample variance. Legacy -999 markers converted to null only for valid inputs.",
                  reference=REFERENCES[name], versions=dict(scipy=scipy.__version__, numpy=np.__version__),
                  test_sha256=sha256(Path(__file__).read_bytes()).hexdigest(), tolerance=TOLERANCE,
                  expected=expected, observed=observed, numerical_differences=differences, errors=errors,
                  deviation=len(errors), conclusion=state, acceptance=False)
    record_property("packaged_matrix", json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))
    assert not errors, errors
