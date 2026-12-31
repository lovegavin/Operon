"""Separate direct operator behavior from upstream guards under docs/protocol/operator.md."""

from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pytest

from operonsi import analysis, table_wheel
from operonsi.assets import blob_store
from operonsi.capsules import interpreter, python_runtime
from operonsi.capsules.validation import canonical
from runtime_assets import install
from scientific_observations import examples
from scripts.build_operator_runtime import SHA256
from test_packaged_scientific_replay import TABLES, _packages, _write


def _batch_examples(rows, samples):
    """Allow only the known test fixture alongside an otherwise exact set of observations."""
    extra = samples.keys() - rows.keys()
    if extra:
        assert extra == {(*TABLES, op) for op in table_wheel.ALL}, "Unexpected observation identity"
    assert rows.keys() <= samples.keys(), "Missing observations for the selected batch"
    return {key: samples[key] for key in rows}


def _invalid_forms(original):
    form = deepcopy(original)
    del form["info"]["missing_code"]
    yield "missing_marker", form
    form = deepcopy(original)
    form["info"]["missing_code"] = -999
    yield "conflicting_marker", form
    form = deepcopy(original)
    form["data"][0].pop()
    yield "row_width", form
    form = deepcopy(original)
    dim = max(form["dims"], key=lambda d: len(form["labels"][d]))
    labels = form["labels"][dim]
    if len(labels) > 1:
        first, second, *_ = labels
        labels[second] = labels[first]
        yield "duplicate_position", form
    else:
        labels[next(iter(labels))] = 1
        yield "invalid_position", form
    form = deepcopy(original)
    axis = form["dims"][0]
    assert "test_annotation" not in form["info"]
    form["axis_info"].setdefault(axis, []).append("test_annotation")
    form["info"]["test_annotation"] = [None] * (len(form["data"]) + 1)
    yield "annotation_length", form
    form = deepcopy(original)
    form["data"][0][0] = True
    yield "boolean_numeric_cell", form


def _invalid_files(key, port, value):
    assert value
    yield "empty_file", ""
    lines = value.splitlines()
    if port in {"features", "barcodes"}:
        yield "duplicate_identifier", "\n".join([lines[0], lines[0], *lines[2:]]) + "\n"
        yield "short_axis", "\n".join(lines[:-1]) + "\n"
    elif port == "matrix":
        yield "short_matrix", "\n".join(lines[:-1]) + "\n"
    else:
        yield "row_width", lines[0] + "\n" + lines[1] + ",extra\n"
        yield "duplicate_header", lines[0] + "," + lines[0].split(",")[0] + "\n" + lines[1] + ",0\n"
        if key[2] == "spatial.read_reference":
            yield "duplicate_identifier", "\n".join([lines[0], lines[1], lines[1]]) + "\n"


def probes(key, metadata, inputs):
    for port, kind in sorted(metadata["inputs"].items()):
        assert kind in ("form", "text")
        source = inputs[port]
        if kind == "form":
            interpreter._validate_form(source)
            changes = _invalid_forms(source)
        else:
            changes = _invalid_files(key, port, source)
        for fault, changed in changes:
            guard = None
            if kind == "form":
                with pytest.raises(ValueError) as caught:
                    interpreter._validate_form(changed)
                guard = str(caught.value)
            yield dict(port=port, fault=fault, upstream_form_guard=guard), {**inputs, port: changed}


def _measure(key, pair, inputs, bound, data):
    metadata, source = pair
    interpreter.check_trusted({key: pair})
    with TemporaryDirectory() as temp:
        root = Path(temp).resolve() / "operator"
        env = interpreter._prepare(root, metadata, data)
        version = interpreter._verify_environment(env, metadata, source, 30)
        assert not python_runtime.executable(root).samefile(sys.executable)
        return _probe_worker(key, pair, inputs, bound, env, version)


def _additional_annotations(pair, inputs, params, env, baseline):
    checks = []
    name = "unrelated_test_key"

    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k != name}
        if isinstance(value, list):
            return list(map(strip, value))
        return value

    for port, kind in sorted(pair[0]["inputs"].items()):
        if kind != "form":
            continue
        extra = deepcopy(inputs)
        assert name not in extra[port]["info"] and strip(baseline) == baseline
        extra[port]["info"][name] = "literal annotation"
        interpreter._validate_form(extra[port])
        item = dict(port=port, inputs_sha256=analysis._digest(extra))
        try:
            result = interpreter._run(env, pair, extra, params)
            assert result.keys() == pair[0]["outputs"].keys()
            interpreter._validate_values(result, pair[0]["outputs"])
        except ValueError as exc:
            item.update(outcome="error", error=str(exc))
        else:
            item.update(outcome="unchanged" if canonical(strip(result)) == canonical(baseline) else "changed",
                        retained=strip(result) != result, outputs_sha256=analysis._digest(result))
        checks.append(item)
    return checks


