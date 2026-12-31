"""Single-file exchange and independent replay per docs/protocol/{capsule,capsule-run}.md."""

import base64
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest

from operonsi.capsules import frozen, interpreter
from scripts import build_official_library as official
from test_analysis_exchange_flow import analysis_cli, check_reference, compare_cli, export_cli
from test_codex_exact_form_live import CSV, RAW, _check_steps, _graph
from test_codex_library_graph_live import _application, _change, _rejected
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import _login
from test_codex_queue_live import _select
from test_supplied_library_live import _execute


MEDIA = "application/vnd.operonsi.capsule"
FILE = "capsule.opcapsule"


def _digest(data):
    return sha256(data).hexdigest()


def _unpack(raw):
    with ZipFile(BytesIO(raw)) as capsule:
        assert capsule.namelist() == ["plan.json"] and capsule.testzip() is None
        return capsule.read("plan.json")


def _binary(bundle, plan, reference=None):
    files = bundle["files"]
    assert set(files) == ({FILE, "record.json"} if reference else {FILE})
    item = files[FILE]
    raw = base64.b64decode(item["content"], validate=True)
    assert item == dict(media_type=MEDIA, encoding="base64", content=base64.b64encode(raw).decode("ascii"),
                        bytes=len(raw), sha256=_digest(raw))
    assert _unpack(raw) == plan
    if reference:
        assert files["record.json"] == dict(media_type="application/json", content=reference.decode(),
                                            bytes=len(reference), sha256=_digest(reference))
    else:
        assert "run_id" not in bundle
    return raw


def _validate(plan, record):
    graph, inputs, ops = frozen.verify(json.loads(plan), check_operators=interpreter.check_trusted)
    assert graph == _graph() and inputs == {"table": RAW} and len(ops) == 3
    assert json.loads(plan)["capsule_id"] == record["capsule_id"]
    interpreter.verify_record(record, graph, ops)
    _check_steps(record, {key[2]: interpreter._APPROVED[key] for key in ops})


@contextmanager
def _client(app, folder, *, producer=False):
    verbs = "discover run result export-capsule".split()
    verbs += ["save", "build"] if producer else ["list", "inspect-capsule", "import-capsule", "compare"]
    with app.serve() as owner, httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30) as alice:
        _login(owner, "owner", app.owner)
        _login(alice, "alice", app.analyst)
        config, key = _select(app.call, owner, ",".join("analysis." + verb for verb in verbs))
        try:
            with _codex(config, folder) as (tools, call):
                assert set(tools) == {"analysis__" + verb.replace("-", "_") for verb in verbs}

                def both(verb, **args):
                    mcp = _payload(call(verb.replace("-", "_"), **args))
                    assert mcp == _execute(alice, "analysis." + verb, **args)
                    return mcp

                yield call, both
        finally:
            app.call("mcp-token", "revoke", key)
        assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401


def _export(app, folder, record, plan, remote, remote_raw):
    cap, revision, run = record["capsule_id"], record["revision"], record["run_id"]
    location = ("--capsule", cap)
    default = export_cli(app, cap, revision, record)
    reference = default["record.json"]
    assert default["plan.json"] == plan
    assert remote_raw == analysis_cli(app, "export-capsule", *location, "--run", run)
    archives = {}
    for with_run in (False, True):
        args = (*location, "--run", run) if with_run else location
        bundle = analysis_cli(app, "export-capsule", *args, "--format", "operonsi")
        assert bundle == remote[with_run]
        assert bundle["capsule_id"] == cap and bundle["revision"] == revision
        if with_run:
            assert bundle["run_id"] == run
        archives[with_run] = _binary(bundle, plan, reference if with_run else None)
        expected = {FILE: archives[with_run]}
        if with_run:
            expected["record.json"] = reference
        for explicit in (False, True):
            dest = folder / f"写出 胶囊 {with_run} {explicit}"
            flag = ("--format", "operonsi") if explicit else ()
            analysis_cli(app, "export-capsule", *args, *flag, "--output-dir", str(dest))
            assert {path.name: path.read_bytes() for path in dest.iterdir()} == expected
    assert archives[False] == archives[True]
    return {FILE: archives[True], "record.json": reference}


