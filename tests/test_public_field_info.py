"""Run public observations through frozen graphs under docs/protocol/capsule-run.md."""

from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
from io import StringIO
import json
import math
import os
from pathlib import Path
import sys

import pandas as pd
import pytest

from field_models import penguin_calibration, penguin_mass, spray_counts
from field_observations import ID, MASS, SOURCES, observations
from field_reference import Case, conformal, declared, hourly, iris_regression, traits
from operonsi import analysis
from operonsi.capsules import exchange, frozen, interpreter
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_official_library
from scripts.build_operator_runtime import SHA256
from scripts.build_studio_libraries import BUILDERS
from test_forecast_evidence import DISCRETE
from test_official_form_formats import _node, official, workspace


def _save(path, name, data):
    if path:
        with (path / name).open("xb") as f:
            f.write(data if isinstance(data, bytes) else analysis._encode(data))


def _prepare(case, workspace, tmp_path):
    path = None
    if parent := os.getenv("OPERONSI_FIELD_OUT"):
        path = Path(parent) / case.graph["graph_id"]
        path.mkdir(parents=True)
    libraries = {node["operator"]["library_id"] for node in case.graph["nodes"]}
    for library in BUILDERS:
        if library is not build_official_library and library.LIBRARY["name"] in libraries:
            install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    assets_expected = [SHA256]
    if "tables" in libraries:
        from operonsi.assets import blob_store
        from test_tables_validation_evidence import MAPPING

        receipt = blob_store.add_asset(workspace.data, str(MAPPING))
        assert receipt["sha256"] == case.details["mapping"]
        assets_expected.append(receipt["sha256"])
    versions = {name: version(name) for name in ("numpy", "pandas", "scipy", "scikit-learn", "statsmodels",
                                                "crepes", "ruptures", "hmmlearn")}
    versions.update(case.details.get("reference_versions", {}))
    _save(path, "inputs.json", case.raw)
    _save(path, "expected.json", dict(methods=case.expected, provenance=case.details, software=versions,
          python=sys.version, platform=sys.platform, runtime_sha256=SHA256, acceptance=False,
          comparison="abs <= atol + rtol * abs(reference); relative denominator floor 1e-12. "
                     "Exact identifiers, axis bindings, annotations, missingness and discrete results."))
    spec = json.dumps(case.graph)
    saved = workspace.save(spec)
    rev, ordered = saved["revision"], saved["graph"]
    assert rev == analysis._digest(ordered)
    by_id = sorted(case.graph["nodes"], key=lambda n: n["id"])
    assert dict(ordered, nodes=sorted(ordered["nodes"], key=lambda n: n["id"])) == dict(case.graph, nodes=by_id)
    case.graph = ordered
    portable = workspace.export_graph(spec)
    _save(path, portable["filename"], portable["document"].encode())
    cap = workspace.build(rev, json.dumps(case.raw))["capsule_id"]
    attachment = workspace.export_capsule(cap, format="operonsi")["files"][exchange.NAME]
    packed = b64decode(attachment["content"], validate=True)
    _save(path, exchange.NAME, packed)
    assert sha256(packed).hexdigest() == attachment["sha256"]
    plan = json.loads(exchange.unpack(packed))
    graph, inputs, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert graph == case.graph and inputs == case.raw
    assets = json.loads(plan["files"]["asset-plan.json"])
    assert sorted(item["sha256"] for item in assets["entries"]) == sorted(assets_expected)
    return cap, path, ops


