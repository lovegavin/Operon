"""Frozen acquisition instructions per docs/protocol/capsule.md and asset-plan.md."""

from copy import deepcopy
import hashlib
import json

import pytest

from operon import analysis, root_modules
from operon.accounts import Accounts
from operon.analysis_delegation import _stored, can_submit, compute_usage
from operon.analysis_queue import LocalQueue, work_once
from operon.assets import AssetError, fetch, install, local_files, plan, saved
from operon.capsules import frozen, interpreter
from operon.libraries import LibraryError, deploy_assets, uninstall_library
from runtime_assets import install as install_runtime, runtime_path
from sales_library import FILES, NAME, RUNTIME, RUNTIME_REF, VERSION, _install
from scripts.build_operator_runtime import FILENAME, SIZE
from test_analysis_delegation import pair
from test_asset_install_cli import local_mirror
from test_frozen import canonical, repack


FILE = "asset-plan.json"
COUNT = f"{NAME}@{VERSION}:count"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _resolve(root, capsule, *, save=False, user="alice"):
    ctx = {"root": root, "data": root / "data", "account": user, "role": "agent"}
    return root_modules.handle({"module": "asset", "kind": "resolve", "capsule": capsule, "save": save}, ctx)


@pytest.fixture
def actors(tmp_path):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    user = accounts.create("alice", "agent")["account"]
    accounts.create("bob", "agent")
    admin = accounts.create("admin", "admin")["account"]
    return accounts, user, admin, analysis.Workspace(data, user)


def _build(ws, graph):
    rev = ws.save(json.dumps(graph))["revision"]
    cap = ws.build(rev, json.dumps({"csv": "private raw input"}))["capsule_id"]
    return ws.capsules / cap / "plan.json"


def _sales(root, ws, url="https://example.invalid", *, separate=True, union=False):
    _install(root, url, separate=separate, union=union, measured=True)
    node = {"operator": {"library_id": NAME, "library_version": VERSION, "operator_id": "count"}, "params": {},
            "inputs": {"csv": "input.csv"}}
    graph = {"graph_id": "count", "inputs": {"csv": {"file": "private.csv", "type": "text"}},
             "nodes": [dict(node, id=key) for key in ("first", "again")],
             "outputs": {}}
    path = _build(ws, graph)
    assert _build(ws, graph) == path
    uninstall_library(ws.data, NAME, VERSION)
    return path


@pytest.mark.parametrize("separate,union", [(True, False), (True, True), (False, True), (False, False)])
def test_extract_original_after_uninstall_and_keep_edits_separate(
        actors, tmp_path, monkeypatch, separate, union, record_property):
    accounts, user, _, ws = actors
    path = _sales(tmp_path, ws, separate=separate, union=union)
    before = path.read_bytes()
    bundle = json.loads(before)
    cap = bundle["capsule_id"]
    original = bundle["files"][FILE]
    expected = {"content": original, "sha256": _sha(original.encode())}
    assert expected["sha256"] == bundle["manifest"][FILE]
    body = json.loads(original)
    assert canonical(body) == original and set(body) == {"schema", "source", "entries", "operators", "bytes_total"}
    assert body["schema"] == "asset-plan" and body["source"]["type"] == "capsule"
    assert set(body["operators"]) == {COUNT} and len(body["operators"][COUNT]) == 3
    assert body["operators"][COUNT].count(RUNTIME_REF) == 1
    assert body["source"]["implementations"] == {
        COUNT: {"library_id": NAME, "library_version": VERSION, "operator_id": "count"}}
    assert [e["id"] for e in body["entries"]] == ["prices", "regions", RUNTIME]
    assert not any(s in original for s in ("alice", "private", "def run", "totals", cap, "created_at"))
    prices, regions, runtime = body["entries"]
    assert runtime["size"] == SIZE and runtime["sources"][0]["path"] == FILENAME
    if separate or union:
        assert prices["sources"] == [{"kind": "https", "url": "https://example.invalid/prices.csv"}]
        assert regions["sources"] == [{"kind": "local", "mode": "hardlink", "path": "现有/regions.csv"}]
    else:
        assert prices["sources"][0]["path"] == "prices.csv"
    assert "asset_plan" in ws.preview(cap)["includes"]
    assert _resolve(tmp_path, cap, user="bob")["status"] == "failed"
    with monkeypatch.context() as patch:
        def unexpected(*args, **kwargs):
            pytest.fail("extraction tried to read a library or generate a new selection")
        patch.setattr(analysis, "_catalog", unexpected)
        patch.setattr(local_files, "selection", unexpected)
        preview = _resolve(tmp_path, cap)
        assert preview["frozen_asset_plan"] == expected and not plan._plan_files(ws.data)
        assert {k: preview["plan"][k] for k in body} == body
        result = _resolve(tmp_path, cap, save=True)
    assert result["frozen_asset_plan"] == expected and not result["local_edits"]
    access = saved.PlanAccess(accounts, user, saved.local_identity(tmp_path, ws.data))
    doc = deepcopy(result["plan"])
    doc["entries"][1]["sources"][0]["path"] = "本地/region.csv"
    edited = saved.save_plan(ws.data, doc, access)
    later = _resolve(tmp_path, cap, save=True)
    assert later["local_edits"] and later["plan"] == edited and later["frozen_asset_plan"] == expected
    assert _resolve(tmp_path, cap)["entries"] == body["entries"]
    restored = deepcopy(edited)
    restored["entries"] = deepcopy(body["entries"])
    saved.save_plan(ws.data, restored, access)
    reverted = _resolve(tmp_path, cap, save=True)
    assert not reverted["local_edits"] and reverted["frozen_asset_plan"] == expected
    assert path.read_bytes() == before
    record_property("embedded_plan", json.dumps({"capsule": cap, "sha256": expected["sha256"],
                    "plan": body, "bundle_sha256": _sha(before), "copy_digest": edited["content_sha256"],
                    "library_uninstalled": True, "original_unchanged": True}))


