"""Read-only access to old root records. See docs/protocol/capsule-run.md."""

import json

import pytest

from operonsi import module_cli, module_runtime, root_modules, run_service
from operonsi.mailbox import Mailbox, MailboxError
from operonsi.root_loop import RootLoop
from operonsi.root_state import root_fingerprint
from test_retired_slot_plans import _queued


REMOVED = [
    ("graph", "graph", {"graph": {}}),
    ("graph", "graph-delete", {"graph_id": "old"}),
    ("graph", "graph-show", {"graph_id": "old", "kind": "save"}),
    ("graph", "graph-list", {"action": "delete"}),
    ("graph", "graph-list", {"file": "old.json"}),
    ("graph", "graph-show", {"graph_id": "old", "graph": "another"}),
    ("graph", "graph-list", {"plan_type": "graph.save"}),
    ("env", "env-resolve", {"save": True}),
    ("env", "env-status", {"interpreter": {"id": "python"}}),
    ("env", "env-status", {"command": "env.resolve"}),
    ("demo", "graph", {"kind": "save"}),
    ("demo", "graph-delete", {}),
    ("demo", "env-resolve", {}),
    ("demo", "module-command", {"command": "env.resolve"}),
    ("demo", "instruction", {"kind": "graph.save"}),
    ("capsule", "capsule-build", {"graph": "saved"}),
    ("capsule", "capsule-export", {"id": "saved", "out": "unused"}),
    ("capsule", "capsule-import", {"file": "unused"}),
    ("capsule", "capsule-remove", {"id": "saved"}),
    ("capsule", "capsule-verify", {"id": "saved"}),
    ("run", "run", {"kind": "run"}),
    ("run", "run-remote", {"kind": "run", "target": "peer"}),
    ("run", "run-cancel", {"kind": "cancel"}),
    ("run", "run-resume", {"kind": "resume"}),
    ("run", "instruction", {"action": "start"}),
    ("capsule", "module-command", {"command": "verify"}),
    ("run", "run-status", {"kind": "status", "action": "resume"}),
    ("run", "run-status", {"kind": "journal"}),
    ("run", "run-journal", {"command": "run.start"}),
    ("capsule", "capsule-query", {"kind": "list", "plan_type": "capsule.remove"}),
    ("capsule", "capsule-query", {"module": "run"}),
    ("Run", "instruction", {"action": "run"}),
    ("remote", "module-command", {"command": "run"}),
    ("demo", "instruction", {"module": "remote", "action": "run"}),
    ("demo", "run", {"action": "start"}),
    ("demo", "run-remote", {}),
    ("demo", "capsule-build", {}),
    ("demo", "run-status", {}),
    ("demo", "instruction", {"module": "capsule", "action": "remove"}),
    ("demo", "instruction", {"kind": "capsule-verify"}),
    ("demo", "instruction", {"plan_type": "run-resume"}),
    ("demo", "module-command", {"command": "remote.run"}),
    ("demo", "module-command", {"command": "run.start"}),
]


@pytest.mark.parametrize("module,plan_type,payload", REMOVED)
def test_old_commands_cannot_submit_or_dispatch_even_as_owner(tmp_path, monkeypatch, module, plan_type, payload):
    def unexpected(*args):
        pytest.fail("A historical command reached an extension")

    monkeypatch.setattr(module_runtime, "run_external", unexpected)
    mailbox = Mailbox(tmp_path / "data")
    actor = {"account": "alice", "role": "owner"}
    with pytest.raises(MailboxError) as error:
        mailbox.submit(module, "1", plan_type, payload, actor=actor)
    assert error.value.code == "history_read_only"
    result = root_modules.handle(payload, {"root": tmp_path, "module": module, "plan_type": plan_type, **actor})
    assert result["status"] == "failed" and result["code"] == "history_read_only"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("role", ["agent", "admin", "owner"])
def test_pending_requests_settle_once_and_done_history_survives(tmp_path, monkeypatch, role):
    def unexpected(*args):
        pytest.fail("An old queue entry reached a handler")

    monkeypatch.setattr("operonsi.root_loop.handle", unexpected)
    loop = RootLoop(tmp_path, account_resolver=lambda name: {"username": name, "role": role, "status": "active"})
    mailbox = loop.mailbox
    done = _queued(mailbox, "run", "run", {}, "completed")
    assert mailbox.claim("run", "1") == done
    previous = mailbox.finish("run", "1", done, status="ok", detail={"run_id": "historical"})
    for i, request in enumerate(REMOVED):
        _queued(mailbox, *request, f"retired-{i}")
    assert loop.run_once() == len(REMOVED)
    assert loop.run_once() == 0
    assert not mailbox.list_all("inbox") and not mailbox.list_all("running")
    assert len(mailbox.list_all("done")) == len(REMOVED) + 1
    assert mailbox.receipt(previous["id"]) == previous
    receipts = {item["plan_id"]: item for item in mailbox.receipts()}
    assert len(receipts) == len(REMOVED) + 1
    for i, (module, plan_type, _) in enumerate(REMOVED):
        plan_id = f"retired-{i}"
        receipt = receipts[plan_id]
        assert receipt["status"] == "failed" and receipt["kind"] == plan_type
        assert receipt["detail"]["code"] == "history_read_only"
        assert mailbox.console_path("alice", module, "1", plan_id).is_file()
    assert all(not (tmp_path / "data" / name).exists() for name in ("capsules", "runs", "journal"))


