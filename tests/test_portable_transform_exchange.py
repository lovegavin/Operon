"""Cross-OS frozen transform replay under docs/protocol/{operator,capsule-run}.md."""

from hashlib import sha256
import json
from math import exp
import os
from pathlib import Path
from struct import pack, unpack
import sys

import pytest

from operonsi.analysis import _digest
from operonsi.capsules import exchange
from scripts.build_official_library import LIBRARY, build, inspect_wheel
from test_analysis_exchange_flow import analysis_cli, export_cli, replay_cli
from test_codex_library_graph_live import _application, _change
from test_codex_portable_peer_live import Initiator
from test_official_form_formats import _node


INPUTS = {"linux": ("csv", '001,2,8,"甲,乙"\n1,,4,B\n009,6,,C\n'),
          "win32": ("tsv", "\ufeff001\t2\t8\t甲,乙\r\n1\t\t4\tB\r\n009\t6\t\tC\r\n")}


def _graph(kind):
    return dict(graph_id="transforms", inputs={"table": {"type": "text", "file": "input." + kind}},
                nodes=[_node("read_table", "input.table", format=kind + "_no_header",
                             column_names="id,x,y,note", info_columns="id,note"),
                       _node("impute", "read_table.form", method="median", dim="feature"),
                       _node("min_max_scale", "impute.form", dim="sample"),
                       _node("softmax", "min_max_scale.form", dim="feature"),
                       _node("to_csv", "softmax.form")],
                outputs={"scores_csv": "to_csv.csv"})


def _probability(a, b):
    # Independent two-class logistic reference, rounded once to binary32.
    return unpack("!f", pack("!f", 1 / (1 + exp(b - a))))[0]


