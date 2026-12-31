"""Only Forms cross operator boundaries per docs/protocol/{operator,graph,capsule-run}.md."""

from copy import deepcopy
from hashlib import sha256
import json

import pytest

from operonsi import analysis, analysis_queue
from operonsi.capsules import exchange, interpreter
from operonsi.graphs import bindings
from historical_capsule import current_two_writers, prior_form_pair, without_port_digests
from test_analysis_checkpoints import _fail_at
from test_analysis_queue import failure, local, stored
from test_analysis_surfaces import _build, analysts, provisioned
from scripts.build_operator_runtime import runtime_declaration


@pytest.mark.parametrize("inputs,outputs,counts", [
    (["text", "text"], ["form", "form", "json"], (0, 2)),
    (["form", "form"], ["form", "json"], (2, 1)),
    (["form"], ["form", "form"], (1, 2)),
    (["form", "form"], ["text", "text", "json"], (2, 0)),
    ([], ["form"], None),
    (["json"], ["form"], None),
    (["text", "form"], ["form"], None),
    (["text"], ["json"], None),
    (["text"], ["text"], None),
    (["text"], ["form", "text"], None),
    (["form"], ["json"], None),
    (["form", "json"], ["text"], None),
    (["form"], ["form", "text"], None),
])
def test_named_port_counts_define_role(inputs, outputs, counts):
    ports = lambda kinds: {f"p{i}": kind for i, kind in enumerate(kinds)}
    spec = dict(library_id="fixture", library_version="1.0", operator_id="run",
                inputs=ports(inputs), outputs=ports(outputs), parameters={}, **runtime_declaration())
    if counts is None:
        with pytest.raises(ValueError):
            bindings.validate_declaration(spec)
        return
    bindings.validate_declaration(spec)
    assert bindings.form_counts(spec) == dict(inputs=counts[0], outputs=counts[1])
    with pytest.raises(ValueError):
        bindings.validate_declaration(dict(spec, category="writer"))


@pytest.mark.parametrize("source,target", [
    ("grouped.groups", "chart"), ("chart.svg", "summary"), ("chart.svg", "grouped"),
    ("summary.report", "grouped"), ("input.csv", "chart"), ("grouped.form", "result"),
    ("grouped.groups", "result"),
])
def test_logs_files_and_raw_values_cannot_replace_a_form_or_final_file(local, source, target):
    _, _, _, ws, _ = local
    graph = analysis._group_graph("id", "v")
    if target == "result":
        graph["outputs"]["extra"] = source
    else:
        node = next(n for n in graph["nodes"] if n["id"] == target)
        node["inputs"][next(iter(node["inputs"]))] = source
    before = ws.list()
    failure("invalid_graph", ws.save, json.dumps(graph))
    assert ws.list() == before


@pytest.mark.parametrize("keep_writers", [False, True])
@pytest.mark.usefixtures("provisioned")
def test_cli_http_mcp_for_unnamed_or_no_writer(analysts, keep_writers, record_property):
    alice, _ = analysts
    graph = analysis._group_graph("id", "v")
    graph["outputs"] = {}
    if not keep_writers:
        graph["nodes"] = graph["nodes"][:1]
    revision = alice.cli("save", graph=json.dumps(graph))["revision"]
    cap = _build(alice.mcp, revision=revision, inputs=json.dumps({"csv": "id,v\n001,3\n1,6\n"}))["capsule_id"]
    names = {"chart.svg", "summary.report"} if keep_writers else set()
    preview = alice.http("preview", capsule=cap, expanded=True)
    assert preview["writer_outputs"] == {name: name for name in names}
    for op in preview["operators"]:
        counts = (0, 1) if op["operator_id"] == "table.group" else (1, 0)
        assert op["form_counts"] == dict(inputs=counts[0], outputs=counts[1])
    normal = alice.http("run", capsule=cap)
    audit = alice.cli("run", capsule=cap, retain_forms=True)
    assert audit["retain_forms"] is True and "retain_forms" not in normal
    assert normal["run_id"] != audit["run_id"]
    assert normal["result"] == audit["result"] and normal["result"].keys() == names
    assert normal["file_sha256"] == audit["file_sha256"] == {
        name: sha256(body.encode("utf-8")).hexdigest() for name, body in normal["result"].items()}
    for step, full in zip(normal["steps"], audit["steps"], strict=True):
        assert step["outputs_sha256"] == full["outputs_sha256"] == analysis._digest(full["outputs"])
        assert step["port_sha256"] == full["port_sha256"] == {
            k: analysis._digest(v) for k, v in full["outputs"].items()}
    assert normal["steps"][0]["outputs"].keys() == {"groups"}
    assert [r["group"] for r in normal["steps"][0]["outputs"]["groups"]] == ["001", "1"]
    assert audit["steps"][0]["outputs"]["form"]["labels"]["sample"] == {"001": 0, "1": 1}
    for record in (normal, audit):
        ids = dict(capsule=cap, run=record["run_id"])
        for api in (alice.cli, alice.http, alice.mcp):
            assert api("result", **ids) == record
            files = api("export", format="json", **ids)["files"]
            assert json.loads(files["outputs.json"]["content"]) == record["result"]
            if keep_writers:
                bundle = api("export", **ids)
                assert bundle["writer_names"] == {"chart": "chart.svg", "report": "summary.report"}
                assert set(bundle["files"]) == {"chart.svg", "report.txt"}
                for port, name in [("chart.svg", "result.svg"), ("summary.report", "result.txt")]:
                    single = api("export", **ids, output=port)
                    assert single["files"][name]["content"] == record["result"][port]
                    assert single["files"][name]["sha256"] == record["file_sha256"][port]
            else:
                api("export", **ids, error="unsupported_export")
    record_property("runs", json.dumps(dict(audit=audit, normal=normal, writer_files=sorted(names))))


