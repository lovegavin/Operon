"""Read, fill, write and reread through native MCP per docs/protocol/operator.md."""

from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path

import httpx
import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter
from scripts import build_official_library as official
from test_analysis_exchange_flow import analysis_cli, export_cli, replay_cli
from test_codex_library_graph_live import _application, _change, _rejected
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import _login
from test_codex_queue_live import _select
from test_official_form_formats import _node
from test_supplied_library_live import _execute


RAW = "001,9007199254740992\n1,\n００１,9007199254740994\n"
CSV = "value,id\r\n9007199254740992.0,001\r\n9007199254740993,1\r\n9007199254740994.0,００１\r\n"


def _graph():
    return dict(graph_id="exact_mean", inputs={"table": {"type": "text", "file": "measurements.csv"}},
                nodes=[_node("read_table", "input.table", format="csv_no_header",
                             column_names="id,value", info_columns="id"),
                       _node("impute", "read_table.form", method="mean", dim="feature"),
                       _node("to_csv", "impute.form")],
                outputs={"csv_file": "to_csv.csv"})


def _reread(call, csv, expected):
    # A deliberate second import has its own raw file and capsule (docs/protocol/graph.md).
    graph = dict(graph_id="new_input", inputs={"table": {"type": "text", "file": "result.csv"}},
                 nodes=[_node("read_table", "input.table", format="csv_header", columns="value", info_columns="id")],
                 outputs={})
    revision = _payload(call("save", graph=json.dumps(graph), create_only=True))["revision"]
    cap = _payload(call("build", revision=revision, inputs=json.dumps({"table": csv})))["capsule_id"]
    record = _payload(call("run", capsule=cap, retain_forms=True))
    assert record["result"] == {} and record["retain_forms"] is True
    form = record["steps"][0]["outputs"]["form"]
    assert form == expected and type(form["data"][1][0]) is int
    return record


def _check_steps(record, pins):
    form = dict(dims=["sample", "feature"], labels={"sample": {"0": 0, "1": 1, "2": 2}, "feature": {"value": 0}},
                info={"missing_code": None, "id": ["001", "1", "００１"]}, axis_info={"sample": ["id"]},
                data=[[9007199254740992.0], [None], [9007199254740994.0]])
    restored = dict(form, data=[[9007199254740992.0], [9007199254740993], [9007199254740994.0]])
    filled = dict(restored, info=dict(form["info"], representation="impute"))
    summary = dict(method="mean", dim="feature", min_scale=None, n_total=3, n_missing_before=1, n_imputed=1,
                   fill_value=None, per_feature_fill={"value": 9007199254740993}, all_missing_features=[])
    outputs = [{"form": form}, {"form": filled, "summary": summary}, {"csv": CSV}]
    assert record["status"] == "succeeded"
    assert not {"resume_from", "resume_sha256", "reused_steps"}.intersection(record)
    for step, node, expected in zip(record["steps"], _graph()["nodes"], outputs, strict=True):
        meta, source = pins[node["operator"]["operator_id"]]
        assert step == dict(id=node["id"], operator=node["operator"], status="succeeded",
                            metadata_sha256=meta, source_sha256=source, outputs=expected,
                            port_sha256={name: analysis._digest(value) for name, value in expected.items()},
                            outputs_sha256=analysis._digest(expected))
        assert analysis._digest(step["outputs"]) == step["outputs_sha256"]
    assert type(record["steps"][1]["outputs"]["form"]["data"][1][0]) is int
    assert record["retain_forms"] is True
    result = {"csv_file": CSV}
    assert record["result"] == result
    assert record["result_sha256"] == analysis._digest(record["result"]) == analysis._digest(result)
    return restored


