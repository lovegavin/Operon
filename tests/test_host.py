"""Synchronous execution of one plan (0.0.0 model D18).

These tests exercise :class:`operonsi.host.Host` directly: submit one envelope,
claim exactly that plan, run the shared handler and read the receipt.  The
handler is replaced by a stub so the tests describe the execution contract, not
one installer implementation.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest

from operonsi import module_cli, root_loop
from operonsi.accounts import Accounts
from operonsi.host import Host, HostError
from operonsi.root_modules import success


def make_root(tmp_path):
    root = tmp_path / "root"
    data = root / "data"
    archives = root / "archives"
    data.mkdir(parents=True)
    archives.mkdir(parents=True)
    accounts = Accounts(data, root / "secrets")
    token_path = root / "bootstrap.token"
    accounts.mint_bootstrap_token(token_path)
    accounts.bootstrap("admin", token_file=token_path)
    return root


def stub_handle(monkeypatch, status="succeeded"):
    calls = []

    def fake_handle(plan, ctx):
        calls.append((plan.get("plan_id"), ctx.get("module"), ctx.get("plan_type")))
        if status == "succeeded":
            return success(str(ctx.get("module")), str(ctx.get("plan_type")), stdout="stub")
        return {"status": "failed", "module": str(ctx.get("module")), "kind": "", "code": "stub_failed"}

    monkeypatch.setattr(root_loop, "handle", fake_handle)
    return calls


def actor():
    return {"account": "admin", "role": "admin"}


def test_submit_and_run_executes_and_writes_receipt(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    calls = stub_handle(monkeypatch)
    host = Host(root)

    envelope, status, receipt = host.submit_and_run(
        "library-installer",
        "1",
        "library-install",
        {"tree": "demo"},
        actor=actor(),
    )

    assert status == "ok"
    assert receipt is not None
    assert receipt["plan_id"] == envelope["plan_id"]
    assert receipt["status"] == "ok"
    assert calls == [(envelope["plan_id"], "library-installer", "library-install")]
    assert host.mailbox.receipt(receipt["id"]) is not None


def test_submit_and_run_reports_a_failed_handler(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    stub_handle(monkeypatch, status="failed")
    host = Host(root)

    envelope, status, receipt = host.submit_and_run(
        "library-installer",
        "1",
        "library-install",
        {"tree": "demo"},
        actor=actor(),
    )

    assert status == "failed"
    assert receipt["status"] == "failed"
    assert receipt["plan_id"] == envelope["plan_id"]


def test_claim_can_select_one_exact_plan(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    stub_handle(monkeypatch)
    host = Host(root)

    first = host.submit(
        "library-installer", "1", "library-install", {"tree": "one"}, actor=actor()
    )
    second = host.submit(
        "library-installer", "1", "library-install", {"tree": "two"}, actor=actor()
    )

    claimed = host.mailbox.claim(
        "library-installer", "1", plan_id=second["plan_id"]
    )
    assert claimed is not None
    assert claimed["plan_id"] == second["plan_id"]
    assert claimed["payload"] == {"tree": "two"}

    leftover = host.mailbox.claim("library-installer", "1")
    assert leftover is not None
    assert leftover["plan_id"] == first["plan_id"]


def test_host_raises_when_another_executor_won_the_plan(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    stub_handle(monkeypatch)
    host = Host(root)

    # Another executor wins the race between submit and claim.
    monkeypatch.setattr(host.mailbox, "claim", lambda *args, **kwargs: None)

    with pytest.raises(HostError) as error:
        host.submit_and_run(
            "library-installer",
            "1",
            "library-install",
            {"tree": "demo"},
            actor=actor(),
        )
    assert error.value.code == "plan_not_claimed"


def test_module_command_line_runs_the_plan_synchronously(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    (root / "modules" / "demo" / "1").mkdir(parents=True)
    (root / "modules" / "demo" / "1" / "module.json").write_text(
        json.dumps(
            {
                "schema": "operonsi.module/1",
                "id": "demo",
                "version": "1",
                "protocol": 1,
                "summary": "Demo module.",
                "commands": [
                    {
                        "name": "run",
                        "summary": "Run the demo.",
                        "kind": "asset-query",
                        "file_flag": None,
                        "file_required": False,
                        "args": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    calls = stub_handle(monkeypatch)

    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = module_cli.dispatch(
            root,
            ["demo", "run"],
            session={"username": "admin", "role": "admin", "token": "t"},
        )

    assert code == 0, err.getvalue()
    summary = json.loads(out.getvalue())
    assert summary["status"] == "ok"
    assert summary["receipt"]["status"] == "ok"
    assert calls and calls[0][1] == "demo"


def test_module_command_line_reports_a_failed_plan_as_exit_one(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    (root / "modules" / "demo" / "1").mkdir(parents=True)
    (root / "modules" / "demo" / "1" / "module.json").write_text(
        json.dumps(
            {
                "schema": "operonsi.module/1",
                "id": "demo",
                "version": "1",
                "protocol": 1,
                "summary": "Demo module.",
                "commands": [
                    {
                        "name": "run",
                        "summary": "Run the demo.",
                        "kind": "asset-query",
                        "file_flag": None,
                        "file_required": False,
                        "args": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    stub_handle(monkeypatch, status="failed")

    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = module_cli.dispatch(
            root,
            ["demo", "run"],
            session={"username": "admin", "role": "admin", "token": "t"},
        )

    assert code == module_cli.EXIT_FAILED
    summary = json.loads(out.getvalue())
    assert summary["status"] == "failed"