@pytest.mark.parametrize("checkpoint", [1, 2])
@pytest.mark.parametrize("retain", [False, True])
def test_failed_checkpoint_replacement_reuses_only_durable_steps(local, monkeypatch, checkpoint, retain,
                                                               record_property):
    _, _, _, ws, cap = local
    create = analysis._create

    def stop(path, obj, **kwargs):
        if (path.suffix == ".progress" and not obj["running"]
                and len(obj["outcome"]["record"]["steps"]) == checkpoint + 1):
            raise OSError("cannot replace checkpoint")
        return create(path, obj, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(analysis, "_create", stop)
        calls = _fail_at(patch, 100)
        with pytest.raises(analysis.AnalysisError) as error:
            ws.run(cap, request_id="check", retain_forms=retain)
        assert error.value.code == "checkpoint_failed" and len(calls) == checkpoint + 1
    run = error.value.details["run_id"]
    source = ws.capsules / cap / "runs" / (run + ".json")
    before = source.read_bytes()
    record = stored(ws, cap, run)
    assert "result" not in record and record["checkpoint_count"] == checkpoint
    assert len(record["steps"]) == checkpoint + 1
    assert "form" in record["steps"][0]["outputs"]
    assert record["steps"][-1]["outputs"].keys() == ({"svg"} if checkpoint == 1 else {"report"})
    assert record["checkpoint_sha256"] == interpreter.checkpoint_digest(record)
    visible = ws.result(cap, run, include_failed=True)["record"]
    assert visible["checkpoint"] == {"completed": checkpoint, "total": 3, "remote": False}
    assert visible["steps"] == record["steps"]
    assert not ws._progress(run).exists()
    with monkeypatch.context() as patch:
        calls = _fail_at(patch, 100)
        child = ws.run(cap, request_id="reuse", resume_from=run, retain_forms=retain)
    assert calls == ["table.group", "chart.bar", "report.summary"][checkpoint:]
    assert child["reused_steps"] == checkpoint and child["resume_from"] == run
    assert child == ws.result(cap, child["run_id"])
    assert child["result"] == ws.run(cap)["result"]
    assert source.read_bytes() == before
    record_property("durable_prefix", json.dumps(dict(source=record, calls=calls, child=child,
                                                      original_sha256=sha256(before).hexdigest())))


@pytest.mark.parametrize("code,boundary", [
    ("cancellation_check_failed", 1), ("cancellation_cleanup_failed", 1), ("cleanup_failed", 3),
])
def test_cleanup_or_cancellation_errors_preserve_verified_prefix(local, monkeypatch, code, boundary):
    accounts, _, queue, ws, cap = local
    run = queue.submit(cap, "check")["run_id"]
    clean = interpreter._cleanup
    attempts = 0

    def cancel(self, entry):
        nonlocal attempts
        attempts += 1
        if attempts < 3 or code == "cleanup_failed":
            return False
        if code == "cancellation_check_failed":
            raise OSError("unable to check cancellation")
        return True

    def cleanup(cache):
        clean(cache)
        if code != "cancellation_check_failed":
            raise OSError("unable to confirm cleanup")

    with monkeypatch.context() as patch:
        patch.setattr(analysis_queue.LocalQueue, "_stop", cancel)
        patch.setattr(interpreter, "_cleanup", cleanup)
        assert analysis_queue.work_once(accounts)
    record = stored(ws, cap, run)
    assert "result" not in record and record["error"]["code"] == code
    assert record["checkpoint_count"] == boundary
    assert failure(code, ws.result, cap, run).details["checkpoint"]["completed"] == boundary
    calls = _fail_at(monkeypatch, 100)
    resumed = ws.run(cap, resume_from=run)
    assert resumed["reused_steps"] == boundary
    assert calls == ["table.group", "chart.bar", "report.summary"][boundary:]
    assert stored(ws, cap, run) == record


@pytest.mark.parametrize("named", [False, True])
def test_new_audit_cannot_downgrade_to_legacy_record(local, named):
    _, _, _, ws, _ = local
    graph = analysis._group_graph("id", "v")
    if not named:
        graph["outputs"] = {}
    saved = ws.save(json.dumps(graph), base_revision=ws._current_revision(graph["graph_id"]))
    cap = ws.build(saved["revision"], json.dumps({"csv": "id,v\nA,1\n"}))["capsule_id"]
    record = ws.run(cap, retain_forms=True)
    run = record["run_id"]
    del record["retain_forms"]
    for step in record["steps"]:
        del step["port_sha256"]
    path = ws.capsules / cap / "runs" / (run + ".json")
    path.write_bytes(analysis._encode({"record": record, "sha256": analysis._digest(record)}))
    failure("integrity_error", ws.result, cap, run)


def test_restore_rejects_mixed_prefix_and_missing_audit_values(local, monkeypatch):
    _, _, _, ws, _ = local
    graph = analysis._group_graph("id", "v")
    reader, writer = graph["nodes"][:2]
    graph["outputs"] = {}
    graph["nodes"] = []
    for suffix in "abc":
        graph["nodes"].append(dict(reader, id="read_" + suffix))
        graph["nodes"].append(dict(writer, id="write_" + suffix, inputs={"groups": "read_" + suffix + ".form"}))
    saved = ws.save(json.dumps(graph), base_revision=ws._current_revision(graph["graph_id"]))
    cap = ws.build(saved["revision"], json.dumps({"csv": "id,v\nA,1\n"}))["capsule_id"]
    full = ws.run(cap, retain_forms=True)
    with monkeypatch.context() as patch:
        _fail_at(patch, 6)
        run = failure("step_failed", ws.run, cap).details["run_id"]
    prefix = stored(ws, cap, run)["steps"][:5]
    assert [set(step["outputs"]) for step in prefix[:3]] == [{"groups"}, {"groups"}, {"groups", "form"}]
    with pytest.raises(analysis.AnalysisError) as rejected:
        ws.run(cap, resume_from=run, retain_forms=True)
    assert rejected.value.code == "resume_unavailable"
    graph, raw, ops = ws._verified(cap)
    mixed = deepcopy(prefix)
    mixed[0] = full["steps"][0]
    calls = _fail_at(monkeypatch, 100)
    for source, audit in [(mixed, False), (mixed, True), (prefix, True)]:
        result = interpreter.execute(graph, raw, ops, ws.base / "cache", data=ws.data, reuse=source, retain_forms=audit)
        assert result["error"]["code"] == "resume_unavailable" and not result["steps"]
    assert calls == []
    child = ws.run(cap, resume_from=run)
    assert calls == ["chart.bar"] and child["result"] == full["result"]
    assert child["reused_steps"] == 5 and set(child["result"]) == {"write_a.svg", "write_b.svg", "write_c.svg"}


@pytest.mark.parametrize("request_id", [None, "named"])
def test_sync_audit_request_bound_to_record_and_resumption(local, request_id):
    _, _, _, ws, cap = local
    full = ws.run(cap, request_id, retain_forms=True)
    run = full["run_id"]
    compact = ws.run(cap)
    path = ws.capsules / cap / "runs" / (run + ".json")
    # Another internally consistent run of this exact plan has different retention.
    switched = dict(compact, run_id=run)
    path.write_bytes(analysis._encode(dict(record=switched, sha256=analysis._digest(switched))))
    failure("integrity_error", ws.result, cap, run)
    failure("integrity_error", ws.export, cap, run)
    assert ws.list(capsule=cap)["unavailable_count"] == 1
    if request_id:
        failure("integrity_error", lambda: ws.run(cap, request_id, retain_forms=True))


@pytest.mark.parametrize("request_id", [None, "named"])
def test_prior_form_only_capsule_is_read_only(local, request_id, monkeypatch, record_property):
    _, _, queue, ws, _ = local
    plan, old = prior_form_pair()
    original = json.loads(old)["record"]
    cap, prior = original["capsule_id"], original["run_id"]
    parent = ws.capsules / cap
    preview = ws.inspect_capsule(exchange.pack(plan))
    assert preview["run_supported"] is False
    assert preview["missing_python_runtime"] == sorted(
        [original["steps"][i]["operator"] for i in (0, 1)], key=lambda op: op["operator_id"])
    failure("invalid_plan", ws.import_capsule, exchange.pack(plan), cap)
    assert not parent.exists()
    directory = parent / "runs"
    directory.mkdir(parents=True)
    (parent / "plan.json").write_bytes(plan)
    reference = directory / (prior + ".json")
    reference.write_bytes(old)
    assert ws.preview(cap, expanded=True) == preview
    assert ws.result(cap, prior) == original and original["result"].keys() == {"x"}
    expected = "x,id\r\n4.0,001\r\n8.0,1\r\n7.0,0009\r\n"
    assert original["result"]["x"] == original["steps"][2]["outputs"]["csv"] == expected
    assert original["steps"][1]["outputs"]["csv"] == expected
    files = ws.export_capsule(cap, prior)["files"]
    assert files[exchange.NAME] == exchange.attachment(plan)
    assert files["record.json"]["content"].encode() == old
    with monkeypatch.context() as guard:
        guard.setattr(interpreter, "_prepare", lambda *a, **kw: pytest.fail("prepared an archived plan"))
        guard.setattr(interpreter, "_run", lambda *a, **kw: pytest.fail("executed an archived plan"))
        failure("invalid_plan", lambda: ws.run(cap, request_id, retain_forms=True))
        failure("invalid_plan", lambda: ws.run(cap, resume_from=prior))
        failure("invalid_plan", queue.submit, cap, "queued")
        failure("invalid_plan", queue.submit, cap, "resume", prior)
        assert not queue.jobs()["jobs"]
    assert list(directory.iterdir()) == [reference]
    assert reference.read_bytes() == old and (parent / "plan.json").read_bytes() == plan
    record_property("prior_form_read_only", json.dumps(dict(
        capsule=cap, run=prior, missing=preview["missing_python_runtime"], unchanged=True,
        original_sha256=sha256(old).hexdigest(), plan_sha256=sha256(plan).hexdigest(),
        rejected=["import", "sync", "resume", "queue", "queue_resume"], executions=0)))


@pytest.mark.parametrize("request_id", [None, "named"])
def test_current_two_writer_comparison_and_request_binding(local, request_id, record_property):
    accounts, _, queue, ws, _ = local
    cap = current_two_writers(ws)
    preview = ws.preview(cap, expanded=True)
    assert preview["writer_outputs"] == {"x": "chart.svg", "summary.report": "summary.report"}
    parent = ws.capsules / cap
    plan = (parent / "plan.json").read_bytes()
    directory = parent / "runs"
    current = ws.run(cap, request_id, retain_forms=True)
    run = current["run_id"]
    assert set(current["result"]) == {"x", "summary.report"}
    path = directory / (run + ".json")
    queued = queue.submit(cap, "queued")["run_id"]
    assert analysis_queue.work_once(accounts) and queue.status(queued)["state"] == "succeeded"
    compact = ws.result(cap, queued)
    assert compact["result"] == current["result"] and "retain_forms" not in compact
    forward = ws.compare(cap, run, (directory / (queued + ".json")).read_text(encoding="utf-8"))
    reverse = ws.compare(cap, queued, path.read_text(encoding="utf-8"))
    for report in (forward, reverse):
        assert report["match"] and report["result_match"] and not report["port_differences"]
        assert report["result_sha256"] == report["reference_result_sha256"] == current["result_sha256"]
        assert {item["source"] for item in report["outputs"]} == {"chart.svg", "summary.report"}
    for item in (current, ws.run(cap), compact):
        changed = without_port_digests(current, item["run_id"])
        target = directory / (item["run_id"] + ".json")
        target.write_bytes(analysis._encode(dict(record=changed, sha256=analysis._digest(changed))))
        failure("integrity_error", ws.result, cap, item["run_id"])
        failure("integrity_error", ws.export_capsule, cap, item["run_id"])
    if request_id:
        failure("integrity_error", lambda: ws.run(cap, request_id, retain_forms=True))
    failure("integrity_error", queue.status, queued)
    assert ws.list(capsule=cap)["unavailable_count"] == 3
    assert (parent / "plan.json").read_bytes() == plan
    record_property("current_form_comparison", json.dumps(dict(
        capsule=cap, plan_sha256=sha256(plan).hexdigest(), forward=forward, reverse=reverse)))
