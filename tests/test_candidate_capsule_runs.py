"""Test-only candidate recomputations under docs/protocol/{capsule,capsule-run,operator}.md."""

from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from operonsi import analysis, table_wheel
from operonsi.assets import blob_store
from operonsi.capsules import exchange, frozen, interpreter, validation
from operonsi.capsules.validation import canonical
from runtime_assets import install
from scientific_observations import digest, identity, observed, read
from scripts.form_candidates import VERSIONS
from test_candidate_exchange import _catalog
from test_packaged_scientific_replay import _packages, _write


REPORT = "6c4894fef47f5fab39a772402c6cbc736fb450a8c431538aeb5bcbf6fb2c861c"
OBSERVATIONS = "9ef18e47a1fb87a13e3f693478355a4b9613ac11013544b82a9e66b8f4fbb7e6"
STATIC = "de775e07827bd48e395815f6f6ef6212b88ce5eeae1ab346089a9c4cd087af30"
ROOT = os.getenv("OPERONSI_CANDIDATE_RUN_SOURCES")


def _pinned(path, pin):
    raw = path.read_bytes()
    if not __debug__ or sha256(raw).hexdigest() != pin:
        raise ValueError(f"Unverified candidate fixture {path.name}")
    return json.loads(raw, object_pairs_hook=interpreter._unique_fields)


def _cases():
    if not ROOT:
        return [pytest.param(None, marks=pytest.mark.skip(reason="Requires pinned candidate and public observations"))]
    rows = _pinned(Path(ROOT) / "observations3.json", OBSERVATIONS)["results"]
    static = _pinned(Path(ROOT) / "candidate-plans3/results.json", STATIC)["results"]
    prior = {row["folder"] for row in static}
    assert len(rows) == 38 and len(prior) == 8
    return sorted((r["folder"] for r in rows), key=lambda name: (name not in prior, name))


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    source = Path(ROOT)
    tmp = tmp_path_factory.mktemp("candidate")
    out = Path(os.getenv("OPERONSI_CANDIDATE_RUN_OUT", tmp / "evidence"))
    out.mkdir()
    report = _pinned(source / "candidates3.json", REPORT)
    observations = _pinned(source / "observations3.json", OBSERVATIONS)
    static = _pinned(source / "candidate-plans3/results.json", STATIC)
    assert static["candidates_sha256"] == REPORT and not static["registered"] and not report["registered"]
    pin = report["base_sums_sha256"]
    rows, wheels, mapping = _packages(source / "current", pin, tmp / "wheels")
    bases = {tuple(r["base"]): r for r in report["results"]}
    assert len(bases) == report["operators"] == 24
    assert set(bases) == {k for k in rows if k[:2] in VERSIONS}
    assert all(set(r["files"]) == set(table_wheel.OPERATOR_FILES) for r in bases.values())
    assert all(not interpreter.has_approved_identity(tuple(r["identity"])) for r in bases.values())
    data = tmp / "data"
    runtime = install(data)
    assert runtime["sha256"] == observations["runtime_sha256"] == report["runtime_sha256"]
    assert blob_store.add_asset(data, str(mapping))["sha256"] == digest(mapping)
    _write(out / "design.json", canonical(dict(
        registered=False, published=False, acceptance=False, platform=sys.platform, python=sys.version,
        report_sha256=REPORT, sums_sha256=pin, observations_sha256=OBSERVATIONS, static_sha256=STATIC,
        driver_sha256=digest(Path(__file__)), runtime_sha256=runtime["sha256"], mapping_sha256=digest(mapping),
        scope="Local workspace. Temporary exact fingerprints only. Stored field references and live workflow checks.",
        candidates=[dict(identity=r["identity"], files=r["files"]) for r in report["results"]])))
    return SimpleNamespace(source=source, out=out, data=data, rows=rows, wheels=wheels, bases=bases,
                           cases={r["folder"]: r for r in observations["results"]},
                           prior={r["folder"]: r for r in static["results"]})