@native_client
def test_codex_exact_mean_round_trip_without_library(tmp_path, record_property):
    target = os.getenv("OPERONSI_TEST_CODEX_EXACT_OUT")
    if target:
        target = Path(target).resolve()
        target.mkdir()
    wheel = official.build(tmp_path / "dist")
    if archive := os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE"):
        candidate = Path(archive).parent / wheel.name
        assert candidate.read_bytes() == wheel.read_bytes()
        wheel = candidate
    pins = official.inspect_wheel(wheel)
    graph = _graph()
    raw = {"table": RAW}
    app = _application(tmp_path, record_property)
    cli = app.call
    with ExitStack() as stack:
        stack.callback(cli, "logout")
        installed = _change(app, "install", "--file", str(wheel.resolve()))
        assert installed["digest"] == pins["sha256"] and installed["package_sha256"] == pins["package_sha256"]
        owner = stack.enter_context(app.serve())
        alice = stack.enter_context(httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30))
        _login(owner, "owner", app.owner)
        _login(alice, "alice", app.analyst)
        verbs = "discover save build run result export".split()
        config, key = _select(cli, owner, ",".join("analysis." + verb for verb in verbs))
        stack.callback(cli, "mcp-token", "revoke", key)
        with _codex(config, tmp_path / "精确整数") as (tools, call):
            assert set(tools) == {"analysis__" + verb for verb in verbs}
            found = _payload(call("discover"))
            assert found == _execute(alice, "analysis.discover") == cli("analysis", "discover")
            assert not found.get("unsupported_operators") and not found.get("ambiguous_operators")
            saved = _payload(call("save", graph=json.dumps(graph), create_only=True))
            args = dict(revision=saved["revision"], inputs=json.dumps(raw, ensure_ascii=False))
            cap = _payload(call("build", **args))["capsule_id"]
            plan, = (app.root / "data/analysis").glob("*/capsules/" + cap + "/plan.json")
            before = plan.read_bytes()
            ordered, inputs, ops = frozen.verify(json.loads(before), check_operators=interpreter.check_trusted)
            assert ordered == saved["graph"] == graph and inputs == raw and len(ops) == 3
            _change(app, "uninstall", installed["name"], installed["version"])
            assert not _payload(call("discover"))["operators"]
            _rejected(call("build", **args), "build_failed")
            first = _payload(call("run", capsule=cap, retain_forms=True))
            assert first["capsule_id"] == cap and first["revision"] == saved["revision"]
            interpreter.verify_record(first, ordered, ops)
            expected = _check_steps(first, pins["operators"])
            ids = dict(capsule=cap, run=first["run_id"])
            assert _payload(call("result", **ids)) == _execute(alice, "analysis.result", **ids) == first
            bundle = _payload(call("export", **ids, output="csv_file"))
            assert bundle == _execute(alice, "analysis.export", **ids, output="csv_file")
            digest = sha256(CSV.encode()).hexdigest()
            assert bundle["files"] == {"result.csv": dict(content=CSV, bytes=len(CSV.encode()),
                                                          media_type="text/csv", sha256=digest)}
            _change(app, "install", "--file", str(wheel.resolve()))
            other = _reread(call, bundle["files"]["result.csv"]["content"], expected)
            assert other["capsule_id"] != cap
            _change(app, "uninstall", installed["name"], installed["version"])
            record_property("separate_reread", json.dumps(other))

    app.login("alice", app.analyst)
    dest = tmp_path / "CSV"
    try:
        assert not cli("analysis", "discover")["operators"]
        again = cli("analysis", "run", "--capsule", cap, "--retain-forms")
        assert again["run_id"] != first["run_id"] and again == dict(first, run_id=again["run_id"])
        interpreter.verify_record(again, ordered, ops)
        _check_steps(again, pins["operators"])
        exported = cli("analysis", "export", "--capsule", cap, "--run", again["run_id"],
                       "--output", "csv_file", "--output-dir", str(dest))
        assert (dest / "result.csv").read_bytes() == CSV.encode()
        assert exported["files"]["result.csv"]["sha256"] == digest
        if target:
            files = export_cli(app, cap, saved["revision"], first)
            assert files["plan.json"] == before
            files["result.csv"] = (dest / "result.csv").read_bytes()
    finally:
        cli("logout")
    assert plan.read_bytes() == before and not list((plan.parents[2] / "cache").iterdir())
    proof = dict(
        acceptance=False, package=app.proof, wheel=pins["sha256"], input_sha256=sha256(RAW.encode()).hexdigest(),
        revision=saved["revision"], capsule=cap, plan_sha256=sha256(before).hexdigest(), installed_during_runs=False,
        runs=[first["run_id"], again["run_id"]], steps=first["steps"], result_sha256=first["result_sha256"],
        csv_sha256=digest, interfaces=["codex_mcp", "http", "cli"])
    if target:
        proof["files"] = {name: sha256(data).hexdigest() for name, data in files.items()}
        for name, data in {**files, "proof.json": json.dumps(proof, sort_keys=True).encode()}.items():
            with (target / name).open("xb") as stream:
                stream.write(data)
    record_property("codex_exact_form", json.dumps(proof))


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_CODEX_EXACT_PEER"), reason="Requires a Codex export from the other OS")
def test_replay_codex_exact_mean_on_other_os_without_library(tmp_path, record_property):
    folder = Path(os.environ["OPERONSI_TEST_CODEX_EXACT_PEER"])
    source = json.loads((folder / "proof.json").read_bytes())
    assert source["package"]["platform"] == ("linux" if os.name == "nt" else "win32")
    if source["package"]["mode"] == "portable":
        assert source["package"]["archive_sha256"] == os.environ["OPERONSI_TEST_CODEX_EXACT_PEER_SHA256"]
    files = {name: (folder / name).read_bytes() for name in ("plan.json", "record.json", "result.csv")}
    assert source["files"] == {name: sha256(data).hexdigest() for name, data in files.items()}
    assert files["result.csv"] == CSV.encode() and source["files"]["result.csv"] == source["csv_sha256"]
    plan, reference = files["plan.json"], files["record.json"]
    assert source["plan_sha256"] == source["files"]["plan.json"]
    graph, inputs, ops = frozen.verify(json.loads(plan), check_operators=interpreter.check_trusted)
    assert graph == _graph() and inputs == {"table": RAW} and len(ops) == 3
    assert sha256(RAW.encode()).hexdigest() == source["input_sha256"]
    original = json.loads(reference)["record"]
    assert original["steps"] == source["steps"] and original["result_sha256"] == source["result_sha256"]
    assert original["capsule_id"] == source["capsule"] and original["revision"] == source["revision"]
    assert original["run_id"] == source["runs"][0] and len(set(source["runs"])) == 2
    interpreter.verify_record(original, graph, ops)
    pins = {key[2]: interpreter._APPROVED[key] for key in ops}
    _check_steps(original, pins)
    app = _application(tmp_path, record_property)
    app.call("logout")
    app.login("alice", app.analyst)
    try:
        assert not analysis_cli(app, "discover")["operators"]
        fresh, report = replay_cli(app, original, plan, reference)
        assert fresh["run_id"] not in source["runs"]
        interpreter.verify_record(fresh, graph, ops)
        _check_steps(fresh, pins)
        dest = tmp_path / "复算"
        saved = analysis_cli(app, "export", "--capsule", fresh["capsule_id"], "--run", fresh["run_id"],
                             "--output", "csv_file", "--output-dir", str(dest))
        assert (dest / "result.csv").read_bytes() == files["result.csv"]
        assert saved["files"]["result.csv"]["sha256"] == source["csv_sha256"]
        assert not analysis_cli(app, "discover")["operators"]
    finally:
        app.call("logout")
    record_property("codex_exact_replay", json.dumps(dict(
        acceptance=False, source=source["package"], destination=app.proof, replay=report,
        source_files=source["files"], csv_sha256=source["csv_sha256"], installed_during_run=False)))
