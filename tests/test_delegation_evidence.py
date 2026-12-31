"""Reconcile independently recorded loopback runs under docs/protocol/capsule-run.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re

import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from test_cross_system_delegation import OUTAGE, PLATFORMS, SCHEDULE, SCOPE, _read
from test_public_case_matrix import TASKS, _graphs, _hash, _raw, _verify, _write


def _schedule(endpoints, excluded, *, scope=SCOPE):
    ids = set(excluded)
    for platform, partner in zip(PLATFORMS, reversed(PLATFORMS)):
        own, peer = endpoints[platform], endpoints[partner]
        assert all(own[k] == v and type(own[k]) is type(v) for k, v in scope.items())
        assert own["platform"] == own["package"]["platform"] == platform
        assert own["package"]["mode"] == "portable" and own["package"]["local_operators"] == 0
        assert own["package"]["host_python_on_path"] is False
        assert own["peer"] == peer["root"] != own["root"]
        assert own["peer_ca_sha256"] == peer["ca_sha256"] != own["ca_sha256"]
        assert own["sent"] == peer["received"] and len(own["sent"]) == len(SCHEDULE)
        assert own["usage"]["accepted_runs"] == len(SCHEDULE)
        for run in own["sent"]:
            assert re.fullmatch(r"run_[a-f0-9]{32}", run) and run not in ids
            ids.add(run)


def _polls(row, request, graph, cut):
    receipt, polls = row["receipt"], row["polls"]
    done = dict(receipt, collected=True, state="succeeded")
    assert polls and row["repeat_collection"] == done
    elapsed = completed = 0
    for i, poll in enumerate(polls):
        assert type(poll["elapsed_ms"]) is int and poll["elapsed_ms"] >= elapsed
        elapsed = poll["elapsed_ms"]
        if i == len(polls) - 1:
            assert poll == dict(done, elapsed_ms=elapsed)
            continue
        assert poll["state"] in ("queued", "started")
        expected = dict(receipt, collected=False, state=poll["state"], elapsed_ms=elapsed)
        if "progress" in poll:
            progress = poll["progress"]
            assert poll["state"] == "started"
            assert progress["total"] == len(graph["nodes"]) and progress["reused"] == 0
            assert completed <= progress["completed"] <= progress["total"]
            completed = progress["completed"]
            if progress["current"] is not None:
                assert completed < progress["total"] and progress["current"] == completed + 1
                assert progress["operator"] == graph["nodes"][completed]["operator"]
            else:
                assert progress["operator"] is None
            expected.update(progress=progress)
        assert poll == expected
    if cut:
        outage = row["outage"]
        assert outage["disconnected_after_poll"] == len(polls) - 1 > 0
        assert outage["errors"] == [dict(phase=p, code="remote_unreachable") for p in ("running", "finished")]
        assert 0 < outage["outage_ms"] <= elapsed
        progress = polls[-2]["progress"]
        assert 0 < progress["completed"] < len(graph["nodes"]) and progress["current"] is not None
        snapshot = dict(state="started", progress=progress, sha256=analysis._digest([request, "started", progress]))
        assert outage["progress_sha256"] == analysis._digest(snapshot)
    else:
        assert row["outage"] is None


def _binding(sent, received, row, job):
    receipt = row["receipt"]
    cap, run = receipt["capsule_id"], receipt["run_id"]
    target = dict(root_id=job["root"], account="alice", binding=job["binding"])
    body = dict(target=target, run_id=run, capsule_id=cap, retain_forms=True)
    stored = dict(request=body, retain_forms=True)
    expected = analysis._encode(dict(stored, sha256=analysis._digest(stored)))
    assert (sent / "request.json").read_bytes() == expected == (received / "request.json").read_bytes()
    assert sha256(expected).hexdigest() == row["request_sha256"] == job["request_sha256"]
    assert _read(received / "claim.json") == {"action": "execute"}
    assert _hash(received / "claim.json") == job["claim_sha256"]
    key = analysis._digest([row["workspace"], row["request_id"]])
    signature = analysis._digest([key, ["delegate", cap, target, {"retain_forms": True}]])
    claim = dict(key=key, signature=signature, capsule_id=cap, run_id=run, retain_forms=True)
    assert _read(sent / "claim.json") == dict(claim, sha256=analysis._digest(claim))
    assert _hash(sent / "claim.json") == row["claim_sha256"]
    stamp = _read(sent / "submitted.json")
    value = stamp["submitted"]
    assert type(value) is int and 0 < value < 2**63
    assert stamp == dict(submitted=value, retain_forms=True, sha256=analysis._digest([row["workspace"], body, value, True]))
    assert _hash(sent / "submitted.json") == row["stamp_sha256"]
    return body, value


def _matching_comparison(graph, ref, run, *, remote):
    assert run != ref["run_id"]
    steps = [dict(id=s["id"], operator=s["operator"], outputs_sha256=s["outputs_sha256"],
                  reference_sha256=s["outputs_sha256"], match=True) for s in ref["steps"]]
    outputs = []
    for name, address in graph["outputs"].items():
        value = ref["result"][name]
        digest = analysis._digest(value)
        outputs.append(dict(name=name, source=address, sha256=digest, reference_sha256=digest, match=True))
    return dict(capsule_id=ref["capsule_id"], revision=ref["revision"], run_id=run,
                reference_run_id=ref["run_id"], reference_authenticated=False, remote=remote,
                reused_steps=0, reference_reused_steps=0, steps=steps, match=True,
                outputs=sorted(outputs, key=lambda x: x["name"]), port_differences=[],
                result_match=True, result_sha256=ref["result_sha256"],
                reference_result_sha256=ref["result_sha256"])


def _comparison(sent, graph, ref, run):
    assert _read(sent / "comparison.json") == _matching_comparison(graph, ref, run, remote=True)
    for name, address in graph["outputs"].items():
        value = ref["result"][name]
        ext = {"report": "txt", "csv": "csv", "svg": "svg"}[address.split(".")[1]]
        actual = sent / (name + "." + ext)
        assert actual.read_bytes() == value.encode() and _hash(actual) == ref["file_sha256"][name]


def _pair(folder, source, receiver, case, task, run, root, ref, graph, plan_digest):
    sent, received = folder / source / "sent" / case, folder / receiver / "received" / case
    row, job = _read(sent / "receipt.json"), _read(received / "execution.json")
    cap = ref["capsule_id"]
    assert row["case"] == job["case"] == case and row["task"] == job["task"] == task
    assert row["run"] == job["run"] == run and row["baseline"] == ref["run_id"] != run
    assert row["request_id"] == source + "-" + case
    assert job["root"] == root and job["capsule"] == cap and job["steps"] == len(graph["nodes"])
    assert row["plan_sha256"] == job["plan_sha256"] == plan_digest and row["revision"] == ref["revision"]
    target = dict(name="lab", account="alice", root_id=root)
    assert row["receipt"] == dict(target=target, run_id=run, capsule_id=cap, state="queued", retain_forms=True)
    request, submitted = _binding(sent, received, row, job)
    cut = case == OUTAGE[0]
    assert job["finished_while_disconnected"] is cut
    _polls(row, request, graph, cut)
    current = dict(ref, run_id=run)
    record = analysis._encode(dict(record=current, sha256=analysis._digest(current)))
    assert (sent / "record.json").read_bytes() == record == (received / "record.json").read_bytes()
    assert row["record_sha256"] == job["record_sha256"] == sha256(record).hexdigest()
    assert row["file_sha256"] == job["file_sha256"] == ref["file_sha256"]
    assert row["result_sha256"] == ref["result_sha256"]
    assert _hash(sent / "comparison.json") == row["comparison_sha256"]
    _comparison(sent, graph, ref, run)
    return dict(source=source, receiver=receiver, case=case, task=task, run=run, submitted=submitted,
                capsule=cap, request_id=row["request_id"], baseline=ref["run_id"], steps=job["steps"],
                files=len(ref["file_sha256"]), polls=len(row["polls"]), elapsed_ms=row["polls"][-1]["elapsed_ms"],
                outage=row["outage"], record_sha256=job["record_sha256"], receipt_sha256=_hash(sent / "receipt.json"),
                execution_sha256=_hash(received / "execution.json"))


def _reconcile(folder, excluded, *, scope=SCOPE):
    endpoints = {name: _read(folder / name / "endpoint.json") for name in PLATFORMS}
    graphs = _graphs()
    assert endpoints["linux"]["build"] == endpoints["win32"]["build"]
    if expected_build := os.getenv("OPERONSI_CROSS_BUILD"):
        assert endpoints["linux"]["build"] == int(expected_build)
    known = set(excluded)
    references = {}
    for name, other in zip(PLATFORMS, reversed(PLATFORMS)):
        cases = Path(os.environ["OPERONSI_CASE_" + ("WINDOWS" if name == "win32" else "LINUX")])
        size = 0
        for task in TASKS:
            case = cases / task
            ref = _read(case / "record.json")["record"]
            proof = _read(case / "proof.json")
            meta = _verify(ref, case, task, graphs[task], _raw(task), case / (task + ".opgraph"))
            assert meta == {k: proof[k] for k in meta}
            digest = proof["package"]["archive_sha256"]
            if expected_build:
                # An independently pinned application may execute an earlier frozen plan.
                digest = os.environ["OPERONSI_CROSS_" + name.upper() + "_SHA256"]
            assert digest == endpoints[name]["package"]["archive_sha256"]
            assert proof["package"]["platform"] == name
            plan = exchange.unpack((case / exchange.NAME).read_bytes())
            assert plan == (folder / other / "received" / (task + ".json")).read_bytes()
            graph, _, ops = analysis.Workspace._verify_plan(ref["capsule_id"], json.loads(plan), history=True)
            verified = analysis.Workspace._verify_record(ref["capsule_id"], ref["run_id"], graph, ops,
                                                         _read(case / "record.json"))
            assert verified == ref
            size += len(plan)
            references[name, task] = (ref, graph, meta["plan_sha256"])
            known.add(ref["run_id"])
        steps = sum(len(graphs[t]["nodes"]) for _, t in SCHEDULE)
        assert endpoints[name]["usage"] == dict(accepted_runs=len(SCHEDULE), recorded_steps=steps,
                                                stored_plan_bytes=size, running=0, queued=0, reserved_steps=0,
                                                interrupted_steps=0)
        assert endpoints[name]["limits"] == dict(max_plan_bytes=4194304, max_runs=len(SCHEDULE),
                                                 max_running=1, step_budget=steps)
        assert {f.name for f in (folder / name / "sent").iterdir()} == {k for k, _ in SCHEDULE}
        expected = {k for k, _ in SCHEDULE} | {t + ".json" for t in TASKS}
        assert {f.name for f in (folder / name / "received").iterdir()} == expected
    _schedule(endpoints, known, scope=scope)
    rows = []
    for i, (case, task) in enumerate(SCHEDULE):
        for source, peer in zip(PLATFORMS, reversed(PLATFORMS)):
            run = endpoints[source]["sent"][i]
            rows.append(_pair(folder, source, peer, case, task, run, endpoints[peer]["root"], *references[source, task]))
    regular = [r for r in rows if not r["outage"]]
    separate = [r for r in rows if r["outage"]]
    assert len(regular) == 30 and len(separate) == 2
    # Two independent host clocks need not be synchronized.
    for series in ([rows] if scope == SCOPE else [rows[::2], rows[1::2]]):
        assert all(a["submitted"] < b["submitted"] for a, b in zip(series, series[1:]))
    return dict(**scope, endpoints=endpoints, regular=len(regular), outages=len(separate),
                repeated_collections=len(rows), failed_offline_polls=sum(len(r["outage"]["errors"]) for r in separate),
                regular_steps=sum(r["steps"] for r in regular), regular_files=sum(r["files"] for r in regular),
                outage_steps=sum(r["steps"] for r in separate), outage_files=sum(r["files"] for r in separate),
                jobs=rows)


@pytest.mark.skipif(not os.getenv("OPERONSI_CROSS_PROOF"), reason="Needs both endpoint recordings")
def test_independent_cross_system_evidence(record_property):
    previous = Path(os.environ["OPERONSI_CROSS_PRIOR"])
    assert _hash(previous) == os.environ["OPERONSI_CROSS_PRIOR_SHA256"]
    prior = _read(previous)
    runs = [run for group in prior["distinct_run_ids"].values() for run in group]
    existing = set(runs)
    assert len(existing) == len(runs) == prior["total_indexed"] and prior["acceptance"] is False
    report = _reconcile(Path(os.environ["OPERONSI_CROSS_PROOF"]), existing)
    result = dict(report, previous_hash=_hash(previous), previous_indexed=len(existing))
    if filename := os.environ.get("OPERONSI_CROSS_REPORT"):
        _write(Path(filename), result)
    record_property("verified", json.dumps(result))


def _example():
    endpoints = {}
    for i, platform in enumerate(PLATFORMS):
        package = dict(platform=platform, mode="portable", local_operators=0, host_python_on_path=False)
        sent = [f"run_{n + 100 * i:032x}" for n in range(len(SCHEDULE))]
        endpoints[platform] = dict(**SCOPE, platform=platform, package=package, root=f"root{i}", peer=f"root{1-i}",
                                   ca_sha256=str(i), peer_ca_sha256=str(1-i), usage=dict(accepted_runs=len(sent)),
                                   sent=sent)
    for a, b in zip(PLATFORMS, reversed(PLATFORMS)):
        endpoints[a]["received"] = list(endpoints[b]["sent"])
    return endpoints


@pytest.mark.parametrize("change", ["duplicate", "historical", "swapped", "missing", "outage_again",
                                    "same_root", "wrong_peer", "hosts", "physical", "replay", "accepted", "quota"])
def test_endpoint_totals_cannot_promote_loopback_or_reuse_runs(change):
    endpoints = _example()
    _schedule(endpoints, set())
    a, b = (endpoints[name] for name in PLATFORMS)
    excluded = set()
    if change == "duplicate":
        a["sent"][1] = b["received"][1] = a["sent"][0]
    elif change == "historical":
        excluded.add(b["sent"][0])
    elif change == "swapped":
        b["received"].reverse()
    elif change == "missing":
        a["sent"].pop()
    elif change == "outage_again":
        a["sent"].append(a["sent"][-1])
        b["received"].append(a["sent"][-1])
    elif change == "same_root":
        a["root"] = b["root"]
    elif change == "wrong_peer":
        a["peer"] = "different"
    else:
        if change == "quota":
            b["usage"]["accepted_runs"] += 1
        else:
            field = dict(hosts="physical_hosts", physical="remote_physical_trials", replay="independent_replays",
                         accepted="acceptance")[change]
            a[field] = 2
    with pytest.raises(AssertionError):
        _schedule(endpoints, excluded)


@pytest.mark.parametrize("change", ["run_id", "capsule_id", "target", "operator", "regress",
                                    "repeated", "reused", "premature", "outage"])
def test_receipt_poll_binding(change):
    receipt = dict(target={"root_id": "peer"}, run_id="one", capsule_id="selected", state="queued", retain_forms=True)
    progress = dict(completed=1, current=2, operator="next", reused=0, total=2)
    poll = dict(receipt, state="started", collected=False, progress=progress, elapsed_ms=1)
    done = dict(receipt, collected=True, state="succeeded")
    row = dict(receipt=receipt, polls=[poll, deepcopy(poll), dict(done, elapsed_ms=5)], repeat_collection=done, outage=None)
    graph = dict(nodes=[dict(operator="first"), dict(operator="next")])
    _polls(row, {}, graph, False)
    if change in ("run_id", "capsule_id", "target"):
        poll[change] = "other"
    elif change == "operator":
        progress["operator"] = "another"
    elif change == "regress":
        row["polls"][1]["progress"].update(completed=0, current=1, operator="first")
    elif change == "repeated":
        done["run_id"] = "second"
    elif change == "reused":
        progress["reused"] = 1
    elif change == "premature":
        poll["collected"] = True
    else:
        row["outage"] = {"disconnected_after_poll": 1}
    with pytest.raises(AssertionError):
        _polls(row, {}, graph, False)


@pytest.mark.skipif(not os.getenv("OPERONSI_CROSS_PROOF"), reason="Needs paired receipt and execution originals")
@pytest.mark.parametrize("change", ["task", "request", "peer", "claim", "record", "comparison", "file", "role"])
def test_reconcile_rejects_one_changed_copy(tmp_path, change):
    import shutil

    original = Path(os.environ["OPERONSI_CROSS_PROOF"])
    case, task = SCHEDULE[0]
    sent = Path("linux/sent") / case
    received = Path("win32/received") / case
    for relative in (sent, received):
        shutil.copytree(original / relative, tmp_path / relative)
    row = _read(tmp_path / sent / "receipt.json")
    root = _read(original / "win32/endpoint.json")["root"]
    baseline = Path(os.environ["OPERONSI_CASE_LINUX"]) / task
    ref = _read(baseline / "record.json")["record"]
    graph = _graphs()[task]
    digest = _read(baseline / "proof.json")["plan_sha256"]
    args = (tmp_path, "linux", "win32", case, task, row["run"], root, ref, graph, digest)
    _pair(*args)
    if change == "task":
        row["task"] = TASKS[1]
        (tmp_path / sent / "receipt.json").write_bytes(analysis._encode(row))
    elif change == "peer":
        job = tmp_path / received / "execution.json"
        job.write_bytes(analysis._encode(dict(_read(job), root=_read(original / "linux/endpoint.json")["root"])))
    elif change == "role":
        claim = tmp_path / sent / "claim.json"
        claim.write_bytes((tmp_path / received / "claim.json").read_bytes())
    else:
        altered = {"request": received / "request.json", "claim": received / "claim.json",
                   "record": received / "record.json", "comparison": sent / "comparison.json",
                   "file": sent / "sepal_width_svg.svg"}[change]
        (tmp_path / altered).write_bytes(b"{}")
    with pytest.raises(AssertionError):
        _pair(*args)
