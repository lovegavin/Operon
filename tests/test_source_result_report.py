"""Read back historical result_report files separately from docs/protocol/operator.md identities."""

import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import Form, StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _snapshot
from test_source_regression_diagnostics import isolated_runtime


NOTES = {
    "single": "样本 001",
    "comma": "东,西",
    "quotes": '"quoted"',
    "newline": "上\n下",
    "combined": '甲, "A"\n乙',
    "matrix": "mm",
    "transpose": "kg",
    "missing": "NA",
    "large": "整数",
    "long": "a" * 121,
}
# Every report row represents a key and ONE value. Compare decoded cells, not file spelling.
BROKEN = {"comma", "quotes", "newline", "combined", "matrix", "transpose", "missing"}


def _example(case):
    values = np.array([1.25])
    dims = ["sample"]
    if case in ("matrix", "transpose", "missing"):
        values = np.array([[1.25, -2.5], [0, 7], [8.5, 0]])
        dims.append("feature")
        if case == "transpose":
            dims.reverse()
            values = values.T.copy()
        if case == "missing":
            values[1, 0] = np.nan
    elif case == "large":
        values = np.array([9007199254740993], dtype=np.int64)
    labels = {k: {f"{i:03d}": i for i in range(n)} for k, n in zip(dims, values.shape, strict=True)}
    form = Form(values, dims, labels, info={"missing_code": np.nan, "note": NOTES[case]})
    form.validate()
    return form


def _expected(form, params):
    shape = list(form.data.shape)
    if params["format"] == "json":
        return dict(title=params["title"], shape=shape, dims=form.dims, dtype=str(form.data.dtype))
    preview = [[v] for v in form.data.tolist()] if form.data.ndim == 1 else form.data.tolist()
    return [["item", "value"], ["shape", "x".join(map(str, shape))], ["dims", ", ".join(form.dims)],
            ["dtype", str(form.data.dtype)],
            *[[f"labels[{k}]", f"{len(v)} entries"] for k, v in form.labels.items()],
            ["info[missing_code]", "nan"], ["info[note]", form.info["note"][:120]],
            ["preview", json.dumps(preview)]]


def _record(record_property, proof, env, **details):
    folder = (SEED / proof["source"]).parent
    proof.update(environment=env, test_sha256=_sha(Path(__file__)), helper_sha256=_sha(folder / "_native_results.py"),
                 reference="Python csv.reader(strict=True) and json.loads, direct array dimensions and values",
                 metric="exact decoded fields and record widths", tolerance=0,
                 provenance="Artificial arrays with unique text labels and a literal note",
                 limitations="Historical Form input only. CSV is a short preview. JSON contains title, shape, "
                             "dimension names and dtype only. No claim of full value or annotation retention.")
    record_property("source_result_report", json.dumps(dict(proof, **details), allow_nan=False, sort_keys=True))


@pytest.mark.parametrize("case", NOTES)
@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_result_report_readback(case, fmt, isolated_runtime, tmp_path, record_property):
    step, proof = _source("result_report")
    form = _example(case)
    before = _snapshot(form)
    params = dict(format=fmt, title='Report, "甲"\n001')
    expected = _expected(form, params)
    ctx = _Context(**params)
    ctx.task_dir, ctx.artifacts = tmp_path, {}
    step.run(ctx, [form])
    assert _snapshot(form) == before and not ctx
    artifact, = ctx.artifacts["native_results"]["report"]["files"]
    path, = (x for x in tmp_path.rglob("*") if x.is_file())
    assert path.samefile(artifact["path"]) and path.name == artifact["filename"] == f"report.{fmt}"
    payload = path.read_bytes()
    assert len(payload) == artifact["bytes"] and artifact["title"] == params["title"]
    text = payload.decode("utf-8")
    if fmt == "csv":
        observed = list(csv.reader(StringIO(text, newline=""), strict=True))
        # A separately encoded control must preserve the same expected pairs on both systems.
        control = StringIO(newline="")
        csv.writer(control).writerows(expected)
        control.seek(0)
        assert list(csv.reader(control, strict=True)) == expected
    else:
        observed = json.loads(text)
    issue = None
    if fmt == "csv" and case in BROKEN:
        assert observed != expected
        if case == "quotes":
            assert ["info[note]", "quoted"] in observed
            issue = "literal_quotes_removed"
        else:
            assert any(len(row) != 2 for row in observed)
            issue = "split_record" if "\n" in NOTES[case] else "split_column"
    else:
        assert observed == expected
    _record(record_property, proof, isolated_runtime, case=case, parameters=params, input=before,
            expected=expected, observed=observed, text=text, file_sha256=sha256(payload).hexdigest(),
            bytes=len(payload), truncated_note=fmt == "csv" and len(NOTES[case]) > 120,
            conclusion="discrepancy" if issue else "pass", issue=issue, deviation=int(observed != expected))


@pytest.mark.parametrize("fault", ["format", "input"])
def test_result_report_refuses_unsupported_input(fault, isolated_runtime, tmp_path, record_property):
    step, proof = _source("result_report")
    params = dict(format="unknown" if fault == "format" else "csv")
    ctx = _Context(**params)
    ctx.task_dir, ctx.artifacts = tmp_path, {}
    form = _example("single") if fault == "format" else None
    expected = "unsupported format" if fault == "format" else "input must be a Form"
    with pytest.raises(StepError, match=expected) as exc:
        step.run(ctx, [form])
    assert not ctx.artifacts and not any(x.is_file() for x in tmp_path.rglob("*"))
    _record(record_property, proof, isolated_runtime, case=fault, parameters=params,
            input=_snapshot(form) if form is not None else None, expected=expected,
            observed=str(exc.value), files=[], conclusion="rejected", issue=None)