def _compare(expected, observed):
    ref, actual = expected["form"], observed["form"]
    for k in ["dims", "labels", "axis_info", "info"]:
        assert analysis._encode(actual[k]) == analysis._encode(ref[k]), k
    assert set(actual) == set(ref)
    differences, missing, relative_checks = [], [], []
    fields = sorted(ref["labels"]["feature"], key=ref["labels"]["feature"].get)
    integers = DISCRETE | {"n_valid", "n_missing", "df_num", "df_denom", "n", "df", "n_bins", "events"}
    # PRESS reports p as the number of fitted coefficients. Other models use p for a probability.
    if "press" in fields:
        integers.add("p")

    def check(key, x, y, discrete=False):
        if x is None:
            assert y is None, key
            missing.append(key)
        elif isinstance(x, dict):
            assert x.keys() == y.keys(), key
            for k, v in x.items():
                check(key + "/" + k, v, y[k])
        elif isinstance(x, list):
            if key in expected.get("numeric_lists", []):
                assert type(y) is list and len(x) == len(y), key
                for index, (a, b) in enumerate(zip(x, y, strict=True)):
                    check(f"{key}/{index}", a, b)
            else:
                assert analysis._encode(x) == analysis._encode(y), key
        elif type(x) in (int, float):
            assert type(y) in (int, float) and math.isfinite(x) and math.isfinite(y), key
            delta = abs(x-y)
            exact = discrete or type(x) is int
            if exact:
                assert delta == 0 and type(y) is int, (key, x, y)
            else:
                assert delta <= expected["atol"] + expected["rtol"] * abs(x), (key, x, y, delta)
            differences.append([key, delta, delta / max(1e-12, abs(x))])
        else:
            assert type(x) is type(y) and x == y, key

    for i, (row, values) in enumerate(zip(ref["data"], actual["data"], strict=True)):
        for j, (x, y) in enumerate(zip(row, values, strict=True)):
            field = fields[i if ref["dims"][0] == "feature" else j]
            # read_table projects numeric CSV fields to binary64, including input symbols.
            # Integer output types are checked separately from exact input equality.
            integer = field in integers and expected["summary"] is not None
            if field in expected.get("positive_relative", {}):
                assert type(y) is float and y > 0 and x > 0
                assert abs(y-x) <= expected["positive_relative"][field]*x, (field, x, y)
                relative_checks.append([i, field, abs(y-x)/x])
            if field == "p" and "p" not in integers and expected["summary"] is not None and x is not None:
                assert type(y) is float and 0 <= y <= 1
            if "solver" in expected and field == "p":
                if x is None:
                    assert y is None and math.exp(values[fields.index("log_p")]) == 0
                else:
                    assert y > 0 and math.isclose(x, y, rel_tol=expected["solver"]["positive_p_rtol"])
            check(f"{i}/{j}", x, y, integer)
    if expected["summary"] is None:
        assert observed.keys() == {"form"}
    else:
        port = expected.get("log_port", "summary")
        assert observed.keys() == {"form", port}
        summary = observed[port].copy()
        if "solver" in expected:
            iterations = summary.pop("iterations")
            low, high = expected["solver"]["iterations"]
            assert type(iterations) is int and low <= iterations <= high
        check("summary", expected["summary"], summary)
    names = actual["axis_info"].get("sample", [])
    return dict(conclusion="pass", sample_annotations=names, annotation_cells=len(actual["labels"]["sample"])*len(names),
                axes_sha256=analysis._digest(actual["axis_info"]), info_sha256=analysis._digest(actual["info"]),
                max_abs=max(e[1] for e in differences), max_relative=max(e[2] for e in differences),
                errors_location_absolute_relative=differences, missing=missing,
                positive_relative_by_row_field=relative_checks)


def _writer(text, source):
    fields = sorted(source["labels"]["feature"], key=source["labels"]["feature"].get)
    names = source["axis_info"].get("sample", [])
    rows = pd.read_csv(StringIO(text), dtype=str, na_filter=False)
    assert rows.columns.tolist() == fields + names
    assert rows[names].to_dict("list") == {k: list(map(str, source["info"][k])) for k in names}
    numeric = [[None if x == "" else float(x) for x in row] for row in rows[fields].to_numpy()]
    assert numeric == source["data"]
    # CSV headers can still mention original units after a transformation.
    return dict(reference="pandas.read_csv", conclusion="pass", rows=len(rows), max_abs=0, max_relative=0,
                sample_annotations=names, annotation_cells=len(names)*len(rows),
                not_encoded=sorted(set(source["info"])-set(names)), sample_axis_labels_serialized=False,
                feature_labels=fields, typed_units_serialized=False)


