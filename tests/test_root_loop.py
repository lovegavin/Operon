"""Tests for the root interpreter loop and its mailbox round trip."""

from __future__ import annotations

import hashlib

from operon.accounts import Accounts
from operon.mailbox import Mailbox
from operon.root_loop import RootLoop

GRAPH = {
    "graph_id": "g1",
    "nodes": [],
    "edges": [],
    "slot_version": "1.0",
    "asset_plan": {},
}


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
    submit(mailbox, "graph", "graph", {"kind": "save", "graph": GRAPH}, ADMIN, "plan-graph")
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
    assert stored, "graph save did not write a revision file"

    console = mailbox.console_path("admin", "graph", "1", "plan-graph")
    assert console.is_file()
    text = console.read_text(encoding="utf-8")
    assert "graph saved:" in text
    assert receipt["console_sha256"] == hashlib.sha256(console.read_bytes()).hexdigest()


def test_unknown_module_finishes_failed(tmp_path):
    root, mailbox = make_root(tmp_path)
    submit(
        mailbox,
        "no-such-module",
        "graph",
        {"kind": "save", "graph": GRAPH},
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
        "graph",
        {"kind": "save", "graph": GRAPH},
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
        "graph",
        {"kind": "save", "graph": GRAPH},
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
        "graph",
        "graph",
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
    submit(mailbox, "graph", "graph", {"kind": "save", "graph": GRAPH}, ADMIN, "plan-once")
    loop = RootLoop(root, interval=0.01, once=True)
    assert loop.run_forever() == 1
    assert mailbox.receipts()[0]["status"] == "ok"
