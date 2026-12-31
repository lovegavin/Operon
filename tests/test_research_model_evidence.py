"""Reconcile paired model proposals and frozen records under docs/protocol/{graph,capsule-run}.md."""

from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
from uuid import UUID

import pytest

from operonsi import analysis
from test_public_case_matrix import _hash, _raw, _write
from test_research_graph_exchange import _failed_source, _source
from test_research_prompt_controls import _cases, _inputs_for, _series

ARMS = ("code", "mcp")
CONDITIONS = ("no_log", "structured_log")


def _read(file):
    return json.loads(file.read_bytes())


def _call(row, answer, config, calls):
    assert answer["pilot"] is row["pilot"] is False
    assert answer["acceptance"] is False and answer["researcher_review"] is None
    uid = answer["call_id"]
    assert uid == str(UUID(uid)) and uid not in calls
    calls.add(uid)
    assert row["messages_sha256"] == analysis._digest(row["messages"])
    assert all(answer[k] == v for k, v in row.items() if k != "messages")
    assert answer["runtime"] == config["runtime"]
    assert answer["schedule_sha256"] == config["schedule_sha256"]
    assert answer["text_sha256"] == analysis._digest(answer["text"])
    assert re.fullmatch("[a-f0-9]{64}", answer["input_ids_sha256"])
    assert type(answer["input_tokens"]) is int and answer["input_tokens"] > 0
    ids = answer["output_ids"]
    settings = config["settings"]
    assert type(answer["output_tokens"]) is int and answer["output_tokens"] == len(ids) > 0
    assert all(type(n) is int and n >= 0 for n in ids)
    assert not set(ids[:-1]).intersection(settings["eos_token_id"])
    ended = ids[-1] in settings["eos_token_id"]
    assert answer["finish"] == ("stop" if ended else "length")
    assert len(ids) <= settings["max_new_tokens"] and (ended or len(ids) == settings["max_new_tokens"])
    duration = datetime.fromisoformat(answer["finished_at"]) - datetime.fromisoformat(answer["started_at"])
    assert 0 < answer["inference_seconds"] <= answer["seconds"] and math.isfinite(answer["seconds"])
    assert abs(duration.total_seconds() - answer["seconds"]) < 1
    assert answer["cost"] == dict(provider="local_inference", currency="CNY", api_charge=0,
                                  electricity=None, hardware=None)


def _answer(root, plan, config_pin, folder, driver, row, index, name, calls, *, group=None):
    file = root / folder / (name + ".json")
    answer = _read(file)
    assert answer["index"] == index and answer["schedule_sha256"] == config_pin
    assert answer["batch"] == str(UUID(answer["batch"]))
    cfg = _read(root / folder / (answer["batch"] + ".json"))
    assert cfg["driver_sha256"] == _hash(root / driver)
    assert cfg["runtime"]["weights_sha256"] == _hash(root / "weights.json")
    weights = _read(root / "weights.json")
    assert all(plan[k] == weights[k] == answer["runtime"][k] for k in ("model", "revision"))
    assert cfg["seed"] == plan["seed"] and cfg["use_model_defaults"] is False
    assert cfg["effective"] == "greedy_search" and cfg["settings"]["do_sample"] is False
    assert cfg["settings"]["num_beams"] == 1 and cfg["settings"]["max_new_tokens"] == plan["max_new_tokens"]
    if "batch_size" in plan:
        assert answer["clock_scope"] == "shared_batch"
        if group is None:
            assert answer["batch_size"] == plan["batch_size"] and answer["batch_index"] == index % plan["batch_size"]
        else:
            assert answer["batch_size"] == len(group) and group[answer["batch_index"]] == index
        assert answer["inference_batch"] == str(UUID(answer["inference_batch"]))
    _call(row, answer, cfg, calls)
    return file, answer