def audit(case, record):
    assert record["retain_forms"] and not record.get("reused_steps")
    assert record["result_sha256"] == analysis._digest(record["result"])
    result, forms = {}, {}
    for step in record["steps"]:
        name, outputs = step["id"], step["outputs"]
        assert step["status"] == "succeeded"
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in outputs.items()}
        if name == "to_mtx":
            from field_formats import matrix_reread

            for port, text in outputs.items():
                assert record["result"][port] == text
                assert record["file_sha256"][port] == sha256(text.encode()).hexdigest()
            check = matrix_reread(outputs, forms["selected"])
        elif name.startswith("write_"):
            key = name.removeprefix("write_")
            text = record["result"][key]
            assert outputs == {"csv": text} and record["file_sha256"][key] == sha256(text.encode()).hexdigest()
            check = _writer(text, forms[key])
        else:
            check = _compare(case.expected[name], outputs)
            forms[name] = outputs["form"]
            node, = [n for n in case.graph["nodes"] if n["id"] == name]
            prev = [v.split(".")[0] for v in node["inputs"].values() if not v.startswith("input.")]
            if "recheck_adjustment" in case.expected[name]:
                from test_statistics_validation_evidence import LIMIT, reference

                source, = prev
                raw = [row[0] for row in forms[source]["data"]]
                _, _, direct = reference(name, raw)
                differences = [abs(x-y[0]) for x, y in zip(direct, forms[name]["data"], strict=True)]
                assert max(differences) <= LIMIT
                assert all(d <= x*5e-13 for d, x in zip(differences, direct, strict=True))
                check["adjustment_on_observed_input"] = dict(expected=direct, max_abs=max(differences),
                                                             atol=LIMIT, rtol=5e-13)
            annotations = set(check["sample_annotations"])
            check["omitted_by_input"] = {p: sorted(set(forms[p]["axis_info"].get("sample", []))-annotations)
                                         for p in prev}
        result[name] = dict(check, **{k: step[k] for k in ("operator", "metadata_sha256", "source_sha256")})
    assert set(forms) == set(case.expected)
    assert set(record["result"]) == set(case.graph["outputs"])
    return result


@pytest.mark.parametrize("case_fn", [traits, conformal, hourly, iris_regression,
                                     penguin_calibration, penguin_mass, spray_counts])
def test_field_comparisons(case_fn, workspace, tmp_path, record_property):
    run_field_case(case_fn(), workspace, tmp_path, record_property)


def run_field_case(case, workspace, tmp_path, record_property):
    cap, path, ops = _prepare(case, workspace, tmp_path)
    try:
        record = workspace.run(cap, retain_forms=True)
    except analysis.AnalysisError as exc:
        if run := exc.details.get("run_id"):
            _save(path, "unexpected.json", workspace.result(cap, run, include_failed=True))
        raise
    _save(path, "record.json", dict(record=record, sha256=analysis._digest(record)))
    for key, text in record["result"].items():
        filename = key + ".csv"
        if case.graph["outputs"][key].startswith("to_mtx."):
            from test_matrix_market_exchange import NAMES

            filename = NAMES[key]
        _save(path, filename, text.encode())
    interpreter.verify_record(record, case.graph, ops)
    results = audit(case, record)
    report = dict(run=record["run_id"], capsule=cap, steps=results, acceptance=False,
                  same_physical_device=True, independent_physical_recomputations_added=0)
    _save(path, "comparison.json", report)
    record_property("field", json.dumps(dict(run=record["run_id"], capsule=cap, steps=len(results),
                                             comparison_sha256=analysis._digest(report))))


