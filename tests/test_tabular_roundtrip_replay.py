"""Exercise actual file outputs and runtime receipts under docs/protocol/operator.md."""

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
from scripts import build_tabular_roundtrip_library as library
from scripts import library_maintenance
from scripts.verify_operator_assets import operators
from test_tabular_roundtrip import cases, invalid, readback, reference


def digest(value):
    return sha256(validation.canonical(value)).hexdigest()


def measure(tmp_path, pair, pd):
    data = tmp_path / "assets"
    data.mkdir()
    receipt = install(data)
    work = tmp_path / "runtime"
    meta, source = pair
    env = interpreter._prepare(work, meta, data)
    version = interpreter._verify_environment(env, meta, source, 30)
    executable = python_runtime.executable(work)
    assert executable.resolve().is_relative_to(work.resolve()) and not executable.samefile(sys.executable)
    assert tuple(version) == (3, 12, 16)

    def evaluate(task):
        name, f, opts, origin = task
        args = {"form": f}
        before = digest([args, opts])
        interpreter._validate_values(args, meta["inputs"])
        outputs = interpreter._run(env, pair, args, opts)
        assert before == digest([args, opts]) and outputs.keys() == meta["outputs"].keys()
        interpreter._validate_values(outputs, meta["outputs"])
        step = {"id": name}
        interpreter._complete(step, outputs, meta, {})
        assert step["outputs_sha256"] == digest(outputs)
        assert step["port_sha256"] == {k: digest(v) for k, v in outputs.items()}
        expected, _ = reference(f, opts)
        target = tmp_path / (name + "." + expected["summary"]["format"])
        reading = readback(pd, target, outputs, f, opts)
        request = dict(source="tests/test_tabular_roundtrip.py, deterministic input " + name,
                       form=f, case=name, origin=origin, readback=reading, runtime="CPython 3.12.16")
        comparison = dict(
            reference=dict(implementation="pandas.read_csv C parser and separate literal field encoder",
                           version="pandas " + pd.__version__),
            input=request, parameters=opts, expected=expected, observed=outputs, metric="exact",
            tolerance=0, deviation=int(validation.canonical(outputs) != validation.canonical(expected)),
            conclusion="pass",
            scope="Exact UTF-8 bytes and omission log. Write to disk, read without type or NA inference, "
                  "compare labels in position order, integer digits, binary64 values and missing tokens. "
                  "Windows and WSL Linux on one machine.",
            limitations="Single numeric matrix. No native artifact reuse. CSV and TSV omit unselected annotations, units, "
                        "transformations, encoders and second axis name. A selected text ID replaces row labels. Without labels both names and labels "
                        "are lost. No guarantee about automatic spreadsheet conversions or Studio run admission.")
        validation._case(comparison, meta)
        call = dict(inputs_sha256=digest(args), parameters=opts, outputs_sha256=digest(outputs))
        return call, comparison

    def reject(task):
        name, f, opts = task
        with pytest.raises(ValueError) as failure:
            interpreter._run(env, pair, {"form": f}, opts)
        reason = str(failure.value)
        assert reason and all(x not in reason for x in ("Traceback", "operator exited", "timeout"))
        return name, dict(input_sha256=digest([f, opts]), reason=reason, form=f, params=opts)

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(evaluate, cases()))
        rejections = dict(pool.map(reject, invalid()))
    assert len(rows) == 192 and len(rejections) == 72
    execution = dict(declaration=meta["python_runtime"], version=list(version),
                     executable_sha256=file_sha256(executable), calls=[r[0] for r in rows])
    return receipt["sha256"], execution, [r[1] for r in rows], rejections


def test_packaged_tabular_roundtrip_replay(tmp_path):
    pd = pytest.importorskip("pandas")
    wheel = library.build(tmp_path / "release")
    (meta, files), = operators(wheel)
    pair = meta, files["operator.py"].decode()
    assert meta == library.metadata() and files["operator.py"] == library.source()
    validation.check_files(library.KEY, pair, files)
    runtime, execution, measured, rejections = measure(tmp_path, pair, pd)
    saved = json.loads(files["validation.json"])["cases"]
    replay = []
    for actual, frozen in zip(measured, saved, strict=True):
        delta = {k: int(validation.canonical(actual[k]) != validation.canonical(frozen[k]))
                 for k in ("expected", "observed")}
        assert actual["input"] == frozen["input"] and not any(delta.values())
        replay.append(dict(measurement=deepcopy(actual), difference_from_record=delta))
    row = dict(identity=list(library.KEY), wheel=wheel.name, wheel_sha256=file_sha256(wheel),
               files={k: sha256(v).hexdigest() for k, v in files.items()},
               execution=execution, replay=replay, rejections=rejections)
    assert library_maintenance._measure(row, meta, saved) == execution["calls"]
    report = dict(platform=sys.platform, runtime_sha256=runtime, results=[row],
                  direct_reference=True, studio_admission_tested=False)
    if output := os.getenv("OPERONSI_TABULAR_ROUNDTRIP_REPLAY"):
        with Path(output).open("xb") as stream:
            stream.write(validation.canonical(report))
