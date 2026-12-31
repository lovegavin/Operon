"""Check independent runs of model and control graphs under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

import pytest

from operonsi import analysis
from operonsi.capsules import exchange, frozen
from operonsi.graphs.bindings import normalize
from runtime_assets import supply_portable
from test_analysis_exchange_flow import analysis_cli, compare_cli
from test_codex_portable_peer_live import Initiator
from test_public_case_matrix import _hash, _raw, _verify, _write
from test_research_prompt_controls import _cases, _inputs_for


def _receiver(tmp_path, record_property):
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("owner", app.owner)
    try:
        supply_portable(app, tmp_path)
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    return app


def _check_submission(text, saved, plan):
    """Replay only graph validation and dependency ordering on the frozen declarations."""
    graph, _, operators = frozen.verify(plan)
    declarations = {key: metadata for key, (metadata, _) in operators.items()}
    proposal = analysis._parse_graph(text)
    canonical = normalize(proposal, declarations)
    assert analysis._encode(canonical) == analysis._encode(saved) == analysis._encode(graph)
    assert analysis._digest(saved) == plan["manifest"]["graph.json"]


def _source(folder, pin, item):
    assert _hash(folder / "observation.json") == pin
    obs = json.loads((folder / "observation.json").read_bytes())
    assert obs["arm"] in ("mcp", "scripted") and obs["status"] == "succeeded"
    assert obs["acceptance"] is False and obs["researcher_review"] is None
    assert obs["category"] == item["category"] and item["category"] in ("specified", "contrast")
    graph = json.loads((folder / "graph.json").read_bytes())
    if obs["arm"] == "mcp":
        submitted = (folder / "submitted.txt").read_bytes().decode()
        assert analysis._digest(submitted) == obs["submission_sha256"]
        plan = json.loads(exchange.unpack((folder / exchange.NAME).read_bytes()))
        _check_submission(submitted, graph, plan)
    raw = _inputs_for(item, _raw(item["task"]))
    assert raw.keys() == graph["inputs"].keys()
    ref = (folder / "record.json").read_bytes()
    record = json.loads(ref)["record"]
    verified = _verify(record, folder, graph["graph_id"], graph, raw, folder / "proposal.opgraph")
    assert verified == obs["details"] and verified["run"] == obs["run"]
    assert verified["revision"] == obs["revision"] and verified["capsule"] == obs["capsule"]
    events = obs["mcp"]
    assert not any(r["error"] for r in events)
    assert [r["tool"] for r in events if r["tool"] in ("analysis__run", "analysis__result")] == [
        "analysis__run", "analysis__result"]
    assert all(r["response_sha256"] == analysis._digest(record) for r in events
               if r["tool"] in ("analysis__run", "analysis__result"))
    return obs, graph, raw, ref


def _receive(app, folder, target, pin, item):
    before = {p.name: _hash(p) for p in folder.iterdir() if p.is_file()}
    obs, graph, raw, ref = _source(folder, pin, item)
    cap = obs["capsule"]
    source = ("--capsule-file", str(folder / exchange.NAME))
    history = analysis_cli(app, "list")
    assert analysis_cli(app, "inspect-capsule", *source)["capsule_id"] == cap
    assert analysis_cli(app, "list") == history
    if cap not in {c["capsule_id"] for c in history["capsules"]}:
        imported = analysis_cli(app, "import-capsule", *source, "--capsule", cap)
        assert imported == dict(capsule_id=cap, revision=obs["revision"])
    run = analysis_cli(app, "run", "--capsule", cap, "--retain-forms")
    compare = compare_cli(app, run, json.loads(ref)["record"], ref)
    assert not compare["port_differences"] and all(row["match"] for row in compare["outputs"])
    target.mkdir()
    analysis_cli(app, "export-capsule", "--capsule", cap, "--run", run["run_id"], "--output-dir", str(target))
    check = _verify(run, target, graph["graph_id"], graph, raw, folder / "proposal.opgraph")
    for name in ("plan_sha256", "revision", "inputs_sha256", "ports", "results"):
        assert check[name] == obs["details"][name]
    for i, (name, contents) in enumerate(run["result"].items()):
        payload = contents.encode()
        assert sha256(payload).hexdigest() == check["results"][name]
        with (target / f"writer-{i}.bin").open("xb") as stream:
            stream.write(payload)
    assert before == {p.name: _hash(p) for p in folder.iterdir() if p.is_file()}
    _write(target / "comparison.json", compare)
    evidence = dict(arm=obs["arm"], question=obs["question"], condition=obs.get("condition"), result=check,
                    comparison_sha256=_hash(target / "comparison.json"), original=obs["run"], observation_sha256=pin)
    _write(target / "proof.json", evidence)
    return evidence


def _failed_source(folder, pin, item):
    assert _hash(folder / "observation.json") == pin
    obs = json.loads((folder / "observation.json").read_bytes())
    assert obs["acceptance"] is False and obs["researcher_review"] is None
    assert obs["arm"] == "mcp" and obs["status"] == "rejected" and obs["execution_applicable"] is True
    assert obs["condition"] in ("no_log", "structured_log", "original", "diagnostic")
    assert folder.name == f"{obs['question']}-mcp-{obs['condition']}"
    assert obs["category"] == item["category"] and item["category"] in ("specified", "contrast")
    assert obs["error"]["code"] == "step_failed" and not {"run", "results", "details"}.intersection(obs)
    detail = obs["error"]["details"]
    assert detail["status"] == "failed" and detail["retain_forms"] is True
    assert re.fullmatch("run_[a-f0-9]{32}", detail["run_id"])
    event = obs["mcp"][-1]
    assert event["tool"] == "analysis__run" and event["error"] is True
    assert not any(e["error"] or e["tool"] in ("analysis__run", "analysis__result") for e in obs["mcp"][:-1])
    assert event["request_sha256"] == analysis._digest(dict(capsule=obs["capsule"], retain_forms=True))
    archive = (folder / exchange.NAME).read_bytes()
    plan = json.loads(exchange.unpack(archive))
    assert plan["capsule_id"] == obs["capsule"] == detail["capsule_id"]
    graph = json.loads((folder / "graph.json").read_bytes())
    submitted = (folder / "submitted.txt").read_bytes().decode()
    _check_submission(submitted, graph, plan)
    assert obs["graph_sha256"] == obs["revision"]
    assert analysis._digest(submitted) == obs["submission_sha256"]
    assert analysis._digest(graph) == obs["revision"] == detail["revision"] == plan["manifest"]["graph.json"]
    assert detail["failed_step"] in {n["id"] for n in graph["nodes"]}
    raw = _inputs_for(item, _raw(item["task"]))
    assert obs["bound_inputs_sha256"] == analysis._digest(raw)
    assert {k: v for k, v in plan["files"].items() if k.startswith("inputs/")} == {
        "inputs/" + sha256(k.encode()).hexdigest() + ".txt": v for k, v in raw.items()}
    return obs, graph


@pytest.mark.skipif(not os.getenv("OPERONSI_RESEARCH_FAILURE_INDEX"), reason="Requires a pinned failed run")
def test_failed_proposals_cannot_claim_results_or_switch_steps(tmp_path):
    from copy import deepcopy
    import shutil

    index = Path(os.environ["OPERONSI_RESEARCH_FAILURE_INDEX"])
    assert _hash(index) == os.environ["OPERONSI_RESEARCH_FAILURE_SHA256"]
    cases = {x["id"]: x for x in _cases()}
    rows = json.loads(index.read_bytes())["items"]
    assert rows
    for entry in rows:
        folder = tmp_path / entry["key"]
        shutil.copytree(index.parent / "revision-check" / entry["key"], folder)
        item = cases[entry["case"]]
        obs, _ = _failed_source(folder, entry["sha256"], item)
        for fault in ("partial", "state", "step", "request", "repeat", "source", "condition", "question"):
            draft = deepcopy(obs)
            if fault == "partial":
                draft["results"] = {"unexpected": "file"}
            elif fault == "state":
                draft["error"]["details"]["status"] = "succeeded"
            elif fault == "step":
                draft["error"]["details"]["failed_step"] = "not_in_graph"
            elif fault == "request":
                draft["mcp"][-1]["request_sha256"] = analysis._digest({})
            elif fault == "repeat":
                draft["mcp"].append(draft["mcp"][-1])
            elif fault == "condition":
                draft["condition"] = "original" if obs["condition"] != "original" else "diagnostic"
            elif fault == "question":
                draft["question"] = "q00"
            else:
                draft["bound_inputs_sha256"] = analysis._digest({})
            file = folder / "observation.json"
            file.write_bytes(analysis._encode(draft))
            with pytest.raises(AssertionError):
                _failed_source(folder, _hash(file), item)


@pytest.mark.skipif(not os.getenv("OPERONSI_RESEARCH_FAILURE_INDEX"), reason="Requires a pinned failed run")
def test_failed_model_capsule_stops_at_the_same_step(tmp_path, record_property):
    index = Path(os.environ["OPERONSI_RESEARCH_FAILURE_INDEX"])
    assert _hash(index) == os.environ["OPERONSI_RESEARCH_FAILURE_SHA256"]
    rows = json.loads(index.read_bytes())
    assert rows["items"] and rows["acceptance"] is False
    cases = {x["id"]: x for x in _cases()}
    target = Path(os.environ["OPERONSI_RESEARCH_FAILURE_OUT"])
    target.mkdir()
    app = _receiver(tmp_path, record_property)
    results, seen = {}, set()
    try:
        for row in rows["items"]:
            key = row["key"]
            assert re.fullmatch(r"q[0-9]{2}-mcp-(?:no_log|structured_log|original|diagnostic)", key)
            assert key not in results
            folder = index.parent / "revision-check" / key
            snapshot = {f.name: _hash(f) for f in folder.iterdir() if f.is_file()}
            obs, graph = _failed_source(folder, row["sha256"], cases[row["case"]])
            assert row["question"] == obs["question"] and row["arm"] == obs["arm"]
            cap = obs["capsule"]
            earlier = obs["error"]["details"]
            source = ("--capsule-file", str(folder / exchange.NAME))
            history = analysis_cli(app, "list")
            assert analysis_cli(app, "inspect-capsule", *source)["capsule_id"] == cap
            assert analysis_cli(app, "list") == history
            if cap not in {x["capsule_id"] for x in history["capsules"]}:
                analysis_cli(app, "import-capsule", *source, "--capsule", cap)
            error = analysis_cli(app, "run", "--capsule", cap, "--retain-forms", error="step_failed")
            run = error["details"]["run_id"]
            assert error["details"] == dict(earlier, run_id=run)
            assert error["message"] == obs["error"]["message"]
            for rid in (earlier["run_id"], run):
                assert rid not in seen
                seen.add(rid)
            record = analysis_cli(app, "result", "--capsule", cap, "--run", run, "--include-failed")["record"]
            assert record["status"] == "failed" and record["run_id"] == run
            assert record["revision"] == obs["revision"] and record["capsule_id"] == cap
            assert not record.get("reused_steps") and "resume_from" not in record
            assert not {"result", "result_sha256", "file_sha256"}.intersection(record)
            steps = record["steps"]
            assert steps[-1]["status"] == "failed" and steps[-1]["id"] == earlier["failed_step"]
            assert all(s["status"] == "succeeded" and not s.get("reused") for s in steps[:-1])
            assert [(s["id"], s["operator"]) for s in steps] == [
                (n["id"], n["operator"]) for n in graph["nodes"][:len(steps)]]
            assert snapshot == {f.name: _hash(f) for f in folder.iterdir() if f.is_file()}
            _write(target / (key + ".json"), record)
            results[key] = dict(original=earlier["run_id"], run=run, failed_step=steps[-1]["id"],
                                record_sha256=_hash(target / (key + ".json")), capsule=cap, error=error)
        assert not analysis_cli(app, "discover")["operators"]
        assert not list((app.root / "data/analysis").glob("*/cache/*"))
    finally:
        app.call("logout")
    proof = dict(results=results, package=app.proof, index_sha256=_hash(index),
                 acceptance=False, independent_public_credit=0, physical_delegations=0)
    _write(target / "failures.json", proof)
    record_property("rejections", json.dumps(proof))


@pytest.mark.skipif(not os.getenv("OPERONSI_RESEARCH_EXCHANGE"), reason="Requires pinned research recordings")
def test_independent_research_graph_exchange(tmp_path, record_property):
    index = Path(os.environ["OPERONSI_RESEARCH_EXCHANGE"])
    assert _hash(index) == os.environ["OPERONSI_RESEARCH_EXCHANGE_SHA256"]
    spec = json.loads(index.read_bytes())
    assert {spec["platform"], sys.platform} == {"linux", "win32"}
    assert spec["acceptance"] is False and spec["researcher_review"] is None
    cases = {x["id"]: x for x in _cases()}
    out = Path(os.environ["OPERONSI_RESEARCH_EXCHANGE_OUT"])
    out.mkdir()
    app = _receiver(tmp_path, record_property)
    results = {}
    seen = set()
    try:
        assert not analysis_cli(app, "discover")["operators"]
        for entry in spec["items"]:
            key, group = entry["key"], entry["group"]
            assert re.fullmatch(r"[a-z0-9_-]+", key) and key not in results
            assert re.fullmatch(r"[a-z0-9_-]+", group)
            folder = index.parent / group / key
            result = _receive(app, folder, out / key, entry["sha256"], cases[entry["case"]])
            assert result["question"] == entry["question"] and result["arm"] == entry["arm"]
            for rid in (result["original"], result["result"]["run"]):
                assert rid not in seen
                seen.add(rid)
            results[key] = result
        assert results and not analysis_cli(app, "discover")["operators"]
        assert not list((app.root / "data/analysis").glob("*/cache/*"))
    finally:
        app.call("logout")
    data = dict(acceptance=False, researcher_review=None, package=app.proof, results=results,
                scripted=sum(item["arm"] == "scripted" for item in results.values()),
                model=sum(item["arm"] == "mcp" for item in results.values()),
                independent_public_credit=0, physical_delegations=0, index_sha256=_hash(index))
    _write(out / "exchange.json", data)
    record_property("exchange", json.dumps(data))
