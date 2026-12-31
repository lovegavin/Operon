"""Public table writer controls and isolated probes per docs/protocol/operator.md."""

from base64 import b64decode
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

import pytest

from operonsi import analysis
from operonsi.capsules import exchange, frozen, interpreter, python_runtime
from operonsi.capsules.validation import canonical
from operonsi.libraries import install_library
from public_table_pins import DATA_COMMIT, FILES
from runtime_assets import install
from scientific_observations import digest, identity, observed
from scripts.build_operator_runtime import SHA256
from scripts.check_form_info import check_output
from test_candidate_exchange import _catalog
from test_matrix_market import _reference as decode_mtx
from test_packaged_scientific_replay import MATRIX, SEED, _packages, _write
from test_scientific_invalid_inputs import _invalid_forms
from test_table_observations import SOURCES, SVG, _input
from test_tables_validation_evidence import AGGREGATE, _query

CSV, MTX, REPORT, BAR = "operonsi-seed.to_csv", "matrix.to_mtx", "report.summary", "chart.bar"
WRITERS = {CSV: "write_air", MTX: "write_counts", REPORT: "summary", BAR: "chart"}
LIMITS = dict(csv=0, matrix=0, integer=0, label=0, display_relative=5e-12, svg_absolute=0.000500001,
              reader_absolute=1e-12)
REQUIRED = "reject"
UNKNOWN = "undetermined"
OUT = "OPERONSI_WRITER_BOUNDARIES_OUT"


def _inputs():
    import pandas as pd
    from field_observations import observations
    from field_reference import Case, declared

    case = Case("writer_boundaries")
    _, air, fields, notes, detail = observations("huairou")
    case.read("air", air, fields, notes)
    case.write("air")
    source = Path(os.environ["OPERONSI_PUBLIC_INPUTS"]) / "InsectSprays.csv"
    raw = source.read_bytes()
    size, pin = FILES["InsectSprays"]
    assert sha256(raw).hexdigest() == pin
    data = pd.read_csv(BytesIO(raw), dtype={"rownames": str})
    assert len(data) == size and data.rownames.is_unique and (data["count"] == 0).any()
    case.read("counts", data, ["count"], ["rownames", "spray"], counts=True)
    assert case.raw["counts"] == raw.decode()
    mtx = declared(MTX, {"form": "counts.form"}, sample_key="rownames")
    case.graph["nodes"].append(dict(mtx, id=WRITERS[MTX]))
    case.graph["outputs"].update({k: "write_counts." + k for k in ("matrix", "features", "barcodes")})
    case.raw["csv"] = _input("iris")
    group = analysis._group_graph("sepal_width", "petal_length")
    case.graph["nodes"].extend(group["nodes"])
    for key in ("inputs", "outputs"):
        case.graph[key].update(group[key])
    iris = pd.read_csv(StringIO(case.raw["csv"]), dtype=str)
    labels = iris[["sepal_width", "petal_length"]].to_csv(index=False)
    groups = _query(labels, AGGREGATE)
    assert sum(row["count"] for row in groups) == len(iris) == 150 and len(groups) == 23
    case.details = dict(air=detail, counts=dict(
        url=f"https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/{DATA_COMMIT}/csv/datasets/{source.name}",
        sha256=pin, rows=size, field="count", id="rownames", annotation="spray"),
        iris=dict(source=SOURCES["iris"], group="sepal_width", value="petal_length", sql=AGGREGATE,
                  comparison="SQLite aggregates on the two source columns. Each sepal width is a text label."))
    return case, groups


def _group_input(outputs, groups):
    form = outputs["form"]
    assert form["axis_info"] == {} and form["info"] == {"missing_code": None}
    assert form["dims"] == ["sample", "feature"]
    assert form["labels"] == dict(feature={"count": 0, "sum": 1, "mean": 2},
                                 sample={row["group"]: i for i, row in enumerate(groups)})
    differences = []
    for row, log, target in zip(form["data"], outputs["groups"], groups, strict=True):
        n, total, mean = row
        assert log == dict(group=target["group"], count=n, sum=total, mean=mean)
        assert type(n) is int and n == target["count"]
        differences.append(dict(label=target["group"], count=0, sum=abs(total - target["sum"]),
                                mean=abs(mean - target["mean"])))
    assert max(max(d["sum"], d["mean"]) for d in differences) <= LIMITS["reader_absolute"]
    return differences


