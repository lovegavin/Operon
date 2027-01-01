"""Independent wheel replay for docs/protocol/operator.md and operator-library.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import interpreter, python_runtime, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_ratings_library as ratings
from scripts import library_maintenance
from scripts.verify_operator_assets import operators
from test_ratings_library import direct_estimates, enumeration, example, expected, inputs, rejected


def _digest(obj):
    return sha256(validation.canonical(obj)).hexdigest()


def test_small_panels_and_axis_permutations():
    functions = {}
    for method in ratings.METHODS:
        namespace = {}
        exec(compile(ratings.source(method), method, "exec"), namespace)
        functions[method] = namespace["run"]
    # All 2 x 3 binary panels with nulls, and the same labels recoded.
    valid = 0
    for cells in product((0, 1, None), repeat=6):
        rows = [list(cells[:3]), list(cells[3:])]
        if any(row.count(None) > 1 for row in rows) or not {0, 1} <= set(cells):
            continue
        valid += 1
        inverse = [[None if x is None else 17 - 23 * x for x in row[::-1]] for row in rows[::-1]]
        for name, run in functions.items():
            target = expected(name, enumeration(rows, name))
            assert run({"form": example(rows)}, {}) == target
            assert run({"form": example(inverse, transposed=True)}, {}) == target
    assert valid == 368


def test_packaged_ratings_replay(tmp_path):
    data = tmp_path / "assets"
    data.mkdir()
    receipt = install(data)
    wheel = ratings.build(tmp_path / "release")
    fixtures = dict(inputs())
    direct = None
    if program := os.getenv("OPERONSI_IRRCAC_R"):
        r_version, package_version, direct = direct_estimates(program, fixtures)
    report = dict(platform=sys.platform, runtime_sha256=receipt["sha256"], results=[],
                  direct_reference=direct is not None, studio_admission_tested=False)
    for meta, files in operators(wheel):
        key = tuple(meta[k] for k in ("library_id", "library_version", "operator_id"))
        method = key[2].split(".")[-1]
        assert meta == ratings.metadata(method) and files["operator.py"] == ratings.source(method)
        pair = meta, files["operator.py"].decode()
        validation.check_files(key, pair, files)
        directory = tmp_path / method
        env = interpreter._prepare(directory, meta, data)
        version = interpreter._verify_environment(env, *pair, 30)
        program = python_runtime.executable(directory)
        assert not program.samefile(sys.executable) and program.resolve().is_relative_to(directory.resolve())
        calls, measured, negatives = [], [], {}
        saved = json.loads(files["validation.json"])["cases"]
        by_form = {_digest(example(rows)): name for name, rows in fixtures.items()}
        assert len(saved) == len(by_form)
        for case in saved:
            form = case["input"]["form"]
            reference_id = by_form.pop(_digest(form))
            arguments = {"form": form}
            params = case["parameters"]
            before = _digest([arguments, params])
            result = interpreter._run(env, pair, arguments, params)
            assert _digest([arguments, params]) == before
            interpreter._validate_values(result, meta["outputs"])
            calls.append(dict(inputs_sha256=_digest(arguments), parameters=params, outputs_sha256=_digest(result)))
            assert result == expected(method, enumeration(fixtures[reference_id], method))
            assert result["form"] == case["input"]["observed_form"]
            assert result["summary"] == case["input"]["observed_summary"]
            actual = deepcopy(case)
            actual["observed"] = result["form"]["data"][0]
            if direct is not None:
                estimate = direct[reference_id, method]
                actual["reference"]["version"] = f"irrCAC {package_version} on R {r_version}"
                actual["expected"] = estimate[:6]
                assert case["input"]["raw_reference"] == estimate[6:]
            actual["deviation"] = validation._difference(actual["observed"], actual["expected"])
            assert actual["deviation"] <= case["tolerance"]
            drift = {k: validation._difference(actual[k], case[k]) for k in ("expected", "observed")}
            measured.append(dict(measurement=actual, difference_from_record=drift))
        assert not by_form
        for label, invalid, opts in rejected():
            with pytest.raises(ValueError) as failure:
                interpreter._run(env, pair, {"form": invalid}, opts)
            reason = str(failure.value)
            assert reason and "Traceback" not in reason and "operator exited" not in reason
            negatives[label] = dict(request_sha256=_digest([invalid, opts]), reason=reason)
        assert len(negatives) == 27
        execution = dict(declaration=meta["python_runtime"], version=list(version),
                         executable_sha256=file_sha256(program), calls=calls)
        row = dict(identity=list(key), wheel=wheel.name, wheel_sha256=file_sha256(wheel),
                   files={k: sha256(v).hexdigest() for k, v in files.items()},
                   execution=execution, replay=measured, rejections=negatives)
        assert library_maintenance._measure(row, meta, saved) == calls
        report["results"].append(row)
    assert len(report["results"]) == len(ratings.METHODS)
    if target := os.getenv("OPERONSI_RATINGS_REPLAY"):
        with Path(target).open("xb") as stream:
            stream.write(validation.canonical(report))


def test_managed_ratings_asset_under_an_alternate_temp_path(tmp_path, monkeypatch):
    import tempfile

    from operonsi.assets import managed
    from operonsi.assets.inspection import reference
    from scripts.verify_operator_assets import _installation

    wheel = ratings.build(tmp_path / "dist")
    parent = tmp_path / "temporary directory"
    parent.mkdir()
    alias = tmp_path / "alternate"
    try:
        alias.symlink_to(parent, target_is_directory=True)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows does not allow this account to create test symlinks")
        raise
    monkeypatch.setattr(tempfile, "tempdir", str(alias))
    with _installation(wheel.parent, [wheel.name]) as (root, data, owner, accounts):
        assert root.parent == parent.resolve() and data == accounts.data_root.resolve()
        issued = managed.generate(root, accounts, owner, ratings.LIBRARY["name"],
                                  ratings.LIBRARY["version"], ["ratings.gwet_ac1"])
        ref = reference(issued)
        path, selection = managed.resolve(root, accounts, owner, **ref, material=issued["path"])
        assert path == data / "root-workspace" / "asset-plans" / (ref["plan_id"] + ".json")
        assert ref["plan_id"] == ref["content_sha256"]
        assert selection["entries"][0]["sha256"] == ratings.metadata("gwet_ac1")["assets"][0]["selector"]["sha256"]