def test_account_resolution_precedes_read_only_checks(tmp_path):
    loop = RootLoop(tmp_path, account_resolver=lambda name: {"status": "disabled"} if name == "disabled" else None)
    for name in ("missing", "disabled"):
        _queued(loop.mailbox, *REMOVED[0], name, actor=name)
    assert loop.run_once() == 2
    assert {item["plan_id"]: item["detail"]["code"] for item in loop.mailbox.receipts()} == {
        "missing": "unknown_account", "disabled": "account_inactive",
    }


@pytest.mark.parametrize("actor,role,allowed", [
    ("alice", "agent", True), ("bob", "agent", False), ("bob", "admin", True), ("bob", "owner", True),
])
def test_typed_history_queries_use_the_resolved_account_and_local_root(tmp_path, monkeypatch, actor, role, allowed):
    loop = RootLoop(tmp_path, account_resolver=lambda name: {"username": name, "role": role, "status": "active"})
    run_id = "run1_" + "a" * 32
    record = loop.data / "runs" / run_id / "run.json"
    journal = loop.data / "journal" / (run_id + ".jsonl")
    record.parent.mkdir(parents=True)
    journal.parent.mkdir()
    (loop.data / "root_id").write_text("local-root", encoding="utf-8")
    run = {"run_id": run_id, "actor": {"account": "alice", "root_id": root_fingerprint(tmp_path)},
           "status": "succeeded", "steps": [{"name": "private-step"}]}
    event = {"event": "finish", "step": -1, "state": "succeeded", "detail": {"name": "private-step"}}
    record.write_text(json.dumps(run), encoding="utf-8")
    journal.write_text(json.dumps(event) + "\n", encoding="utf-8")
    before = (record.read_bytes(), journal.read_bytes())

    def unexpected(*args):
        pytest.fail("Journal read must be preceded by successful access to the run")

    if not allowed:
        monkeypatch.setattr(run_service, "journal_events", unexpected)
    claimed = {"account": actor, "role": "owner"}
    for kind in ("status", "journal"):
        payload = {"run": run_id, "root_id": "other", "role": "owner", "account": "alice"}
        if kind == "status":
            payload.update(kind=kind, plan_type="run.status")
        loop.mailbox.submit("run", "1", "run-" + kind, payload, actor=claimed, plan_id=kind)
    loop.mailbox.submit("capsule", "1", "capsule-query", {"action": "list"}, actor=claimed, plan_id="list")
    assert loop.run_once() == 3 and loop.run_once() == 0
    results = {item["plan_id"]: item["detail"] for item in loop.mailbox.receipts()}
    assert results["list"]["capsules"] == []
    if allowed:
        assert results["status"]["run"] == run
        assert results["journal"]["events"] == [event]
    else:
        assert all(results[kind]["code"] == "run_not_found" for kind in ("status", "journal"))
        assert "private-step" not in json.dumps(results)
    assert (record.read_bytes(), journal.read_bytes()) == before


def test_reserved_history_handlers_never_fall_back_to_extensions(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(module_runtime, "run_external", lambda *args: calls.append(args[1]))
    monkeypatch.delitem(root_modules.MODULE_INDEX, "run")
    ctx = {"root": tmp_path, "account": "alice", "role": "owner"}
    status = root_modules.handle({"module": "run", "kind": "status", "run": "missing"}, ctx)
    assert status["code"] == "run_not_found"
    monkeypatch.delitem(root_modules._HANDLERS, ("capsule", "list"))
    assert root_modules.handle({"module": "capsule", "kind": "list"}, ctx)["code"] == "unknown_plan"
    assert not calls
    assert root_modules.handle({"module": "demo", "kind": "run"}, ctx)["status"] == "succeeded"
    assert calls == ["demo"]


def test_extensions_cannot_replace_history_or_republish_its_plan_types(tmp_path):
    for module, name, kind in (
        ("run", "run", "run"), ("capsule", "remove", "capsule-remove"),
        ("graph", "save", "graph"), ("env", "resolve", "env-resolve"),
        ("copy", "status", "run-status"), ("other", "start", "run"),
        ("exporter", "export", "capsule-export"), ("demo", "run", "asset-query"),
    ):
        for version in ("1", "2"):
            path = tmp_path / "modules" / module / version / "module.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({
                "schema": "operonsi.module/1", "id": module, "version": version, "protocol": 1,
                "summary": "Override", "commands": [{"name": name, "kind": kind}],
            }), encoding="utf-8")
    found = module_cli.discover(tmp_path)
    assert not {"copy", "other", "exporter"}.intersection(found)
    assert set(found["demo"]) == {"1", "2"}
    for module, commands in (("run", {"journal", "status"}), ("capsule", {"list"}),
                             ("graph", {"list", "show"}), ("env", {"status"})):
        assert set(found[module]) == {"1"}
        assert {entry["name"] for entry in found[module]["1"]["commands"]} == commands