def test_exact_runtime_plan_and_m49_link(actors):
    from scripts.build_operator_runtime import SHA256

    _, _, _, ws = actors
    for graph, n in [(analysis._group_graph("team", "price"), 1), (analysis._region_graph("team", "price"), 2)]:
        path = _build(ws, graph)
        original = json.loads(path.read_bytes())
        body = json.loads(original["files"][FILE])
        assert len(body["entries"]) == n and len(body["operators"]) == len(graph["nodes"]) == 3
        assert frozen.freeze(*frozen.verify(original)) == original
        runtime = body["entries"][0]
        assert runtime["sha256"] == SHA256 and runtime["size"] == SIZE
        ref = runtime["id"] + "@any@" + SHA256
        assert all(required.count(ref) == 1 for required in body["operators"].values())
        if n == 2:
            entry = body["entries"][1]
            assert entry["id"] == "m49_regions"
            assert all(len(e["sources"]) >= 2 and all(s["kind"] == "https" for s in e["sources"])
                       for e in body["entries"])
            assert "placement" not in entry and body["bytes_total"] == SIZE + entry["size"]
        else:
            assert body["bytes_total"] == SIZE and all(items == [ref] for items in body["operators"].values())


def test_original_cannot_be_replaced_by_repacking_invalid_instructions(actors, tmp_path):
    _, _, _, ws = actors
    bundle = json.loads(_sales(tmp_path, ws).read_bytes())
    files = bundle["files"]
    body = json.loads(files[FILE])
    for mutate in (
        lambda b: b.update(created_by="someone"),
        lambda b: b.update(bytes_total=True),
        lambda b: b["operators"].update({COUNT: []}),
        lambda b: b["source"]["implementations"][COUNT].update(library_version="2.0.0"),
        lambda b: b["source"]["implementations"][COUNT].update(library_id="other"),
        lambda b: b["source"]["implementations"][COUNT].update(operator_id="total"),
        lambda b: b["source"]["files"][0].update(mount="another.csv"),
        lambda b: b["entries"][0].update(placement="../wrong"),
        lambda b: b["entries"][0].update(size=0),
        lambda b: b["entries"][0].update(sources=[]),
        lambda b: b["entries"][0]["sources"].append(b["entries"][0]["sources"][0]),
        lambda b: b["entries"][0]["sources"][0].update(url="http://example.invalid/price"),
        lambda b: b["entries"][0]["sources"][0].update(url="HTTPS://example.invalid/price"),
        lambda b: b["entries"][0]["sources"][0].update(url="https://example.invalid/price?token=fixture"),
        lambda b: b["entries"][1]["sources"][0].update(path="../other"),
        lambda b: b["entries"].reverse(),
        lambda b: b["entries"].pop(),
    ):
        altered = deepcopy(body)
        mutate(altered)
        bad = repack({**files, FILE: canonical(altered)})
        with pytest.raises(ValueError):
            frozen.verify(bad)
        with pytest.raises(analysis.AnalysisError) as exc:
            ws._verify_plan(bad["capsule_id"], bad, review=True, history=True)
        assert exc.value.code == "invalid_plan"
    with pytest.raises(ValueError):
        frozen.verify(repack({**files, FILE: files[FILE] + " "}))