def _files(path):
    return {p.name: digest(p) for p in path.iterdir() if p.is_file()}


def _prepare(inputs, path, observation):
    assert _files(path) == observation["files"]
    graph, raw, ops, previous = observed(path)
    assert previous["run_id"] == observation["run"] and previous["capsule_id"] == observation["capsule"]
    catalog, changes = _catalog(ops, inputs.bases, inputs.rows, inputs.wheels)
    assert changes
    updated = deepcopy(graph)
    for node in updated["nodes"]:
        key = identity(node["operator"])
        if key in changes:
            node["operator"]["library_version"] = changes[key][1]
            assert identity(node["operator"]) == changes[key]
    plan = frozen.freeze(updated, raw, catalog)
    assert plan["capsule_id"] != previous["capsule_id"]
    payload = canonical(plan)
    if path.name in inputs.prior:
        row = inputs.prior[path.name]
        archive = (inputs.source / "candidate-plans3" / row["archive"]).read_bytes()
        assert sha256(archive).hexdigest() == row["archive_sha256"]
        assert plan["capsule_id"] == row["capsule_id"] and row["original_run"] == previous["run_id"]
    else:
        archive = exchange.pack(payload)
    assert exchange.unpack(archive) == payload
    checked_graph, checked_raw, checked_ops = frozen.verify(plan)
    assert checked_graph == updated and checked_raw == raw and checked_ops == catalog
    pins = {}
    for base, key in changes.items():
        files = inputs.bases[base]["files"]
        assert key not in interpreter.PUBLISHED_IDENTITIES and key not in validation._REVIEWED
        assert {k: sha256(v).hexdigest() for k, v in catalog.companions[key].items()} == files
        pins[key] = files["operator.json"], files["operator.py"]
    return updated, raw, previous, plan, archive, checked_ops, pins


def _unapproved(ops, pins):
    for key in pins:
        assert not interpreter.has_approved_identity(key)
        with pytest.raises(ValueError, match="^unapproved operator: "):
            interpreter.check_trusted({key: ops[key]})


def _run(ws, archive, plan, ops, pins, folder, monkeypatch):
    cap = plan["capsule_id"]
    prior = interpreter._APPROVED
    _unapproved(ops, pins)
    with pytest.raises(analysis.AnalysisError) as before:
        ws.import_capsule(archive, cap)
    assert before.value.code == "invalid_plan" and not (ws.capsules / cap).exists()
    try:
        with monkeypatch.context() as patch:
            # Only the exact identities referenced by this one proven plan are added to the test copy.
            patch.setattr(interpreter, "_APPROVED", {**prior, **pins})
            interpreter.check_trusted(ops)
            preview = ws.inspect_capsule(archive)
            assert preview["capsule_id"] == cap and not (ws.capsules / cap).exists()
            assert ws.import_capsule(archive, cap)["revision"] == plan["manifest"]["graph.json"]
            assert all(item["verified"] for item in ws.assets(cap)["files"])
            try:
                record = ws.run(cap, retain_forms=True)
            except analysis.AnalysisError as exc:
                if not (exc.details or {}).get("run_id"):
                    raise
                record = ws.result(cap, exc.details["run_id"], include_failed=True)["record"]
                assert record["status"] == "failed"
            run = record["run_id"]
            assert ws.result(cap, run, include_failed=True)["record"] == record
            envelope = canonical(dict(record=record, sha256=analysis._digest(record)))
            _write(folder / "record.json", envelope)
            export = ws.export_capsule(cap, run if record["status"] == "succeeded" else None)["files"]
            if record["status"] == "succeeded":
                assert export["record.json"]["content"].encode() == envelope
            assert exchange.unpack(exchange.decode(export[exchange.NAME]["content"])) == canonical(plan)
            assert (ws.capsules / cap / "plan.json").read_bytes() == canonical(plan)
            assert not any((ws.base / "cache").iterdir())
    finally:
        assert interpreter._APPROVED is prior
        _unapproved(ops, pins)
    with pytest.raises(analysis.AnalysisError) as after:
        ws.run(cap)
    assert after.value.code == "invalid_plan" and not (after.value.details or {}).get("run_id")
    assert [f.stem for f in (ws.capsules / cap / "runs").glob("*.json")] == [run]
    return record