def _capsule(case, ws, out, rows, packages):
    graph = json.dumps(case.graph)
    saved = ws.save(graph)
    assert ws.check(saved["revision"])["valid"]
    _write(out / (out.name + ".opgraph"), ws.export_graph(graph)["document"].encode())
    _write(out / "inputs.json", canonical(case.raw))
    capsule = ws.build(saved["revision"], json.dumps(case.raw))["capsule_id"]
    try:
        run = ws.run(capsule, retain_forms=True)
    except analysis.AnalysisError as exc:
        if run_id := exc.details.get("run_id"):
            _write(out / "failed.json", canonical(ws.result(capsule, run_id, include_failed=True)))
        raise
    files = ws.export_capsule(capsule, run["run_id"], format="operonsi")["files"]
    data = b64decode(files[exchange.NAME]["content"], validate=True)
    assert sha256(data).hexdigest() == files[exchange.NAME]["sha256"]
    _write(out / exchange.NAME, data)
    _write(out / "record.json", files["record.json"]["content"].encode())
    ordered, inputs, ops, record = observed(out)
    assert record == run and run["status"] == "succeeded" and not run.get("reused_steps")
    assert inputs == case.raw and ordered == saved["graph"]
    assert run["result_sha256"] == analysis._digest(run["result"])
    assert run["result"].keys() == run["file_sha256"].keys() == ordered["outputs"].keys()
    assert {key for key in rows if rows[key]["role"] == "writer"} == {k for k in ops if k[2] in WRITERS}
    catalog, changes = _catalog(ops, {}, rows, packages)
    assert not changes and catalog == ops
    plan = json.loads(exchange.unpack(data))
    for item in frozen.describe_verified(plan, ordered, ops)["operators"]:
        files = catalog.companions[identity(item)]
        assert item["documentation"]["markdown"].encode() == files["operator.md"]
        assert item["validation"]["json"].encode() == files["validation.json"]
    steps = {s["id"]: s for s in record["steps"]}
    for key, value in run["result"].items():
        step, port = ordered["outputs"][key].split(".")
        assert steps[step]["outputs"][port] == value
        item, = ws.export(capsule, run["run_id"], output=key)["files"].values()
        assert item["content"] == value and item["sha256"] == run["file_sha256"][key]
        assert sha256(value.encode()).hexdigest() == item["sha256"]
        _write(out / (key + "." + port), value.encode())
    assert all(steps[k]["outputs"] == {"form": v["form"]} for k, v in case.expected.items())
    return ordered, catalog, steps, record


def _decode_report(text):
    first, blank, *lines = text.splitlines()
    assert blank == ""
    size, count = re.fullmatch(r"分组汇总：共 (\d+) 组，(\d+) 个有效值。", first).groups()
    rows = []
    for line in lines:
        name, n, total, mean = re.fullmatch(r'(".*")：有效值 (\d+) 个，合计 (\S+)，均值 (\S+)。', line).groups()
        rows.append(dict(group=json.loads(name), count=int(n), sum=float(total), mean=float(mean)))
    assert int(size) == len(rows) and int(count) == sum(r["count"] for r in rows)
    return rows


def _bars(text, groups):
    from matplotlib.figure import Figure

    # The same 460-unit plot area and three-decimal coordinates as the wheel comparison.
    axis = Figure(figsize=(4.6, 3), dpi=100).add_axes([0, 0, 1, 1])
    means = [row["mean"] for row in groups]
    assert min(means) > 0
    axis.set_xlim(0, max(means))
    bars = axis.barh([row["group"] for row in groups], means)
    target, actual = [], []
    root = ElementTree.fromstring(text)
    assert root.tag == SVG + "svg"
    for entry, row, patch in zip(root.findall(SVG + "g"), groups, bars, strict=True):
        box = patch.get_window_extent()
        target.append(dict(group=row["group"], mean=row["mean"], x=float(box.xmin), width=float(box.width)))
        name, value = entry.findall(SVG + "text")
        assert entry.findtext(SVG + "title") == f"{name.text}: {value.text}"
        rect, = entry.findall(SVG + "rect")
        actual.append(dict(group=name.text, mean=float(value.text), x=float(rect.get("x")) - 208,
                           width=float(rect.get("width"))))
    return target, actual


