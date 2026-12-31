"""Tests for the OperonSI 6.0.0 mailbox and receipt kernel."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import threading
from datetime import datetime, timedelta, timezone

import pytest

from operonsi.mailbox import CONSOLE_TRUNCATION_MARKER, Mailbox, MailboxError, redact


ACCOUNT = {"account": "alice", "role": "user"}
MODULE = "demo"
VERSION = "1.0.0"


def fixed_clock(moment):
    return lambda: moment


class StepClock:
    """Return an increasing UTC timestamp on every call."""

    def __init__(self, step_seconds=1.0):
        self._value = datetime(2026, 12, 12, 8, 0, 0, tzinfo=timezone.utc)
        self._step = timedelta(seconds=step_seconds)

    def __call__(self):
        value = self._value
        self._value += self._step
        return value


def make_mailbox(tmp_path, clock=None):
    return Mailbox(tmp_path / "data", clock=clock)


def submit(mailbox, plan_id=None, **overrides):
    options = {
        "module": MODULE,
        "version": VERSION,
        "plan_type": "instruction",
        "payload": {"goal": "smoke"},
        "actor": ACCOUNT,
        "channel": "cli",
        "remote": None,
        "plan_id": plan_id,
    }
    options.update(overrides)
    return mailbox.submit(**options)


def state_dir(tmp_path, state):
    return tmp_path / "data" / "mailbox" / MODULE / VERSION / state


def entry_for(directory, plan_id):
    matches = [path for path in directory.iterdir() if path.name.endswith(f"-{plan_id}.json")]
    assert len(matches) == 1, matches
    return matches[0]


def duplicate_into(directory, source, plan_id):
    shutil.copyfile(source, directory / f"{'0' * 20}-{plan_id}.json")


def test_submit_builds_envelope_and_lists_inbox(tmp_path):
    moment = datetime(2026, 12, 12, 3, 4, 5, 123456, tzinfo=timezone.utc)
    mailbox = make_mailbox(tmp_path, clock=fixed_clock(moment))
    payload = {
        "alpha": 1,
        "items": [1, 2, 3],
        "label": "caf\u00e9",
        "nested": {"flag": True},
    }

    envelope = mailbox.submit(
        "instruction",
        "1.2.3",
        "instruction",
        payload,
        actor={"account": "alice", "role": "operator"},
        channel="http",
        remote="office-01",
    )

    assert set(envelope) == {
        "envelope_version",
        "plan_id",
        "plan_type",
        "module",
        "module_version",
        "actor",
        "submitted_at",
        "origin",
        "payload",
        "payload_sha256",
    }
    assert envelope["envelope_version"] == "envelope/1"
    assert len(envelope["plan_id"]) == 32
    assert int(envelope["plan_id"], 16) >= 0
    assert envelope["plan_type"] == "instruction"
    assert envelope["module"] == "instruction"
    assert envelope["module_version"] == "1.2.3"
    assert envelope["actor"] == {"account": "alice", "role": "operator"}
    assert envelope["submitted_at"] == "2026-12-12T03:04:05.123456Z"
    assert envelope["origin"] == {"channel": "http", "remote": "office-01"}
    assert envelope["payload"] == payload

    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    assert envelope["payload_sha256"] == hashlib.sha256(canonical).hexdigest()

    assert mailbox.pending_modules() == [("instruction", "1.2.3")]
    listed = mailbox.list("instruction", "1.2.3")
    assert listed == [envelope]
    assert mailbox.list("instruction", "1.2.3", "running") == []
    assert mailbox.list("instruction", "1.2.3", "done") == []
    assert len(list((tmp_path / "data" / "mailbox" / "instruction" / "1.2.3" / "inbox").iterdir())) == 1


def test_claim_returns_oldest_and_skips_running_and_done(tmp_path):
    mailbox = make_mailbox(tmp_path, clock=StepClock())
    for index in range(3):
        submit(mailbox, plan_id=f"plan-{index}", payload={"index": index})

    first = mailbox.claim(MODULE, VERSION)
    second = mailbox.claim(MODULE, VERSION)
    assert [first["plan_id"], second["plan_id"]] == ["plan-0", "plan-1"]
    assert [item["plan_id"] for item in mailbox.list(MODULE, VERSION, "running")] == [
        "plan-0",
        "plan-1",
    ]

    # A stale duplicate of a running envelope must not be claimed twice.
    duplicate_into(
        state_dir(tmp_path, "inbox"),
        entry_for(state_dir(tmp_path, "running"), "plan-0"),
        "plan-0",
    )
    third = mailbox.claim(MODULE, VERSION)
    assert third["plan_id"] == "plan-2"
    assert mailbox.claim(MODULE, VERSION) is None

    duplicate_into(
        state_dir(tmp_path, "inbox"),
        entry_for(state_dir(tmp_path, "running"), "plan-1"),
        "plan-1",
    )
    assert mailbox.claim(MODULE, VERSION) is None

    mailbox.finish(MODULE, VERSION, first)
    duplicate_into(
        state_dir(tmp_path, "inbox"),
        entry_for(state_dir(tmp_path, "done"), "plan-0"),
        "plan-0",
    )
    assert mailbox.claim(MODULE, VERSION) is None
    stale = sorted(path.name for path in state_dir(tmp_path, "inbox").iterdir())
    assert stale == [f"{'0' * 20}-plan-0.json", f"{'0' * 20}-plan-1.json"]
    assert [item["plan_id"] for item in mailbox.list(MODULE, VERSION, "running")] == [
        "plan-1",
        "plan-2",
    ]
    assert [item["plan_id"] for item in mailbox.list(MODULE, VERSION, "done")] == ["plan-0"]


def test_submit_rejects_duplicate_plan_id(tmp_path):
    mailbox = make_mailbox(tmp_path)

    submit(mailbox, plan_id="fixed-plan")
    with pytest.raises(MailboxError) as info:
        submit(mailbox, plan_id="fixed-plan")
    assert info.value.code == "plan_id_exists"

    claimed = mailbox.claim(MODULE, VERSION)
    mailbox.finish(MODULE, VERSION, claimed)
    with pytest.raises(MailboxError) as info:
        submit(mailbox, plan_id="fixed-plan")
    assert info.value.code == "plan_id_exists"
    assert len(mailbox.receipts()) == 1


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("module", "../escape", "invalid_module"),
        ("module", "a/b", "invalid_module"),
        ("module", "..", "invalid_module"),
        ("module", "", "invalid_module"),
        ("module", ".hidden", "invalid_module"),
        ("version", "..\\escape", "invalid_version"),
        ("version", "a//b", "invalid_version"),
        ("version", "", "invalid_version"),
        ("plan_id", "../plan", "invalid_plan_id"),
        ("plan_id", "a/b", "invalid_plan_id"),
        ("plan_id", "..", "invalid_plan_id"),
        ("plan_id", "a\\b", "invalid_plan_id"),
        ("plan_id", "", "invalid_plan_id"),
    ],
)
def test_submit_rejects_path_traversal(tmp_path, field, value, code):
    mailbox = make_mailbox(tmp_path)
    options = {
        "module": MODULE,
        "version": VERSION,
        "plan_type": "instruction",
        "payload": {},
        "actor": ACCOUNT,
    }
    options[field] = value

    with pytest.raises(MailboxError) as info:
        mailbox.submit(**options)
    assert info.value.code == code
    assert not mailbox.root.exists()


@pytest.mark.parametrize("plan_type", ["", "deploy", "RUN", "run ", None, {}, []])
def test_submit_rejects_unknown_plan_type(tmp_path, plan_type):
    mailbox = make_mailbox(tmp_path)
    with pytest.raises(MailboxError) as info:
        submit(mailbox, plan_type=plan_type)
    assert info.value.code == "invalid_plan_type"
    assert not mailbox.root.exists()


@pytest.mark.parametrize("value", [[], {}])
def test_malformed_stored_plan_type_is_reported_as_corrupt(tmp_path, value):
    mailbox = make_mailbox(tmp_path)
    envelope = submit(mailbox)
    path = entry_for(state_dir(tmp_path, "inbox"), envelope["plan_id"])
    path.write_text(json.dumps({**envelope, "plan_type": value}), encoding="utf-8")
    with pytest.raises(MailboxError) as error:
        mailbox.list(MODULE, VERSION)
    assert error.value.code == "envelope_corrupt"


@pytest.mark.parametrize("payload", [None, [], "text", 7, {"bad": {1, 2}}])
def test_submit_rejects_invalid_payload(tmp_path, payload):
    mailbox = make_mailbox(tmp_path)
    with pytest.raises(MailboxError) as info:
        submit(mailbox, payload=payload)
    assert info.value.code == "invalid_payload"
    assert not mailbox.root.exists()


def test_finish_writes_receipt_and_is_idempotent(tmp_path):
    mailbox = make_mailbox(tmp_path, clock=StepClock())
    envelope = submit(
        mailbox,
        plan_id="plan-ok",
        plan_type="instruction",
        payload={"job": "ok"},
        channel="http",
        remote="office-01",
    )
    claimed = mailbox.claim(MODULE, VERSION)
    assert claimed == envelope

    receipt = mailbox.finish(
        MODULE,
        VERSION,
        claimed,
        detail={"exit_code": 0},
        console_sha256="f" * 64,
        duration_ms=120,
    )
    assert {
        "receipt_version",
        "id",
        "kind",
        "status",
        "actor",
        "origin",
        "plan_id",
        "detail",
        "created_at",
        "console_sha256",
        "duration_ms",
    }.issubset(receipt)
    assert receipt["schema"] == "receipt/1"
    assert receipt["receipt_version"] == "receipt/1"
    assert receipt["receipt_id"] == receipt["id"]
    assert receipt["receipt_id"].startswith("rcp1_")
    assert len(receipt["receipt_id"]) == 37
    assert receipt["state"] == "succeeded"
    assert receipt["seq"] == 1
    assert receipt["prev_sha256"] == "0" * 64
    assert len(receipt["sha256"]) == 64
    assert receipt["kind"] == "instruction"
    assert receipt["status"] == "ok"
    assert receipt["actor"] == ACCOUNT
    assert receipt["origin"] == {"channel": "http", "remote": "office-01"}
    assert receipt["plan_id"] == "plan-ok"
    assert receipt["detail"] == {"exit_code": 0}
    assert receipt["console_sha256"] == "f" * 64
    assert receipt["duration_ms"] == 120
    assert receipt["created_at"].endswith("Z")

    assert mailbox.list(MODULE, VERSION, "inbox") == []
    assert mailbox.list(MODULE, VERSION, "running") == []
    assert [item["plan_id"] for item in mailbox.list(MODULE, VERSION, "done")] == ["plan-ok"]

    again = mailbox.finish(MODULE, VERSION, claimed, status="failed", detail="ignored")
    assert again == receipt
    assert len(mailbox.receipts()) == 1

    submit(mailbox, plan_id="plan-fail", plan_type="module-command", payload={"job": "fail"})
    failed_envelope = mailbox.claim(MODULE, VERSION)
    failed = mailbox.finish(
        MODULE,
        VERSION,
        failed_envelope,
        status="failed",
        detail="boom",
        duration_ms=9,
    )
    assert failed["kind"] == "module-command"
    assert failed["status"] == "failed"
    assert failed["detail"] == "boom"
    assert failed["duration_ms"] == 9
    assert failed["console_sha256"] is None

    with pytest.raises(MailboxError) as info:
        mailbox.finish(MODULE, VERSION, {"plan_id": "missing"})
    assert info.value.code == "envelope_not_found"

    with pytest.raises(MailboxError) as info:
        mailbox.finish(MODULE, VERSION, failed_envelope, status="weird")
    assert info.value.code == "invalid_status"


def test_receipts_list_read_and_index(tmp_path):
    mailbox = make_mailbox(tmp_path, clock=StepClock())

    submit(mailbox, plan_id="plan-instruction", plan_type="instruction")
    instruction_receipt = mailbox.finish(
        MODULE, VERSION, mailbox.claim(MODULE, VERSION), detail="ok"
    )

    submit(mailbox, plan_id="plan-module", plan_type="module-command")
    module_receipt = mailbox.finish(
        MODULE,
        VERSION,
        mailbox.claim(MODULE, VERSION),
        status="failed",
        detail={"reason": "bad"},
    )

    receipts = mailbox.receipts()
    assert [item["id"] for item in receipts] == [instruction_receipt["id"], module_receipt["id"]]
    assert [item["plan_id"] for item in mailbox.receipts("instruction")] == ["plan-instruction"]
    assert [item["plan_id"] for item in mailbox.receipts("module-command")] == ["plan-module"]
    assert mailbox.receipt(module_receipt["id"]) == module_receipt
    assert mailbox.receipt("0" * 32) is None

    index_path = tmp_path / "data" / "receipts" / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert [item["receipt_id"] for item in index] == [
        instruction_receipt["receipt_id"],
        module_receipt["receipt_id"],
    ]
    assert (tmp_path / "data" / "receipts" / "instruction" / f"{instruction_receipt['id']}.json").is_file()

    with pytest.raises(MailboxError) as info:
        mailbox.receipt("../escape")
    assert info.value.code == "invalid_receipt_id"


def test_console_path_redaction_and_truncation(tmp_path):
    mailbox = make_mailbox(tmp_path)
    expected = (
        tmp_path
        / "data"
        / "logs"
        / "alice"
        / MODULE
        / VERSION
        / "plan-1"
        / "console.txt"
    )
    assert mailbox.console_path("alice", MODULE, VERSION, "plan-1") == expected

    returned = mailbox.write_console(
        "alice",
        MODULE,
        VERSION,
        "plan-1",
        "password=hunter2\napi_key=abc123\ntoken: s3cr3t\nsecret = sesame\nrec1_0123456789abcdef0123456789abcdef\n",
    )
    assert returned == expected
    text = expected.read_text(encoding="utf-8")
    for secret in ("hunter2", "abc123", "s3cr3t", "sesame", "rec1_0123456789abcdef0123456789abcdef"):
        assert secret not in text
    assert text.count("[redacted]") == 5
    assert "password=[redacted]" in text
    assert "api_key=[redacted]" in text

    mailbox.write_console("alice", MODULE, VERSION, "plan-1", "second line\n")
    assert expected.read_text(encoding="utf-8").endswith("second line\n")

    truncated = mailbox.console_path("alice", MODULE, VERSION, "plan-2")
    mailbox.write_console("alice", MODULE, VERSION, "plan-2", "A" * 500, max_bytes=64)
    raw = truncated.read_bytes()
    marker = CONSOLE_TRUNCATION_MARKER.encode("utf-8")
    assert len(raw) == 64
    assert raw.startswith(marker)
    assert raw[len(marker):] == b"A" * (64 - len(marker))

    mailbox.write_console("alice", MODULE, VERSION, "plan-2", "B", max_bytes=64)
    raw = truncated.read_bytes()
    assert len(raw) == 64
    assert raw.startswith(marker)
    assert raw.endswith(b"B")

    assert redact("rec1_0123456789abcdef0123456789abcdef password=letmein") == "[redacted] password=[redacted]"

    with pytest.raises(MailboxError) as info:
        mailbox.write_console("alice", MODULE, VERSION, "plan-3", "x", max_bytes=0)
    assert info.value.code == "invalid_max_bytes"

    with pytest.raises(MailboxError) as info:
        mailbox.console_path("../alice", MODULE, VERSION, "plan-1")
    assert info.value.code == "invalid_account"


def test_concurrent_claim_returns_each_envelope_once(tmp_path):
    mailbox = make_mailbox(tmp_path, clock=StepClock())
    plan_ids = [f"race-{index}" for index in range(8)]
    for plan_id in plan_ids:
        submit(mailbox, plan_id=plan_id)

    barrier = threading.Barrier(len(plan_ids))
    guard = threading.Lock()
    results = []
    errors = []

    def worker():
        try:
            barrier.wait(timeout=10)
            claimed = mailbox.claim(MODULE, VERSION)
        except BaseException as exc:  # noqa: BLE001 - surfaced through errors
            with guard:
                errors.append(exc)
            return
        with guard:
            results.append(claimed)

    threads = [threading.Thread(target=worker) for _ in plan_ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert [thread for thread in threads if thread.is_alive()] == []
    assert errors == []
    assert all(envelope is not None for envelope in results)
    claimed_ids = [envelope["plan_id"] for envelope in results]
    assert sorted(claimed_ids) == sorted(plan_ids)
    assert len(set(claimed_ids)) == len(plan_ids)

    assert mailbox.claim(MODULE, VERSION) is None
    assert mailbox.list(MODULE, VERSION, "inbox") == []
    assert len(mailbox.list(MODULE, VERSION, "running")) == len(plan_ids)


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits only")
def test_posix_directory_and_file_modes(tmp_path):
    mailbox = make_mailbox(tmp_path)
    submit(mailbox, plan_id="plan-modes")
    claimed = mailbox.claim(MODULE, VERSION)
    receipt = mailbox.finish(MODULE, VERSION, claimed)
    console = mailbox.write_console("alice", MODULE, VERSION, "plan-modes", "hello\n")

    data = tmp_path / "data"
    directories = [
        data,
        data / "mailbox",
        data / "mailbox" / ".staging",
        data / "mailbox" / MODULE,
        data / "mailbox" / MODULE / VERSION,
        state_dir(tmp_path, "inbox"),
        state_dir(tmp_path, "running"),
        state_dir(tmp_path, "done"),
        data / "receipts",
        data / "receipts" / "instruction",
        console.parent,
    ]
    for directory in directories:
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700, directory

    files = [
        entry_for(state_dir(tmp_path, "done"), "plan-modes"),
        data / "receipts" / "instruction" / f"{receipt['id']}.json",
        data / "receipts" / "index.json",
        console,
    ]
    for file_path in files:
        assert stat.S_IMODE(file_path.stat().st_mode) == 0o600, file_path
