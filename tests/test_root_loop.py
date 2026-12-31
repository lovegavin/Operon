"""Tests for the root interpreter loop and its mailbox round trip."""

from __future__ import annotations

import hashlib

from operonsi.accounts import Accounts
from operonsi.mailbox import Mailbox
from operonsi.root_loop import RootLoop

from legacy_graph_fixture import seed_graph
from test_root_modules import graph_document


def make_root(tmp_path, extra=()):
    root = tmp_path / "root"
    (root / "data").mkdir(parents=True)
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap("admin")
    for name in extra:
        accounts.create(name, role="user")
    return root, Mailbox(root / "data")


def submit(mailbox, module, plan_type, payload, actor, plan_id):
    return mailbox.submit(module, "1", plan_type, payload, actor=actor, plan_id=plan_id)


ADMIN = {"account": "admin", "role": "admin"}


def test_graph_plan_round_trip(tmp_path):
    root, mailbox = make_root(tmp_path)
    seed_graph(root / "data", graph_document(), created_by="admin")
    submit(mailbox, "graph", "graph-show", {"graph_id": "g1"}, ADMIN, "plan-graph")
    loop = RootLoop(root, interval=0.01)
    assert loop.run_once() == 1

    receipts = mailbox.receipts()
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt["status"] == "ok"
    assert receipt["detail"]["status"] == "succeeded"
    assert receipt["plan_id"] == "plan-graph"
    assert receipt["console_sha256"]

    stored = sorted((root / "data" / "graphs" / "g1").glob("*.json"))
    assert len(stored) == 1 and receipt["detail"]["graph_id"] == "g1"

    console = mailbox.console_path("admin", "graph", "1", "plan-graph")
    assert console.is_file()
    text = console.read_text(encoding="utf-8")
    assert "graph g1: revision 1" in text
    assert receipt["console_sha256"] == hashlib.sha256(console.read_bytes()).hexdigest()


def test_unknown_module_finishes_failed(tmp_path):
    root, mailbox = make_root(tmp_path)
    submit(
        mailbox,
        "no-such-module",
        "instruction",
        {"kind": "save"},
        ADMIN,
        "plan-unknown",
    )
    loop = RootLoop(root, interval=0.01)
    assert loop.run_once() == 1
    receipt = mailbox.receipts()[0]
    assert receipt["status"] == "failed"
    assert receipt["detail"]["code"] == "unknown_plan"
    assert mailbox.console_path("admin", "no-such-module", "1", "plan-unknown").is_file()


def test_missing_account_finishes_failed(tmp_path):
    root, mailbox = make_root(tmp_path)
    submit(
        mailbox,
        "graph",
        "graph-list",
        {},
        {"account": "ghost", "role": "admin"},
        "plan-ghost",
    )
    loop = RootLoop(root, interval=0.01)
    assert loop.run_once() == 1
    receipt = mailbox.receipts()[0]
    assert receipt["status"] == "failed"
    assert receipt["detail"]["code"] == "unknown_account"
    assert not list((root / "data" / "graphs").glob("g1/*.json"))


def test_disabled_account_finishes_failed(tmp_path):
    root, mailbox = make_root(tmp_path, extra=("alice",))
    Accounts(root / "data", root / "secrets").disable("alice")
    submit(
        mailbox,
        "graph",
        "graph-list",
        {},
        {"account": "alice", "role": "user"},
        "plan-alice",
    )
    loop = RootLoop(root, interval=0.01)
    assert loop.run_once() == 1
    receipt = mailbox.receipts()[0]
    assert receipt["status"] == "failed"
    assert receipt["detail"]["code"] == "account_inactive"


def test_lifecycle_plan_needs_an_administrator(tmp_path):
    root, mailbox = make_root(tmp_path, extra=("bob",))
    submit(
        mailbox,
        "demo",
        "instruction",
        {"kind": "root-upgrade"},
        {"account": "bob", "role": "user"},
        "plan-upgrade",
    )
    loop = RootLoop(root, interval=0.01)
    assert loop.run_once() == 1
    receipt = mailbox.receipts()[0]
    assert receipt["status"] == "failed"
    assert receipt["detail"]["code"] == "forbidden"


def test_run_forever_once_drains_one_round(tmp_path):
    root, mailbox = make_root(tmp_path)
    submit(mailbox, "graph", "graph-list", {}, ADMIN, "plan-once")
    loop = RootLoop(root, interval=0.01, once=True)
    assert loop.run_forever() == 1
    assert mailbox.receipts()[0]["status"] == "ok"