def _probe_worker(key, pair, inputs, bound, env, version):
    metadata, _ = pair
    params = deepcopy(bound["parameters"])
    tests = []
    baseline = interpreter._run(env, pair, inputs, params)
    assert analysis._digest(baseline) == bound["outputs_sha256"], key
    positive = _additional_annotations(pair, inputs, params, env, baseline)
    for probe, values in probes(key, metadata, inputs):
        probe["inputs_sha256"] = analysis._digest(values)
        assert probe["inputs_sha256"] != bound["inputs_sha256"]
        try:
            out = interpreter._run(env, pair, values, params)
        except ValueError as exc:
            message = str(exc)
            crash = (not message or "Traceback (most recent call last)" in message
                     or "operator exited with status" in message)
            probe.update(outcome="worker_error" if crash else "rejected", error=message)
        else:
            probe.update(outcome="accepted", outputs_sha256=analysis._digest(out))
            try:
                assert out.keys() == metadata["outputs"].keys()
                interpreter._validate_values(out, metadata["outputs"])
            except ValueError as exc:
                probe["invalid_return"] = str(exc)
        tests.append(probe)
    assert tests and analysis._digest(inputs) == bound["inputs_sha256"]
    assert analysis._digest(params) == analysis._digest(bound["parameters"])
    return dict(identity=key, baseline=bound, python=version, tests=tests, additional_metadata=positive,
                all_rejected=all(t["outcome"] == "rejected" for t in tests))


@pytest.mark.skipif(not os.getenv("OPERONSI_INVALID_OUT"), reason="Requires audited local observations")
def test_every_active_input(tmp_path, record_property):
    digest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    rows, packages, mapping = _packages(Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]), digest, tmp_path / "wheels")
    samples = _batch_examples(rows, examples())
    data = tmp_path / "assets"
    data.mkdir()
    install(data)
    if mapping is not None:
        blob_store.add_asset(data, str(mapping))
    results = []
    for key, (_, pair, inputs, bound) in sorted(samples.items()):
        files = rows[key]["files"]
        assert bound["source_sha256"] == files["operator.py"]
        # Some packages indent operator.json. Verify raw bytes and canonical metadata separately.
        stem = key[2] if key[0] == "tables" else key[2].split(".", 1)[1]
        raw = packages[rows[key]["wheel"]][stem + "/operator.json"]
        assert sha256(raw).hexdigest() == files["operator.json"]
        assert bound["metadata_sha256"] == analysis._digest(json.loads(raw)) == analysis._digest(pair[0])
        results.append(_measure(key, pair, inputs, bound, data))
    counts = Counter(t["outcome"] for r in results for t in r["tests"])
    summary = dict(operators=len(results), all_rejected=sum(r["all_rejected"] for r in results),
                   outcomes=counts, platform=sys.platform, runtime_sha256=SHA256,
                   extra_properties=Counter(t["outcome"] for r in results for t in r["additional_metadata"]),
                   sums_sha256=digest, acceptance=False)
    report = dict(summary, results=results,
                  scope="Direct worker probes per port after exact successful replay. Malformed Forms are "
                        "also checked separately at the upstream output boundary. One context per identity.")
    _write(Path(os.environ["OPERONSI_INVALID_OUT"]), canonical(report))
    record_property("invalid_inputs", canonical(summary).decode())
    assert set(summary["extra_properties"]) == {"unchanged"}, summary
    assert not counts["worker_error"] and not counts["accepted"], summary


def test_injected_form_errors_are_rejected_upstream():
    base = dict(data=[[0], [1]], dims=["sample", "feature"], labels=dict(sample={"a": 0, "b": 1},
                feature={"x": 0}), info=dict(missing_code=None), axis_info={})
    checks = list(probes(("test", "1", "op"), {"inputs": {"x": "form"}}, {"x": base}))
    assert len(checks) == 6 and all(test["upstream_form_guard"] for test, _ in checks)
    assert base["labels"]["sample"]["b"] == base["data"][1][0] == 1


def test_observation_selection_never_drops_a_required_operator():
    required = {("operonsi-seed", "2.7.1", "operonsi-seed.read_table"): "reader"}
    tables = {(*TABLES, op): op for op in table_wheel.ALL}
    mixed = required | tables
    assert _batch_examples(required, required) == _batch_examples(required, mixed) == required
    assert _batch_examples(mixed, mixed) == mixed
    with pytest.raises(AssertionError, match="Missing observations"):
        _batch_examples(mixed, required)
    with pytest.raises(AssertionError, match="Missing observations"):
        _batch_examples(required, tables)
    with pytest.raises(AssertionError, match="Unexpected observation"):
        _batch_examples(required, mixed | {("tables", "1.4.1", "table.group"): "other"})
