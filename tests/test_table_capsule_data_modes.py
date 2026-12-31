"""Exercise docs/protocol/{capsule,capsule-run,operator}.md on pinned raw tables."""

from hashlib import sha256
from importlib.metadata import version
import io
import json
import os
from pathlib import Path
import struct
import sys
import zipfile
import zlib

import pytest

from operonsi import analysis, analysis_export, analysis_files
from operonsi.capsules import exchange, frozen, interpreter
from runtime_assets import install
from test_analysis_exchange_flow import _digest, check_reference
from test_public_case_matrix import DATA_COMMIT, FILES, TOLERANCE, _groups, _hash, _raw, _write
from test_public_case_reference import _ref_groups


COLUMNS = {"loblolly": "Seed", "orange": "Tree", "chickweight": "Diet"}


def _case():
    graph = _groups("growth")
    graph["nodes"].sort(key=lambda node: ("csv" not in node["inputs"], node["id"]))
    for node in graph["nodes"]:
        if "csv" in node["inputs"]:
            key = node["inputs"]["csv"].removeprefix("input.")
            node["params"]["group"] = COLUMNS[key]
    return graph, _raw("growth")


def _check_plan(ws, cap, graph, raw, local):
    original = (ws.capsules / cap / exchange.PLAN).read_bytes()
    plan = json.loads(original)
    bound, contents, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert bound == graph and contents == ({} if local else raw)
    assert plan["capsule_id"] == cap == "cap_" + _digest(plan["manifest"])
    files = plan["files"]
    assert plan["manifest"] == {key: sha256(text.encode()).hexdigest() for key, text in files.items()}
    assert all(str(ws.data) not in text for text in files.values())
    assert (frozen.LOCAL_INPUTS in files) == local
    if local:
        refs = json.loads(files[frozen.LOCAL_INPUTS])
        assert set(refs) == {"binding", "inputs"}
        assert refs["inputs"] == {key: dict(bytes=len(v.encode()), sha256=sha256(v.encode()).hexdigest())
                                  for key, v in raw.items()}
        assert not any(name.startswith("inputs/") for name in files)
        assert all(v not in files.values() for v in raw.values())
    return original, ops


def _check_zip(data, original, level):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        member, = archive.infolist()
        assert member.filename == "plan.json" and not member.flag_bits & 1
        assert member.compress_type == (zipfile.ZIP_DEFLATED if level else zipfile.ZIP_STORED)
        assert archive.read(member) == original == exchange.unpack(data)
        # The ZIP method alone cannot distinguish DEFLATE levels.
        name, extra = struct.unpack_from("<HH", data, member.header_offset + 26)
        start = member.header_offset + 30 + name + extra
        expected = original
        if level:
            compressor = zlib.compressobj(level, zlib.DEFLATED, -15)
            expected = compressor.compress(original) + compressor.flush()
        assert data[start:start + member.compress_size] == expected


def _reopen(ws, folder, cap, original, level, local, raw):
    bundle = ws.export_capsule(cap, compression_level=level)
    if level == 6:
        assert bundle == ws.export_capsule(cap)
    analysis_export.save_capsule_export(bundle, str(folder), protected=(ws.data,))
    archive = analysis_export.read_capsule_file(folder / exchange.NAME)
    attachment = bundle["files"][exchange.NAME]
    assert sha256(archive).hexdigest() == attachment["sha256"] and len(archive) == attachment["bytes"]
    _check_zip(archive, original, level)
    before = ws.list()
    review = ws.inspect_capsule(archive)
    assert review["capsule_id"] == cap and review.get("local_only", False) is local
    assert review["input_bytes"] == sum(len(text.encode()) for text in raw.values())
    assert ("raw_inputs" in review["includes"]) != local
    assert before == ws.list()
    assert ws.import_capsule(archive, review["capsule_id"]) == dict(capsule_id=cap, revision=review["revision"])
    assert before == ws.list()
    return archive


def _refused(ws, cap, code):
    before = ws.list()
    with pytest.raises(analysis.AnalysisError) as error:
        ws.run(cap, retain_forms=True)
    assert error.value.code == code and not (error.value.details or {}).get("run_id")
    assert before == ws.list()
    return error.value.code


def _receive(ws, folder, archives, caps):
    assert ws.list()["capsules"] == []
    for mode, archive in archives.items():
        review = ws.inspect_capsule(archive)
        assert review.get("run_supported", True) is (mode == "embedded")
        assert review["capsule_id"] == caps[mode]
        ws.import_capsule(archive, review["capsule_id"])
    refused = _refused(ws, caps["local"], "local_only")
    assert not analysis_files.directory(ws).exists()
    folder.mkdir()
    with (folder / exchange.NAME).open("xb") as stream:
        stream.write(archives["embedded"])
    return refused