def _compare(name, output, expected, groups):
    if name == CSV:
        import pandas as pd

        df = pd.read_csv(StringIO(output["csv"]), dtype=str, na_filter=False, engine="c")
        fields = sorted(expected["labels"]["feature"], key=expected["labels"]["feature"].get)
        keep = expected["axis_info"]["sample"]
        assert df.columns.tolist() == fields + keep
        numeric = [[float(v) if v else None for v in row] for row in df[fields].to_numpy()]
        assert df[keep].to_dict("list") == {k: expected["info"][k] for k in keep}
        assert numeric == expected["data"]
        missing = [[i, j] for i, row in enumerate(numeric) for j, v in enumerate(row) if v is None]
        assert len(missing) == 37
        return dict(reference="pandas.read_csv", expected_form="inputs.form", observed=numeric,
                    annotations=df[keep].to_dict("list"), fields=fields, missing=missing,
                    deviation=0, metric="exact values, text, order and missing positions",
                    lost=["labels.sample", "feature annotations including unit", "Form properties"])
    if name == MTX:
        target = dict(samples_by_features=expected["data"], features=[["count"]],
                      barcodes=[[v] for v in expected["info"]["rownames"]])
        actual = decode_mtx(output)
        assert target == actual
        return dict(reference="scipy.io.mmread and pandas.read_csv", expected=target, observed=actual,
                    deviation=0, metric="exact matrix including implicit zeros, axis IDs and order",
                    lost=["labels.sample", "spray", "unit", "representation", "missing_code"])
    if name == REPORT:
        target, actual = groups, _decode_report(output["report"])
        method, omitted = "sqlite3 AVG, SUM and COUNT with JSON decoding of labels", []
    else:
        assert name == BAR
        target, actual = _bars(output["svg"], groups)
        method, omitted = "SQLite AVG, Matplotlib Axes.barh, XML decoding of SVG", ["count", "sum"]
    differences = []
    for ref, obs in zip(target, actual, strict=True):
        assert obs["group"] == ref["group"] and ref.keys() == obs.keys()
        for key, value in ref.items():
            if key == "group":
                continue
            error = abs(obs[key] - value)
            limit = (LIMITS["integer"] if key == "count" else LIMITS["svg_absolute"] if key in {"x", "width"}
                     else abs(value) * LIMITS["display_relative"])
            differences.append(dict(label=ref["group"], field=key, absolute=error, limit=limit,
                                    relative=error / abs(value) if value else None))
    assert all(d["absolute"] <= d["limit"] for d in differences)
    return dict(reference=method, expected=target, observed=actual, deviation=differences,
                lost=["unit", "axis annotations", "Form properties", *omitted])

def _changes(name, form):
    for fault, value in _invalid_forms(form):
        yield fault, "structure", REQUIRED, value
    samples, labels = form["labels"]["sample"], form["labels"]["feature"]
    first = next(iter(samples))
    # The original to_csv failure used one row. Also exercise an out-of-range
    # position on the complete table, independently of duplicate positions.
    patches = {
        "invalid_position": (["labels", "sample", first], len(samples)),
        "boolean_position": (["labels", "feature", min(labels, key=labels.get)], False),
        "short_unit_annotation": (["info", "unit"], form["info"]["unit"][:-1]),
        "duplicate_axis_binding": (["axis_info", "feature"], ["unit", "unit"]),
        "invalid_axis": (["axis_info", "absent"], []),
        "nested_feature_annotation": (["info", "unit", 0], ["nested"]),
    }
    for fault, (keys, value) in patches.items():
        row = deepcopy(form)
        current = row
        for key in keys[:-1]:
            current = current[key]
        current[keys[-1]] = value
        yield fault, "structure", REQUIRED, row

    if name in (BAR, REPORT):
        mean = labels["mean"]
        for fault, key, value in [("boolean_mean", mean, True), ("missing_mean", mean, None)]:
            row = deepcopy(form)
            row["data"][0][key] = value
            yield fault, "structure" if value is True else "precondition", REQUIRED, row
        if name == REPORT:
            for fault, key, value in [("zero_count", "count", 0), ("floating_count", "count", 1.0),
                                      ("missing_sum", "sum", None)]:
                row = deepcopy(form)
                row["data"][0][labels[key]] = value
                yield fault, "precondition", REQUIRED, row
            # This writer promises to render the input, with no sum / count consistency guarantee.
            row = deepcopy(form)
            row["data"][0][mean] += 1
            yield "inconsistent_statistics", "advisory", UNKNOWN, row
    elif name == MTX:
        for fault, value in [("missing_count", None), ("negative_count", -1), ("fraction", 1.5),
                              ("above_exact_limit", 2**53)]:
            row = deepcopy(form)
            row["data"][0][0] = value
            yield fault, "precondition", REQUIRED, row
        for fault, value in [("duplicate_identifier", form["info"]["rownames"][1]), ("empty_identifier", "")]:
            row = deepcopy(form)
            row["info"]["rownames"][0] = value
            yield fault, "precondition", REQUIRED, row
        row = deepcopy(form)
        del row["info"]["representation"]
        yield "unknown_counts", "precondition", REQUIRED, row
        row = deepcopy(form)
        row["info"]["transform"] = "scaled"
        yield "conflicting_counts", "precondition", REQUIRED, row
    else:
        assert name == CSV
        row = deepcopy(form)
        row["data"][0][0] = "NA"
        yield "text_sentinel", "structure", REQUIRED, row
        row = deepcopy(form)
        key = next(iter(labels))
        row["info"][key] = list(samples)
        row["axis_info"]["sample"].append(key)
        yield "duplicate_csv_header", "precondition", REQUIRED, row

    # Only the MTX writer expressly requires absence of stale rank parameters.
    row = deepcopy(form)
    row["info"]["method"] = "average"
    yield "orphan_rank_method", "info", REQUIRED if name == MTX else UNKNOWN, row


