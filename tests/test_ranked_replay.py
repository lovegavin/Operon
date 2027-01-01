"""Check the RNK wheel directly under docs/protocol/operator.md."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import interpreter, python_runtime, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_ranked_library as library
from scripts import library_maintenance
from scripts.verify_operator_assets import operators
from test_ranked_reader import SPEC, direct, fixtures, invalid, target


def digest(value):
    return sha256(validation.canonical(value)).hexdigest()


def test_packaged_ranked_replay(tmp_path):
    toolkit = pytest.importorskip("gseapy")
    assert toolkit.__version__ == "1.3.2"
    wheel = library.build(tmp_path / "release")
    (meta, files), = operators(wheel)
    pair = meta, files["operator.py"].decode()
    assert meta == library.metadata() and files["operator.py"] == library.source()
    validation.check_files(library.KEY, pair, files)
    saved = json.loads(files["validation.json"])["cases"]
    data = tmp_path / "assets"
    data.mkdir()
    receipt = install(data)
    work = tmp_path / "runtime"
    env = interpreter._prepare(work, meta, data)
    version = interpreter._verify_environment(env, *pair, 30)
    executable = python_runtime.executable(work)
    assert executable.resolve().is_relative_to(work.resolve()) and not executable.samefile(sys.executable)
    assert tuple(version) == (3, 12, 16)

    def run(row):
        key, text, opts = row
        inputs = {"text": text}
        before = digest([inputs, opts])
        interpreter._validate_values(inputs, meta["inputs"])
        outputs = interpreter._run(env, pair, inputs, opts)
        assert before == digest([inputs, opts]) and outputs.keys() == meta["outputs"].keys()
        interpreter._validate_values(outputs, meta["outputs"])
        step = {"id": key}
        interpreter._complete(step, outputs, meta, {})
        assert step["outputs_sha256"] == digest(outputs)
        assert step["port_sha256"] == {k: digest(v) for k, v in outputs.items()}
        call = dict(inputs_sha256=digest(inputs), parameters=opts, outputs_sha256=digest(outputs))
        return outputs, call

    def reject(row):
        key, text, opts = row
        with pytest.raises(ValueError) as failure:
            interpreter._run(env, pair, {"text": text}, opts)
        reason = str(failure.value)
        assert reason and all(x not in reason for x in ("Traceback", "operator exited", "timeout"))
        return key, dict(input_sha256=digest([{"text": text}, opts]), reason=reason)

    rows = sorted(fixtures())
    assert len(saved) == len(rows) == 76
    with ThreadPoolExecutor(max_workers=4) as pool:
        measured = list(pool.map(run, rows))
        rejected = dict(pool.map(reject, invalid()))
    assert len(rejected) == 68
    replay = []
    for args, (outputs, call), frozen in zip(rows, measured, saved, strict=True):
        key, text, opts = args
        request = frozen["input"]
        assert request["key"] == key and request["text"] == text and frozen["parameters"] == opts
        assert request["specification"] == SPEC and request["runtime"] == "CPython 3.12.16"
        assert request["format_sha256"] == "3a3bd34bc605fe0f72cc7bc95f9ece13db13ac0e6eb7a8220462fe8d81a6a235"
        path = tmp_path / (key + ".rnk")
        path.write_bytes(text.encode("utf-8"))
        ranks, warnings = direct(path)
        assert warnings == request["tie_warnings"]
        assert ranks.index.tolist() == [s.split("\t")[0] for s in text.splitlines() if s and not s.startswith("#")]
        expected = target(list(ranks.index), list(ranks), opts)
        assert validation.canonical(expected) == validation.canonical(outputs)
        reference = dict(implementation="GSEApy Prerank.load_ranking", version=toolkit.__version__)
        assert frozen["reference"] == reference and frozen["metric"] == "exact" and frozen["tolerance"] == 0
        measurement = dict(frozen, reference=reference, expected=expected, observed=outputs,
                           deviation=0, conclusion="pass")
        delta = {k: int(validation.canonical(measurement[k]) != validation.canonical(frozen[k]))
                 for k in ("expected", "observed")}
        assert not any(delta.values())
        replay.append(dict(measurement=measurement, difference_from_record=delta))
    execution = dict(declaration=meta["python_runtime"], version=list(version),
                     executable_sha256=file_sha256(executable), calls=[call for _, call in measured])
    row = dict(identity=list(library.KEY), wheel=wheel.name, wheel_sha256=file_sha256(wheel),
               files={k: sha256(v).hexdigest() for k, v in files.items()},
               execution=execution, replay=replay, rejections=rejected)
    assert library_maintenance._measure(row, meta, saved) == execution["calls"]
    report = dict(platform=sys.platform, runtime_sha256=receipt["sha256"], results=[row],
                  direct_reference=True, studio_admission_tested=False)
    if output := os.getenv("OPERONSI_RANKED_REPLAY"):
        with Path(output).open("xb") as stream:
            stream.write(validation.canonical(report))
