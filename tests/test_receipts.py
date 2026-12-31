"""Tests for the ``receipt/1`` store and built-in command receipts."""

from __future__ import annotations

import contextlib
import io
import json
import sys

import pytest

from operonsi import root_cli
from operonsi.mailbox import Mailbox
from operonsi.receipts import (
    RECEIPT_SCHEMA,
    ReceiptStore,
    sha256_of,
)

ACCOUNT = {"account": "alice", "role": "user"}
MODULE = "demo"
VERSION = "1.0.0"
STARTED = "2026-12-12T08:00:00.000Z"
FINISHED = "2026-12-12T08:00:01.000Z"


class Result:
    def __init__(self, code, out, err):
        self.code = code
        self.out = out
        self.err = err


def invoke(root, argv, stdin_text=None):
    out = io.StringIO()
    err = io.StringIO()
    previous_stdin = sys.stdin
    if stdin_text is not None:
        sys.stdin = io.StringIO(stdin_text)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = root_cli.main(["--root", str(root)] + list(argv))
    finally:
        sys.stdin = previous_stdin
    return Result(code, out.getvalue(), err.getvalue())


def bootstrap(root, user="admin"):
    token_file = root / "bootstrap.token"
    minted = invoke(
        root, ["account", "bootstrap-token", "--token-file", str(token_file)]
    )
    assert minted.code == 0, minted.err
    created = invoke(
        root, ["account", "bootstrap", "--user", user, "--token-file", str(token_file)]
    )
    assert created.code == 0, created.err
    for line in created.out.splitlines():
        if line.startswith("One-time password:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError("bootstrap did not print a password: %r" % created.out)


def login(root, password, user="admin"):
    return invoke(
        root, ["login", "--user", user, "--password-stdin"], stdin_text=password + "\n"
    )




def issue_ticket(root, password, purpose):
    result = invoke(
        root,
        ["elevated", "issue", "--purpose", purpose, "--password-stdin"],
        stdin_text=password + "\n",
    )
    assert result.code == 0, result.err
    for line in result.out.splitlines():
        if line.startswith("Elevated ticket issued"):
            return line.rsplit(":", 1)[1].strip()
    raise AssertionError("no elevated ticket: %r" % result.out)


def store(root):
    return ReceiptStore(root / "data")


def sealed(document):
    return {key: value for key, value in document.items() if key != "sha256"}


def test_store_write_seals_and_chains(tmp_path):
    receipts = store(tmp_path)
    first = receipts.write(
        command="account.create",
        state="succeeded",
        started_at=STARTED,
        finished_at=FINISHED,
        executor={"root_id": "root-1", "account": "admin", "build": "6.0.0"},
    )

    assert first["schema"] == RECEIPT_SCHEMA
    assert first["receipt_id"].startswith("rcp1_")
    assert len(first["receipt_id"]) == 37
    assert first["seq"] == 1
    assert first["prev_sha256"] == "0" * 64
    assert first["sha256"] == sha256_of(sealed(first))
    assert first["started_at"] == STARTED
    assert first["finished_at"] == FINISHED
    assert first["target"] == "local"

    second = receipts.write(
        command="account.disable",
        state="failed",
        error={"code": "unknown_account", "message": "no such account"},
        started_at=FINISHED,
        finished_at=FINISHED,
        executor={"root_id": "root-1", "account": "admin", "build": "6.0.0"},
    )
    assert second["seq"] == 2
    assert second["prev_sha256"] == first["sha256"]
    assert second["state"] == "failed"
    assert second["error"] == {"code": "unknown_account", "message": "no such account"}

    receipt_file = (
        tmp_path / "data" / "receipts" / "account" / (first["receipt_id"] + ".json")
    )
    assert receipt_file.is_file()
    index = json.loads(
        (tmp_path / "data" / "receipts" / "index.json").read_text(encoding="utf-8")
    )
    assert [row["receipt_id"] for row in index] == [
        first["receipt_id"],
        second["receipt_id"],
    ]
    assert receipts.get(first["receipt_id"]) == first
    assert receipts.get("0" * 32) is None
    assert [item["receipt_id"] for item in receipts.list("account")] == [
        first["receipt_id"],
        second["receipt_id"],
    ]

    view = receipts.view(first)
    assert view["command"] == "account.create"
    assert view["state"] == "succeeded"
    assert view["seq"] == 1


def test_store_wait_times_out_and_finds_plan_receipt(tmp_path):
    receipts = store(tmp_path)
    assert receipts.wait(plan_id="plan-1", timeout=0.05) is None
    written = receipts.write(
        command="run",
        plan_id="plan-1",
        state="queued",
        started_at=STARTED,
        finished_at=STARTED,
    )
    found = receipts.wait(plan_id="plan-1", timeout=0.05)
    assert found == written


def test_builtin_commands_write_receipts(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0

    created = invoke(
        root,
        [
            "--ticket",
            issue_ticket(root, password, "account.create"),
            "--json",
            "account",
            "create",
            "bob",
            "--role",
            "user",
        ],
    )
    assert created.code == 0, created.err

    receipts = store(root)
    documents = receipts.list()
    commands = [item["command"] for item in documents]
    assert "account.create" in commands
    assert "auth.login" in commands

    for position, document in enumerate(documents, start=1):
        assert document["schema"] == RECEIPT_SCHEMA
        assert document["seq"] == position
        assert document["sha256"] == sha256_of(sealed(document))
        if position > 1:
            assert document["prev_sha256"] == documents[position - 2]["sha256"]
    assert documents[0]["prev_sha256"] == "0" * 64

    account_create = [
        item for item in documents if item["command"] == "account.create"
    ][-1]
    assert account_create["state"] == "succeeded"
    assert account_create["executor"]["root_id"]
    assert account_create["executor"]["account"] == "admin"
    assert account_create["plan_id"] == ""
    assert account_create["target"] == "local"

    listed = invoke(root, ["--json", "receipt", "ls"])
    assert listed.code == 0, listed.err
    rows = json.loads(listed.out)["receipts"]
    assert [row["receipt_id"] for row in rows] == [
        item["receipt_id"] for item in documents
    ]

    shown = invoke(root, ["--json", "receipt", "show", account_create["receipt_id"]])
    assert shown.code == 0, shown.err
    assert json.loads(shown.out)["command"] == "account.create"


def test_failed_builtin_command_writes_failed_receipt(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0

    failed = invoke(
        root,
        [
            "--ticket",
            issue_ticket(root, password, "account.disable"),
            "account",
            "disable",
            "ghost",
        ],
    )
    assert failed.code != 0

    documents = store(root).list()
    last = documents[-1]
    assert last["command"] == "account.disable"
    assert last["state"] == "failed"
    assert last["error"]["code"]


def test_receipt_wait_finds_mailbox_receipt(tmp_path):
    root = tmp_path / "root"
    mailbox = Mailbox(root / "data")
    envelope = mailbox.submit(
        MODULE,
        VERSION,
        "instruction",
        {"goal": "smoke"},
        actor=ACCOUNT,
        plan_id="plan-wait",
    )
    claimed = mailbox.claim(MODULE, VERSION)
    assert claimed == envelope
    mailbox.finish(MODULE, VERSION, claimed, detail={"exit_code": 0})

    denied = invoke(root, ["--json", "receipt", "wait", "plan-wait", "--timeout", "0"])
    assert denied.code != 0 and "not_logged_in" in denied.err
    assert login(root, bootstrap(root)).code == 0
    waited = invoke(
        root, ["--json", "receipt", "wait", "plan-wait", "--timeout", "1"]
    )
    assert waited.code == 0, waited.err
    payload = json.loads(waited.out)
    assert payload["plan_id"] == "plan-wait"
    assert payload["state"] == "succeeded"


def test_module_receipt_keeps_new_and_legacy_fields(tmp_path):
    mailbox = Mailbox(tmp_path / "data")
    envelope = mailbox.submit(
        MODULE, VERSION, "instruction", {"goal": "smoke"}, actor=ACCOUNT
    )
    claimed = mailbox.claim(MODULE, VERSION)
    assert claimed == envelope
    receipt = mailbox.finish(MODULE, VERSION, claimed, detail={"exit_code": 0})

    assert receipt["schema"] == RECEIPT_SCHEMA
    assert receipt["receipt_id"] == receipt["id"]
    assert receipt["state"] == "succeeded"
    assert receipt["status"] == "ok"
    assert receipt["kind"] == "instruction"
    assert receipt["plan_id"] == envelope["plan_id"]
    assert receipt["plan_sha256"] == envelope["payload_sha256"]
    assert receipt["seq"] == 1
    assert receipt["sha256"] == sha256_of(sealed(receipt))
    assert receipt["console"]["tail_sha256"] == ""
    path = (
        tmp_path
        / "data"
        / "receipts"
        / "instruction"
        / (receipt["receipt_id"] + ".json")
    )
    assert path.is_file()


def test_legacy_receipt_is_listed_and_viewed(tmp_path):
    legacy_id = "0123456789abcdef0123456789abcdef"
    legacy = {
        "receipt_version": "receipt/1",
        "id": legacy_id,
        "kind": "run",
        "status": "ok",
        "actor": ACCOUNT,
        "origin": {"channel": "cli", "remote": None},
        "plan_id": "plan-legacy",
        "detail": {"exit_code": 0},
        "created_at": STARTED,
        "console_sha256": None,
        "duration_ms": 12,
    }
    directory = tmp_path / "data" / "receipts" / "run"
    directory.mkdir(parents=True)
    (directory / (legacy_id + ".json")).write_text(
        json.dumps(legacy), encoding="utf-8"
    )

    receipts = store(tmp_path)
    [found] = receipts.list()
    assert found["id"] == legacy_id
    view = receipts.view(found)
    assert view["receipt_id"] == legacy_id
    assert view["command"] == "run"
    assert view["state"] == "succeeded"
    assert receipts.get(legacy_id) == legacy

    written = receipts.write(
        command="account.create",
        state="succeeded",
        started_at=FINISHED,
        finished_at=FINISHED,
    )
    assert written["prev_sha256"] == sha256_of(legacy)
    assert written["seq"] == 1


@pytest.mark.parametrize("state", ["succeeded", "failed"])
def test_builtin_receipt_states_match_model(tmp_path, state):
    receipts = store(tmp_path)
    document = receipts.write(
        command="account.create",
        state=state,
        started_at=STARTED,
        finished_at=STARTED,
        error={"code": "x", "message": "y"} if state == "failed" else None,
    )
    assert document["state"] == state
    assert document["state"] in {
        "queued",
        "running",
        "succeeded",
        "failed",
        "cancelled",
        "interrupted",
    }