def _check(app, record, plan, platform, dest):
    kind, raw = INPUTS[platform]
    graph = _graph(kind)
    files = json.loads(plan)["files"]
    assert json.loads(files["graph.json"]) == graph
    assert files["inputs/" + sha256(b"table").hexdigest() + ".txt"] == raw
    assert record["status"] == "succeeded" and not record.get("reused_steps")
    for node, step in zip(graph["nodes"], record["steps"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["outputs_sha256"] == _digest(step["outputs"])
    reader, filled, scaled, scores, writer = [step["outputs"] for step in record["steps"]]
    assert scaled["form"]["info"] == dict(reader["form"]["info"], transform="min_max_scale")
    assert scores["form"]["info"] == dict(reader["form"]["info"], transform="softmax")
    assert filled["summary"]["n_imputed"] == 2 and filled["summary"]["per_feature_fill"] == {"x": 4, "y": 6}
    units = [[0, 1], [0.5, 0], [1, 0.5]]
    probabilities = [[_probability(a, b), _probability(b, a)] for a, b in units]
    for output, expected in [(reader, [[2, 8], [None, 4], [6, None]]), (filled, [[2, 8], [4, 4], [6, 6]]),
                             (scaled, units), (scores, probabilities)]:
        form = output["form"]
        assert form["dims"] == ["sample", "feature"]
        assert form["labels"] == {"sample": {"0": 0, "1": 1, "2": 2}, "feature": {"x": 0, "y": 1}}
        assert form["data"] == expected and form["axis_info"] == {"sample": ["id", "note"]}
        assert form["info"]["id"] == ["001", "1", "009"] and form["info"]["note"] == ["甲,乙", "B", "C"]
    rows = zip(probabilities, ['001,"甲,乙"', "1,B", "009,C"], strict=True)
    text = "x,y,id,note\r\n" + "".join(f"{x},{y},{tail}\r\n" for (x, y), tail in rows)
    assert writer == {"csv": text} and record["result"] == {"scores_csv": text}
    assert record["result_sha256"] == _digest(record["result"])
    bundle = analysis_cli(app, "export", "--capsule", record["capsule_id"], "--run", record["run_id"],
                          "--output", "scores_csv", "--output-dir", str(dest))
    data = (dest / "result.csv").read_bytes()
    assert data == text.encode() and record["file_sha256"] == {"scores_csv": sha256(data).hexdigest()}
    assert bundle["files"] == {"result.csv": dict(bytes=len(data), sha256=sha256(data).hexdigest(),
                                                  media_type="text/csv")}
    return data


def _produce(app, wheel, platform, dest):
    pins = inspect_wheel(wheel)
    assert _change(app, "install", "--file", str(wheel))["digest"] == pins["sha256"]
    app.call("logout")
    kind, raw = INPUTS[platform]
    app.login("alice", app.analyst)
    try:
        saved = analysis_cli(app, "save", "--graph-stdin", stdin=json.dumps(_graph(kind)).encode())
        revision = saved["revision"]
        built = analysis_cli(app, "build", "--revision", revision, "--inputs-stdin",
                             stdin=json.dumps({"table": raw}, ensure_ascii=False).encode())
        cap = built["capsule_id"]
        record = analysis_cli(app, "run", "--capsule", cap, "--retain-forms")
        for step in record["steps"]:
            assert [step["metadata_sha256"], step["source_sha256"]] == pins["operators"][step["operator"]["operator_id"]]
        files = export_cli(app, cap, revision, record)
        plan = files.pop("plan.json")
        files["result.csv"] = _check(app, record, plan, platform, dest)
        saved = analysis_cli(app, "export-capsule", "--capsule", cap, "--run", record["run_id"],
                             "--output-dir", str(dest))
        assert saved["files"].keys() == {exchange.NAME, "record.json"}
        assert (dest / "record.json").read_bytes() == files["record.json"]
        files[exchange.NAME] = (dest / exchange.NAME).read_bytes()
        assert exchange.unpack(files[exchange.NAME]) == plan
    finally:
        app.call("logout")
    proof = dict(acceptance=False, package=app.proof, seed=LIBRARY, wheel_sha256=pins["sha256"], format=kind,
                 input_sha256=sha256(raw.encode()).hexdigest(), capsule=cap, revision=revision, run=record["run_id"],
                 steps={s["id"]: s["outputs_sha256"] for s in record["steps"]}, result=record["result_sha256"],
                 plan_sha256=sha256(plan).hexdigest(), files={name: sha256(data).hexdigest() for name, data in files.items()})
    return files, proof


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TRANSFORM_OUT"), reason="Requires portable export destination")
def test_export_transform_capsule(tmp_path, record_property):
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    built = build(tmp_path / "dist")
    wheel = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"]).resolve().parent / built.name
    assert wheel.read_bytes() == built.read_bytes()
    files, proof = _produce(app, wheel, sys.platform, tmp_path / "result")
    target = Path(os.environ["OPERONSI_TEST_TRANSFORM_OUT"])
    target.mkdir()
    for name, data in files.items():
        (target / name).write_bytes(data)
    evidence = json.dumps(proof, sort_keys=True)
    (target / "proof.json").write_bytes(evidence.encode())
    record_property("transform_export", evidence)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TRANSFORM_PEER"), reason="Requires transform export from the other OS")
def test_replay_transform_capsule_without_libraries(tmp_path, record_property):
    peer = Path(os.environ["OPERONSI_TEST_TRANSFORM_PEER"])
    proof = json.loads((peer / "proof.json").read_bytes())
    source = proof["package"]
    platform = "linux" if os.name == "nt" else "win32"
    assert source["mode"] == "portable" and source["platform"] == platform
    assert source["archive_sha256"] == os.environ["OPERONSI_TEST_TRANSFORM_PEER_SHA256"]
    kind, raw = INPUTS[platform]
    assert proof["format"] == kind and proof["input_sha256"] == sha256(raw.encode()).hexdigest()
    files = {name: (peer / name).read_bytes() for name in (exchange.NAME, "record.json", "result.csv")}
    assert proof["files"] == {name: sha256(data).hexdigest() for name, data in files.items()}
    plan = exchange.unpack(files[exchange.NAME])
    assert sha256(plan).hexdigest() == proof["plan_sha256"]
    original = json.loads(files["record.json"])["record"]
    assert proof["seed"] == LIBRARY and proof["capsule"] == original["capsule_id"]
    assert proof["revision"] == original["revision"] and proof["run"] == original["run_id"]
    assert proof["steps"] == {s["id"]: s["outputs_sha256"] for s in original["steps"]}
    assert proof["result"] == original["result_sha256"]
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("alice", app.analyst)
    try:
        assert analysis_cli(app, "discover")["operators"] == []
        replay, report = replay_cli(app, original, plan, files["record.json"], capsule_file=peer / exchange.NAME)
        assert {item["name"]: item["match"] for item in report["comparison"]["outputs"]} == {
            "scores_csv": True}
        assert _check(app, replay, plan, platform, tmp_path / "result") == files["result.csv"]
        assert (peer / exchange.NAME).read_bytes() == files[exchange.NAME]
        assert analysis_cli(app, "discover")["operators"] == []
    finally:
        app.call("logout")
    record_property("transform_replay", json.dumps(dict(acceptance=False, source=proof, destination=app.proof,
                                                       replay=report, csv_sha256=proof["files"]["result.csv"])))
