"""Recheck packaged vector autoregression by series and lag and complete Form outputs under docs/protocol/operator.md."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from operonsi.capsules import interpreter, python_runtime, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_vector_autoregression_library as lib
from scripts import independent_library, library_maintenance
from scripts.verify_operator_assets import operators
from test_vector_autoregression import LIMIT, TAIL_LIMIT, REFERENCE, compare, direct, examples, independent, negatives, numbers, originals
from test_tabular_roundtrip import readback


def digest(obj):
    return sha256(validation.canonical(obj)).hexdigest()


def _environment(tmp_path, data, pair):
    meta, source = pair
    work = tmp_path / meta["operator_id"]
    env = interpreter._prepare(work, meta, data)
    version = interpreter._verify_environment(env, meta, source, 30)
    executable = python_runtime.executable(work)
    assert executable.resolve().is_relative_to(work.resolve()) and not executable.samefile(sys.executable)
    assert tuple(version) == (3, 12, 16)
    return env, file_sha256(executable), list(version)


def _run(env, pair, inputs, opts):
    before = digest([inputs, opts])
    interpreter._validate_values(inputs, pair[0]["inputs"])
    result = interpreter._run(env, pair, inputs, opts)
    interpreter._validate_values(result, pair[0]["outputs"])
    assert digest([inputs, opts]) == before
    step = {"id": "verify"}
    interpreter._complete(step, result, pair[0], {})
    assert step["port_sha256"] == {k: digest(v) for k, v in result.items()}
    assert step["outputs_sha256"] == digest(result)
    return result, dict(inputs_sha256=digest(inputs), parameters=opts, outputs_sha256=digest(result))


def _measure(tmp_path, data, wheel, meta, files, program):
    name = meta["operator_id"].split(".")[-1]
    key = meta["library_id"], meta["library_version"], meta["operator_id"]
    assert meta == lib.metadata(name) and files["operator.py"] == lib.source(name)
    pair = meta, files["operator.py"].decode()
    validation.check_files(key, pair, files)
    env, binary, version = _environment(tmp_path, data, pair)
    saved = json.loads(files["validation.json"])["cases"]
    by_name = {}
    for row in saved:
        req = row["input"]
        case = {"form": req["form"]}, row["parameters"]
        assert by_name.setdefault(req["key"], case) == case
    assert len(saved) == 2*len(by_name) == 202
    assert len({(row["input"]["key"], row["reference"]["implementation"]) for row in saved}) == 202
    fixtures = {k: (f, opts) for k, f, opts in examples(name)}
    assert len(fixtures) == 96 and all(by_name[k] == v for k, v in fixtures.items())
    reference = {}
    if program:
        raw = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
        fixtures.update({k: (f, opts) for k, f, opts in originals(name, raw)})
        assert fixtures == by_name
        r_versions, reference, _ = direct(program, name, fixtures)
        assert r_versions == ["4.3.3", "4.3.3"]

    def check(row):
        request = row["input"]
        label = request["key"]
        f, opts = by_name[label]
        assert {side: request[side] for side in f} == f and row["parameters"] == opts
        actual, call = _run(env, pair, f, opts)
        assert validation.canonical(actual) == validation.canonical(request["observed_outputs"])
        result = independent(name, f, opts)
        assert compare(name, f, opts, actual, result)["probability"] <= request["tail_limit"] == TAIL_LIMIT
        assert compare(name, f, opts, actual, request["reference_outputs"]) == request["comparison"]
        current = deepcopy(row)
        current["observed"] = numbers(actual)
        if row["reference"]["implementation"].startswith("R stats::"):
            if reference:
                ref = reference[label]
                compare(name, f, opts, actual, ref)
                assert validation.canonical(request["reference_outputs"]) == validation.canonical(ref)
                current["expected"] = numbers(ref)
        else:
            assert row["reference"]["implementation"].startswith("statsmodels.tsa.vector_ar.")
            assert result == request["platforms"][sys.platform]["outputs"]
            current["expected"] = numbers(result)
        current["deviation"] = validation._difference(current["observed"], current["expected"])
        assert current["deviation"] <= current["tolerance"] == LIMIT
        delta = {k: validation._difference(row[k], current[k]) for k in ("expected", "observed")}
        return call, dict(measurement=current, difference_from_record=delta)

    def reject(record):
        label, f, opts = record
        with pytest.raises(ValueError) as failure:
            interpreter._run(env, pair, f, opts)
        reason = str(failure.value)
        assert reason and all(x not in reason for x in ("Traceback", "operator exited", "timeout"))
        return label, dict(input_sha256=digest([f, opts]), reason=reason)

    for case_name, (inputs, params) in by_name.items():
        order = params.get("lags", 1)
        values = inputs["form"]
        ids = values["labels"][params.get("sample_dim", "sample")]
        names = values["labels"][params.get("feature_dim", "feature")]
        expected = next(case["input"]["observed_outputs"] for case in saved if case["input"]["key"] == case_name)
        summary = expected["summary"]
        assert summary["ordered_ids"] == sorted(ids, key=ids.get)
        assert summary["series"] == sorted(names, key=names.get)
        assert summary["nobs"] == len(ids)-order and summary["lags"] == order
        labels = expected["form"]["labels"]["coefficient"]
        assert [json.loads(x) for x in sorted(labels, key=labels.get)] == [
            [eq, *term] for eq in summary["series"] for term in summary["terms"]]
        assert summary["df_resid"] == summary["nobs"]-len(summary["terms"]) >= len(names)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(check, saved))
        rejected = dict(pool.map(reject, negatives(name)))
    assert len(rejected) == 174
    execution = dict(declaration=meta["python_runtime"], executable_sha256=binary,
                     version=version, calls=[row[0] for row in rows])
    result = dict(identity=list(key), wheel=wheel.name, wheel_sha256=file_sha256(wheel),
                  files={k: sha256(v).hexdigest() for k, v in files.items()},
                  execution=execution, replay=[row[1] for row in rows], rejections=rejected)
    assert result["identity"] == [lib.metadata(name)[k] for k in ("library_id", "library_version", "operator_id")]
    assert library_maintenance._measure(result, meta, saved) == execution["calls"]
    return result


def test_measured_vector_autoregression_from_package(tmp_path):
    statsmodels = pytest.importorskip("statsmodels")
    scipy = pytest.importorskip("scipy")
    data = tmp_path / "data"
    data.mkdir()
    asset = install(data)
    wheel = lib.build(tmp_path / "wheel")
    program = os.getenv("OPERONSI_VAR_R")
    rows = [_measure(tmp_path, data, wheel, meta, files, program) for meta, files in operators(wheel)]
    assert len(rows) == len(lib.METHODS) == 1
    report = dict(results=rows, runtime_sha256=asset["sha256"], platform=sys.platform,
                  direct_r=bool(program), direct_statsmodels=statsmodels.__version__, direct_scipy=scipy.__version__,
                  studio_admission_tested=False)
    if output := os.getenv("OPERONSI_VAR_REPLAY"):
        with Path(output).open("xb") as stream:
            stream.write(validation.canonical(report))


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABULAR_ROUNDTRIP_PUBLIC"), reason="Needs the published writer")
def test_vector_autoregression_feeds_published_writer(tmp_path):
    pd = pytest.importorskip("pandas")
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    writer = Path(os.environ["OPERONSI_TEST_TABULAR_ROUNDTRIP_PUBLIC"]) / independent_library.TABULAR_ROUNDTRIP
    independent_library.check_package(writer)
    (target, supplies), = operators(writer)
    output_pair = target, supplies["operator.py"].decode()
    downstream, _, _ = _environment(tmp_path, data, output_pair)
    visited = set()
    for meta, files in operators(lib.build(tmp_path / "wheel")):
        pair = meta, files["operator.py"].decode()
        env, _, _ = _environment(tmp_path, data, pair)
        for row in json.loads(files["validation.json"])["cases"][::2]:
            req = row["input"]
            if req["key"].startswith("grid_") and int(req["key"][5:]) >= 24:
                continue
            inputs = {"form": req["form"]}
            actual, _ = _run(env, pair, inputs, row["parameters"])
            assert actual == req["observed_outputs"]
            for fmt in ("csv", "tsv"):
                options = dict(format=fmt, missing="empty")
                result, _ = _run(downstream, output_pair, {"form": actual["form"]}, options)
                filename = meta["operator_id"] + "_" + req["key"] + "." + fmt
                readback(pd, tmp_path / filename, result, actual["form"], options)
                visited.add(filename)
    assert len(visited) == 58