def test_capsule_mirrors_require_exact_approval_and_original(actors, tmp_path, local_mirror, record_property):
    accounts, user, admin, ws = actors
    url, files, calls = local_mirror
    files["/prices.csv"] = FILES["prices"]
    path = _sales(tmp_path, ws, url, union=True)
    before = path.read_bytes()
    cap = path.parent.name
    result = _resolve(tmp_path, cap, save=True)
    doc = result["plan"]
    approval = {"plan_id": doc["plan_id"], "content_sha256": doc["plan_id"]}
    assert doc["entries"][0]["sources"] == [{"kind": "https", "url": url + "/prices.csv"}]
    local = ws.data / "workspaces/admin/现有/regions.csv"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(FILES["regions"])
    (local.parents[1] / FILENAME).write_bytes(runtime_path().read_bytes())
    access = saved.PlanAccess(accounts, user, saved.local_identity(tmp_path, ws.data))
    altered = deepcopy(doc)
    altered["entries"][0]["sources"][0]["url"] = url + "/other.csv"
    with pytest.raises(AssetError):
        saved.save_plan(ws.data, altered, access)
    bob, = accounts.list(only="bob")
    other = saved.PlanAccess(accounts, bob, access.root_id)
    with pytest.raises(AssetError) as denied:
        saved.import_plan(ws.data, doc, other)
    assert denied.value.code == "permission_denied"
    with pytest.raises(AssetError) as denied:
        saved.import_plan(ws.data, plan.finalize_plan(altered), access)
    assert denied.value.code == "asset_plan_changed"
    with pytest.raises(AssetError) as denied:
        saved.import_plan(ws.data, plan.finalize_plan({**doc, "bytes_total": None}), access)
    assert denied.value.code == "asset_plan_changed"
    assert len(plan._plan_files(ws.data)) == 1
    for fn, args in [(install.probe_plan, (doc,)), (fetch.fetch_assets, (doc, tmp_path / "download"))]:
        with pytest.raises(AssetError) as denied:
            fn(*args)
        assert denied.value.code == "permission_denied"
    options = {"plan": result["plan_path"], "account": admin, "expected_plan": approval}
    for variant in [{"account": user}, {"expected_plan": None},
                    {"expected_plan": {**approval, "content_sha256": "a" * 64}}]:
        with pytest.raises(LibraryError):
            deploy_assets(ws.data, **{**options, **variant})
    assert not calls
    moved = path.with_suffix(".aside")
    path.rename(moved)
    try:
        with pytest.raises(LibraryError):
            deploy_assets(ws.data, **options)
    finally:
        moved.rename(path)
    assert not calls and deploy_assets(ws.data, **options, dry_run=True)["network_downloads"] == 1
    assert not calls
    report = deploy_assets(ws.data, **options)
    assert calls == ["/prices.csv"] and {e["id"]: e["mode"] for e in report["installed"]} == {
        "prices": "download", "regions": "hardlink", RUNTIME: "hardlink"}
    assert (ws.data / "assets/blobs" / doc["entries"][1]["sha256"]).samefile(local)
    assert not deploy_assets(ws.data, **options)["installed"] and calls == ["/prices.csv"]
    assert before == path.read_bytes()
    record_property("capsule_supply", json.dumps({"capsule": cap, "artifact": result["frozen_asset_plan"]["sha256"],
                    "downloads": calls, "installed": [r["mode"] for r in report["installed"]],
                    "bytes_installed": report["bytes_installed"], "uninstalled": True, "second_downloads": 0}))