def _guard(check, value):
    try:
        check(value)
    except ValueError as exc:
        return str(exc)
    return None


def _probe(env, pair, source, params, baseline):
    metadata, _ = pair
    port, = metadata["inputs"]
    tests = []
    for fault, category, expected, changed in _changes(metadata["operator_id"], source):
        values = {port: changed}
        item = dict(fault=fault, category=category, expected=expected, inputs_sha256=analysis._digest(values),
                    upstream_guard_error=_guard(interpreter._validate_form, changed),
                    development_info_error=_guard(check_output, changed))
        if category == "structure":
            assert item["upstream_guard_error"], fault
        if category == "info":
            assert item["development_info_error"], fault
        try:
            out = interpreter._run(env, pair, values, params)
        except ValueError as exc:
            error = str(exc)
            crash = not error or "Traceback (most recent call last)" in error or "operator exited with status" in error
            item.update(outcome="worker_error" if crash else "rejected", error=error)
        else:
            assert out.keys() == metadata["outputs"].keys()
            interpreter._validate_values(out, metadata["outputs"])
            item.update(outcome="accepted", outputs_sha256=analysis._digest(out),
                        same_as_valid_output=canonical(baseline) == canonical(out))
            if not item["same_as_valid_output"]:
                item["outputs"] = out
        item["conclusion"] = ("fail" if item["outcome"] == "worker_error" else UNKNOWN if expected == UNKNOWN
                              else "pass" if item["outcome"] == "rejected" else "fail")
        tests.append(item)
    assert len(tests) == len({r["fault"] for r in tests}) == len({r["inputs_sha256"] for r in tests})
    return tests


def _measure(root, key, pair, row, graph, steps, case, groups):
    metadata, source = pair
    name = key[2]
    node, = [n for n in graph["nodes"] if n["id"] == WRITERS[name]]
    params = node["params"]
    port, = node["inputs"]
    origin = node["inputs"][port].split(".")[0]
    original = steps[origin]["outputs"]["form"]
    expected = case.expected[origin]["form"] if origin in case.expected else original
    baseline = steps[node["id"]]["outputs"]
    with TemporaryDirectory() as folder:
        worker = Path(folder).resolve() / "operator"
        env = interpreter._prepare(worker, metadata, root)
        python = interpreter._verify_environment(env, metadata, source, 30)
        binary = python_runtime.executable(worker)
        assert not binary.samefile(sys.executable)
        execution = dict(python=python, executable_sha256=digest(binary), runtime=metadata["python_runtime"])
        inputs = {port: deepcopy(original)}
        inputs_hash = analysis._digest(inputs)
        assert canonical(interpreter._run(env, pair, inputs, params)) == canonical(baseline)
        assert analysis._digest(inputs) == inputs_hash
        # Add known units and an unrelated property without changing the observations.
        form = inputs[port]
        units = {"count": "observations", "mean": "cm", "sum": "cm"}
        if name == CSV:
            units = case.details["air"]["source"]["units"]
        fields = form["labels"]["feature"]
        form["axis_info"]["feature"] = ["unit"]
        form["info"].update(unit=[units[k] for k in sorted(fields, key=fields.get)], test_note="omission control")
        interpreter._validate_form(form)
        check_output(form)
        context_hash = analysis._digest(inputs)
        output = interpreter._run(env, pair, inputs, params)
        assert canonical(output) == canonical(baseline)
        readback = _compare(name, output, expected, groups)
        tests = _probe(env, pair, form, params, output)
        assert analysis._digest(inputs) == context_hash
    return dict(identity=key, base=identity(node["operator"]), files=row["files"], execution=execution,
                metadata_sha256=analysis._digest(metadata), source_sha256=sha256(source.encode()).hexdigest(),
                role="writer", parameters=params, inputs=inputs, inputs_sha256=context_hash,
                original_input_sha256=inputs_hash, outputs=output, outputs_sha256=analysis._digest(output),
                positive=dict(readback=readback, unchanged_after_extra_metadata=True,
                              caller_inputs_unchanged=True, conclusion="pass"),
                negative=tests, counts=Counter(t["conclusion"] for t in tests))