def _reference(path, folder, kind, graph, raw, record):
    if kind == "workflow":
        from test_current_public_workflows import _workflow_checks
        for name, address in graph["outputs"].items():
            filename = name + "." + address.rsplit(".", 1)[1]
            _write(folder / filename, record["result"][name].encode())
        return _workflow_checks(path.name, graph, raw, record, folder, folder)
    from test_public_field_info import _compare, audit
    expected = read(path / "expected.json")
    methods = expected["methods"]
    if kind == "rejection":
        failure = expected["provenance"]["expected_failure"]
        assert record["status"] == "failed" and record["error"]["code"] == "step_failed"
        assert "result" not in record and "file_sha256" not in record
        assert record["steps"][-1]["id"] == failure["node"] and failure["message"] in record["error"]["message"]
        return dict(expected=failure, actual=record["error"],
                    prefix={s["id"]: _compare(methods[s["id"]], s["outputs"]) for s in record["steps"][:-1]})
    return audit(SimpleNamespace(graph=graph, expected=methods), record)


def _changes(previous, record, graph, ops):
    assert previous["run_id"] != record["run_id"] and record["revision"] == analysis._digest(graph)
    assert record["retain_forms"] and not record.get("reused_steps") and "resume_from" not in record
    expected = dict(previous, capsule_id=record["capsule_id"], revision=record["revision"], run_id=record["run_id"])
    expected["steps"] = []
    for old, node in zip(previous["steps"], graph["nodes"]):
        spec = node["operator"]
        metadata, source = ops[identity(spec)]
        assert old["id"] == node["id"]
        expected["steps"].append(dict(old, operator=spec, metadata_sha256=analysis._digest(metadata),
                                      source_sha256=sha256(source.encode()).hexdigest()))
    return canonical(expected) == canonical(record)


@pytest.mark.parametrize("name", _cases())
def test_candidate_capsule_recomputation(name, inputs, monkeypatch, record_property):
    observation = inputs.cases[name]
    kind = observation["kind"]
    source = inputs.source / ("workflows1" if kind == "workflow" else "fields2") / name
    folder = inputs.out / name
    graph, raw, previous, plan, archive, ops, pins = _prepare(inputs, source, observation)
    archive_file = _write(folder / exchange.NAME, archive)
    ws = analysis.Workspace(inputs.data, dict(username="test", created_at=name))
    record = _run(ws, archive, plan, ops, pins, folder, monkeypatch)
    assert record["capsule_id"] == plan["capsule_id"] and record["status"] == previous["status"]
    same = _changes(previous, record, graph, ops)
    report = dict(acceptance=False, registered=False, published=False, name=name, kind=kind,
                  candidate_identities=sorted(pins), static=name in inputs.prior, run=record["run_id"],
                  capsule_id=record["capsule_id"], status=record["status"], original_run=previous["run_id"],
                  original_capsule_id=previous["capsule_id"], archive_sha256=digest(archive_file),
                  steps=len(record["steps"]), record_sha256=digest(folder / "record.json"),
                  original_outputs_exact=same, default_rejected_before=True, default_rejected_after=True)
    _write(folder / "run.json", canonical(report))
    checks = _reference(source, folder, kind, graph, raw, record)
    result = _write(folder / "comparison.json", canonical(checks))
    assert _files(source) == observation["files"] and archive_file.read_bytes() == archive
    record_property("candidate_run", canonical(dict(report, comparison_sha256=digest(result))).decode())
    assert same, "Candidate run differs beyond operator identities, implementation digests and run identifiers"
