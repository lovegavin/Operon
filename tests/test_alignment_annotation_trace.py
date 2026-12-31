"""Compare independently joined tables and archived differences per docs/protocol/capsule-run.md."""

from copy import deepcopy
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pytest

from operonsi import analysis
from operonsi.capsules import interpreter, python_runtime, validation
from operonsi.libraries import install_library
from operonsi.libraries.package import read_library_wheel
from runtime_assets import install
from scripts import build_alignment_library as library
from scripts.build_operator_runtime import SHA256
from test_alignment_evidence import fixture, verify
from test_alignment_graph import graph_and_inputs
from test_analysis_surfaces import analysts, provisioned
from test_analysis_trace import _ids, _step
from test_official_form_formats import official


KEYS = ("001", "1", "1 ", "É", "E\u0301", "甲,乙", "9007199254740992", "9007199254740993")
CASES = ("base", "right_order", "left_order", "annotation", "measurement")


def _csv(side, case):
    rows = []
    for i, key in enumerate(KEYS):
        note = str(i).zfill(3) if side == "left" else ("a;b", "a", "", "c", "纸,笔", 'A"B', "东\n区", "1 ")[i]
        value = i + 1
        if side == "right" and i == 0:
            if case == "annotation":
                note = "b;a"
            if case == "measurement":
                value = 2**53 + 2
        rows.append([key, note, value, None if i == 4 else 2**53 + 1 + i])
    if side == "right":
        rows = rows[3:] + rows[:3]
    if case == side + "_order":
        rows.reverse()
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["sid", "code" if side == "left" else "tag", "score", "amount"])
    writer.writerows(rows)
    return stream.getvalue()


def _check(raw, run, graph, case):
    assert run["status"] == "succeeded" and run["retain_forms"] and not run.get("reused_steps")
    assert run["result_sha256"] == analysis._digest(run["result"])
    for step, node in zip(run["steps"], graph["nodes"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
    left, right, joined, writer = run["steps"]
    inputs = {"left": left["outputs"]["form"], "right": right["outputs"]["form"]}
    check = verify(case, inputs, graph["nodes"][2]["params"], joined["outputs"])
    text = run["result"]["join"]
    assert writer["outputs"] == {"csv": text}
    assert sha256(text.encode()).hexdigest() == run["file_sha256"]["join"]
    # Read original and written CSV independently of both intermediate Forms.
    a, b = [list(csv.DictReader(StringIO(raw[k], newline=""), strict=True)) for k in ("left", "right")]
    lookup = {row["sid"]: row for row in b}
    rows = list(csv.DictReader(StringIO(text, newline=""), strict=True))
    assert [row["sid"] for row in rows] == [row["sid"] for row in a]
    assert len(lookup) == len(KEYS) == len(rows)
    for original, row in zip(a, rows, strict=True):
        other = lookup[row["sid"]]
        assert row["tag"] == other["tag"] and row["code"] == original["code"]
        for prefix, source in [("", original), ("R.", other)]:
            for field in ("score", "amount"):
                value = row[prefix + field]
                assert value.removesuffix(".0") == source[field]
    return check


def _snapshots(root):
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in root.glob("*/capsules/*/**/*.json") if p.is_file()}


@pytest.mark.usefixtures("provisioned")
def test_trace_aligned_orders_annotations_and_measurements(analysts, official, tmp_path, record_property):
    alice, _ = analysts
    wheels = {}
    for wheel in (official[0], library.build(tmp_path / "dist")):
        digest = sha256(wheel.read_bytes()).hexdigest()
        installed = install_library(tmp_path / "data", wheel, expected_sha256=digest)
        assert installed["digest"] == digest
        wheels[wheel.name] = digest
    graph, _ = graph_and_inputs("exact")
    for node, key in zip(graph["nodes"][:2], ("code", "tag"), strict=True):
        node["params"]["info_columns"] = "sid," + key
    revision = alice.mcp("save", graph=json.dumps(graph))["revision"]
    runs, trials, comparisons = {}, {}, {}
    for case in CASES:
        raw = {side: _csv(side, case) for side in ("left", "right")}
        capsule = alice.http("build", revision=revision, inputs=json.dumps(raw))["capsule_id"]
        run = alice.cli("run", capsule=capsule, retain_forms=True)
        assert run["revision"] == revision and run["capsule_id"] == capsule
        runs[case] = run
        trials[case] = dict(inputs=raw, run=run, reference=_check(raw, run, graph, case))
    assert len({r["run_id"] for r in runs.values()}) == len({r["capsule_id"] for r in runs.values()}) == len(CASES)
    history = tmp_path / "data" / "analysis"
    before = _snapshots(history)
    assert sum(p.endswith("/plan.json") for p in before) == len(CASES)
    assert {p.split("/")[-1] for p in before if "/runs/" in p} == {r["run_id"] + ".json" for r in runs.values()}
    for case in CASES[1:]:
        args = dict(_ids(runs["base"], runs[case]), sample_key="sid")
        report = alice.http("trace", **args)
        assert report == alice.cli("trace", **args) == alice.mcp("trace", **args)
        source = "left" if case == "left_order" else "right"
        assert report["first_steps"] == ["read_" + source] and report["raw_input_changes"] == [source]
        assert not report["changes"] and report["result_match"] == (case == "right_order")
        assert report["changed_results"] == ([] if case == "right_order" else ["join"])
        for node in ("read_" + source, "join"):
            step = _step(report, node)
            if node == "join" and case == "right_order":
                assert not step["ports"] and step["upstream"] == ["read_right.form"]
                continue
            port, = step["ports"]
            audit = port["audit"]
            assert port["port"] == "form" and audit["state"] == "aligned"
            assert audit["row_key"] == "annotation" and audit["annotation"] == "sid"
            assert audit["samples_reordered"] == case.endswith("_order")
            assert not audit["missingness_changes"] and not audit["binding_changes"]
            assert audit["metadata_changes"] == (["tag"] if case == "annotation" else [])
            assert audit["different_values"] == int(case == "measurement")
            assert audit["max_abs"] == audit["max_relative_nonzero_base"] == (2**53 + 1 if case == "measurement" else 0)
        comparisons[case] = report
    assert _snapshots(history) == before
    proof = dict(acceptance=False, graph=graph, wheels=wheels, runtime_sha256=SHA256, records=trials,
                 comparisons=comparisons, interfaces=["CLI", "HTTP", "MCP"], archived_files=before,
                 archived_files_unchanged=True)
    record_property("alignment_trace", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))