def _run(ws, folder, cap, graph, raw, ops, level):
    record = ws.run(cap, retain_forms=True)
    run = record["run_id"]
    interpreter.verify_record(record, graph, ops)
    assert record["status"] == "succeeded" and record["retain_forms"]
    assert record["capsule_id"] == cap and record["revision"] == _digest(graph)
    assert not record.get("reused_steps") and "resume_from" not in record
    assert ws.result(cap, run) == record and not any((ws.base / "cache").iterdir())
    exported = ws.export_capsule(cap, run, compression_level=level)["files"]
    payload = exported["record.json"]["content"].encode()
    check_reference(payload, record)
    with (folder / "record.json").open("xb") as stream:
        stream.write(payload)
    assert payload == (ws.capsules / cap / "runs" / (run + ".json")).read_bytes()
    assert exchange.decode(exported[exchange.NAME]["content"]) == (folder / exchange.NAME).read_bytes()
    assert record["result"].keys() == graph["outputs"].keys()
    for node, step in zip(graph["nodes"], record["steps"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["status"] == "succeeded" and not step.get("reused")
        directory = analysis.TABLES / node["operator"]["operator_id"]
        assert step["source_sha256"] == _hash(directory / "operator.py")
        assert step["metadata_sha256"] == _digest(json.loads((directory / "operator.json").read_bytes()))
        values = step["outputs"]
        assert step["port_sha256"] == {k: _digest(v) for k, v in values.items()}
        assert step["outputs_sha256"] == _digest(values)
        if "csv" in node["inputs"]:
            assert set(values) == {"form", "groups"}
            assert set(values["form"]) == {"dims", "data", "labels", "info", "axis_info"}
        else:
            key = node["id"]
            port = graph["outputs"][key].split(".")[1]
            assert values == {port: record["result"][key]}
    assert record["result_sha256"] == _digest(record["result"])
    assert record["file_sha256"] == {k: sha256(v.encode()).hexdigest() for k, v in record["result"].items()}
    checks = _ref_groups(graph, raw, record)
    counts = {key: len(test["reference"]) for key, test in checks.items()}
    assert counts == {"loblolly": 14, "orange": 5, "chickweight": 4}
    _write(folder / "comparison.json", checks)
    return record


@pytest.mark.skipif(not os.getenv("OPERONSI_PUBLIC_INPUTS"), reason="Requires pinned Rdatasets growth files")
def test_three_public_inputs_reopen_and_recompute_all_levels(tmp_path, record_property):
    pytest.importorskip("pandas")
    graph, raw = _case()
    account = dict(username="tables", created_at="original")
    ws = analysis.Workspace(tmp_path / "data", account)
    runtime = install(ws.data)
    out = Path(os.getenv("OPERONSI_TABLE_DATA_MODES_OUT", tmp_path / "results"))
    out.mkdir()
    sources, bindings, paths = {}, {}, {}
    for key, item in graph["inputs"].items():
        file = item["file"]
        rows, digest = FILES[Path(file).stem]
        base = "https://raw.githubusercontent.com/vincentarelbundock/Rdatasets"
        sources[key] = dict(rows=rows, sha256=digest, url=f"{base}/{DATA_COMMIT}/csv/datasets/{file}")
        bindings[key] = analysis_files.import_csv(ws, file, raw[key])
        paths[key] = analysis_files.directory(ws) / file
        assert _hash(paths[key]) == bindings[key]["sha256"] == digest
    _write(out / "design.json", dict(
        graph=graph, sources=sources, levels=list(range(10)), runtime_sha256=runtime["sha256"],
        host_python=sys.version, platform=sys.platform, zlib=zlib.ZLIB_RUNTIME_VERSION, pandas=version("pandas"),
        reference="pandas groupby over Decimal, XML chart and parsed text report",
        limits={k: TOLERANCE[k] for k in ("group_ulp", "svg_pixels", "decimal_display_rtol")},
        scope="Descriptive means across all observations within each label. Repeated measures are not independent.",
        acceptance=False, test_sha256=_hash(Path(__file__))))
    saved = ws.save(json.dumps(graph), files=bindings)
    rev = saved["revision"]
    expected = dict(graph, inputs={key: {"type": item["type"]} for key, item in graph["inputs"].items()})
    assert saved["graph"] == expected and ws.show(rev, graph_inputs=True)["files"] == bindings
    graph = expected
    caps = {"embedded": analysis_files.build(ws, rev, bindings)["capsule_id"],
            "local": analysis_files.build(ws, rev, {}, local_inputs=True)["capsule_id"]}
    assert len(set(caps.values())) == 2
    plans = {mode: _check_plan(ws, cap, graph, raw, mode == "local") for mode, cap in caps.items()}
    baseline, rows, records = None, [], {}
    for level in range(10):
        ws = analysis.Workspace(ws.data, account)
        key = sorted(paths)[level % len(paths)]
        source, data = paths[key], raw[key].encode()
        assert source.read_bytes() == data
        # Change one measured value while preserving byte length and valid CSV syntax.
        header, first, rest = data.split(b"\n", 2)
        field = {"loblolly": 1, "orange": 3, "chickweight": 1}[key]
        cells = first.split(b",")
        cells[field] = b"9" + cells[field][1:]
        changed = b"\n".join((header, b",".join(cells), rest))
        assert changed != data and len(changed) == len(data)
        directories = {name: out / str(level) / name for name in caps}
        received_folder = out / str(level) / "received"
        source.unlink()
        try:
            archives = {m: _reopen(ws, directories[m], cap, plans[m][0], level, m == "local", raw)
                        for m, cap in caps.items()}
            missing = _refused(ws, caps["local"], "not_found")
            other = analysis.Workspace(ws.data, dict(account, created_at=f"recreated-{level}"))
            foreign = _receive(other, received_folder, archives, caps)
            received = _run(other, received_folder, caps["embedded"], graph, raw, plans["embedded"][1], level)
            assert not analysis_files.directory(other).exists()
            if level % 2:
                source.write_bytes(changed)
            embedded = _run(ws, directories["embedded"], caps["embedded"], graph, raw, plans["embedded"][1], level)
            if not level % 2:
                source.write_bytes(changed)
            mismatch = _refused(ws, caps["local"], "input_changed")
        finally:
            source.write_bytes(data)
        local = _run(ws, directories["local"], caps["local"], graph, raw, plans["local"][1], level)
        assert not ws.trace(caps["local"], local["run_id"], caps["embedded"], embedded["run_id"])["raw_input_changes"]
        for owner, mode, record, folder in ((ws, "embedded", embedded, directories["embedded"]),
                                            (ws, "local", local, directories["local"]),
                                            (other, "embedded", received, received_folder)):
            cap, run = caps[mode], record["run_id"]
            assert run not in records and (folder / exchange.NAME).read_bytes() == archives[mode]
            if baseline is None:
                baseline = record
            assert record == dict(baseline, capsule_id=cap, run_id=run)
            digest = _hash(folder / "record.json")
            records[run] = (owner.base, owner.capsules / cap / "runs" / (run + ".json"), digest)
            rows.append(dict(level=level, mode=mode, origin_account=owner is ws, capsule_id=cap, run_id=run,
                             record_sha256=digest, archive_bytes=len(archives[mode]),
                             archive_sha256=_hash(folder / exchange.NAME),
                             plan_sha256=sha256(plans[mode][0]).hexdigest(), result_sha256=record["result_sha256"],
                             files=record["file_sha256"], comparison_sha256=_hash(folder / "comparison.json")))
        _write(out / str(level) / "controls.json", dict(
            source=key, changed_sha256=sha256(changed).hexdigest(), changed_bytes=len(changed),
            embedded_source="changed" if level % 2 else "missing", local_rejections=[missing, mismatch, foreign]))
    assert len(records) == len(rows) == 30
    original_runs = {run for run, (base, _, _) in records.items() if base == ws.base}
    assert {r for c in ws.list()["capsules"] for r in c["runs"]} == original_runs
    assert len(original_runs) == 20
    for _, path, digest in records.values():
        assert _hash(path) == digest
    for mode, cap in caps.items():
        assert (ws.capsules / cap / exchange.PLAN).read_bytes() == plans[mode][0]
    assert all(_hash(path) == sources[k]["sha256"] for k, path in paths.items())
    assert _raw("growth") == raw
    result = dict(acceptance=False, graph_revision=rev, successful_runs=rows, controls_per_level=3,
                  remote_runs=0, reference_groups_per_run=23, conclusion="pass")
    _write(out / "results.json", result)
    record_property("table_data_modes", json.dumps(dict(runs=len(rows), sha256=_hash(out / "results.json"))))