@native_client
def test_export_operonsi_after_uninstall(tmp_path, record_property):
    target = Path(os.environ["OPERONSI_TEST_OPERONSI_OUT"]) if os.getenv("OPERONSI_TEST_OPERONSI_OUT") else None
    if target:
        target.mkdir()
    wheel = official.build(tmp_path / "dist")
    if archive := os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE"):
        candidate = Path(archive).parent / wheel.name
        assert candidate.read_bytes() == wheel.read_bytes()
        wheel = candidate
    pins = official.inspect_wheel(wheel)
    app = _application(tmp_path, record_property)
    try:
        installed = _change(app, "install", "--file", str(wheel.resolve()))
        assert installed["digest"] == pins["sha256"] and installed["package_sha256"] == pins["package_sha256"]
        with _client(app, tmp_path / "生成", producer=True) as (call, both):
            saved = _payload(call("save", graph=json.dumps(_graph()), create_only=True))
            args = dict(revision=saved["revision"], inputs=json.dumps({"table": RAW}, ensure_ascii=False))
            cap = _payload(call("build", **args))["capsule_id"]
            path, = (app.root / "data/analysis").glob("*/capsules/" + cap + "/plan.json")
            plan = path.read_bytes()
            _change(app, "uninstall", installed["name"], installed["version"])
            assert not both("discover")["operators"]
            _rejected(call("build", **args), "build_failed")
            record = _payload(call("run", capsule=cap, retain_forms=True))
            assert record["capsule_id"] == cap and record["revision"] == saved["revision"]
            _validate(plan, record)
            _check_steps(record, pins["operators"])
            ids = dict(capsule=cap, run=record["run_id"])
            assert both("result", **ids) == record
            remote_raw = both("export-capsule", **ids)
            remote = {False: both("export-capsule", capsule=cap, format="operonsi"),
                      True: both("export-capsule", **ids, format="operonsi")}
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        assert not analysis_cli(app, "discover")["operators"]
        files = _export(app, tmp_path, record, plan, remote, remote_raw)
    finally:
        app.call("logout")
    assert path.read_bytes() == plan and not list((path.parents[2] / "cache").iterdir())
    proof = dict(acceptance=False, package=app.proof, seed=installed["version"], wheel=pins["sha256"],
                 capsule=cap, revision=saved["revision"], run=record["run_id"], plan_sha256=_digest(plan),
                 input_sha256=_digest(RAW.encode()), csv_sha256=_digest(CSV.encode()), installed_during_run=False,
                 result_sha256=record["result_sha256"], steps=[step["outputs_sha256"] for step in record["steps"]],
                 files={name: _digest(data) for name, data in files.items()}, interfaces=["codex_mcp", "http", "cli"])
    if target:
        for name, body in {**files, "proof.json": json.dumps(proof, sort_keys=True).encode()}.items():
            with (target / name).open("xb") as out:
                out.write(body)
    record_property("operonsi_export", json.dumps(proof))