def test_numeric_annotations_keep_their_encoders(tmp_path, record_property):
    wheel = library.build(tmp_path / "wheels")
    files = read_library_wheel(wheel)["files"]
    parts = {k: files["join/" + k] for k in ("operator.py", "operator.json", "operator.md",
                                             "asset-plan.json", "validation.json")}
    meta = json.loads(parts["operator.json"])
    pair = meta, parts["operator.py"].decode()
    key = ("operonsi-alignment", "1.0.0", "alignment.join")
    interpreter.check_trusted({key: pair})
    validation.check_files(key, pair, parts, definitions={})
    data = tmp_path / "data"
    data.mkdir()
    asset = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == asset["sha256"] == SHA256
    checks = []
    with TemporaryDirectory(dir=tmp_path) as cache:
        root = Path(cache) / "runtime"
        env = interpreter._prepare(root, meta, data)
        version = interpreter._verify_environment(env, meta, pair[1], 30)
        assert ".".join(map(str, version)) == meta["python_runtime"]["version"]
        assert not python_runtime.executable(root).samefile(sys.executable)
        for mode in ("exact", "left", "inner"):
            for reverse in (False, True):
                inputs, params = fixture("encoders", mode)
                for side, field in (("left", "batch"), ("right", "group")):
                    table = inputs[side]
                    info = table["info"]
                    codes = info["encoders"]["sample"][field]
                    info[field] = [codes[v] for v in info[field]]
                    if reverse:
                        table["dims"].reverse()
                        table["data"] = [list(row) for row in zip(*table["data"], strict=True)]
                if mode != "exact":
                    inputs["right"]["info"]["sid"][1] = "new"
                original = deepcopy(inputs)
                result = interpreter._run(env, pair, inputs, params)
                assert inputs == original
                proof = verify("integer category codes", inputs, params, result)
                mappings = result["form"]["info"]["encoders"]["sample"]
                assert mappings == {k: {"east": 0, "west": 1} for k in ("batch", "group")}
                checks.append(dict(transposed=reverse, check=proof))
        # Matching numeric values cannot establish equal category meanings.
        conflict, params = fixture("encoders", "exact")
        for side in ("left", "right"):
            f = conflict[side]
            if side == "right":
                f["axis_info"]["sample"].append("batch")
                f["info"]["encoders"]["sample"]["batch"] = {"west": 0, "east": 1}
            f["info"]["batch"] = [0] * len(f["info"]["sid"])
        with pytest.raises(ValueError, match="Conflicting encoders for batch") as exc:
            interpreter._run(env, pair, conflict, params)
    assert not root.exists()
    proof = dict(acceptance=False, identity=key, cases=checks, conflict=conflict, parameters=params,
                 rejection=str(exc.value).splitlines()[-1], runtime=meta["python_runtime"], runtime_sha256=SHA256,
                 wheel_sha256=sha256(wheel.read_bytes()).hexdigest(),
                 files={k: sha256(v).hexdigest() for k, v in parts.items()})
    record_property("alignment_codes", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
