"""Recheck packaged Aalen–Johansen estimates and complete Form outputs under docs/protocol/operator.md."""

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
from scripts import build_competing_risks_library as lib
from scripts import independent_library, library_maintenance
from scripts.verify_operator_assets import operators
from test_competing_risks import LIMIT, cases, compare, direct, independent, negatives, numbers
from test_competing_risks import check as check_comparison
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


def _measure(tmp_path, data, wheel, meta, files, reference):
    name = meta["operator_id"].split(".")[-1]
    key = meta["library_id"], meta["library_version"], meta["operator_id"]
    assert meta == lib.metadata(name) and files["operator.py"] == lib.source(name)
    pair = meta, files["operator.py"].decode()
    validation.check_files(key, pair, files)
    env, binary, version = _environment(tmp_path, data, pair)
    saved = json.loads(files["validation.json"])["cases"]
    by_name = {k: (f, opts) for k, f, opts in cases()}
    assert len(saved) == 2*len(by_name) == 192 and {r["input"]["key"] for r in saved} == by_name.keys()

    def check(row):
        request = row["input"]
        label = request["key"]
        f, opts = by_name[label]
        assert {side: request[side] for side in f} == f and row["parameters"] == opts
        actual, call = _run(env, pair, f, opts)
        assert validation.canonical(actual) == validation.canonical(request["observed_outputs"])
        result = independent(f, opts)
        check_comparison(compare(f, opts, actual, result))
        check_comparison(compare(f, opts, actual, request["reference_outputs"]))
        current = deepcopy(row)
        current["observed"] = numbers(actual)
        if row["reference"]["implementation"].startswith("survival::survfit"):
            if reference:
                ref = reference[label]
                check_comparison(compare(f, opts, actual, ref))
                assert validation.canonical(request["reference_outputs"]) == validation.canonical(ref)
                current["expected"] = numbers(ref)
        else:
            assert "statsmodels.duration.survfunc.CumIncidenceRight" in row["reference"]["implementation"]
            assert result == request["platforms"][sys.platform]["output"]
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

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(check, saved))
        rejected = dict(pool.map(reject, negatives()))
    assert len(rejected) == 173
    assert sum(key.startswith("representation_") for key in rejected) == 6
    execution = dict(declaration=meta["python_runtime"], executable_sha256=binary,
                     version=version, calls=[row[0] for row in rows])
    result = dict(identity=list(key), wheel=wheel.name, wheel_sha256=file_sha256(wheel),
                  files={k: sha256(v).hexdigest() for k, v in files.items()},
                  execution=execution, replay=[row[1] for row in rows], rejections=rejected)
    assert library_maintenance._measure(result, meta, saved) == execution["calls"]
    return result


def test_measured_cumulative_incidence_from_package(tmp_path):
    statsmodels = pytest.importorskip("statsmodels")
    scipy = pytest.importorskip("scipy")
    data = tmp_path / "data"
    data.mkdir()
    asset = install(data)
    wheel = lib.build(tmp_path / "wheel")
    reference = {}
    if program := os.getenv("OPERONSI_AJ_R"):
        data_sets = {k: (f, opts) for k, f, opts in cases()}
        version, reference, _ = direct(program, data_sets)
        assert version == ["4.3.3", "3.8.3"]
    rows = [_measure(tmp_path, data, wheel, meta, files, reference) for meta, files in operators(wheel)]
    assert len(rows) == len(lib.METHODS) == 1
    report = dict(results=rows, runtime_sha256=asset["sha256"], platform=sys.platform,
                  direct_r=bool(reference), direct_statsmodels=statsmodels.__version__, direct_scipy=scipy.__version__,
                  studio_admission_tested=False)
    if output := os.getenv("OPERONSI_AJ_REPLAY"):
        with Path(output).open("xb") as stream:
            stream.write(validation.canonical(report))


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABULAR_ROUNDTRIP_PUBLIC"), reason="Needs the published writer")
def test_cumulative_incidence_feeds_published_writer(tmp_path):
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
        for row in json.loads(files["validation.json"])["cases"][:62:2]:
            req = row["input"]
            inputs = {"form": req["form"]}
            actual, _ = _run(env, pair, inputs, row["parameters"])
            assert actual == req["observed_outputs"]
            for fmt in ("csv", "tsv"):
                options = dict(format=fmt, missing="empty")
                result, _ = _run(downstream, output_pair, {"form": actual["form"]}, options)
                filename = meta["operator_id"] + "_" + req["key"] + "." + fmt
                readback(pd, tmp_path / filename, result, actual["form"], options)
                visited.add(filename)
    assert len(visited) == 62
