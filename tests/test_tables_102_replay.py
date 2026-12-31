"""Read-only inspection of real 1.0.2 grouped plans per docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from operonsi import analysis
from operonsi.analysis_export import save_capsule_export
from operonsi.capsules import exchange, frozen, interpreter
from test_analysis_exchange_flow import analysis_cli, export_cli
from test_codex_portable_peer_live import Initiator, _release_sums


ARCHIVES = {
    "linux": "6e21657f26faa728236735260cd78ad1778ee8baa4f0e8d1b387742db228a66f",
    "win32": "1f7d5ac160eca6b726a011916c77827549aa6f784f5fac2a7fa223574db2bba6",
}
WHEEL = "operonsi_table_library-1.0.2-py3-none-any.whl"
WHEEL_SHA256 = "555a5e6ba5b668ece07983acc2b48775fa2e817a040a72413df60b5dfc1ba314"
OPERATORS = {"grouped": "table.group", "chart": "chart.bar", "summary": "report.summary"}
MEDIA = {"groups.json": "application/json", "chart.svg": "image/svg+xml", "report.txt": "text/plain"}
# These are historical outputs, including float conversion and whitespace trimming in 1.0.2.
CASES = {
    "ordinary": ("team", "amount", '\ufeffteam,amount,note\r\nA&B,12,"甲,乙"\r\n"东,区",-4,C\r\nA&B,-2,D\r\nA&B,,E\r\n',
                 [("A&B", 2, 10.0, 5.0), ("东,区", 1, -4.0, -4.0)]),
    "integer": ("id", "value", "id,value\n001,9007199254740993\n1,9007199254740993\n1,-9007199254740992\n"
                "００１,9007199254740993\n００１,9007199254740993\n",
                [("001", 1, 9007199254740992.0, 9007199254740992.0), ("1", 2, 1.0, 0.5),
                 ("００１", 2, 18014398509481984.0, 9007199254740992.0)]),
    "spacing": ("id", "value", 'id,value\n" A ",2\nA,4\n"A ",8\nA B,16\n"A  B",32\n" 001 ",64\n001,128\n',
                [("001", 2, 192.0, 96.0), ("A", 3, 14.0, 14 / 3), ("A  B", 1, 32.0, 32.0), ("A B", 1, 16.0, 16.0)]),
}


def _sha(data):
    return sha256(data).hexdigest()


def _pins(path):
    assert path.name == WHEEL and _sha(path.read_bytes()) == WHEEL_SHA256
    pins = {}
    with ZipFile(path) as archive:
        for name in OPERATORS.values():
            prefix = f"library/tables/{name}/operator."
            meta = json.loads(archive.read(prefix + "json"))
            assert (meta["library_id"], meta["library_version"], meta["operator_id"]) == ("tables", "1.0.2", name)
            pins[name] = (analysis._digest(meta), _sha(archive.read(prefix + "py")))
    return pins


def _manager(app, action, *args):
    binary = app.root.parent / ("tables.cmd" if os.name == "nt" else "tables")
    subprocess.run([binary, action, *args], cwd=app.cwd, env=app.env, check=True,
                   stdin=subprocess.DEVNULL, timeout=60, capture_output=True)


def _check(key, record, plan, pins):
    group, value, raw, expected = CASES[key]
    document = json.loads(plan)
    graph, inputs, ops = frozen.inspect_history(
        document, check_operators=lambda ops: interpreter.check_trusted(ops, history=True))
    assert frozen.historical(document, graph, ops)
    assert inputs == {"csv": raw} and len(ops) == 3
    assert graph["nodes"][0]["params"] == {"group": group, "value": value}
    assert graph["outputs"] == {"groups": "grouped.groups", "chart": "chart.svg", "report": "summary.report"}
    assert record["capsule_id"] == document["capsule_id"] and record["revision"] == analysis._digest(graph)
    interpreter.verify_record(record, graph, ops)
    assert record["status"] == "succeeded" and not record.get("reused_steps")
    for step, (step_id, name) in zip(record["steps"], OPERATORS.items(), strict=True):
        assert step["id"] == step_id and step["status"] == "succeeded"
        assert step["operator"] == dict(library_id="tables", library_version="1.0.2", operator_id=name)
        assert (step["metadata_sha256"], step["source_sha256"]) == pins[name]
        assert step["outputs_sha256"] == analysis._digest(step["outputs"])
    result = record["result"]
    groups = [dict(group=g, count=n, sum=t, mean=m) for g, n, t, m in expected]
    assert result["groups"] == groups and analysis._digest(result["groups"]) == analysis._digest(groups)
    assert record["result_sha256"] == analysis._digest(result)
    titles = [node.text for node in ElementTree.fromstring(result["chart"]).findall("{*}g/{*}title")]
    assert titles == [f"{g}: {m:.12g}" for g, _, _, m in expected]
    lines = [f"分组汇总：共 {len(expected)} 组，{sum(row[1] for row in expected)} 个有效值。", ""]
    lines.extend(f'{json.dumps(g, ensure_ascii=False)}：有效值 {n} 个，合计 {t:.12g}，均值 {m:.12g}。'
                 for g, n, t, m in expected)
    assert result["report"] == "\n".join(lines) + "\n"


def _standard(record):
    result = record["result"]
    return {"groups.json": analysis._encode(result["groups"]), "chart.svg": result["chart"].encode(),
            "report.txt": result["report"].encode()}


def _export(app, record, dest):
    saved = analysis_cli(app, "export", "--capsule", record["capsule_id"], "--run", record["run_id"],
                         "--output-dir", str(dest))
    assert {p.name for p in dest.iterdir()} == set(MEDIA)
    data = {name: (dest / name).read_bytes() for name in MEDIA}
    assert data == _standard(record)
    assert saved["files"] == {name: dict(bytes=len(body), sha256=_sha(body), media_type=MEDIA[name])
                              for name, body in data.items()}
    return data


def _history(listing, runs):
    for group, value in [("team", "amount"), ("id", "value"), ("id", "amount")]:
        rows = [{field: record[field] for field in ("revision", "capsule_id", "run_id", "status")}
                for key, record in runs if CASES[key][:2] == (group, value)]
        expected = sorted(rows, key=lambda item: (item["capsule_id"], item["run_id"]))
        assert listing(group, value) == dict(group=group, value=value, matches=expected)


def _cli_history(app, runs):
    _history(lambda g, v: analysis_cli(app, "list", "--group", g, "--value", v), runs.items())


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABLES_102_OUT"), reason="Requires a 1.0.2 portable export destination")
def test_export_tables_102(tmp_path, record_property):
    target = Path(os.environ["OPERONSI_TEST_TABLES_102_OUT"])
    target.mkdir()
    archive = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    assert os.environ["OPERONSI_TEST_INITIATOR_SHA256"] == ARCHIVES[sys.platform]
    wheel = archive.parent / WHEEL
    pins = _pins(wheel)
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    runs, cases = {}, {}
    app.login("alice", app.analyst)
    try:
        _manager(app, "install", wheel)
        found = analysis_cli(app, "discover")
        assert found["table_library"]["library_version"] == "1.0.2"
        assert {op["operator_id"] for op in found["operators"]} == set(OPERATORS.values()) | {"table.m49_region"}
        for key, (group, value, raw, _) in CASES.items():
            runs[key] = analysis_cli(app, "group", "--group", group, "--value", value, "--csv-stdin",
                                     stdin=raw.encode())
        _manager(app, "remove")
        assert not analysis_cli(app, "discover")["operators"]
        _cli_history(app, runs)
        for key, record in runs.items():
            files = export_cli(app, record["capsule_id"], record["revision"], record)
            _check(key, record, files["plan.json"], pins)
            dest = target / key
            contents = _export(app, record, dest)
            for name, data in files.items():
                with (dest / name).open("xb") as out:
                    out.write(data)
            cases[key] = dict(capsule=record["capsule_id"], run=record["run_id"], revision=record["revision"],
                              result_sha256=record["result_sha256"], input_sha256=_sha(CASES[key][2].encode()),
                              files={name: _sha(data) for name, data in {**files, **contents}.items()})
    finally:
        app.call("logout")
    proof = dict(acceptance=False, package=app.proof, wheel_sha256=WHEEL_SHA256, pins=pins, cases=cases,
                 removed_before_export=True)
    with (target / "proof.json").open("x", encoding="utf-8") as out:
        json.dump(proof, out, sort_keys=True)
    record_property("tables_102_export", json.dumps(proof))


# The archived plan and result are stable across OS. Each genuine run has a fresh run_id.
BASELINE = {
    "ordinary": ("c5e1a3bc956779e16ccbcd61e28094d8da483b27e048c68ca84628b64b20cfcc",
                 "e84dcba78131101aafe516ba631dd1833c19e6e784a9ad8bb700a5e22b63eb10"),
    "integer": ("751192279674d17576a51ebfb609474a5a753355a134dd61c0b26a6f82acf35c",
                "e8c2f00741cd49d6a460e3e02c5c8ec3c694c4280d203ac2fa89d955eecac5a6"),
    "spacing": ("4e9753cd26fce11b91ef59b80ce5a33e9374beccebddce36b1a7301c81263e12",
                "faf43edef9b298f87ae5eff201bafef9a1de67103982a680a3ea95c472230d02"),
}


def _references(folder=None, expected=None):
    folder = folder or Path(os.environ["OPERONSI_TEST_TABLES_102_PEER"])
    contents = (folder / "proof.json").read_bytes()
    assert _sha(contents) == (expected or os.environ["OPERONSI_TEST_TABLES_102_PEER_SHA256"])
    proof = json.loads(contents)
    package = proof["package"]
    assert package["mode"] == "portable" and package["archive_sha256"] == ARCHIVES[package["platform"]]
    assert proof["wheel_sha256"] == WHEEL_SHA256 and proof["removed_before_export"]
    pins = _pins(Path(os.environ["OPERONSI_TEST_TABLES_102_WHEEL"]))
    assert {k: list(pair) for k, pair in pins.items()} == proof["pins"]
    assert proof["cases"].keys() == CASES.keys()
    records = {}
    for key, row in proof["cases"].items():
        data = {name: (folder / key / name).read_bytes() for name in ("plan.json", "record.json", *MEDIA)}
        assert {name: _sha(body) for name, body in data.items()} == row["files"]
        assert (row["files"]["plan.json"], row["result_sha256"]) == BASELINE[key]
        assert row["input_sha256"] == _sha(CASES[key][2].encode())
        envelope = json.loads(data["record.json"])
        original = envelope["record"]
        assert analysis._digest(original) == envelope["sha256"]
        assert original["result_sha256"] == row["result_sha256"] and original["revision"] == row["revision"]
        assert original["capsule_id"] == row["capsule"] and original["run_id"] == row["run"]
        _check(key, original, data["plan.json"], pins)
        assert {name: data[name] for name in MEDIA} == _standard(original)
        records[key] = original, data
    assert len({row["run"] for row in proof["cases"].values()}) == len(CASES)
    return proof, pins, records


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABLES_102_PEER"), reason="Requires archived 1.0.2 exports")
def test_frozen_tables_102_with_current_library_and_without_it(tmp_path, monkeypatch, record_property):
    proof, pins, records = _references()
    ws = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    installed = analysis.table_library()
    assert installed["state"] == "ready" and installed["library_id"] == "tables"
    for original, data in records.values():
        _existing_workspace(ws, original, data)
    steps = list((key, row[0]) for key, row in records.items())
    monkeypatch.setattr(interpreter, "_prepare", lambda *args: pytest.fail("historical plan prepared"))
    for present in (True, False):
        if not present:
            monkeypatch.setattr(analysis, "TABLES", tmp_path / "absent")
            assert not analysis.discover(data=ws.data)["operators"]
        for key, (original, data) in records.items():
            cap, run = original["capsule_id"], original["run_id"]
            plan = data["plan.json"].decode()
            preview = ws.preview(cap, expanded=True)
            assert preview["run_supported"] is False
            assert preview["graph"]["outputs"]["groups"] == "grouped.groups"
            assert list(frozen.asset_declarations(json.loads(plan))) == [[], [], []]
            assert original == ws.result(cap, run)
            assert ws.inspect_capsule(exchange.pack(data["plan.json"])) == preview
            archive = ws.export_capsule(cap, run, format="operonsi")
            target = tmp_path / "delivery" / key
            saved = save_capsule_export(archive, str(target), protected=[ws.data])
            assert set(saved["files"]) == {exchange.NAME, "record.json"}
            payload = (target / exchange.NAME).read_bytes()
            assert exchange.unpack(payload) == data["plan.json"]
            assert (target / "record.json").read_bytes() == data["record.json"]
            external = analysis.Workspace(tmp_path / "other", {"username": "bob", "created_at": "test"})
            assert external.inspect_capsule(payload) == preview
            assert not (external.capsules / cap).exists()
            for command, args in [(ws.run, (cap,)), (ws.run, (cap, None, run)),
                                  (ws.import_capsule, (payload, cap)), (external.import_capsule, (payload, cap))]:
                with pytest.raises(analysis.AnalysisError) as blocked:
                    command(*args)
                assert blocked.value.code == "invalid_plan"
            assert not (external.capsules / cap).exists()
            with pytest.raises(analysis.AnalysisError) as self_compare:
                ws.compare(cap, run, data["record.json"].decode())
            assert self_compare.value.code == "invalid_reference"
            saved = ws.export_capsule(cap, run)["files"]
            assert set(saved) == {exchange.NAME, "record.json"}
            assert saved[exchange.NAME] == exchange.attachment(data["plan.json"])
            assert saved["record.json"]["content"].encode() == data["record.json"]
            bundle = ws.export(cap, run)
            from operonsi.workspace_actions import validate_result
            validate_result("export", {"capsule": cap, "run": run}, bundle, _frozen_graph=preview["graph"])
            assert bundle["files"].keys() == MEDIA.keys()
            for name, item in bundle["files"].items():
                assert item == dict(content=data[name].decode(), media_type=MEDIA[name],
                                    bytes=len(data[name]), sha256=_sha(data[name]))
            _existing_workspace(ws, original, data, verify=True)
        _history(ws.list, steps)
        history = ws.list()
        assert not history["graphs"] and len(history["capsules"]) == len(records)
        assert all(row["run_supported"] is False and len(row["runs"]) == 1 for row in history["capsules"])
    assert not (ws.base / "cache").exists()
    record_property("tables_102_source", json.dumps(dict(
        acceptance=False, installed=installed["library_version"], source=proof["package"],
        reference_sha256=os.environ["OPERONSI_TEST_TABLES_102_PEER_SHA256"],
        runs=[dict(case=key, run=row["run_id"], result=row["result_sha256"]) for key, row in steps])))


def _existing_workspace(ws, original, data, *, verify=False):
    directory = ws.capsules / original["capsule_id"]
    record = directory / "runs" / (original["run_id"] + ".json")
    if not verify:
        record.parent.mkdir(parents=True)
    for path, name in [(directory / "plan.json", "plan.json"), (record, "record.json")]:
        if not verify:
            with path.open("xb") as handle:
                handle.write(data[name])
        assert path.read_bytes() == data[name]
    assert list(record.parent.iterdir()) == [record]


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABLES_102_PAIR"), reason="Requires both original 1.0.2 exports")
def test_compare_archived_tables_across_roots(tmp_path, record_property):
    directory = Path(os.environ["OPERONSI_TEST_TABLES_102_PAIR"])
    _, _, windows = _references(directory / "windows-export",
                                "a9f108b4deecf5cac418dd170ba398a25cd54efd680150a854d682486da974dd")
    _, _, linux = _references(directory / "linux-export",
                              "c71f9e2d1ea072e3e4966d28f23248fa4ceba59c15a92a7136ea6f6866293136")
    ws = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    comparisons = {}
    for key, (original, data) in windows.items():
        other, reference = linux[key]
        assert data["plan.json"] == reference["plan.json"] and other["run_id"] != original["run_id"]
        _existing_workspace(ws, original, data)
        report = ws.compare(original["capsule_id"], original["run_id"], reference["record.json"].decode())
        assert report["match"] and report["result_match"] and report["reused_steps"] == 0
        assert all(row["match"] for row in report["outputs"] + report["steps"])
        assert report["reference_run_id"] == other["run_id"]
        _existing_workspace(ws, original, data, verify=True)
        comparisons[key] = report
    record_property("read_only_comparisons", json.dumps(comparisons))


@pytest.mark.skipif(not (os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE") and os.getenv("OPERONSI_TEST_TABLES_102_PEER")),
                    reason="Requires a portable destination and archived 1.0.2 exports")
def test_read_only_tables_102_on_other_os(tmp_path, record_property):
    proof, pins, records = _references()
    assert proof["package"]["platform"] == ("linux" if os.name == "nt" else "win32")
    directory = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"]).parent
    wheel, = directory.glob("operonsi_table_library-*-py3-none-any.whl")
    checksum = _release_sums(directory)[wheel.name]
    assert _sha(wheel.read_bytes()) == checksum
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    reports, runs = {}, {}
    app.login("alice", app.analyst)
    try:
        _manager(app, "install", wheel)
        library = analysis_cli(app, "discover")["table_library"]
        assert library["state"] == "ready" and library["library_id"] == "tables"
        assert wheel.name == "operonsi_table_library-" + library["library_version"] + "-py3-none-any.whl"
        _manager(app, "remove")
        assert not analysis_cli(app, "discover")["operators"]
        for key, (original, data) in records.items():
            plan = data["plan.json"]
            from operonsi.accounts import Accounts
            accounts = Accounts(app.root / "data", app.root / "secrets")
            ws = analysis.Workspace(accounts.data_root, accounts._peer_account("alice"))
            _existing_workspace(ws, original, data)
            location = ("--capsule", original["capsule_id"])
            analysis_cli(app, "import-capsule", "--plan-stdin", *location, stdin=plan, error="invalid_plan")
            analysis_cli(app, "run", *location, error="invalid_plan")
            preview = analysis_cli(app, "preview", *location)
            assert preview["run_supported"] is False
            assert analysis_cli(app, "result", *location, "--run", original["run_id"]) == original
            exported = _export(app, original, tmp_path / key)
            assert all(body == data[name] for name, body in exported.items())
            _existing_workspace(ws, original, data, verify=True)
            reports[key] = dict(run=original["run_id"], files={name: _sha(body) for name, body in exported.items()})
            runs[key] = original
        _cli_history(app, runs)
        assert not analysis_cli(app, "discover")["operators"]
    finally:
        app.call("logout")
    record_property("tables_102_inspection", json.dumps(dict(
        acceptance=False, source=proof["package"], destination=app.proof, removed=library["library_version"],
        reference_sha256=os.environ["OPERONSI_TEST_TABLES_102_PEER_SHA256"], wheel_sha256=checksum, cases=reports)))
