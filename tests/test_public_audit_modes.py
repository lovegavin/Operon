"""Measure local normal and audited runs under docs/protocol/{capsule,capsule-run}.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter_ns

import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from runtime_assets import supply_portable
from test_analysis_exchange_flow import analysis_cli
from test_codex_library_graph_live import _change
from test_codex_portable_peer_live import Initiator
from test_public_case_matrix import _graphs, _hash, _raw, _verify, _write, seed_library
from test_workspace_contract_review import build_personal_example, site


@pytest.mark.parametrize("writers", [True, False], ids=["two-writers", "log-only"])
def test_personal_capsule_audit_preserves_results_and_prior_record(site, writers):
    capsule = build_personal_example(site, writers=writers)
    auth = site.headers(site.call("api-token.issue", scope="@all")["key"])
    normal = site.cli("analysis", "run", "--args", json.dumps({
        "capsule": capsule, "request_id": "ordinary"}))["result"]
    saved = site.call("capsule.save-record", auth=auth, capsule=capsule, run=normal["run_id"],
                      path="~/data/ordinary.json")
    audit = site.mcp("analysis__run", capsule=capsule, request_id="audit", retain_forms=True)
    assert normal["run_id"] != audit["run_id"] and normal["revision"] == audit["revision"]
    assert "retain_forms" not in normal and audit["retain_forms"] is True
    assert normal["result"] == audit["result"]
    assert normal["result"].keys() == ({"chart", "report"} if writers else set())
    assert normal["result_sha256"] == audit["result_sha256"] == analysis._digest(normal["result"])
    assert normal["file_sha256"] == audit["file_sha256"] == {
        name: sha256(content.encode()).hexdigest() for name, content in normal["result"].items()}
    assert audit["steps"][0]["outputs"].keys() == {"groups", "form"}
    for compact, full in zip(normal["steps"], audit["steps"], strict=True):
        assert compact == dict(full, outputs={k: v for k, v in full["outputs"].items() if k != "form"})
        assert full["port_sha256"] == {k: analysis._digest(v) for k, v in full["outputs"].items()}

    for record in (normal, audit):
        assert record["status"] == "succeeded" and record["capsule_id"] == capsule
        assert not record.get("reused_steps") and "resume_from" not in record
        run = record["run_id"]
        assert site.call("analysis.result", auth=auth, capsule=capsule, run=run) == record
        receipt = site.call("workspace.receipt", auth=auth, run=run)
        assert receipt["state"] == "succeeded" and receipt["result_sha256"] == record["result_sha256"]
        assert receipt["completed"] == receipt["total"] == len(record["steps"])
    original = site.download(saved["path"], auth).raise_for_status().content
    assert sha256(original).hexdigest() == saved["sha256"] and json.loads(original)["record"] == normal
    comparison = site.cli("analysis", "compare", "--source-path", saved["path"], "--args",
                          json.dumps({"capsule": capsule, "run": audit["run_id"]}))["result"]
    assert comparison["run_id"] == audit["run_id"] and comparison["reference_run_id"] == normal["run_id"]
    assert comparison["match"] and comparison["result_match"] and not comparison["port_differences"]


def _timed(action, *args, **kwargs):
    start = perf_counter_ns()
    result = action(*args, **kwargs)
    return result, perf_counter_ns() - start


def _check_pair(app, folder, original, reference, graph, operators, frozen):
    cap = original["capsule_id"]
    rows, modes = [], ("normal", "audit")
    if sys.platform == "win32":
        modes = modes[::-1]
    for mode in modes:
        audit = mode == "audit"
        options = ["--retain-forms"] if audit else []
        record, run_ns = _timed(analysis_cli, app, "run", "--capsule", cap, *options)
        assert record["status"] == "succeeded" and bool(record.get("retain_forms")) == audit
        assert not record.get("reused_steps") and "resume_from" not in record
        assert record["result"] == original["result"] and record["file_sha256"] == original["file_sha256"]
        retained = omitted = 0
        for actual, expected in zip(record["steps"], original["steps"], strict=True):
            assert actual["operator"] == expected["operator"]
            ports = operators[analysis._identity(actual["operator"])][0]["outputs"]
            forms = {p for p, kind in ports.items() if kind == "form"}
            outputs = {k: v for k, v in expected["outputs"].items() if audit or k not in forms}
            assert analysis._encode(actual) == analysis._encode(dict(expected, outputs=outputs))
            retained += len(forms & actual["outputs"].keys())
            omitted += len(forms - actual["outputs"].keys())
        assert retained + omitted > 0 and (retained if not audit else omitted) == 0
        assert analysis._digest(graph) == record["revision"]
        args = ("--capsule", cap, "--run", record["run_id"])
        loaded, read_ns = _timed(analysis_cli, app, "result", *args)
        assert loaded == record
        report, compare_ns = _timed(analysis_cli, app, "compare", *args, "--reference-stdin", stdin=reference)
        assert report["match"] and report["result_match"] and not report["port_differences"]
        assert not report["remote"] and not report["reference_authenticated"]
        assert report["run_id"] == record["run_id"] != original["run_id"] == report["reference_run_id"]
        assert report["reused_steps"] == report["reference_reused_steps"] == 0
        assert all(s["match"] for s in report["steps"]) and len(report["steps"]) == len(graph["nodes"])
        assert {r["name"] for r in report["outputs"] if r["match"]} == record["result"].keys()
        dest = folder / mode
        analysis_cli(app, "export-capsule", *args, "--output-dir", str(dest))
        assert exchange.unpack((dest / exchange.NAME).read_bytes()) == frozen
        payload = (dest / "record.json").read_bytes()
        assert json.loads(payload) == {"record": record, "sha256": analysis._digest(record)}
        workspace, = (app.root / "data/analysis").iterdir()
        assert (workspace / "capsules" / cap / "runs" / (record["run_id"] + ".json")).read_bytes() == payload
        assert (workspace / "capsules" / cap / "plan.json").read_bytes() == frozen
        assert not list((workspace / "cache").glob("*"))
        _write(dest / "comparison.json", report)
        rows.append(dict(mode=mode, capsule=cap, revision=record["revision"], run=record["run_id"],
                         base=original["run_id"], record_bytes=len(payload), record_sha256=sha256(payload).hexdigest(),
                         retained_forms=retained, omitted_forms=omitted, run_cli_ns=run_ns,
                         verify_result_cli_ns=read_ns, compare_cli_ns=compare_ns,
                         file_sha256=record["file_sha256"], result_sha256=record["result_sha256"]))
    first, second = rows
    assert first["run"] != second["run"] and first["result_sha256"] == second["result_sha256"]
    by_mode = {row["mode"]: row for row in rows}
    assert by_mode["audit"]["record_bytes"] > by_mode["normal"]["record_bytes"]
    assert first["retained_forms"] == second["omitted_forms"] and first["omitted_forms"] == second["retained_forms"]
    assert _hash(folder / first["mode"] / "record.json") == first["record_sha256"]
    return rows


@pytest.mark.skipif(not os.getenv("OPERONSI_LOCAL_AUDIT_OUT"), reason="Needs public case archives and delivered package")
def test_normal_and_audit_costs_and_writer_free_graph(tmp_path, record_property):
    out = Path(os.environ["OPERONSI_LOCAL_AUDIT_OUT"])
    out.mkdir()
    source = Path(os.environ["OPERONSI_CASE_" + ("WINDOWS" if sys.platform == "win32" else "LINUX")])
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("owner", app.owner)
    try:
        record_property("runtime_sha256", supply_portable(app, tmp_path))
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    results = {}
    try:
        for task, graph in _graphs().items():
            directory = source / task
            reference = (directory / "record.json").read_bytes()
            original = json.loads(reference)["record"]
            meta = _verify(original, directory, task, graph, _raw(task), directory / (task + ".opgraph"))
            file = directory / exchange.NAME
            frozen = exchange.unpack(file.read_bytes())
            cap = meta["capsule"]
            _, _, operators = analysis.Workspace._verify_plan(cap, json.loads(frozen), history=True)
            inspected = analysis_cli(app, "inspect-capsule", "--capsule-file", str(file))
            assert inspected["capsule_id"] == cap
            analysis_cli(app, "import-capsule", "--capsule-file", str(file), "--capsule", cap)
            rows = _check_pair(app, out / task, original, reference, graph, operators, frozen)
            results[task] = rows
            assert _hash(file) == meta["capsule_file_sha256"] and _hash(directory / "record.json") == meta["record_sha256"]
        assert not app.call("analysis", "discover")["operators"]
    finally:
        app.call("logout")
    app.login("owner", app.owner)
    try:
        wheel = seed_library.build(tmp_path / "wheel")
        published = Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]) / wheel.name
        assert wheel.read_bytes() == published.read_bytes()
        assert _change(app, "install", "--file", str(published))["digest"] == _hash(published)
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        graph = _graphs()["tree_traits"]
        graph.update(graph_id="tree_without_writer", nodes=graph["nodes"][:3], outputs={})
        rev = analysis_cli(app, "save", "--graph-stdin", stdin=analysis._encode(graph))["revision"]
        cap = analysis_cli(app, "build", "--revision", rev, "--inputs-stdin",
                           stdin=analysis._encode(_raw("tree_traits")))["capsule_id"]
        audit = analysis_cli(app, "run", "--capsule", cap, "--retain-forms")
        ref = out / "writer_free" / "reference"
        analysis_cli(app, "export-capsule", "--capsule", cap, "--run", audit["run_id"], "--output-dir", str(ref))
        assert audit["result"] == audit["file_sha256"] == {} and len(audit["steps"]) == 3
        assert all("summary" in row["outputs"] for row in audit["steps"][1:])
        full = json.loads((source / "tree_traits" / "record.json").read_bytes())["record"]
        assert audit["steps"] == full["steps"][:3]
        frozen = exchange.unpack((ref / exchange.NAME).read_bytes())
        _, _, operators = analysis.Workspace._verify_plan(cap, json.loads(frozen), history=True)
        results["writer_free"] = _check_pair(app, out / "writer_free", audit, (ref / "record.json").read_bytes(),
                                             graph, operators, frozen)
        ids = [r["run"] for pair in results.values() for r in pair] + [audit["run_id"]]
        history = app.call("analysis", "list")["capsules"]
        assert len(ids) == len(set(ids)) == 13 and {n for c in history for n in c["runs"]} == set(ids)
    finally:
        app.call("logout")
    differences = {}
    for task, pair in results.items():
        modes = {row["mode"]: row for row in pair}
        differences[task] = {field: modes["audit"][field] - modes["normal"][field]
                             for field in ("record_bytes", "run_cli_ns", "verify_result_cli_ns", "compare_cli_ns")}
    report = dict(cases=results, package=app.proof, acceptance=False, units="ns",
                  audit_minus_normal=differences, source_sha256=_hash(Path(__file__)),
                  timing="single observation including local CLI startup, transport and output parsing",
                  record_size="published JSON envelope bytes", cross_os_recomputations=0, remote_delegations=0)
    _write(out / "audit.json", report)
    record_property("local_audit", json.dumps(report))