def _negative(mode):
    case = Case("rejected_" + mode)
    origin = "huairou" if mode in ("huairou", "gaps") else "penguins"
    raw, table, fields, annotations, case.details = observations(origin)
    if mode in SOURCES:
        # Give the reader the actual numeric NA spelling first.
        case.read("source", table, fields, annotations[1:])
        case.raw["source"] = raw
        return case, "source", "Use numeric data"
    if mode == "gaps":
        case.read("source", table, ["PM2.5"], annotations)
        op = declared("forecast.changepoints", dict(form="source.form"),
                      value="PM2.5", sample_key=ID, min_size=12, penalty=100.)
        case.graph["nodes"].append(dict(op, id="segments"))
        case.write("segments")
        return case, "segments", "complete series"
    if mode == "duplicate":
        case.read("source", table, [MASS], annotations)
        op = declared("forecast.local_level", dict(form="source.form"), value=MASS,
                      sample_key="Individual ID", process_variance=4., observation_variance=9.)
        case.graph["nodes"].append(dict(op, id="duplicate"))
        case.write("duplicate")
        return case, "duplicate", "unique nonempty text sample IDs"
    assert mode == "island"
    changed = table.copy()
    other = table.index[table.Island != table.Island.iloc[0]][0]
    changed.loc[[0, other], "Island"] = table.loc[[other, 0], "Island"].to_numpy()
    case.details["swapped_island_ids"] = table.loc[[0, other], ID].tolist()
    case.read("source", table, [MASS], annotations)
    case.read("changed", changed, [MASS], annotations)
    op = declared("alignment.join", dict(left="source.form", right="changed.form"),
                  left_key=ID, right_key=ID, how="exact", prefix="other_")
    case.graph["nodes"].append(dict(op, id="conflict"))
    case.write("conflict")
    return case, "conflict", "Conflicting sample annotations for Island"


@pytest.mark.parametrize("mode", [*SOURCES, "gaps", "duplicate", "island"])
def test_field_limits(mode, workspace, tmp_path, record_property):
    run_field_rejection(*_negative(mode), workspace, tmp_path, record_property)


def run_field_rejection(case, node, message, workspace, tmp_path, record_property):
    case.details["expected_failure"] = dict(node=node, message=message)
    cap, path, _ = _prepare(case, workspace, tmp_path)
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    record = workspace.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
    _save(path, "record.json", dict(record=record, sha256=analysis._digest(record)))
    assert "result" not in record and "file_sha256" not in record
    assert record["status"] == record["steps"][-1]["status"] == "failed"
    assert record["steps"][-1]["id"] == node and message in record["error"]["message"]
    for step in record["steps"][:-1]:
        _compare(case.expected[step["id"]], step["outputs"])
    report = dict(capsule=cap, run=record["run_id"], expected=case.details["expected_failure"],
                  error=record["error"], conclusion="expected_rejection", acceptance=False)
    _save(path, "comparison.json", report)
    record_property("rejection", json.dumps(report))


@pytest.mark.parametrize("change", ["missing", "annotation", "label", "axis", "transform", "numeric"])
def test_field_detects_corruption(change):
    entry = traits().expected["logged"]
    original = dict(form=entry["form"], summary=entry["summary"])
    altered = deepcopy(original)
    form = altered["form"]
    if change == "missing":
        form["data"][3][0] = 0.
    elif change == "annotation":
        form["info"]["Individual ID"].reverse()
    elif change == "label":
        form["labels"]["sample"]["0"] = 1
    elif change == "axis":
        form["axis_info"]["sample"].pop()
    elif change == "transform":
        del form["info"]["representation"]
    else:
        form["data"][0][0] += .01
    with pytest.raises(AssertionError):
        _compare(entry, altered)


@pytest.mark.parametrize("change", ["probability", "underflow", "iterations", "missing_id", "term_order"])
def test_field_detects_model_corruption(change):
    entry = penguin_mass().expected["gamma"]
    result = deepcopy(dict(form=entry["form"], summary=dict(entry["summary"], iterations=8)))
    _compare(entry, result)
    if change == "probability":
        result["form"]["data"][1][3] *= 2
    elif change == "underflow":
        result["form"]["data"][0][3] = 0.
    elif change == "iterations":
        result["summary"]["iterations"] = 0
    elif change == "missing_id":
        result["summary"]["excluded_ids"].pop()
    else:
        result["form"]["info"]["term"].reverse()
    with pytest.raises(AssertionError):
        _compare(entry, result)
