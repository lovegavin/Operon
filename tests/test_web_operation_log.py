"""Studio receipt views expose the transportable operation log (read projection)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from operon import operation_log
from operon.accounts import Accounts
from operon.receipts import ReceiptStore
from src.web.v0 import create_app
from tests.test_run_service import _capsule, _env
from tests.test_root_remote import (
    bootstrap,
    invoke,
    login as cli_login,
    loopback_exec,
    remote_login,
)
from tests.test_web_tasks import _headers, _wait


def _studio_remote_pair(tmp_path):
    """A Studio-authenticated client root, a server root, and a local capsule."""

    root = tmp_path / "studio-client"
    server = tmp_path / "studio-server"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    client = TestClient(create_app(root))
    owner = _headers(client, "owner", "owner-pass-1")
    server_password = bootstrap(server)
    assert cli_login(root, "owner-pass-1", user="owner").code == 0
    client_env = _env(root)
    capsule_id = _capsule(root, client_env)
    added = invoke(
        root,
        [
            "--json",
            "remote",
            "add",
            "--name",
            "b",
            "--channel",
            "loopback",
            "--exec",
            loopback_exec(server),
            "--account",
            "admin",
        ],
    )
    assert added.code == 0, added.err
    signed_in = remote_login(root, "b", server_password)
    assert signed_in.code == 0, signed_in.err
    return client, owner, root, server, capsule_id


def _submit_remote_run(client, owner, capsule_id, timeout=45):
    submitted = client.post(
        "/api/tasks",
        headers=owner,
        json={
            "command": "remote.run",
            "args": {"name": "b", "capsule": capsule_id},
        },
    )
    assert submitted.status_code == 200, submitted.text
    return _wait(client, owner, submitted.json()["task"]["task_id"], timeout=timeout)


def test_studio_remote_run_receipt_projects_operation_log_on_failure_and_success(tmp_path):
    client, owner, root, server, capsule_id = _studio_remote_pair(tmp_path)

    # The target is initially empty: the remote preflight fails, but the real
    # command receipt and its operation log must already be readable in Studio.
    failed = _submit_remote_run(client, owner, capsule_id)
    assert failed["state"] == "failed", failed
    assert failed["error"]["code"] == "slot_not_installed", failed["error"]
    assert failed["receipt_id"].startswith("rcp1_")
    failed_detail = client.get(
        f"/api/receipts/{failed['receipt_id']}", headers=owner
    )
    assert failed_detail.status_code == 200, failed_detail.text
    failed_view = failed_detail.json()
    failed_log = failed_view.get("operation_log")
    assert failed_log is not None
    operation_log.validate(failed_log)
    failed_kinds = [event["kind"] for event in failed_log["events"]]
    assert "initiator.preflight.started" in failed_kinds
    assert "target.preflight.started" in failed_kinds
    assert "target.preflight.failed" in failed_kinds
    assert "target.preflight.succeeded" not in failed_kinds
    assert failed["error"]["detail"]["operation_log"] == failed_log

    # A sealed ReceiptStore record stays immutable; the operation log is a
    # read-time projection, exactly like task/result in the existing UI.
    persisted = ReceiptStore(root / "data").get(failed["receipt_id"])
    assert persisted["receipt_id"] == failed["receipt_id"]
    assert "operation_log" not in persisted
    assert "task" not in persisted

    # Install a real target environment and submit the same local capsule again.
    # Success is written through the same task/receipt route and shows the
    # shared, extended log rather than a second synthetic log.
    _env(server)
    completed = _submit_remote_run(client, owner, capsule_id)
    assert completed["state"] == "succeeded", completed
    assert completed["receipt_id"].startswith("rcp1_")
    success_detail = client.get(
        f"/api/receipts/{completed['receipt_id']}", headers=owner
    )
    assert success_detail.status_code == 200, success_detail.text
    success_view = success_detail.json()
    success_log = success_view.get("operation_log")
    assert success_log is not None
    operation_log.validate(success_log)
    success_kinds = [event["kind"] for event in success_log["events"]]
    assert "target.preflight.succeeded" in success_kinds
    assert "target.progress" in success_kinds
    assert "target.result" in success_kinds
    assert "initiator.result_received" in success_kinds
    assert success_log == completed["result"]["operation_log"]
    assert success_log["receipt_id"] != completed["receipt_id"]
    assert "operation_log" not in ReceiptStore(root / "data").get(completed["receipt_id"])