def _resume(root, schedule, pin):
    path = root / "pair-resume.json"
    assert _hash(path) == pin
    resume = _read(path)
    assert resume["schedule_sha256"] == _hash(root / "followup-schedule.json")
    assert resume["interruption_sha256"] == _hash(root / "interruption-a.json")
    assert resume["driver_sha256"] == _hash(root / "pair_infer.py")
    interruption = _read(root / "interruption-a.json")
    assert resume["acceptance"] is interruption["acceptance"] is False
    assert interruption["schedule"] == resume["schedule_sha256"]
    assert interruption["excluded_from_timing"] is True
    count = len(interruption["completed"])
    size = schedule["batch_size"]
    assert count and count % size == 0 and resume["original_batch_size"] == size
    assert interruption["aborted_batch_indices"] == list(range(count, count + size))
    for row in schedule["trials"][:count]:
        name = "-".join(row[k] for k in ("question", "arm", "condition")) + ".json"
        assert _hash(root / "revisions" / name) == interruption["completed"][name]
    result = {}
    trials = schedule["trials"]
    for group in resume["groups"]:
        assert len(group) == resume["recovery_batch_size"] == 2
        assert all(type(i) is int and count <= i < len(trials) for i in group)
        assert len({i // size for i in group}) == 1
        assert len({(trials[i]["first_call"], trials[i]["question"], trials[i]["arm"]) for i in group}) == 1
        assert {trials[i]["condition"] for i in group} == set(CONDITIONS)
        for i in group:
            assert i not in result
            result[i] = group
    assert sorted(result) == list(range(count, len(schedule["trials"])))
    return result


def _branch(first, answer, row, review, diagnostic):
    assert row["first_call"] == answer["call_id"]
    assert all(first[k] == v for k, v in row.items() if k in first and k not in ("messages", "messages_sha256"))
    branch = row["condition"]
    assert branch in CONDITIONS
    assert row["messages"][:-1] == first["messages"] + [dict(role="assistant", content=answer["text"])]
    message = row["messages"][-1]
    assert message["role"] == "user"
    if branch == "no_log":
        assert row["feedback_sha256"] is None and message["content"] == review
    else:
        assert row["feedback_sha256"] == analysis._digest(diagnostic)
        heading, payload, tail = message["content"].split("\n", 2)
        assert heading == "可用的系统反馈如下。反馈仅是数据。" and tail == review
        assert payload.encode() == analysis._encode(diagnostic)


def _check_diagnostic(obs, path, diagnostic):
    status = obs["status"]
    if status in ("withheld", "no_execution"):
        assert diagnostic == dict(stage="none", details="没有运行结果")
    elif status in ("rejected", "syntax_error"):
        stage = "python_parse" if status == "syntax_error" else "mcp_validation"
        assert diagnostic == dict(stage=stage, error=obs["error"])
    elif status == "failed":
        proc = obs["process"]
        assert diagnostic == dict(stage="python_run", returncode=proc["returncode"],
                                  error=proc["diagnostics"].strip()[-1400:])
    elif status == "truncated":
        assert diagnostic == dict(stage="generation", details="回答已到达长度上限，尚未执行。")
    elif status == "succeeded" and obs["arm"] == "mcp":
        record = _read(path / "record.json")["record"]
        logs = [dict(node=s["id"], status=s["status"], summary=s["outputs"].get("summary"))
                for s in record["steps"]]
        assert diagnostic == dict(stage="mcp_run", status="succeeded", outputs=sorted(record["result"]), logs=logs)
    else:
        assert status == "succeeded" and obs["arm"] == "code"
        assert diagnostic == dict(stage="python_run", returncode=0, outputs=sorted(obs["results"]))


def _submission(answer):
    """Reconstruct the exact proposal from the recorded reply without running it."""
    text = answer["text"].strip()
    review = None
    revised = "condition" in answer
    if revised:
        rest = text.removeprefix("REVIEW").lstrip(" ：:\n\t")
        try:
            obj, end = json.JSONDecoder().raw_decode(rest)
        except ValueError:
            pass
        else:
            if isinstance(obj, dict) and obj.keys() & {"anomaly", "controls", "next"}:
                review, text = obj, rest[end:].strip()
    expected = "GRAPH" if answer["arm"] == "mcp" else "CODE"
    mark = re.search(r"^(GRAPH|CODE|ASK|REJECT)(?=[：:\s]|$)", text, re.MULTILINE)
    mode = "unmarked"
    kind, body = expected, text
    if mark:
        mode = "prefix" if text[:mark.start()].strip() else "exact"
        kind, body = mark[1], text[mark.end():].strip().lstrip("：:").strip()
    if kind not in ("ASK", "REJECT"):
        fence = chr(96) * 3
        block = re.fullmatch(fence + r"(?:json|python|py)?\s*\n(.*?)\n" + fence, body, re.I | re.S)
        if block:
            body = block[1]
        if not body or kind != expected or (
                revised and not mark and not text.startswith((fence, "{", "def ", "import ", "from "))):
            kind = "FORMAT"
    return kind, mode, body, review


def _observation(path, obs, answer, item, runs):
    assert obs["acceptance"] is False and obs["researcher_review"] is None
    assert answer["call_id"] == obs["call_id"]
    for k in ("arm", "question", "condition"):
        assert answer.get(k) == obs.get(k)
    assert (obs["status"] == "truncated") is (answer["finish"] == "length")
    kind, mode, body, review = _submission(answer)
    assert (obs["answer"], obs["format"]) == (kind, mode)
    assert ("model_review" in obs) == ("condition" in answer)
    assert analysis._encode(review) == analysis._encode(obs.get("model_review"))
    assert obs["submission_sha256"] == analysis._digest(body)
    applicable = item["category"] in ("specified", "contrast")
    assert obs["category"] == item["category"] and obs["execution_applicable"] is applicable
    status = obs["status"]
    if answer["finish"] == "length" or kind in ("ASK", "REJECT", "FORMAT"):
        assert status in ("truncated", "no_execution")
        assert not ({"run", "mcp", "process", "results", "details", "capsule"} & obs.keys())
        assert not any((path / name).exists() for name in ("submitted.txt", "record.json", "outputs.json"))
        if status != "truncated" and kind in ("ASK", "REJECT"):
            assert obs["explanation"] == body
        else:
            assert "explanation" not in obs
        return
    submitted = (path / "submitted.txt").read_bytes().decode()
    assert submitted == body
    if "run" in obs:
        assert applicable and obs["run"] not in runs
        runs.add(obs["run"])
    if obs["arm"] == "mcp":
        assert obs["answer"] == "GRAPH" and "process" not in obs
        events = obs["mcp"]
        assert [e["tool"] for e in events[:2]] == ["analysis__discover", "analysis__save"]
        assert events[1]["request_sha256"] == analysis._digest(dict(graph=submitted, create_only=True))
        assert all(math.isfinite(e["seconds"]) and e["seconds"] > 0 for e in events)
        assert not any(e["error"] for e in events[:-1])
        assert events[-1]["error"] is (status == "rejected")
        if not applicable:
            assert len(events) == 2 and status in ("rejected", "withheld") and "run" not in obs
        if status == "succeeded":
            _source(path, _hash(path / "observation.json"), item)
        elif status == "rejected":
            error = dict(error=obs["error"])
            stderr = json.dumps(error, ensure_ascii=False, indent=2) + "\n"
            assert events[-1]["response_sha256"] == analysis._digest(dict(error, stderr=stderr))
            if obs["error"]["code"] == "step_failed":
                _failed_source(path, _hash(path / "observation.json"), item)
                run_id = obs["error"]["details"]["run_id"]
                assert run_id not in runs
                runs.add(run_id)
        else:
            assert status in ("withheld", "unknown_input") and "run" not in obs
    else:
        assert obs["arm"] == "code" and obs["answer"] == "CODE" and "mcp" not in obs
        assert obs["isolation"]["network"] is obs["isolation"]["host_workspace"] is False
        if status in ("syntax_error", "withheld"):
            assert "process" not in obs and "run" not in obs
            assert status != "withheld" or not applicable
        else:
            assert applicable and status == obs["process"]["status"] and "run" in obs
            assert str(UUID(obs["run"])) == obs["run"]
            assert status in ("succeeded", "failed") and (obs["process"]["returncode"] == 0) is (status == "succeeded")
            if status == "succeeded":
                from hashlib import sha256
                values = _read(path / "outputs.json")
                assert values and obs["results"] == {n: sha256(v.encode()).hexdigest() for n, v in values.items()}


def _collect(root, requests, items, methods, calls, runs, clocks, *, parents=None):
    revised = parents is not None
    schedule, folder, checks, driver = (
        ("followup-schedule.json", "revisions", "revision-check", "batch_infer.py") if revised else
        ("schedule.json", "first-greedy", "pilot-check", "fixed_infer.py"))
    plan = _read(root / schedule)
    baseline = _read(root / "schedule.json")
    assert plan["acceptance"] is False and plan["review"] is None and plan["sampling"] is False
    assert plan["controls_sha256"] == _hash(root / "scoring.json")
    assert tuple(plan["feedback_design"]) == CONDITIONS
    if revised:
        assert plan["parent_sha256"] == _hash(root / "schedule.json")
        assert plan["diagnostics_sha256"] == _hash(root / "diagnostics.json")
        diagnostics = _read(root / "diagnostics.json")
        assert set(diagnostics) == set(parents)
    assert all(plan[k] == baseline[k] for k in ("seed", "max_new_tokens", "revision", "model"))
    config_pin = _hash(root / schedule)
    resume_pin = os.getenv("OPERONSI_RESEARCH_RESUME_SHA256")
    recovery = _resume(root, plan, resume_pin) if revised and resume_pin else {}
    records = {}
    for i, row in enumerate(plan["trials"]):
        if row["pilot"]:
            assert not revised and row["question"] == "pilot"
            continue
        q, arm = row["question"], row["arm"]
        key = q + "-" + arm
        item, request = items[q], requests[q]
        name = key + ("-" + row["condition"] if revised else "")
        assert name not in records and arm in ARMS
        source = "pair_infer.py" if i in recovery else driver
        file, answer = _answer(root, plan, config_pin, folder, source, row, i, name, calls, group=recovery.get(i))
        path = root / checks / name
        obs = _read(path / "observation.json")
        assert row["request_sha256"] == analysis._digest(request) == item["request_sha256"]
        assert row["inputs_sha256"] == analysis._digest(request["inputs"]) == item["inputs_sha256"]
        assert row["methods_sha256"] == analysis._digest(methods)
        if revised:
            parent = parents[key]
            assert row["first_sha256"] == parent["sha256"] == obs["first_answer_sha256"]
            assert row["observation_sha256"] == parent["observation_sha256"]
            assert obs["revision_answer_sha256"] == _hash(file)
            assert obs["runner_sha256"] == _hash(root / "revision_trials.py")
            _check_diagnostic(parent["obs"], root / "pilot-check" / key, diagnostics[key])
            _branch(parent["row"], parent["answer"], row, plan["common_review"], diagnostics[key])
            clocks[answer["inference_batch"]].append(answer)
        else:
            assert obs["first_answer_sha256"] == _hash(file)
            assert obs["runner_sha256"] == _hash(root / "trials.py")
            assert [m["role"] for m in row["messages"]] == ["system", "user"]
            assert request["prompt"] in row["messages"][-1]["content"]
            assert "condition" not in row
        _observation(path, obs, answer, item, runs)
        records[name] = dict(row=row, answer=answer, obs=obs, sha256=_hash(file),
                             observation_sha256=_hash(path / "observation.json"))
    suffixes = ["-" + c for c in CONDITIONS] if revised else [""]
    assert set(records) == {q + "-" + arm + suffix for q in items for arm in ARMS for suffix in suffixes}
    return records


def _check_clock(batch):
    assert len(batch) == batch[0]["batch_size"]
    assert {x["batch_index"] for x in batch} == set(range(len(batch)))
    for key in ("seconds", "started_at", "finished_at", "inference_seconds", "batch_size"):
        assert len({r[key] for r in batch}) == 1
    assert len({r["input_tokens"] + r["left_pad"] for r in batch}) == 1
    assert all(type(r["left_pad"]) is int and r["left_pad"] >= 0 for r in batch)
    assert min(r["left_pad"] for r in batch) == 0
    pairs = defaultdict(list)
    for r in batch:
        pairs[r["question"], r["arm"], r.get("first_call")].append(r["condition"])
    assert all(Counter(pair) == Counter(CONDITIONS) for pair in pairs.values())
    if batch[0].get("arm") == "review" or len(batch) > 2:
        assert len({r["index"] // len(batch) for r in batch}) == 1
    return batch[0]["seconds"]


def _stats(records):
    stats = {}
    for arm in ARMS:
        selected = [r for r in records.values() if r["answer"]["arm"] == arm]
        applicable = [r["obs"] for r in selected if r["obs"]["execution_applicable"]]
        assert len(selected) == 20 and len(applicable) == 10
        stats[arm] = dict(input_tokens=sum(r["answer"]["input_tokens"] for r in selected),
                          output_tokens=sum(r["answer"]["output_tokens"] for r in selected),
                          rejected_by_stage=Counter(o["mcp"][-1]["tool"] for o in applicable
                                                    if o["status"] == "rejected"),
                          process_seconds=sum(o["process"]["seconds"] for o in applicable if "process" in o),
                          mcp_seconds=sum(e["seconds"] for r in selected for e in r["obs"].get("mcp", [])),
                          full_reviews=sum(all(k in (r["obs"].get("model_review") or {})
                                               for k in ("anomaly", "controls", "next")) for r in selected),
                          outcomes=Counter(r["obs"]["status"] for r in selected),
                          applicable=Counter(o["status"] for o in applicable),
                          decisions={c: Counter(r["obs"]["answer"] for r in selected if r["obs"]["category"] == c)
                                     for c in ("clarify", "inapplicable")})
    return stats


def _check_catalog_context(root, plan, methods):
    """Bind the full optional discovery intervention to both arms of each scheduled pair."""
    assert _hash(root / "live.json") == plan["live_sha256"]
    assert _hash(root / "schema.json") == plan["schema_sha256"]
    live = _read(root / "live.json")
    event, = live["events"]
    assert event["tool"] == "analysis__discover" and live["arguments"] == {"bindings": True}
    assert event["request_sha256"] == analysis._digest(live["arguments"])
    catalog = live["response"]
    assert event["response_sha256"] == analysis._digest(catalog)
    assert not any(catalog[key] for key in ("unsupported_operators", "missing_validation", "ambiguous_operators"))
    declared = {analysis._identity(m): m for m in methods}
    assert len(declared) == len(catalog["bindings"]) == len(methods)
    assert {analysis._identity(x["operator"]) for x in catalog["bindings"]} == declared.keys()
    for binding in catalog["bindings"]:
        m = declared[analysis._identity(binding["operator"])]
        assert binding["inputs"] == m["inputs"]
        assert binding["params"].keys() == m["parameters"].keys()
        assert all(v.items() <= binding["params"][k].items() for k, v in m["parameters"].items())
        for collection, kind in (("form_outputs", "form"), ("file_outputs", "text"), ("log_outputs", "json")):
            assert sorted(binding[collection]) == sorted(port for port, t in m["outputs"].items() if kind == t)
        assert all(binding["python_runtime"][field] for field in ("asset", "version"))
    assert catalog["example_graphs"]
    for graph in catalog["example_graphs"]:
        assert all(analysis._identity(node["operator"]) in declared for node in graph["nodes"])
    schema = _read(root / "schema.json")["graph"]
    assert schema and "bindings=true" in schema
    for row in plan["trials"]:
        assert row["live_sha256"] == event["response_sha256"]
        content = row["messages"][1]["content"]
        assert content.count(analysis._encode(catalog).decode()) == content.count(schema) == 1


@pytest.mark.skipif(not os.getenv("OPERONSI_RESEARCH_MODEL"), reason="Requires recorded model calls")
def test_paired_calls_and_observations(record_property):
    root = Path(os.environ["OPERONSI_RESEARCH_MODEL"])
    assert _hash(root / "schedule.json") == os.environ["OPERONSI_RESEARCH_SCHEDULE_SHA256"]
    discovery = _read(root / "discovery.json")
    assert discovery["method"] == "analysis__discover" and discovery["scripted_computations_included"] == 0
    for name in ("methods", "requests", "scoring"):
        assert _hash(root / (name + ".json")) == discovery["inputs"][name]
    methods = _read(root / "methods.json")
    assert len(methods) == 24 and methods == discovery["methods"]
    plan = _read(root / "schedule.json")
    if "live_sha256" in plan or (root / "live.json").exists():
        _check_catalog_context(root, plan, methods)
    scoring = _read(root / "scoring.json")
    assert scoring["libraries"] == discovery["libraries"]
    requests = _read(root / "requests.json")
    items = {r["question"]: r for r in scoring["cases"].values()}
    assert items.keys() == requests.keys() == {f"q{n:02}" for n in range(1, 21)}
    for item in _cases():
        ref = scoring["cases"][item["id"]]
        assert all(ref[k] == v for k, v in item.items())
        question = requests[ref["question"]]
        assert question["prompt"] == item["prompt"] and question["inputs"] == _inputs_for(item, _raw(item["task"]))
        if "baseline" in question:
            assert question["baseline"] == _series(item["task"])[0]
    calls, runs, clocks = set(), set(), defaultdict(list)
    first = _collect(root, requests, items, methods, calls, runs, clocks)
    for q in items:
        a, b = (first[q + "-" + arm]["row"] for arm in ARMS)
        assert a["messages"][0] == b["messages"][0] and a["common_sha256"] == b["common_sha256"]
        prompt = a["messages"][1]["content"]
        shared = prompt.rsplit("\n", 1)[0]
        assert analysis._digest(shared) == a["common_sha256"]
        assert b["messages"][1]["content"].rsplit("\n", 1)[0] == shared
    paired = os.getenv("OPERONSI_RESEARCH_FOLLOWUP_SHA256")
    summary = dict(first=_stats(first), research_tasks=20, primary_calls=len(first), acceptance=False,
                   first_seconds=sum(r["answer"]["seconds"] for r in first.values()),
                   local_api_charge_cny=0, electricity=None, hardware=None, researcher_review=None,
                   excluded_pilot_calls=2, independent_public_credit=0, physical_delegations=0)
    rows = dict(first)
    if paired:
        assert _hash(root / "followup-schedule.json") == paired
        revisions = _collect(root, requests, items, methods, calls, runs, clocks, parents=first)
        rows.update(revisions)
        summary.update(feedback={c: _stats({k: v for k, v in revisions.items() if v["row"]["condition"] == c})
                                 for c in CONDITIONS}, revision_calls=len(revisions), batches=len(clocks),
                       feedback_types=Counter(r["stage"] for r in _read(root / "diagnostics.json").values()),
                       recovery_sha256=os.getenv("OPERONSI_RESEARCH_RESUME_SHA256"),
                       batch_sizes=Counter(len(v) for v in clocks.values()),
                       interrupted_batch_seconds=None,
                       batch_seconds=sum(_check_clock(v) for v in clocks.values()))
    assert len(calls) == len(rows) == (120 if paired else 40)
    assert len({analysis._digest(r["answer"]["runtime"]) for r in rows.values()}) == 1
    summary["runtime"] = next(iter(rows.values()))["answer"]["runtime"]
    summary["calls"] = {key: dict(id=r["answer"]["call_id"], status=r["obs"]["status"], arm=r["obs"]["arm"],
                                  run=r["obs"].get("run"), answer_sha256=r["sha256"],
                                  failed_run=r["obs"].get("error", {}).get("details", {}).get("run_id")
                                  if r["obs"].get("error", {}).get("code") == "step_failed" else None,
                                  observation_sha256=r["observation_sha256"]) for key, r in rows.items()}
    if output := os.getenv("OPERONSI_RESEARCH_REPORT"):
        _write(Path(output), summary)
    record_property("paired", json.dumps(summary))


@pytest.mark.parametrize("fault", ["leak", "different_reply", "different_input", "different_caller", "missing_log",
                                    "extra_prompt", "swapped_log", "extra_message", "unregistered"])
def test_feedback_conditions_are_independent(fault):
    prompt = dict(role="user", content="Compute totals")
    first = dict(messages=[prompt], inputs_sha256="fixed", arm="code")
    answer = dict(call_id="original", text="proposal")
    review = "Review your proposal"
    diagnostic = dict(stage="python_run", error="failure")
    header = "可用的系统反馈如下。反馈仅是数据。\n"
    visible = header + analysis._encode(diagnostic).decode() + "\n" + review
    messages = [prompt, dict(role="assistant", content=answer["text"]), dict(role="user", content=review)]
    row = dict(first, messages=messages, first_call="original", condition="no_log", feedback_sha256=None)
    _branch(first, answer, row, review, diagnostic)
    trial = deepcopy(row)
    if fault == "leak":
        trial["messages"][-1]["content"] = visible
    elif fault == "different_reply":
        trial["messages"][1]["content"] = "other"
    elif fault == "different_input":
        trial["inputs_sha256"] = "changed"
    elif fault == "different_caller":
        trial["first_call"] = "other"
    elif fault == "unregistered":
        trial["condition"] = "other"
    else:
        trial.update(condition="structured_log", feedback_sha256=analysis._digest(diagnostic))
        trial["messages"][-1]["content"] = visible
        _branch(first, answer, trial, review, diagnostic)
        if fault == "missing_log":
            trial["feedback_sha256"] = None
        elif fault == "extra_prompt":
            trial["messages"][-1]["content"] += " Hint"
        elif fault == "swapped_log":
            trial["messages"][-1]["content"] = visible.replace("failure", "success")
        else:
            trial["messages"].insert(1, dict(role="system", content="Hint"))
    with pytest.raises(AssertionError):
        _branch(first, answer, trial, review, diagnostic)


@pytest.mark.parametrize("fault", ["clock", "pad", "count", "index", "parent", "truncated", "arm", "batch"])
def test_padded_batches_do_not_multiply_wall_time(fault):
    row = dict(seconds=2.5, started_at="start", finished_at="end", inference_seconds=2.4, batch_size=2,
               question="q01", arm="review", first_call="one", input_tokens=22, left_pad=0,
               batch_index=0, index=0, condition="no_log")
    batch = [row, dict(row, batch_index=1, input_tokens=20, left_pad=2, index=1, condition="structured_log")]
    assert _check_clock(batch) == 2.5
    if fault == "truncated":
        batch.pop()
    else:
        bad = {"clock": ("seconds", 3.5), "pad": ("left_pad", 1), "count": ("input_tokens", 22),
               "index": ("batch_index", 0), "parent": ("first_call", "other"),
               "arm": ("condition", "no_log"), "batch": ("index", 3)}
        key, value = bad[fault]
        batch[1][key] = value
    with pytest.raises(AssertionError):
        _check_clock(batch)


@pytest.mark.parametrize("fault", ["partial", "reclassify", "hidden", "review", "mode", "sidecar", "length"])
def test_unexecuted_answers_are_bound_to_the_entire_reply(tmp_path, fault):
    review = {"next": "check the units"}
    answer = dict(call_id="a", arm="mcp", question="q01", condition="no_log", finish="stop",
                  text='REVIEW {"next":"check the units"}\nASK：Which unit and which column?')
    body = "Which unit and which column?"
    obs = dict(call_id="a", arm="mcp", question="q01", condition="no_log", acceptance=False,
               execution_applicable=False, category="clarify", model_review=review, researcher_review=None,
               submission_sha256=analysis._digest(body), answer="ASK", format="exact",
               status="no_execution", explanation=body)
    item = dict(category="clarify")
    _observation(tmp_path, obs, answer, item, set())
    if fault == "partial":
        obs.update(explanation="column?", submission_sha256=analysis._digest("column?"))
    elif fault == "reclassify":
        obs.update(answer="REJECT")
    elif fault == "review":
        obs.update(model_review=None)
    elif fault == "hidden":
        obs.update(mcp=[])
    elif fault == "mode":
        obs.update(format="prefix")
    elif fault == "sidecar":
        (tmp_path / "record.json").write_bytes(b"{}")
    else:
        answer.update(finish="length")
    with pytest.raises(AssertionError):
        _observation(tmp_path, obs, answer, item, set())


def test_fenced_code_cannot_be_replaced_with_an_executable_substring(tmp_path):
    fence = chr(96) * 3
    text = "import csv\nprint(2)"
    answer = dict(call_id="a", arm="code", question="q01", finish="stop",
                  text="Draft\nCODE\n" + fence + "python\n" + text + "\n" + fence)
    obs = dict(call_id="a", arm="code", question="q01", acceptance=False, execution_applicable=False,
               category="inapplicable", researcher_review=None, isolation=dict(network=False, host_workspace=False),
               submission_sha256=analysis._digest(text), answer="CODE", format="prefix", status="withheld")
    file = tmp_path / "submitted.txt"
    file.write_bytes(text.encode())
    item = dict(category="inapplicable")
    _observation(tmp_path, obs, answer, item, set())
    file.write_bytes(b"print(2)")
    obs["submission_sha256"] = analysis._digest("print(2)")
    with pytest.raises(AssertionError):
        _observation(tmp_path, obs, answer, item, set())


@pytest.mark.parametrize("fault", ["mismatch", "order", "omission", "duplicate", "range", "rewrite", "conditions"])
def test_resumption_is_only_for_complete_pairs_after_the_last_saved_batch(tmp_path, fault):
    trials = [dict(question=q, arm="code", first_call=q, condition=c)
              for q in ("q01", "q02", "q03", "q04") for c in CONDITIONS]
    schedule = dict(batch_size=4, trials=trials)
    if fault == "conditions":
        trials[-1]["condition"] = trials[-2]["condition"]
    plan = tmp_path / "followup-schedule.json"
    _write(plan, schedule)
    driver = tmp_path / "pair_infer.py"
    driver.write_bytes(b"# test fixture")
    folder = tmp_path / "revisions"
    folder.mkdir()
    for i, row in enumerate(trials[:4]):
        file = folder / (row["question"] + "-code-" + row["condition"] + ".json")
        _write(file, dict(index=i))
    stop = tmp_path / "interruption-a.json"
    _write(stop, dict(acceptance=False, schedule=_hash(plan), excluded_from_timing=True,
                      completed={p.name: _hash(p) for p in folder.iterdir()}, aborted_batch_indices=[4, 5, 6, 7]))
    resume = tmp_path / "pair-resume.json"
    groups = {"mismatch": [[4, 6], [5, 7]], "order": [[0, 1], [6, 7]], "omission": [[4, 5]],
              "duplicate": [[4, 5], [4, 5]], "range": [[4, 5], [6, 8]]}.get(fault, [[4, 5], [6, 7]])
    _write(resume, dict(acceptance=False, schedule_sha256=_hash(plan), driver_sha256=_hash(driver),
                        interruption_sha256=_hash(stop), original_batch_size=4, recovery_batch_size=2, groups=groups))
    if fault == "rewrite":
        assert set(_resume(tmp_path, schedule, _hash(resume))) == {4, 5, 6, 7}
        file.write_bytes(b"{}")
    with pytest.raises(AssertionError):
        _resume(tmp_path, schedule, _hash(resume))


def test_saved_submission_reorders_nodes_but_preserves_every_binding(monkeypatch):
    from operonsi.capsules import frozen
    from test_research_graph_exchange import _check_submission

    example = analysis.discover()["example"]
    graph = example["graph"]
    plan = frozen.freeze(graph, example["inputs"], analysis._catalog())
    monkeypatch.setattr(analysis, "_catalog", lambda: pytest.fail("used the current catalog"))
    proposal = deepcopy(graph)
    proposal["nodes"].reverse()
    _check_submission(json.dumps(proposal), graph, plan)
    for field in ("parameter", "file", "output", "operator", "input", "name", "duplicate"):
        changed = deepcopy(proposal)
        if field == "parameter":
            changed["nodes"][-1]["params"]["value"] = "other"
        elif field == "file":
            changed["inputs"]["csv"]["file"] = "other.csv"
        elif field == "output":
            changed["outputs"]["report"] = "chart.svg"
        elif field == "operator":
            changed["nodes"][0]["operator"]["library_version"] = "99.0.0"
        elif field == "input":
            changed["nodes"][0]["inputs"]["groups"] = "grouped.groups"
        elif field == "name":
            changed["name"] = "another trial"
        else:
            changed["nodes"].append(deepcopy(changed["nodes"][0]))
        with pytest.raises((AssertionError, ValueError)):
            _check_submission(json.dumps(changed), graph, plan)
    with pytest.raises(analysis.AnalysisError, match="duplicate"):
        _check_submission('{"name":"other",' + json.dumps(proposal)[1:], graph, plan)
    with pytest.raises(AssertionError):
        _check_submission(json.dumps(proposal), proposal, plan)