def test_archived_without_plan_remains_read_only_and_accounted(actors, pair, monkeypatch):
    accounts, user, _, ws = actors
    install_runtime(ws.data)
    result = ws.group("group,value\nA,1\nB,4\n", "group", "value")
    now = ws.capsules / result["capsule_id"] / "plan.json"
    files = json.loads(now.read_bytes())["files"]
    del files[FILE]
    old = repack(files)
    cap = old["capsule_id"]
    archive = ws.capsules / cap
    (archive / "runs").mkdir(parents=True)
    (archive / "plan.json").write_bytes(analysis._encode(old))
    record = dict(result, capsule_id=cap, run_id="run_" + "1" * 32)
    run = record["run_id"]
    (archive / "runs" / (run + ".json")).write_bytes(analysis._encode(
        dict(record=record, sha256=analysis._digest(record))))
    assert ws.result(cap, run) == record and ws.export(cap, run)["result_sha256"] == record["result_sha256"]
    row, = [x for x in ws.list()["capsules"] if x["capsule_id"] == cap]
    assert row["run_supported"] is False and row["runs"] == [run]
    with pytest.raises(ValueError):
        frozen.verify(old)
    frozen_before = {p: p.read_bytes() for p in archive.rglob("*.json")}
    for fn, args in [(ws.run, (cap,)), (LocalQueue(accounts, user).submit, (cap, "never"))]:
        with pytest.raises(analysis.AnalysisError) as denied:
            fn(*args)
        assert denied.value.code == "invalid_plan"
    with pytest.raises(analysis.AnalysisError) as denied:
        ws.asset_plan({"username": "alice"}, capsule=cap)
    assert denied.value.code == "invalid_plan"
    assert frozen_before == {p: p.read_bytes() for p in archive.rglob("*.json")}
    _, inbox, (request, _) = pair
    with pytest.raises(analysis.AnalysisError):
        inbox.submit(dict(request, capsule_id=cap), old)
    archived = inbox.directory / "capsules" / cap
    archived.mkdir(parents=True)
    (archived / "plan.json").write_bytes(analysis._encode(old))
    assert inbox.usage()["usage"]["stored_plan_bytes"] == len(analysis._encode(old))
    assert not list((inbox.directory / "jobs").glob("*"))

    job = inbox.directory / "jobs" / run
    job.mkdir(parents=True)
    analysis._publish(job / "request.json", _stored(dict(request, capsule_id=cap, run_id=run)))
    analysis._publish(job / "claim.json", {"action": "execute"})
    analysis._publish(archived / "runs" / (run + ".json"), dict(record=record, sha256=analysis._digest(record)))
    monkeypatch.setattr(inbox, "_terminal", lambda *a, **kw: pytest.fail("recovery attempted on archived run"))
    snapshot = {p: p.read_bytes() for p in inbox.directory.rglob("*.json")}
    usage = inbox.usage()["usage"]
    assert usage["accepted_runs"] == 1 and usage["recorded_steps"] == len(record["steps"])
    assert snapshot == {p: p.read_bytes() for p in inbox.directory.rglob("*.json")}


def test_old_pending_runs_are_never_claimed_cancelled_or_recovered(actors, pair):
    accounts, user, _, ws = actors
    _, inbox, (request, plan) = pair
    files = dict(plan["files"])
    del files[FILE]
    old = repack(files)
    cap, run = old["capsule_id"], request["run_id"]
    for base in (ws.base, inbox.directory):
        analysis._publish(base / "capsules" / cap / "plan.json", old)

    remote = dict(request, capsule_id=cap)
    analysis._publish(inbox.directory / "jobs" / run / "request.json", _stored(remote))
    queue = LocalQueue(accounts, user)
    key = analysis._digest([ws.base.name, "archived"])
    entry = dict(key=key, owner=ws.base.name, generation=queue._generation(initialize=True),
                 capsule_id=cap, run_id=run, revision=old["manifest"]["graph.json"], submitted=1)
    analysis._publish(ws.base / "queue" / (run + ".json"), {"key": key, "sha256": analysis._digest(entry)})
    analysis._publish(ws.base / "pending" / key, {"key": key})
    analysis._publish(queue._job(key) / "queue.json", {"entry": entry, "sha256": analysis._digest(entry)})
    marker_run = "run_" + "1" * 32
    with ws._anonymous_lease(marker_run, create=True) as held:
        assert held
        analysis._publish(ws.base / "running" / (marker_run + ".json"),
                          ws._marker(cap, marker_run, entry["revision"], None))

    def state():
        return {p: p.read_bytes() for base in (ws.base, inbox.directory) for p in base.rglob("*")
                if p.is_file() and p.suffix != ".lock"}

    before = state()
    assert queue.status(run)["state"] == inbox.status(remote)["state"] == "queued"
    assert not work_once(accounts)
    for fn, arg in ((queue.cancel, run), (inbox.cancel, remote), (inbox.execute, remote)):
        with pytest.raises(analysis.AnalysisError) as exc:
            fn(arg)
        assert exc.value.code == "invalid_plan"
    usage = inbox.usage()["usage"]
    assert usage["accepted_runs"] == 1 and usage["queued"] == usage["reserved_steps"] == 0
    assert state() == before


def _archive_request(inbox, request, plan):
    old = repack({k: v for k, v in plan["files"].items() if k != FILE})
    capsule, run = old["capsule_id"], "run_" + "0" * 32
    folder = inbox.directory / "capsules" / capsule
    job = inbox.directory / "jobs" / run
    analysis._publish(folder / "plan.json", old)
    analysis._publish(job / "request.json", _stored(dict(request, capsule_id=capsule, run_id=run)))
    return folder, job


