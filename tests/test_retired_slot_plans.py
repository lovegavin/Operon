"""No slot actions or runtime fallback. See docs/protocol/README.md."""

import hashlib
import json

import pytest

from operonsi import module_cli, module_runtime, root_modules
from operonsi.mailbox import ENVELOPE_VERSION, Mailbox, MailboxError
from operonsi.module_pages import load_module_pages
from operonsi.root_loop import RootLoop


REMOVED = [
    ("slot-installer", "slot-install", {"kind": "install"}),
    ("slot-installer", "slot-uninstall", {"kind": "uninstall"}),
    ("slot-installer", "slot-query", {"kind": "list"}),
    ("slot-build", "slot-build", {"kind": "build"}),
    ("slot-pack", "slot-pack", {"kind": "pack"}),
    ("slot-run", "instruction", {"kind": "start"}),
    ("slot", "module-command", {"command": "install"}),
    ("Slot-Installer", "instruction", {"action": "upgrade"}),
    ("demo", "slot-install", {"action": "install"}),
    ("demo", "instruction", {"module": "slot-build", "kind": "build"}),
    ("demo", "instruction", {"plan_type": "slot-pack"}),
    ("demo", "module-command", {"command": "slot-installer.uninstall"}),
    ("demo", "instruction", {"kind": "slot-upgrade"}),
    ("demo", "instruction", {"action": "slot.install"}),
]


def _queued(mailbox, module, plan_type, payload, plan_id, actor="alice"):
    # Preexisting on-disk requests must still be readable after new submissions stop.
    inbox = mailbox.root / module / "1" / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    envelope = {
        "envelope_version": ENVELOPE_VERSION,
        "plan_id": plan_id,
        "plan_type": plan_type,
        "module": module,
        "module_version": "1",
        "actor": {"account": actor, "role": "agent"},
        "submitted_at": "2026-12-01T00:00:00Z",
        "origin": {"channel": "cli", "remote": None},
        "payload": payload,
        "payload_sha256": hashlib.sha256(encoded).hexdigest(),
    }
    (inbox / f"00000000000000000001-{plan_id}.json").write_text(json.dumps(envelope), encoding="utf-8")
    return envelope


@pytest.mark.parametrize("module,plan_type,payload", REMOVED)
def test_no_new_submission_or_direct_dispatch(tmp_path, monkeypatch, module, plan_type, payload):
    mailbox = Mailbox(tmp_path / "data")
    with pytest.raises(MailboxError) as error:
        mailbox.submit(module, "1", plan_type, payload, actor={"account": "alice", "role": "owner"})
    assert error.value.code == "slot_retired"
    assert not mailbox.list_all()
    monkeypatch.setattr(module_runtime, "run_external", lambda *args: pytest.fail("runtime fallback"))
    ctx = {"root": tmp_path, "module": module, "plan_type": plan_type, "account": "alice", "role": "owner"}
    result = root_modules.handle(payload, ctx)
    assert result["status"] == "failed" and result["code"] == "slot_retired"
    assert not (tmp_path / "staging").exists() and not (tmp_path / "trees.json").exists()


@pytest.mark.parametrize("role", ["owner", "admin", "agent"])
def test_old_requests_are_settled_once_and_history_survives(tmp_path, role):
    loop = RootLoop(tmp_path, account_resolver=lambda name: {"username": name, "role": role, "status": "active"})
    mailbox = loop.mailbox
    old = _queued(mailbox, *REMOVED[0], "finished")
    assert mailbox.claim("slot-installer", "1") == old
    previous = mailbox.finish("slot-installer", "1", old, status="ok", detail={"tree_fp": "recorded"})
    for index, request in enumerate(REMOVED):
        _queued(mailbox, *request, f"retired-{index}")
    mailbox.submit("env", "1", "env-status", {}, actor={"account": "alice", "role": role}, plan_id="status")
    assert loop.run_once() == len(REMOVED) + 1
    assert loop.run_once() == 0
    assert mailbox.list_all("inbox") == mailbox.list_all("running") == []
    assert len(mailbox.list_all("done")) == len(REMOVED) + 2
    assert mailbox.receipt(previous["id"]) == previous
    receipts = {item["plan_id"]: item for item in mailbox.receipts()}
    assert len(receipts) == len(REMOVED) + 2
    assert receipts["status"]["status"] == "ok"
    for index, (module, plan_type, _) in enumerate(REMOVED):
        plan_id = f"retired-{index}"
        receipt = receipts[plan_id]
        assert receipt["status"] == "failed" and receipt["kind"] == plan_type
        assert receipt["detail"]["code"] == "slot_retired" and receipt["detail"]["message"]
        assert receipt["executor"]["account"] == "alice"
        assert mailbox.console_path("alice", module, "1", plan_id).is_file()


def test_disabled_and_unknown_accounts_still_fail_before_dispatch(tmp_path):
    def lookup(name):
        return {"username": name, "role": "admin", "status": "disabled"} if name == "disabled" else None

    loop = RootLoop(tmp_path, account_resolver=lookup)
    for name in ("disabled", "missing"):
        _queued(loop.mailbox, *REMOVED[0], name, actor=name)
    assert loop.run_once() == 2
    assert {r["plan_id"]: r["detail"]["code"] for r in loop.mailbox.receipts()} == {
        "disabled": "account_inactive", "missing": "unknown_account",
    }


def test_runtime_manifests_cannot_reintroduce_removed_commands(tmp_path, monkeypatch):
    for module, kind in (("slot-installer", "instruction"), ("slot-pack", "module-command"),
                         ("demo", "slot-install"), ("slot-scheduler", "instruction")):
        path = tmp_path / "modules" / module / "2" / "module.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({
            "schema": "operonsi.module/1", "id": module, "version": "2", "protocol": 1,
            "summary": "Test", "commands": [{"name": "install", "kind": kind}],
        }), encoding="utf-8")
    found = module_cli.discover(tmp_path)
    assert not {"slot-installer", "slot-pack", "demo"}.intersection(found)
    assert "slot-scheduler" in found
    for module in ("slot-installer", "slot-pack"):
        with pytest.raises(module_cli.ModuleError) as error:
            module_cli.resolve_module(tmp_path, module, "2")
        assert error.value.code == "module_not_found"
    pages = load_module_pages(tmp_path, actor_role="owner")
    assert not {"slot-installer", "slot-pack"}.intersection(item["module"] for item in pages["pages"])
    calls = []
    monkeypatch.setattr(module_runtime, "run_external", lambda *args: calls.append(args[1]))
    ctx = {"root": tmp_path, "version": "2", "role": "owner"}
    for module in ("slot-installer", "slot-pack"):
        result = root_modules.handle({"module": module, "kind": "install"}, ctx)
        assert result["status"] == "failed" and result["code"] == "slot_retired"
    assert not calls
    valid = root_modules.handle({"module": "slot-scheduler", "kind": "install"}, ctx)
    assert valid["status"] == "succeeded" and calls == ["slot-scheduler"]
