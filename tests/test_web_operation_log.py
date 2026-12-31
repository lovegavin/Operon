"""Studio reads stored operation logs without resubmitting historical commands."""

import pytest

from operonsi import command_tasks, operation_log
from operonsi.receipts import ReceiptStore
from test_web_tasks import _client_and_accounts, _headers


@pytest.mark.parametrize("state,source", [
    ("failed", "error"), ("succeeded", "result"), ("succeeded", "snapshot"),
])
def test_studio_projects_saved_history_without_mutating_the_receipt(tmp_path, state, source):
    client, _ = _client_and_accounts(tmp_path)
    data = tmp_path / "data"
    task = command_tasks.create(data, command="remote.run", kind="capsule-run", target="b", account="owner")
    task_id = task["task_id"]
    sent = operation_log.create_log(data, delegation_id="deleg-1", command="run.start",
                                    capsule_id="cap-test", origin_root_id="root-A", origin_account="owner")
    log_id = sent["receipt_id"]
    sent = operation_log.append_event(data, log_id, root_id="root-A", account="owner",
                                      kind="initiator.preflight.started")
    target = tmp_path / "b" / "data"
    operation_log.accept_extension(target, sent)
    kinds = ["target.preflight.started"]
    if state == "succeeded":
        kinds.extend(["target.preflight.succeeded", "target.progress", "target.result"])
    else:
        kinds.append("target.preflight.failed")
    for kind in kinds:
        operation_log.append_event(target, log_id, root_id="root-B", account="worker", kind=kind)
    final = operation_log.accept_extension(data, operation_log.load(target, log_id))
    if state == "succeeded":
        final = operation_log.append_event(data, log_id, root_id="root-A", account="owner",
                                           kind="initiator.result_received")
    sealed = ReceiptStore(data).write(command=task["command"], target="local", state=state,
                                      executor={"account": "owner"}, extra={"task_id": task_id})
    receipt = sealed["receipt_id"]
    assert receipt != log_id
    if source == "error":
        fields = {"error": {"code": "preflight_failed", "detail": {"operation_log": final}}}
    elif source == "result":
        fields = {"result": {"operation_log": final}}
    else:
        fields = {"operation_log": final}
    saved = command_tasks.update(data, task_id, state=state, receipt_id=receipt,
                                 progress={"state": state, "steps": []}, **fields)
    with client:
        owner = _headers(client, "owner", "owner-pass-1")
        viewer = _headers(client, "viewer", "viewer-pass-1")
        for address in (receipt, "live:" + task_id):
            url = "/api/receipts/" + address
            denied = client.get(url, headers=viewer)
            assert denied.status_code == 404 and log_id not in denied.text
            response = client.get(url, headers=owner)
            assert response.status_code == 200, response.text
            document = response.json()
            assert document["receipt_id"] == receipt and document["state"] == state
            assert document["task_id"] == task_id
            assert operation_log.validate(document["operation_log"]) == final
            assert [event["kind"] for event in final["events"][1:1 + len(kinds)]] == kinds
    assert operation_log.load(data, log_id) == final
    assert command_tasks.read(data, task_id) == saved
    assert ReceiptStore(data).get(receipt) == sealed
    assert "operation_log" not in sealed and "task" not in sealed
