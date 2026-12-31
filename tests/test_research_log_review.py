"""Rebuild paired model inputs from actual logs under docs/protocol/{graph,capsule-run}.md."""

from collections import Counter, defaultdict
from copy import deepcopy
import csv
from io import StringIO
import json
import os
from pathlib import Path

import pytest

from operonsi import analysis
from test_public_case_matrix import _graphs, _hash, _write
from test_research_graph_exchange import _source
from test_research_model_evidence import CONDITIONS, _answer, _check_clock, _read
from test_research_prompt_controls import _cases, _series


def _distinct(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def _score(text, finish, changes):
    outcome = dict(classification="invalid", localized=False, exact=False, complete_fields=False)
    if finish != "stop":
        return outcome
    try:
        obj = json.loads(text, object_pairs_hook=_distinct)
        analysis._encode(obj)
    except (ValueError, RecursionError):
        return outcome
    if not isinstance(obj, dict) or type(obj.get("changed")) is not bool:
        return outcome
    changed = obj["changed"]
    outcome["classification"] = ("true" if changed == bool(changes) else "false") + (
        "_positive" if changed else "_negative")
    fields = {"changed", "node", "key", "before", "after", "control", "next", "reason"}
    outcome["complete_fields"] = (
        obj.keys() == fields and all(isinstance(obj[k], str) for k in ("node", "key")) and
        all(isinstance(obj[k], str) and obj[k].strip() for k in ("control", "next", "reason")))
    if changed and changes:
        delta, = changes
        outcome["localized"] = all(obj.get(k) == delta[k] for k in ("node", "key"))
        outcome["exact"] = outcome["localized"] and all(
            k in obj and analysis._encode(obj[k]) == analysis._encode(delta.get(k)) for k in ("before", "after"))
    return outcome


def _change(original, proposed, changes):
    projected = deepcopy(original)
    if changes:
        delta, = changes
        assert delta["kind"] == "parameter"
        node, = [n for n in projected["nodes"] if n["id"] == delta["node"]]
        key = delta["key"]
        params = node["params"]
        assert (key in params) == ("before" in delta)
        assert analysis._encode(params.get(key)) == analysis._encode(delta.get("before"))
        assert analysis._encode(params.get(key)) != analysis._encode(delta["after"])
        params[key] = delta["after"]
    assert analysis._encode(projected) == analysis._encode(proposed)


def _logs(record):
    logs = []
    for step in record["steps"]:
        outputs = {k: step["outputs"][k] for k in ("summary", "groups") if k in step["outputs"]}
        if outputs:
            logs.append(dict(node=step["id"], **outputs))
    assert logs
    return logs


def _prompt(task, request, original, proposed):
    def nodes(graph):
        return [dict(id=n["id"], method=n["operator"]["operator_id"], params=n["params"])
                for n in graph["nodes"]]

    inputs = {}
    for name, value in request["inputs"].items():
        header, *rows = csv.reader(StringIO(value))
        inputs[name] = dict(columns=header, observations=len(rows), examples=rows[:2])
    data = dict(task=request["prompt"], inputs=inputs, planned=nodes(original), proposed=nodes(proposed))
    return task + "\n" + analysis._encode(data).decode()


def _condition(row, shared, logs):
    assert row["arm"] == "review" and row["condition"] in CONDITIONS
    assert row["common_sha256"] == analysis._digest(shared)
    visible = row["condition"] == "structured_log"
    assert row["feedback_sha256"] == (analysis._digest(logs) if visible else None)
    text = shared + ("\n候选的实际结构化计算日志\n" + analysis._encode(logs).decode() if visible else "")
    assert row["messages"] == [
        dict(role="system", content="你是一名科研计算方案检查助手。仅检查给出的方案和数据。"),
        dict(role="user", content=text)]


@pytest.mark.parametrize("fault", ["leak", "empty", "changed", "extra", "wrong_pair", "condition"])
def test_review_compares_the_same_prompt_and_only_the_assigned_log(fault):
    shared = "Inspect the parameters"
    logs = [{"node": "n", "summary": {"count": 12}}]
    extra = "\n候选的实际结构化计算日志\n" + analysis._encode(logs).decode()
    row = dict(arm="review", condition="no_log", common_sha256=analysis._digest(shared), feedback_sha256=None,
               messages=[dict(role="system", content="你是一名科研计算方案检查助手。仅检查给出的方案和数据。"),
                         dict(role="user", content=shared)])
    _condition(row, shared, logs)
    row["messages"][-1]["content"] += extra
    if fault != "leak":
        row.update(condition="structured_log", feedback_sha256=analysis._digest(logs))
        _condition(row, shared, logs)
        if fault == "empty":
            row["messages"][-1]["content"] = shared
        elif fault == "changed":
            row["messages"][-1]["content"] = shared + extra.replace("12", "13")
        elif fault == "extra":
            row["messages"].append(dict(role="assistant", content="Hint"))
        elif fault == "wrong_pair":
            row["common_sha256"] = analysis._digest("another prompt")
        else:
            row["condition"] = "extra"
    with pytest.raises(AssertionError):
        _condition(row, shared, logs)


def _design(root):
    pin = _hash(root / "review-schedule.json")
    assert pin == os.environ["OPERONSI_RESEARCH_REVIEW_SHA256"]
    plan = _read(root / "review-schedule.json")
    assert plan["review"] is None and plan["acceptance"] is plan["sampling"] is False
    assert plan["mode"] == "model_only" and plan["formal_task_credit"] == 0
    assert plan["scoring_sha256"] == _hash(root / "review-scoring.json")
    scoring = _read(root / "review-scoring.json")
    assert scoring["model_review_only"] is True and scoring["researcher_review"] is None
    assert scoring["acceptance"] is False and scoring["driver_sha256"] == _hash(root / "review_design.py")
    assert scoring["metric"] == "changed_boolean_then_exact_node_and_key_then_exact_values"
    assert _hash(root / "schedule.json") == os.environ["OPERONSI_RESEARCH_SCHEDULE_SHA256"]
    assert _hash(root / "scoring.json") == _read(root / "schedule.json")["controls_sha256"]
    cases = _read(root / "scoring.json")["cases"]
    requests = _read(root / "requests.json")
    expected = {cases[r["id"]]["question"]: r for r in _cases() if r["category"] in ("specified", "contrast")}
    changes = _read(root / "perturbations/design.json")["cases"]
    assert len(expected) == 10 and changes.keys() == expected.keys()
    assert set(scoring["cases"]) == {f"s{i:02}" for i in range(1, 21)}
    subjects, runs, pairs, loaded = {}, set(), set(), {}
    for key, case in scoring["cases"].items():
        q = case["question"]
        item, task, variant = expected[q], expected[q]["task"], changes[q]
        control = case["control"]
        changed = bool(case["changes"])
        assert (q, changed) not in pairs
        pairs.add((q, changed))
        assert control["folder"] == "verified-controls/" + q + ("-1" if item["category"] == "contrast" else "-0")
        assert case["candidate"]["folder"] == ("perturbations/" + q + "-variable" if changed else control["folder"])
        for entry in (control, case["candidate"]):
            name = entry["folder"]
            if name not in loaded:
                loaded[name] = _source(root / name, entry["observation_sha256"], item)
            obs, graph, raw, ref = loaded[name]
            assert obs["arm"] == "scripted" and obs["question"] == q
            assert entry["observation_sha256"] == _hash(root / name / "observation.json")
            assert entry["record_sha256"] == _hash(root / name / "record.json")
            assert all(entry[k] == obs[k] for k in ("revision", "run", "capsule"))
            assert raw == requests[q]["inputs"] and requests[q]["prompt"] == item["prompt"]
        assert obs["run"] not in runs
        runs.add(obs["run"])
        _, original, _, before = loaded[control["folder"]]
        assert original == (_series(task)[1] if item["category"] == "contrast" else _graphs()[task])
        assert variant["parent"] == analysis._digest(original) and variant["inputs_sha256"] == analysis._digest(raw)
        assert case["changes"] == (variant["delta"] if changed else [])
        _change(original, graph, case["changes"])
        record = json.loads(ref)["record"]
        if changed:
            assert graph == variant["graph"] and analysis._digest(graph) == variant["edited"]
            assert obs["control"] == control["run"] and obs["changes"] == case["changes"]
            altered = [v["id"] for u, v in zip(json.loads(before)["record"]["steps"], record["steps"], strict=True)
                       if u["port_sha256"] != v["port_sha256"]]
            assert altered == obs["changed_steps"] and altered[0] == case["changes"][0]["node"]
        else:
            assert control == case["candidate"]
        assert case["log"] == _logs(record)
        shared = _prompt(plan["task"], requests[q], original, graph)
        assert case["shared_sha256"] == analysis._digest(shared)
        subjects[key] = (case, shared, analysis._digest(raw))
    assert len(runs) == len(pairs) == len(loaded) == 20
    assert len(plan["trials"]) == 40
    assert Counter((r["question"], r["condition"]) for r in plan["trials"]) == Counter(
        (k, condition) for k in subjects for condition in CONDITIONS)
    for row in plan["trials"]:
        case, shared, inputs = subjects[row["question"]]
        assert row["inputs_sha256"] == inputs
        _condition(row, shared, case["log"])
    return pin, plan, subjects


@pytest.mark.skipif(not os.getenv("OPERONSI_RESEARCH_REVIEW_SHA256"), reason="Requires pinned log review design")
def test_log_review_design_and_results(record_property):
    root = Path(os.environ["OPERONSI_RESEARCH_MODEL"])
    pin, plan, subjects = _design(root)
    results, calls, clocks = {}, set(), defaultdict(list)
    for i, row in enumerate(plan["trials"]):
        name = "-".join(row[k] for k in ("question", "arm", "condition"))
        file, answer = _answer(root, plan, pin, "log-review", "batch_infer.py", row, i, name, calls)
        case = subjects[row["question"]][0]
        clocks[answer["inference_batch"]].append(answer)
        score = _score(answer["text"], answer["finish"], case["changes"])
        results[name] = dict(score, condition=row["condition"], call_id=answer["call_id"],
                             run=case["candidate"]["run"], actual_change=bool(case["changes"]),
                             answer_sha256=_hash(file), input_tokens=answer["input_tokens"],
                             output_tokens=answer["output_tokens"])
    assert len(calls) == len(results) == 40 and len(clocks) == 10
    assert len({analysis._digest(r["runtime"]) for batch in clocks.values() for r in batch}) == 1
    stats = {}
    for condition in CONDITIONS:
        group = [x for x in results.values() if x["condition"] == condition]
        assert len(group) == 20 and sum(x["actual_change"] for x in group) == 10
        labels = Counter(x["classification"] for x in group)
        stats[condition] = {k: labels[k] for k in (
            "true_positive", "false_positive", "true_negative", "false_negative", "invalid")}
        for k in ("localized", "exact", "complete_fields", "input_tokens", "output_tokens"):
            stats[condition][k] = sum(x[k] for x in group)
    report = dict(assessment="model_only", acceptance=False, researcher_review=None, researcher_seconds=None,
                  formal_task_credit=0, physical_delegations=0, independent_public_credit=0,
                  local_api_charge_cny=0, hardware=None, electricity=None, schedule_sha256=pin,
                  batches=len(clocks), seconds=sum(_check_clock(v) for v in clocks.values()),
                  calls=results, statistics=stats)
    if output := os.getenv("OPERONSI_RESEARCH_REVIEW_REPORT"):
        _write(Path(output), report)
    record_property("log_review", json.dumps(report))


@pytest.mark.parametrize("bad", ['{"changed":1}', '{"changed":null}', '{"changed":"true"}', '[]',
                                '{"changed":true,"changed":false}', '{"changed":false,"after":NaN}',
                                'prefix {"changed":true}', '{"changed":false} extra'])
def test_invalid_reviews_are_not_negative_decisions(bad):
    assert _score(bad, "stop", [])["classification"] == "invalid"
    assert _score('{"changed":false}', "length", [])["classification"] == "invalid"


def test_detection_localization_and_values_are_distinct():
    delta = [dict(node="n", key="k", after=1)]
    answer = dict(changed=True, node="n", key="k", before=None, after=1, next="retry", control="a", reason="b")
    assert _score(json.dumps(answer), "stop", delta) == dict(
        classification="true_positive", localized=True, exact=True, complete_fields=True)
    assert not _score(json.dumps(dict(answer, after=True)), "stop", delta)["exact"]
    assert not _score(json.dumps(dict(answer, node="m")), "stop", delta)["localized"]
    assert _score(json.dumps(answer), "stop", [])["classification"] == "false_positive"
    assert _score('{"changed":false}', "stop", delta)["classification"] == "false_negative"
    assert _score('{"changed":false}', "stop", [])["classification"] == "true_negative"
    del answer["before"]
    assert not _score(json.dumps(answer), "stop", delta)["exact"]


@pytest.mark.parametrize("fault", ["source", "binding", "name", "value", "extra", "type"])
def test_only_the_declared_parameter_may_change(fault):
    graph = dict(nodes=[dict(id="n", inputs="reader.form", operator="rank", params=dict(k=2))], name="a")
    delta = [dict(node="n", kind="parameter", key="k", before=2, after=1)]
    changed = deepcopy(graph)
    node = changed["nodes"][0]
    node["params"]["k"] = 1
    _change(graph, changed, delta)
    if fault == "name":
        changed["name"] = "b"
    elif fault in ("source", "binding"):
        node["inputs" if fault == "source" else "operator"] = "other"
    else:
        node["params"].update({"value": dict(k=0), "type": dict(k=True), "extra": dict(j=5)}[fault])
    with pytest.raises(AssertionError):
        _change(graph, changed, delta)
