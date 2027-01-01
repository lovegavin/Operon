"""Repeat independent checks on the wheel per docs/protocol/operator.md."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import interpreter, python_runtime, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_event_history_library as lib
from scripts import independent_library, library_maintenance
from scripts.verify_operator_assets import operators
import test_event_history as hazard
import test_logrank as logrank
from test_tabular_library import readback

METHODS = {module.NAME: module for module in (hazard, logrank)}


def digest(obj):
    return sha256(validation.canonical(obj)).hexdigest()


def _prepare(tmp_path, data, pair):
    meta, source = pair
    work = tmp_path / meta["operator_id"]
    env = interpreter._prepare(work, meta, data)
    version = interpreter._verify_environment(env, meta, source, 30)
    binary = python_runtime.executable(work)
    assert binary.resolve().is_relative_to(work.resolve()) and not binary.samefile(sys.executable)
    assert tuple(version) == (3, 12, 16)
    return env, file_sha256(binary), list(version)


def _execute(env, pair, form, options):
    inputs = {"form": form}
    before = digest([inputs, options])
    interpreter._validate_values(inputs, pair[0]["inputs"])
    result = interpreter._run(env, pair, inputs, options)
    interpreter._validate_values(result, pair[0]["outputs"])
    assert digest([inputs, options]) == before
    step = {"id": "verify"}
    interpreter._complete(step, result, pair[0], {})
    assert step["port_sha256"] == {k: digest(v) for k, v in result.items()}
    assert step["outputs_sha256"] == digest(result)
    return result, dict(inputs_sha256=digest(inputs), parameters=options, outputs_sha256=digest(result))


def _check(tmp_path, data, wheel, meta, files, program):
    name = meta["operator_id"].split(".")[-1]
    method = METHODS[name]
    assert list(method.KEY) == [meta["library_id"], meta["library_version"], meta["operator_id"]]
    assert meta == lib.metadata(name) and files["operator.py"] == lib.source(name)
    pair = meta, files["operator.py"].decode()
    validation.check_files(method.KEY, pair, files)
    env, binary, version = _prepare(tmp_path, data, pair)
    saved = json.loads(files["validation.json"])["cases"]
    fixtures = {key: (form, opts) for key, form, opts in method.cases()}
    assert len(saved) == len(fixtures) == 64 and {r["input"]["key"] for r in saved} == fixtures.keys()
    if program:
        versions, direct = method.survival(program, fixtures)
        assert versions == ["4.3.3", "3.8.3"]

    def repeat(row):
        request = row["input"]
        key = request["key"]
        f, opts = fixtures[key]
        assert request["form"] == f and row["parameters"] == opts
        actual, call = _execute(env, pair, f, opts)
        assert validation.canonical(actual) == validation.canonical(request["observed_outputs"])
        for expected in (method.direct(f, opts), method.rational(f, opts), request["reference_outputs"]):
            method.compare(actual, expected)
        current = deepcopy(row)
        current["observed"] = actual["form"]["data"]
        if program:
            method.compare(actual, direct[key])
            assert validation.canonical(request["reference_outputs"]) == validation.canonical(direct[key])
            current["expected"] = direct[key]["form"]["data"]
        current["deviation"] = validation._difference(current["observed"], current["expected"])
        assert current["deviation"] <= current["tolerance"] == method.TOLERANCE
        delta = {field: validation._difference(row[field], current[field]) for field in ("expected", "observed")}
        return call, dict(measurement=current, difference_from_record=delta)

    def reject(spec):
        key, f, opts = spec
        with pytest.raises(ValueError) as failure:
            interpreter._run(env, pair, {"form": f}, opts)
        reason = str(failure.value)
        assert reason and all(x not in reason for x in ("Traceback", "operator exited", "timeout"))
        return key, dict(input_sha256=digest([f, opts]), reason=reason)

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(repeat, saved))
        rejected = dict(pool.map(reject, method.negatives()))
    assert len(rejected) == (44 if method is hazard else 68)
    execution = dict(declaration=meta["python_runtime"], executable_sha256=binary,
                     version=version, calls=[row[0] for row in rows])
    result = dict(identity=list(method.KEY), wheel=wheel.name, wheel_sha256=file_sha256(wheel),
                  files={k: sha256(v).hexdigest() for k, v in files.items()},
                  execution=execution, replay=[row[1] for row in rows], rejections=rejected)
    assert library_maintenance._measure(result, meta, saved) == execution["calls"]
    return result


def test_measured_methods_from_package(tmp_path):
    lifelines = pytest.importorskip("lifelines")
    scipy = pytest.importorskip("scipy")
    data = tmp_path / "data"
    data.mkdir()
    asset = install(data)
    wheel = lib.build(tmp_path / "wheel")
    program = os.getenv("OPERONSI_SURVIVAL_R")
    rows = [_check(tmp_path, data, wheel, meta, files, program) for meta, files in operators(wheel)]
    assert {tuple(row["identity"]) for row in rows} == {method.KEY for method in METHODS.values()}
    report = dict(results=rows, runtime_sha256=asset["sha256"], platform=sys.platform, direct_survival=bool(program),
                  lifelines=lifelines.__version__, scipy=scipy.__version__, studio_admission_tested=False)
    if output := os.getenv("OPERONSI_EVENT_HISTORY_REPLAY"):
        with Path(output).open("xb") as stream:
            stream.write(validation.canonical(report))


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABULAR_PUBLIC"), reason="Needs downloaded table writer")
def test_event_comparisons_feed_published_writer(tmp_path):
    pd = pytest.importorskip("pandas")
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    writer = Path(os.environ["OPERONSI_TEST_TABULAR_PUBLIC"]) / independent_library.TABULAR
    independent_library.check_package(writer)
    (target, supplies), = operators(writer)
    output_pair = target, supplies["operator.py"].decode()
    downstream, _, _ = _prepare(tmp_path, data, output_pair)
    visited = set()
    for meta, files in operators(lib.build(tmp_path / "wheel")):
        pair = meta, files["operator.py"].decode()
        env, _, _ = _prepare(tmp_path, data, pair)
        for row in json.loads(files["validation.json"])["cases"]:
            req = row["input"]
            if req["key"].startswith("sim_"):
                continue
            actual, _ = _execute(env, pair, req["form"], row["parameters"])
            assert actual == req["observed_outputs"]
            for fmt in ("csv", "tsv"):
                options = dict(format=fmt)
                result, _ = _execute(downstream, output_pair, actual["form"], options)
                filename = meta["operator_id"] + "_" + req["key"] + "." + fmt
                readback(pd, tmp_path / filename, result, actual["form"], options)
                visited.add(filename)
    assert len(visited) == 96
