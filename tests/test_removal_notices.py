"""Real personal mail delivery for docs/protocol/identity.md scheduled removal."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os

import pytest

from operonsi import mail_notifications, personal_mail, removal_notices
from operonsi.accounts import Accounts
from operonsi.analysis import AnalysisError, Workspace
from operonsi.engine.fs import atomic_json
from operonsi.removal_notices import broadcast
from operonsi.workspace_storage import configure


PLAN = {"id": "af" * 16, "deadline": 1815534629, "unrelated": "private-host-path"}
DEADLINE = datetime.fromtimestamp(PLAN["deadline"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for name in ("OPERONSI_DATA", "OPERONSI_SECRETS", "OPERONSI_SMTP_HOST", "OPERONSI_MAIL_DOMAINS"):
        monkeypatch.delenv(name, raising=False)

    def reject_network():
        pytest.fail("No external connection allowed")

    monkeypatch.setattr(mail_notifications, "_relay", reject_network)


@pytest.fixture
def accounts(tmp_path):
    users = Accounts(tmp_path / "data", tmp_path / "secrets")
    users.mint_bootstrap_token()
    users.bootstrap("owner")
    users.create("alice")
    return users


def _workspace(accounts, user):
    row, = accounts.list(only=user)
    return Workspace(accounts.data_root, row)


def _mail(accounts, user, action="list", *, folder="notifications", **args):
    row, = accounts.list(only=user)
    ws = Workspace(accounts.data_root, row)
    if action not in ("settings", "delete"):
        args["folder"] = folder
    return personal_mail.execute(ws, accounts, action, args, lambda: row)


def _receipt(accounts, user, phase="scheduled"):
    ws = _workspace(accounts, user)
    path = ws.storage.state / f"removal-{PLAN['id']}-{phase}.json"
    return json.loads(path.read_bytes())


def _limit(accounts, user, n):
    admin, = accounts.list(only="owner")
    ws = _workspace(accounts, user)
    configure(accounts, admin, user, ws.created_at, storage_bytes=n, upload_bytes_per_second=0)


def test_each_creation_has_its_own_service_message_and_cancellation(tmp_path, accounts):
    accounts.create("Alice")
    assert broadcast(tmp_path, PLAN, cancelled=False) == 3
    owner, = _mail(accounts, "owner")["messages"]
    with pytest.raises(AnalysisError):
        _mail(accounts, "alice", "read", message=owner["message"])
    mids = set()
    for user in ("owner", "alice", "Alice"):
        msg, = _mail(accounts, user)["messages"]
        mids.add(msg["message"])
        assert msg["sender"] == "OperonSI" and msg["sender_created_at"] is None
        assert msg["credential"] == "service" and msg["source"] == "notifications"
        assert msg["to"] == user and not msg["attachments"] and DEADLINE in msg["subject"]
        row = _mail(accounts, user, "read", message=msg["message"])
        assert DEADLINE in row["body"] and "永久删除" in row["body"]
        assert "download" in row["body"].lower() and PLAN["unrelated"] not in row["body"]
        assert str(tmp_path) not in row["body"]
        assert _receipt(accounts, user)["status"] == "delivered"
        personal = accounts.workspace_directory(accounts.data_root, user, created_at=msg["created_at"])
        letter, = (personal / "mailbox" / "notifications").glob("*.eml")
        assert letter.stem == msg["message"]
        assert not _mail(accounts, user, folder="sent")["total"]
    assert len(mids) == 3
    assert broadcast(tmp_path, PLAN, cancelled=True) == 3
    assert broadcast(tmp_path, PLAN, cancelled=True) == 3
    for user in ("owner", "alice", "Alice"):
        messages = _mail(accounts, user)["messages"]
        assert len(messages) == 2
        cancellation, = [m for m in messages if m["message"] not in mids]
        body = _mail(accounts, user, "read", message=cancellation["message"])["body"]
        assert DEADLINE in body and "已取消" in body and "不会删除" in body
        assert _receipt(accounts, user, "cancelled")["status"] == "delivered"


def test_concurrent_retry_new_user_and_recreated_name(tmp_path, accounts):
    def call(_):
        return broadcast(tmp_path, PLAN, cancelled=False)

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(call, range(5))) == [2] * 5
    previous, = _mail(accounts, "alice")["messages"]
    _mail(accounts, "owner", "trash", message=_mail(accounts, "owner")["messages"][0]["message"])
    _mail(accounts, "owner", "delete", message=_mail(accounts, "owner", folder="trash")["messages"][0]["message"])
    accounts.delete("alice")
    accounts.create("alice")
    accounts.create("new")
    assert _mail(accounts, "alice")["total"] == 0
    assert call(None) == 3
    assert _mail(accounts, "owner")["total"] == 0
    assert _mail(accounts, "new")["total"] == 1
    active, = _mail(accounts, "alice")["messages"]
    assert active["created_at"] != previous["created_at"] and active["message"] != previous["message"]
    with pytest.raises(AnalysisError):
        _mail(accounts, "alice", "read", message=previous["message"])


def test_full_or_inactive_mailbox_does_not_block_others_or_waive_limits(tmp_path, accounts):
    accounts.create("inactive")
    accounts.disable("inactive")
    _limit(accounts, "alice", 1)
    start = _workspace(accounts, "alice").storage.summary()["used_bytes"]
    assert broadcast(tmp_path, PLAN, cancelled=False) == 1
    assert _mail(accounts, "owner")["total"] == 1
    assert _mail(accounts, "alice")["total"] == 0
    for user in ("alice", "inactive"):
        assert _receipt(accounts, user)["status"] == "pending"
    usage = _workspace(accounts, "alice").storage.summary()
    assert usage["storage_bytes"] == 1 and usage["used_bytes"] == start
    _limit(accounts, "alice", 8192)
    accounts.enable("inactive")
    assert broadcast(tmp_path, PLAN, cancelled=False) == 3
    assert _workspace(accounts, "alice").storage.summary()["used_bytes"] > start
    for user in ("alice", "inactive", "owner"):
        assert _mail(accounts, user)["total"] == 1
    _limit(accounts, "alice", 1)
    assert broadcast(tmp_path, PLAN, cancelled=True) == 2
    assert _receipt(accounts, "alice", "cancelled")["status"] == "pending"
    _limit(accounts, "alice", 0)
    assert broadcast(tmp_path, PLAN, cancelled=True) == 3
    assert _mail(accounts, "alice")["total"] == 2


def test_external_notice_only_reports_the_sender_and_is_independent(tmp_path, accounts, monkeypatch):
    sent = []

    def capture(address, text, mid):
        sent.append((address, text, mid))
        if len(sent) == 2:
            raise OSError("offline")
        return "accepted"

    monkeypatch.setattr(mail_notifications, "_deliver", capture)
    for user, row in (("owner", {"pending": "not-verified@example.invalid"}),
                      ("alice", {"address": "verified@example.invalid"})):
        ws = _workspace(accounts, user)
        atomic_json(mail_notifications._paths(ws)[0], row)
    assert broadcast(tmp_path, PLAN, cancelled=False) == 2
    assert broadcast(tmp_path, PLAN, cancelled=False) == 2
    assert _mail(accounts, "alice", "settings")["delivery"] == "accepted"
    assert broadcast(tmp_path, PLAN, cancelled=True) == 2
    assert len(sent) == 2
    for address, text, mid in sent:
        assert address == "verified@example.invalid"
        assert text == "您收到了一封来自 OperonSI 的站内邮件。"
        assert len(mid) == 32
    assert _mail(accounts, "alice")["total"] == 2


def test_delivery_acknowledgement_failure_rolls_back_and_retries(tmp_path, accounts, monkeypatch):
    create = removal_notices._create

    def interrupted(path, value, **kwargs):
        if value.get("status") == "delivered":
            raise OSError("storage unavailable")
        return create(path, value, **kwargs)

    with monkeypatch.context() as fault:
        fault.setattr(removal_notices, "_create", interrupted)
        assert broadcast(tmp_path, PLAN, cancelled=False) == 0
    assert not list(tmp_path.rglob("*.eml"))
    assert _mail(accounts, "alice")["total"] == 0
    assert _receipt(accounts, "owner")["status"] == "pending"
    assert broadcast(tmp_path, PLAN, cancelled=False) == 2
    assert _mail(accounts, "alice")["total"] == 1


def test_recover_after_message_publication_without_duplicate(tmp_path, accounts, monkeypatch):
    publish = personal_mail._publish

    def interrupted(deliveries, verify, *, finish):
        publish(deliveries, verify)
        raise OSError("simulated shutdown before acknowledgement")

    with monkeypatch.context() as fault:
        fault.setattr(personal_mail, "_publish", interrupted)
        assert broadcast(tmp_path, PLAN, cancelled=False) == 0
    assert _receipt(accounts, "owner")["status"] == "pending"
    assert broadcast(tmp_path, PLAN, cancelled=False) == 2
    assert _receipt(accounts, "owner")["status"] == "delivered"
    assert _mail(accounts, "owner")["total"] == 1


def test_unsafe_state_entry_fails_only_that_recipient(tmp_path, accounts):
    ws = _workspace(accounts, "alice")
    state = ws.storage.state
    state.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "unrelated"
    outside.write_bytes(b"untouched")
    marker = state / f"removal-{PLAN['id']}-scheduled.json"
    os.link(outside, marker)
    assert broadcast(tmp_path, PLAN, cancelled=False) == 1
    assert _mail(accounts, "alice")["total"] == 0
    assert outside.read_bytes() == b"untouched"
    marker.unlink()
    assert broadcast(tmp_path, PLAN, cancelled=False) == 2


@pytest.mark.parametrize("change", [{"id": "../bad"}, {"id": "A" * 32}, {"deadline": True},
                                    {"deadline": -1}, {"deadline": "1"}, {"deadline": 10**20}])
def test_invalid_notice_is_rejected_before_publication(tmp_path, change):
    with pytest.raises(ValueError):
        broadcast(tmp_path, {**PLAN, **change}, cancelled=False)
    assert not list(tmp_path.iterdir())


def test_no_accounts_does_not_initialize_a_root(tmp_path):
    assert broadcast(tmp_path, PLAN, cancelled=False) == 0
    assert not list(tmp_path.iterdir())
