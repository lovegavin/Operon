"""Reader, CSV writer and exact grouping via a native client per docs/protocol/operator.md."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from xml.etree import ElementTree

import httpx
import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter
from scripts import build_official_library as official
from test_analysis_exchange_flow import analysis_cli, export_cli, replay_cli
from test_codex_library_graph_live import RELEASE, _application, _change, _rejected, _wheels
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import _login
from test_codex_queue_live import _select
from test_codex_sync_recovery_live import _tables
from test_official_form_formats import _node
from test_supplied_library_live import _execute


BIG = 9007199254740993
LONG = 1234567890123456789
RAW = ('001,9007199254740993\n" 001 ",9007199254740993\n" 001 ",9007199254740993\n'
       '"001 ",-9007199254740993\n" 001",-2\n1,9007199254740993\n1,-9007199254740992\n'
       '００１,0.1\n００１,0.1\n００１,0.1\n"A  B",4\n"A B",6\n'
       '0000000000000001,1234567890123456789\nX,999999999999999\n')
IDS = ["001", " 001 ", " 001 ", "001 ", " 001", "1", "1", "００１", "００１", "００１", "A  B", "A B",
       "0000000000000001", "X"]
VALUES = [BIG, BIG, BIG, -BIG, -2.0, BIG, -9007199254740992.0, 0.1, 0.1, 0.1, 4.0, 6.0, LONG, 999999999999999.0]
CSV = "value,id\r\n" + "".join(f"{x},{key}\r\n" for key, x in zip(IDS, VALUES, strict=True))
GROUPS = [dict(group=key, count=n, sum=total, mean=mean) for key, n, total, mean in [
    (" 001", 1, -2.0, -2.0), (" 001 ", 2, BIG * 2, BIG), ("0000000000000001", 1, LONG, LONG),
    ("001", 1, BIG, BIG),
    ("001 ", 1, -BIG, -BIG), ("1", 2, 1.0, 0.5), ("A  B", 1, 4.0, 4.0), ("A B", 1, 6.0, 6.0),
    ("X", 1, 999999999999999.0, 999999999999999.0), ("００１", 3, 0.3, 0.1),
]]


def _graph():
    graph = analysis._group_graph("id", "value")
    assert graph["nodes"][0]["operator"] == dict(library_id="tables", library_version=RELEASE,
                                                  operator_id="table.group")
    return graph


def _source_file(call):
    graph = dict(graph_id="raw", inputs={"csv": {"type": "text", "file": "rows.csv"}},
                 nodes=[_node("read_table", "input.csv", format="csv_no_header", column_names="id,value",
                              columns="value", info_columns="id"), _node("to_csv", "read_table.form")],
                 outputs={"file": "to_csv.csv"})
    revision = _payload(call("save", graph=json.dumps(graph), create_only=True))["revision"]
    cap = _payload(call("build", revision=revision, inputs=json.dumps({"csv": RAW})))["capsule_id"]
    record = _payload(call("run", capsule=cap, retain_forms=True))
    reader, writer = record["steps"]
    form = dict(dims=["sample", "feature"], labels={"sample": {str(i): i for i in range(len(IDS))},
                                                   "feature": {"value": 0}},
                info={"missing_code": None, "id": IDS}, axis_info={"sample": ["id"]}, data=[[x] for x in VALUES])
    assert reader["outputs"] == {"form": form} and reader["outputs_sha256"] == analysis._digest({"form": form})
    assert writer["outputs"] == {"csv": CSV} and record["result"] == {"file": CSV}
    exported = _payload(call("export", capsule=cap, run=record["run_id"], output="file"))
    assert exported["files"]["result.csv"]["content"] == CSV
    return record, exported["files"]["result.csv"]["content"]


def _standard(record):
    return {"chart.svg": record["result"]["chart"].encode(), "report.txt": record["result"]["report"].encode()}


def _export(app, record, destination):
    saved = analysis_cli(app, "export", "--capsule", record["capsule_id"], "--run", record["run_id"],
                         "--output-dir", str(destination))
    data = {path.name: path.read_bytes() for path in destination.iterdir()}
    assert data == _standard(record) and saved["files"].keys() == data.keys()
    for name, raw in data.items():
        assert saved["files"][name]["sha256"] == sha256(raw).hexdigest()
    return data


def _check(plan, record):
    graph, inputs, ops = frozen.verify(json.loads(plan), check_operators=interpreter.check_trusted)
    assert graph == _graph() and inputs == {"csv": CSV} and len(ops) == 3
    interpreter.verify_record(record, graph, ops)
    assert record["status"] == "succeeded" and not record.get("reused_steps")
    assert record["capsule_id"] == json.loads(plan)["capsule_id"] and record["revision"] == analysis._digest(graph)
    grouped, chart, report = record["steps"]
    assert grouped["outputs"] == {"groups": GROUPS}
    assert grouped["port_sha256"]["groups"] == analysis._digest(GROUPS)
    groups = grouped["outputs"]["groups"]
    assert type(groups[1]["sum"]) is type(groups[1]["mean"]) is int
    assert groups[-1]["sum"] / 3 != groups[-1]["mean"] == 0.1
    svg = ElementTree.fromstring(chart["outputs"]["svg"])
    assert len(svg.findall("{*}g")) == len(GROUPS)
    titles = [node.text for node in svg.findall("{*}g/{*}title")]
    visible = [tuple(item.text for item in row.findall("{*}text")) for row in svg.findall("{*}g")]
    labels = ["␠001", "␠001␠", "0000000000000001", "001", "001␠", "1", "A␠␠B", "A B", "X", "００１"]
    values = ["-2", str(BIG), str(LONG), str(BIG), str(-BIG), "0.5", "4", "6", "999999999999999", "0.1"]
    assert visible == list(zip(labels, values, strict=True))
    assert titles == [f"{row['group']}: {text}" for row, text in zip(GROUPS, values, strict=True)]
    lines = report["outputs"]["report"].splitlines()
    assert lines[:2] == ["分组汇总：共 10 组，14 个有效值。", ""]
    assert [json.loads(line.split("：", 1)[0]) for line in lines[2:]] == [row["group"] for row in GROUPS]
    assert f'" 001 "：有效值 2 个，合计 {BIG * 2}，均值 {BIG}。' in lines
    assert f'"0000000000000001"：有效值 1 个，合计 {LONG}，均值 {LONG}。' in lines
    assert '"X"：有效值 1 个，合计 999999999999999，均值 999999999999999。' in lines
    assert '"００１"：有效值 3 个，合计 0.3，均值 0.1。' in lines
    assert record["result"] == dict(chart=chart["outputs"]["svg"], report=report["outputs"]["report"])
    assert record["result_sha256"] == analysis._digest(record["result"])


def _install(app, tmp_path):
    seed = official.build(tmp_path / "dist")
    if app.proof["mode"] == "portable":
        folder = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"]).parent
        assert (folder / seed.name).read_bytes() == seed.read_bytes()
        seed = folder / seed.name
        tables = folder / f"operonsi_table_library-{RELEASE}-py3-none-any.whl"
        _tables(app, "install")
    else:
        (name, wheel), = _wheels(tmp_path, analysis._catalog())
        tables = Path(wheel)
        assert name == "tables"
        installed = _change(app, "install", "--file", str(tables))
        assert installed["version"] == RELEASE and installed["digest"] == sha256(tables.read_bytes()).hexdigest()
    installed = _change(app, "install", "--file", str(seed))
    assert installed["digest"] == sha256(seed.read_bytes()).hexdigest()
    return dict(seed=installed["digest"], tables=sha256(tables.read_bytes()).hexdigest())


def _uninstall(app):
    _change(app, "uninstall", official.LIBRARY["name"], official.LIBRARY["version"])
    if app.proof["mode"] == "portable":
        _tables(app, "remove")
    else:
        _change(app, "uninstall", "tables", RELEASE)


@contextmanager
def _client(app, directory, *, build=False):
    verbs = "discover run result list export".split() + (["save", "build"] if build else [])
    with app.serve() as owner, httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30) as alice:
        _login(owner, "owner", app.owner)
        _login(alice, "alice", app.analyst)
        config, key = _select(app.call, owner, ",".join("analysis." + verb for verb in verbs))
        try:
            with _codex(config, directory) as (tools, call):
                assert set(tools) == {"analysis__" + verb for verb in verbs}
                yield call, alice
        finally:
            app.call("mcp-token", "revoke", key)
        assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401


def _matches(records):
    rows = [{name: record[name] for name in ("status", "revision", "capsule_id", "run_id")} for record in records]
    return dict(group="id", value="value", matches=sorted(rows, key=lambda r: r["run_id"]))


def _mcp_run(call, alice, cap, plan, previous=()):
    assert not _payload(call("discover"))["operators"]
    record = _payload(call("run", capsule=cap))
    _check(plan, record)
    ids = dict(capsule=cap, run=record["run_id"])
    assert _payload(call("result", **ids)) == _execute(alice, "analysis.result", **ids) == record
    match = dict(group="id", value="value")
    assert _payload(call("list", **match)) == _execute(alice, "analysis.list", **match) == _matches([*previous, record])
    assert not _payload(call("list", group="id", value="wrong"))["matches"]
    bundle = _payload(call("export", **ids))
    assert bundle == _execute(alice, "analysis.export", **ids)
    assert {k: v["content"].encode() for k, v in bundle["files"].items()} == _standard(record)
    return record


@native_client
def test_codex_exact_groups_after_uninstall(tmp_path, record_property):
    target = Path(os.environ["OPERONSI_TEST_TABLES_EXACT_OUT"]) if os.getenv("OPERONSI_TEST_TABLES_EXACT_OUT") else None
    if target:
        target.mkdir()
    app = _application(tmp_path, record_property)
    try:
        wheels = _install(app, tmp_path)
        with _client(app, tmp_path / "分组", build=True) as (call, alice):
            selected = _payload(call("discover", library_id="tables", library_version=RELEASE))
            assert len(selected["operators"]) == 4 and not selected.get("unsupported_operators")
            source, text = _source_file(call)
            record_property("independent_file_writer", json.dumps(source))
            saved = _payload(call("save", graph=json.dumps(_graph()), create_only=True))
            args = dict(revision=saved["revision"], inputs=json.dumps({"csv": text}, ensure_ascii=False))
            cap = _payload(call("build", **args))["capsule_id"]
            assert cap != source["capsule_id"]
            path, = (app.root / "data/analysis").glob("*/capsules/" + cap + "/plan.json")
            plan = path.read_bytes()
            _uninstall(app)
            _rejected(call("build", **args), "build_failed")
            first = _mcp_run(call, alice, cap, plan)
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        assert not analysis_cli(app, "discover")["operators"]
        fresh = analysis_cli(app, "run", "--capsule", cap)
        assert fresh["run_id"] != first["run_id"] and fresh == dict(first, run_id=fresh["run_id"])
        _check(plan, fresh)
        assert analysis_cli(app, "list", "--group", "id", "--value", "value") == _matches([first, fresh])
        files = export_cli(app, cap, saved["revision"], first)
        assert files["plan.json"] == path.read_bytes() == plan
        files.update(_export(app, fresh, tmp_path / "导出"))
    finally:
        app.call("logout")
    proof = dict(acceptance=False, package=app.proof, wheels=wheels, tables=RELEASE, seed=official.LIBRARY["version"],
                 capsule=cap, revision=saved["revision"], runs=[first["run_id"], fresh["run_id"]],
                 source_sha256=sha256(RAW.encode()).hexdigest(), writer_sha256=sha256(CSV.encode()).hexdigest(),
                 files={k: sha256(v).hexdigest() for k, v in files.items()}, result_sha256=first["result_sha256"],
                 steps=[row["outputs_sha256"] for row in first["steps"]], installed_during_runs=False)
    if target:
        for name, body in {**files, "proof.json": json.dumps(proof, sort_keys=True).encode()}.items():
            with (target / name).open("xb") as out:
                out.write(body)
    record_property("codex_exact_groups", json.dumps(proof))


@native_client
@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABLES_EXACT_PEER"), reason="Requires the other OS's three-step grouping run")
def test_replay_exact_groups_on_other_os(tmp_path, record_property):
    folder = Path(os.environ["OPERONSI_TEST_TABLES_EXACT_PEER"])
    manifest = (folder / "proof.json").read_bytes()
    assert sha256(manifest).hexdigest() == os.environ["OPERONSI_TEST_TABLES_EXACT_PEER_SHA256"]
    source = json.loads(manifest)
    assert source["package"]["platform"] == ("linux" if os.name == "nt" else "win32")
    assert source["tables"] == RELEASE and source["seed"] == official.LIBRARY["version"]
    files = {k: (folder / k).read_bytes() for k in ("plan.json", "record.json", "chart.svg", "report.txt")}
    assert {k: sha256(v).hexdigest() for k, v in files.items()} == source["files"]
    original = json.loads(files["record.json"])["record"]
    _check(files["plan.json"], original)
    assert original["run_id"] == source["runs"][0] and original["capsule_id"] == source["capsule"]
    app = _application(tmp_path, record_property)
    app.call("logout")
    app.login("alice", app.analyst)
    try:
        assert not analysis_cli(app, "discover")["operators"]
        fresh, report = replay_cli(app, original, files["plan.json"], files["record.json"])
        _check(files["plan.json"], fresh)
        assert all(data == files[name] for name, data in _export(app, fresh, tmp_path / "复算").items())
    finally:
        app.call("logout")
    app.login("owner", app.owner)
    try:
        with _client(app, tmp_path / "对端") as (call, alice):
            again = _mcp_run(call, alice, fresh["capsule_id"], files["plan.json"], [fresh])
            assert again == dict(fresh, run_id=again["run_id"])
            assert len({*source["runs"], fresh["run_id"], again["run_id"]}) == 4
    finally:
        app.call("logout")
    assert not list((app.root / "data/analysis").glob("*/cache/*"))
    record_property("codex_exact_groups_replay", json.dumps(dict(
        acceptance=False, source=source["package"], destination=app.proof, replay=report, mcp_run=again["run_id"],
        source_files=source["files"], installed_during_runs=False)))
