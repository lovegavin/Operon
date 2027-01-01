"""Exhaust the binary-time four-subject cases under docs/protocol/operator.md."""

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from itertools import combinations, product
import math
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_event_history_library as lib
from scripts.verify_operator_assets import operators
import test_event_history as hazard
from test_event_history_replay import _execute, _prepare, digest
import test_logrank as logrank


def _enumerate(rows):
    # At an event time enumerate all failure subsets of the same size among people at risk.
    score = variance = Fraction()
    trajectory = []
    terms = []
    for time in sorted({r[0] for r in rows}):
        risk = [arm for t, _, arm in rows if t >= time]
        deaths = [arm for t, event, arm in rows if t == time and event]
        sizes = [sum(subset) for subset in combinations(risk, len(deaths))]
        mean = Fraction(sum(sizes), len(sizes))
        score += sum(deaths) - mean
        variance += sum((s - mean)**2 for s in sizes) / len(sizes)
        terms.extend(Fraction(1, len(risk) - j) for j in range(len(deaths)))
        trajectory.append([len(risk), len(deaths), float(sum(terms)), math.sqrt(sum(q*q for q in terms))])
    contrast = None
    if variance:
        statistic = float(score**2 / variance)
        contrast = [[statistic, 1, math.erfc(math.sqrt(statistic / 2))]]
    return {hazard.NAME: trajectory if terms else None, logrank.NAME: contrast}


def _run_grid(method, run):
    def check(record):
        rows = [(time, flag, arm) for (time, flag), arm in zip(record, (0, 0, 1, 1), strict=True)]
        ref = _enumerate(rows)[method.NAME]
        if method is hazard:
            f = hazard.table([(time, flag) for time, flag, _ in rows])
        else:
            f = logrank.table(rows)
        result = dict(rows=rows, input_sha256=digest([f, method.PARAMS]), reference=ref)
        if ref is None:
            with pytest.raises(ValueError) as error:
                run(f)
            message = str(error.value)
            assert ("observed event" if method is hazard else "full-rank") in message
            result["rejection"] = message
        else:
            got = run(f)
            if method is hazard:
                expected = hazard.target(f, method.PARAMS, list(range(4)), sorted({r[0] for r in rows}), ref)
            else:
                expected = logrank.target(f, method.PARAMS, ref)
            method.compare(got, expected)
            result.update(outputs=got, deviation=validation._difference(got["form"]["data"], ref))
        return result

    columns = product((0, 1), repeat=2)
    with ThreadPoolExecutor(max_workers=3) as pool:
        cases = list(pool.map(check, product(columns, repeat=4)))
    assert len({r["input_sha256"] for r in cases}) == 256
    assert len(cases) == 256
    return cases


@pytest.mark.parametrize("method", (hazard, logrank))
def test_all_binary_time_patterns(method):
    run = method.implementation()
    checks = _run_grid(method, lambda f: run({"form": f}, method.PARAMS))
    assert max(r.get("deviation", 0) for r in checks) <= method.TOLERANCE
    assert sum("rejection" in r for r in checks) == (16 if method is hazard else 36)


@pytest.mark.skipif(not os.getenv("OPERONSI_EVENT_HISTORY_GRID"), reason="Needs a destination for runtime data")
def test_grid_in_declared_runtime(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    asset = install(data)
    wheel = lib.build(tmp_path / "wheel")
    report = dict(platform=sys.platform, asset=asset["sha256"], wheel=file_sha256(wheel), results={})
    for meta, files in operators(wheel):
        method = {hazard.KEY[-1]: hazard, logrank.KEY[-1]: logrank}[meta["operator_id"]]
        pair = meta, files["operator.py"].decode()
        validation.check_files(method.KEY, pair, files)
        env, binary, _ = _prepare(tmp_path, data, pair)
        assert report.setdefault("executable", binary) == binary
        rows = _run_grid(method, lambda f: _execute(env, pair, f, method.PARAMS)[0])
        report["results"][method.NAME] = rows
    assert set(report["results"]) == set(lib.METHODS)
    with Path(os.environ["OPERONSI_EVENT_HISTORY_GRID"]).open("xb") as stream:
        stream.write(validation.canonical(report))