@pytest.mark.parametrize("archive", ["queued", "execute", "cancel", "completed"])
def test_archived_requests_leave_capacity_for_current_work(pair, archive, monkeypatch, record_property):
    outbox, inbox, (request, plan) = pair
    folder, job = _archive_request(inbox, request, plan)
    if archive != "queued":
        analysis._publish(job / "claim.json", {"action": "cancel" if archive == "cancel" else "execute"})
    if archive == "completed":
        prior = outbox.workspace.run(request["capsule_id"])
        record = dict(prior, capsule_id=folder.name, run_id=job.name)
        analysis._publish(folder / "runs" / (job.name + ".json"), dict(record=record, sha256=analysis._digest(record)))

    def snapshot():
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for root in (folder, job)
                for p in root.rglob("*") if p.is_file()}

    def check_usage(expected):
        assert inbox.usage()["usage"] == expected
        assert compute_usage(inbox.accounts, "root-b", "worker")["usage"] == expected

    before = snapshot()
    count = len(json.loads(plan["files"]["graph.json"])["nodes"])
    size = len(analysis._encode(plan))
    historical = dict(stored_plan_bytes=(folder / "plan.json").stat().st_size, accepted_runs=1, running=0, queued=0,
                      reserved_steps=0, recorded_steps=count if archive == "completed" else 0,
                      interrupted_steps=count if archive == "execute" else 0)
    check_usage(historical)
    limits = dict(max_plan_bytes=historical["stored_plan_bytes"] + size, max_runs=2, max_running=1,
                  step_budget=historical["recorded_steps"] + historical["interrupted_steps"] + count)

    def allocate(**changes):
        inbox.accounts.set_compute_limits("worker", "root-b", actor="owner", binding=inbox.target["binding"],
                                          limits={**limits, **changes})

    for field in ("max_runs", "max_plan_bytes", "step_budget"):
        allocate(**{field: limits[field] - 1})
        with pytest.raises(analysis.AnalysisError) as denied:
            inbox.submit(request, plan, immediate=True)
        assert denied.value.code == ("budget_exhausted" if field == "step_budget" else "quota_exceeded")
        check_usage(historical)

    allocate()
    assert can_submit(dict(limits=limits, usage=historical), steps=count, plan_bytes=size)
    queued = inbox.submit(request, plan, immediate=True)
    assert queued["state"] == "queued" and inbox.submit(request, plan, immediate=True) == queued
    admitted = dict(historical, accepted_runs=2, stored_plan_bytes=limits["max_plan_bytes"], reserved_steps=count)
    check_usage(dict(admitted, queued=1))
    calls = []
    execute = interpreter._run

    def observe(*args, **kwargs):
        if not calls:
            check_usage(dict(admitted, running=1))
        calls.append(args[1][0]["operator_id"])
        return execute(*args, **kwargs)

    monkeypatch.setattr(interpreter, "_run", observe)
    done = inbox.execute(request)
    assert done["state"] == "succeeded" and inbox.submit(request, plan, immediate=True) == done
    assert inbox.execute(request) == done
    record = outbox.collect(request["run_id"], inbox.target, inbox.fetch(request))
    assert len(calls) == count and calls == [step["operator"]["operator_id"] for step in record["steps"]]
    final = dict(admitted, reserved_steps=0, recorded_steps=historical["recorded_steps"] + count)
    check_usage(final)
    assert before == snapshot()
    record_property("archived_allocation", json.dumps(dict(
        archive=archive, limits=limits, initial=historical, final=final,
        unchanged=True, current_run=request["run_id"], executed=calls)))


@pytest.mark.parametrize("damage", ["missing_claim", "invalid_claim", "invalid_record"])
def test_archived_accounting_still_rejects_inconsistent_evidence(pair, damage):
    _, inbox, (request, plan) = pair
    folder, job = _archive_request(inbox, request, plan)
    if damage != "missing_claim":
        analysis._publish(job / "claim.json", {"action": "unknown" if damage == "invalid_claim" else "execute"})
    if damage != "invalid_claim":
        analysis._publish(folder / "runs" / (job.name + ".json"), {})
    with pytest.raises(analysis.AnalysisError) as denied:
        inbox.submit(request, plan, immediate=True)
    assert denied.value.code == "integrity_error"
    assert not (inbox.directory / "jobs" / request["run_id"]).exists()
    assert not (inbox.directory / "capsules" / request["capsule_id"]).exists()