def _pinned(name):
    path = Path(os.environ[name])
    pin = os.environ[name + "_SHA256"]
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == pin
    return json.loads(raw, object_pairs_hook=interpreter._unique_fields), pin


def _summarize(results):
    tests = [t for row in results for t in row["negative"]]
    return dict(operators=len(results), positive_pass=sum(row["positive"]["conclusion"] == "pass" for row in results),
                rejection_pass=sum(row["counts"]["fail"] == 0 for row in results),
                independent_physical_devices_added=0,
                outcomes=Counter(t["conclusion"] for t in tests),
                failures=Counter(t["fault"] for t in tests if t["conclusion"] == "fail"),
                upstream_blocked=sum(t["conclusion"] == "fail" and t["upstream_guard_error"] is not None
                                     for t in tests))


@pytest.fixture(scope="module")
def writer_measurements(tmp_path_factory):
    if not os.getenv(OUT):
        pytest.skip("Set OPERONSI_WRITER_BOUNDARIES_OUT and the pinned public, package and probe inputs")
    scratch = tmp_path_factory.mktemp("writer-controls")
    out = Path(os.environ[OUT])
    out.mkdir(parents=True)
    manifest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    historical, history_pin = _pinned("OPERONSI_WRITER_INVALID")
    candidates, candidate_pin = _pinned("OPERONSI_WRITER_CANDIDATES")
    assert historical["sums_sha256"] == candidates["base_sums_sha256"] == manifest
    assert candidates["registered"] is False and not historical["acceptance"]
    copies = scratch / "wheels"
    rows, packages, _ = _packages(Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]), manifest, copies)
    writers = {key: row for key, row in rows.items() if row["role"] == "writer"}
    assert {k[2] for k in writers} == WRITERS.keys()
    bases = {tuple(r["base"]): r for r in candidates["results"] if r["role"] == "writer"}
    previous = {tuple(r["identity"]): r for r in historical["results"] if tuple(r["identity"]) in writers}
    assert previous.keys() == writers.keys()
    assert bases.keys() == {k for k, row in previous.items() if not row["all_rejected"]}
    case, groups = _inputs()
    design = dict(acceptance=False, sums_sha256=manifest, previous_invalid_sha256=history_pin,
                  previous_candidate_sha256=candidate_pin, sources=case.details, method_limits=LIMITS,
                  scope="Pinned public tables, one local capsule with four writers. Direct probes replay the writer "
                        "inputs with feature units. Candidate files are checked and tested outside capsule admission.",
                  limitations=["No network or cross-device test", "Worker isolation verifies caller inputs only",
                               "No inference on applicability outside this format or on statistical methods",
                               "Writer fault expectations exclude consistency of derived statistics and metadata "
                               "unrelated to declared preconditions. Development metadata checks are separate."],
                  platform=sys.platform, python=sys.version, runtime_sha256=SHA256,
                  versions={n: version(n) for n in ("scipy", "matplotlib", "pandas", "numpy")},
                  test_sha256=digest(Path(__file__)), groups=groups)
    design["versions"]["sqlite"] = sqlite3.sqlite_version
    _write(out / "design.json", canonical(design))

    ws = analysis.Workspace(scratch / "data", {"username": "alice", "created_at": "test"})
    install(ws.data)
    for key in (SEED, MATRIX):
        row, = [v for k, v in writers.items() if k[:2] == key]
        assert install_library(ws.data, copies / row["wheel"])["digest"] == row["wheel_sha256"]
    path = out / case.graph["graph_id"]
    graph, catalog, steps, run = _capsule(case, ws, path, rows, packages)
    grouped_errors = _group_input(steps["grouped"]["outputs"], groups)
    proposal, changes = _catalog(catalog, bases, rows, packages)
    assert changes.keys() == bases.keys()
    results = {"current": [], "candidate": []}
    for base, row in sorted(writers.items()):
        past = previous[base]["baseline"]
        assert row["files"]["operator.py"] == past["source_sha256"]
        assert analysis._digest(catalog[base][0]) == past["metadata_sha256"]
        entry = _measure(ws.data, base, catalog[base], row, graph, steps, case, groups)
        entry.update(wheel=row["wheel"], wheel_sha256=row["wheel_sha256"],
                     previous_failures=[t["fault"] for t in previous[base]["tests"] if t["outcome"] == "accepted"])
        failed = {t["fault"] for t in entry["negative"] if t["conclusion"] == "fail"}
        entry["previous_faults_reproduced"] = sorted(failed.intersection(entry["previous_failures"]))
        results["current"].append(entry)
        if base in changes:
            key = changes[base]
            assert not interpreter.has_approved_identity(key)
            compared = _measure(ws.data, key, proposal[key], bases[base], graph, steps, case, groups)
            assert compared["inputs_sha256"] == entry["inputs_sha256"]
            assert [(t["fault"], t["inputs_sha256"], t["expected"]) for t in compared["negative"]] == [
                (t["fault"], t["inputs_sha256"], t["expected"]) for t in entry["negative"]]
            compared.update(registered=False, capsule_run=False)
            results["candidate"].append(compared)
    summary = {scope: _summarize(items) for scope, items in results.items()}
    receipt = dict(acceptance=False, design_sha256=digest(out / "design.json"), summary=summary, results=results,
                   grouped_reader_absolute_errors=grouped_errors,
                   capsule=run["capsule_id"], run=run["run_id"], file_sha256=run["file_sha256"],
                   steps={k: {field: s[field] for field in ("operator", "metadata_sha256", "source_sha256",
                                                            "outputs_sha256")} for k, s in steps.items()},
                   archive={p.name: digest(p) for p in path.iterdir()})
    _write(out / "results.json", canonical(receipt))
    return receipt