@native_client
@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_OPERONSI_PEER"), reason="Requires a .opcapsule file from the other OS")
def test_import_operonsi_on_other_os_without_library(tmp_path, record_property):
    folder = Path(os.environ["OPERONSI_TEST_OPERONSI_PEER"])
    manifest = (folder / "proof.json").read_bytes()
    assert _digest(manifest) == os.environ["OPERONSI_TEST_OPERONSI_PEER_SHA256"]
    source = json.loads(manifest)
    assert source["package"]["platform"] == ("linux" if os.name == "nt" else "win32")
    raw = (folder / FILE).read_bytes()
    assert _digest(raw) == source["files"][FILE]
    plan = _unpack(raw)
    assert _digest(plan) == source["plan_sha256"] and source["input_sha256"] == _digest(RAW.encode())
    cap, revision = source["capsule"], source["revision"]
    saved = dict(capsule_id=cap, revision=revision)
    local = tmp_path / "孤立 文件" / "精确标识 001.opcapsule"
    local.parent.mkdir()
    local.write_bytes(raw)
    file_args = ("--capsule-file", str(local))
    location = ("--capsule", cap)
    uri = f"data:{MEDIA};base64," + base64.b64encode(raw).decode("ascii")
    app = _application(tmp_path, record_property)
    app.call("logout")
    app.login("alice", app.analyst)
    data = app.root / "data/analysis"
    try:
        assert not analysis_cli(app, "discover")["operators"]
        empty = analysis_cli(app, "list")
        assert empty == dict(graphs=[], capsules=[])
        preview = analysis_cli(app, "inspect-capsule", *file_args)
        assert preview == analysis_cli(app, "inspect-capsule", "--plan-stdin", stdin=plan)
        assert preview["capsule_id"] == cap and preview["revision"] == revision
        assert preview["graph"] == _graph() and preview["plan_bytes"] == len(plan) and preview["sent"] is False
        assert {item["path"]: item["sha256"] for item in preview["files"]} == json.loads(plan)["manifest"]
        wrong = "cap_" + "0" * 64
        analysis_cli(app, "import-capsule", *file_args, "--capsule", wrong, error="capsule_changed")
    finally:
        app.call("logout")
    app.login("owner", app.owner)
    try:
        with _client(app, tmp_path / "复算") as (call, both):
            assert not both("discover")["operators"]
            assert both("inspect-capsule", plan=uri) == preview
            _rejected(call("import_capsule", plan=uri, capsule=wrong), "capsule_changed")
            assert both("list") == empty and not list(data.glob("*/capsules/*"))
            assert both("import-capsule", plan=uri, capsule=cap) == saved
            assert both("list") == dict(graphs=[], capsules=[dict(saved, runs=[])])
            path, = data.glob("*/capsules/" + cap + "/plan.json")
            assert path.read_bytes() == plan
            fresh = _payload(call("run", capsule=cap, retain_forms=True))
            assert fresh["run_id"] != source["run"] and fresh["revision"] == revision
            _validate(plan, fresh)
            ids = dict(capsule=cap, run=fresh["run_id"])
            assert both("result", **ids) == fresh
            restored = both("export-capsule", capsule=cap, format="operonsi")
            assert _binary(restored, plan) == raw
            # The separate reference is first opened after independent execution.
            reference = (folder / "record.json").read_bytes()
            assert source["files"] == {FILE: _digest(raw), "record.json": _digest(reference)}
            original = json.loads(reference)["record"]
            check_reference(reference, original)
            _validate(plan, original)
            assert original["run_id"] == source["run"] and original["result_sha256"] == source["result_sha256"]
            assert [step["outputs_sha256"] for step in fresh["steps"]] == source["steps"]
            comparison = both("compare", **ids, reference=reference.decode())
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        assert not analysis_cli(app, "discover")["operators"]
        assert analysis_cli(app, "import-capsule", *file_args, *location) == saved
        assert analysis_cli(app, "list") == dict(graphs=[], capsules=[dict(saved, runs=[fresh["run_id"]])])
        assert compare_cli(app, fresh, original, reference) == comparison
        assert export_cli(app, cap, revision) == {"plan.json": plan}
        dest = tmp_path / "结果"
        output = analysis_cli(app, "export", *location, "--run", fresh["run_id"], "--output", "csv_file",
                              "--output-dir", str(dest))
        assert (dest / "result.csv").read_bytes() == CSV.encode()
        assert output["files"]["result.csv"]["sha256"] == _digest(CSV.encode()) == source["csv_sha256"]
    finally:
        app.call("logout")
    assert {p.name: p.read_bytes() for p in local.parent.iterdir()} == {local.name: raw}
    assert path.read_bytes() == plan and not list(data.glob("*/cache/*"))
    record_property("operonsi_replay", json.dumps(dict(
        acceptance=False, source=source["package"], destination=app.proof, source_files=source["files"],
        seed=source["seed"], plan_sha256=_digest(plan), csv_sha256=source["csv_sha256"], comparison=comparison,
        installed_during_run=False, interfaces=["codex_mcp", "http", "cli"])))
