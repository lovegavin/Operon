"""Repeat the comparisons from the distribution under docs/protocol/operator.md."""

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
from scripts import build_item_analysis_library as library
from scripts import library_maintenance
from scripts.verify_operator_assets import operators
from test_item_alpha import TOLERANCE, analytic, cases, compare, direct, negatives


def _digest(obj):
    return sha256(validation.canonical(obj)).hexdigest()


def _numbers(result):
    return [row[0] for row in result["form"]["data"]]


def test_packaged_alpha_replay(tmp_path):
    data = tmp_path / "assets"
    data.mkdir()
    receipt = install(data)
    wheel = library.build(tmp_path / "release")
    (meta, files), = operators(wheel)
    assert meta == library.metadata() and files["operator.py"] == library.source()
    pair = meta, files["operator.py"].decode()
    validation.check_files(library.KEY, pair, files)
    assert set(files) == {"operator.py", *validation.REQUIRED}
    directory = tmp_path / "runtime"
    env = interpreter._prepare(directory, meta, data)
    version = interpreter._verify_environment(env, *pair, 30)
    executable = python_runtime.executable(directory)
    assert not executable.samefile(sys.executable)
    assert executable.resolve().is_relative_to(directory.resolve())

    fixtures = {label: (form, opts) for label, form, opts in cases()}
    by_input = {_digest(pair): name for name, pair in fixtures.items()}
    reference, note = {}, ""
    if program := os.getenv("OPERONSI_PSYCH_R"):
        (r, psych), reference, note = direct(program, fixtures)
    saved = json.loads(files["validation.json"])["cases"]
    assert len(saved) == len(by_input)
    calls, measured, rejected = [], [], {}
    for case in saved:
        form, options = case["input"]["form"], case["parameters"]
        label = by_input.pop(_digest([form, options]))
        args = {"form": form}
        before = _digest([args, options])
        actual = interpreter._run(env, pair, args, options)
        assert _digest([args, options]) == before
        interpreter._validate_values(actual, meta["outputs"])
        assert actual == {"form": case["input"]["observed_form"], "summary": case["input"]["observed_summary"]}
        assert case["tolerance"] == TOLERANCE
        compare(actual, analytic(form, options))
        calls.append(dict(inputs_sha256=_digest(args), parameters=options, outputs_sha256=_digest(actual)))
        check = deepcopy(case)
        check["observed"] = _numbers(actual)
        if reference:
            compare(actual, reference[label])
            check["reference"]["version"] = f"psych {psych} on R {r}"
            check["expected"] = _numbers(reference[label])
            if label == "negative":
                assert note.strip() == case["input"]["reference_warning"]
        check["deviation"] = validation._difference(check["observed"], check["expected"])
        assert check["deviation"] <= TOLERANCE
        delta = {k: validation._difference(check[k], case[k]) for k in ("expected", "observed")}
        measured.append(dict(measurement=check, difference_from_record=delta))
    assert not by_input
    for label, form, opts in negatives():
        with pytest.raises(ValueError) as failure:
            interpreter._run(env, pair, {"form": form}, opts)
        reason = str(failure.value)
        assert reason and all(x not in reason for x in ("Traceback", "operator exited", "timeout"))
        rejected[label] = dict(input_sha256=_digest([form, opts]), reason=reason)
    assert len(rejected) == 31
    execution = dict(declaration=meta["python_runtime"], version=list(version),
                     executable_sha256=file_sha256(executable), calls=calls)
    row = dict(identity=list(library.KEY), wheel=wheel.name, wheel_sha256=file_sha256(wheel),
               files={k: sha256(v).hexdigest() for k, v in files.items()},
               execution=execution, replay=measured, rejections=rejected)
    assert library_maintenance._measure(row, meta, saved) == calls
    report = dict(platform=sys.platform, runtime_sha256=receipt["sha256"], results=[row],
                  direct_reference=bool(reference), studio_admission_tested=False)
    if output := os.getenv("OPERONSI_ITEM_ALPHA_REPLAY"):
        with Path(output).open("xb") as stream:
            stream.write(validation.canonical(report))