@pytest.mark.parametrize("scope,name", [("current", n) for n in WRITERS] +
                         [("candidate", n) for n in WRITERS if n != MTX])
def test_writer_rejection_on_public_controls(scope, name, writer_measurements, record_property):
    entry, = [r for r in writer_measurements["results"][scope] if r["identity"][2] == name]
    record_property("writer_probe", canonical(dict(scope=scope, identity=entry["identity"], counts=entry["counts"],
                                                  acceptance=False)).decode())
    failures = [t["fault"] for t in entry["negative"] if t["conclusion"] == "fail"]
    assert not failures, (entry["identity"], failures)


def test_writer_controls_do_not_credit_wrong_labels_or_rounded_counts():
    reference = [dict(group="001", count=2, sum=6., mean=3.)]
    report = '分组汇总：共 1 组，2 个有效值。\n\n"001"：有效值 2 个，合计 6，均值 3。\n'
    assert _decode_report(report) == reference
    for changed in (report.replace('"001"', '"1"'), report.replace("2 个", "3 个"),
                    report.replace("均值 3", "均值 4")):
        with pytest.raises(AssertionError):
            _compare(REPORT, {"report": changed}, None, reference)


def test_unknown_info_expectation_cannot_establish_rejection():
    form = dict(data=[[2, 6, 3], [1, 1, 1]], dims=["sample", "feature"],
                labels=dict(feature={"count": 0, "sum": 1, "mean": 2}, sample={"A": 0, "B": 1}),
                info=dict(missing_code=None, unit=["observations", "cm", "cm"]),
                axis_info=dict(feature=["unit"]))
    before = canonical(form)
    checks = list(_changes(REPORT, form))
    assert canonical(form) == before
    assert {fault for fault, _, expected, _ in checks if expected == UNKNOWN} == {
        "orphan_rank_method", "inconsistent_statistics"}
    for fault, category, _, value in checks:
        assert canonical(value) != before, fault
        if category == "structure":
            with pytest.raises(ValueError):
                interpreter._validate_form(value)
