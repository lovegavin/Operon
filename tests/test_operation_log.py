"""Focused tests for the transportable operation log (operation-log/1)."""

from __future__ import annotations

import copy
import json

import pytest

from operon import operation_log
from operon.root_remote import RemoteError


def _empty(**overrides):
    fields = {
        "delegation_id": "delegation-test",
        "command": "run.start",
        "capsule_id": "cap-test",
        "origin_root_id": "root-origin",
        "origin_account": "alice",
    }
    fields.update(overrides)
    return operation_log.new_log(**fields)


def _event(log, kind="initiator.preflight.started", root="root-origin", account="alice"):
    return operation_log.append(
        log,
        root_id=root,
        account=account,
        kind=kind,
        detail={"check": kind},
    )


def test_append_is_pure_chained_and_validated():
    original = _empty()
    first = _event(original)
    assert original["events"] == []
    assert len(first["events"]) == 1
    assert first["events"][0]["seq"] == 1
    assert first["events"][0]["prev_sha256"] == "0" * 64
    assert operation_log.validate(first) is first

    second = _event(first, "initiator.preflight.succeeded")
    assert len(first["events"]) == 1
    assert len(second["events"]) == 2
    assert second["events"][1]["prev_sha256"] == first["events"][0]["sha256"]
    assert second["events"][1]["seq"] == 2
    assert operation_log.validate(second) is second


def test_validate_rejects_tampering_of_recorded_events():
    log = _event(_empty())
    tampered = copy.deepcopy(log)
    tampered["events"][0]["detail"]["check"] = "changed"
    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.validate(tampered)
    assert failed.value.code == "operation_log_invalid"

    malformed = copy.deepcopy(log)
    malformed["events"][0]["seq"] = 2
    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.validate(malformed)
    assert failed.value.code == "operation_log_invalid"


def test_require_extension_allows_only_strict_growth_of_same_identity():
    original = _empty()
    first = _event(original)
    second = _event(first, "initiator.preflight.succeeded")
    assert operation_log.require_extension(first, second) is second
    assert operation_log.merge(first, second) is second
    assert operation_log.require_extension(first, first, strict=False) is first

    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.require_extension(first, first)
    assert failed.value.code == "operation_log_not_extension"

    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.require_extension(second, first)
    assert failed.value.code == "operation_log_not_extension"

    foreign = _empty(delegation_id="delegation-other")
    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.require_extension(original, foreign)
    assert failed.value.code == "operation_log_identity_mismatch"

    changed_header = copy.deepcopy(original)
    changed_header["origin_account"] = "mallory"
    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.require_extension(original, changed_header)
    assert failed.value.code == "operation_log_metadata_mismatch"


def test_store_accepts_extensions_and_first_sighting_without_silent_replacement(tmp_path):
    data = tmp_path / "data"
    original = _empty()
    receipt_id = original["receipt_id"]
    operation_log.save_new(data, original)
    assert operation_log.load(data, receipt_id) == original
    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.save_new(data, original)
    assert failed.value.code == "operation_log_exists"

    appended = operation_log.append_event(
        data,
        receipt_id,
        root_id="root-origin",
        account="alice",
        kind="initiator.preflight.started",
        detail={"check": "store"},
    )
    assert operation_log.load(data, receipt_id) == appended

    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.accept_extension(data, appended)
    assert failed.value.code == "operation_log_not_extension"

    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.accept_extension(data, appended, receipt_id=_empty()["receipt_id"])
    assert failed.value.code == "operation_log_identity_mismatch"

    changed_header = copy.deepcopy(original)
    changed_header["capsule_id"] = "cap-other"
    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.accept_extension(data, changed_header)
    assert failed.value.code == "operation_log_metadata_mismatch"

    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.append_event(data, "rcp1_" + "0" * 32, root_id="r", account="a", kind="x")
    assert failed.value.code == "operation_log_not_found"
    with pytest.raises(operation_log.OperationLogError) as failed:
        operation_log.load(data, "../escape")
    assert failed.value.code == "operation_log_invalid"

    fresh = _empty()
    operation_log.accept_extension(data, fresh)
    assert operation_log.load(data, fresh["receipt_id"]) == fresh


def _pair_with_capsule(tmp_path, *, target_installed):
    """Build real root A and B; install target library/slot only when requested."""

    from tests.test_run_service import _capsule, _env
    from tests.test_root_remote import (
        adapter_for,
        bootstrap,
        invoke,
        login,
        loopback_exec,
        remote_login,
    )

    client = tmp_path / "a"
    server = tmp_path / "b"
    client_password = bootstrap(client)
    assert login(client, client_password).code == 0
    server_password = bootstrap(server)
    client_env = _env(client)
    if target_installed:
        _env(server)
    capsule_id = _capsule(client, client_env)
    added = invoke(
        client,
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
    signed_in = remote_login(client, "b", server_password)
    assert signed_in.code == 0, signed_in.err
    return client, server, capsule_id, adapter_for(client), adapter_for(server)


def _error_payload(result):
    text = (result.err or result.out).strip()
    assert text, f"no error output; code={result.code}"
    return json.loads(text)["error"]


def test_remote_run_success_shares_one_extended_log_and_persists_it(tmp_path):
    from tests.test_root_remote import invoke

    client, server, capsule_id, client_adapter, server_adapter = _pair_with_capsule(
        tmp_path, target_installed=True
    )
    result = invoke(
        client,
        ["--json", "remote", "run", "b", "--capsule", capsule_id],
    )
    assert result.code == 0, (result.out, result.err)
    completed = result.json()
    log = completed["operation_log"]
    assert operation_log.validate(log) is log
    assert log["command"] == "run.start"
    assert log["origin_root_id"] == client_adapter.local_root_id()
    assert log["delegation_id"]
    assert log["receipt_id"].startswith("rcp1_")

    kinds = [event["kind"] for event in log["events"]]
    assert kinds[0] == "initiator.preflight.started"
    assert kinds.count("target.preflight.failed") == 0
    assert "initiator.preflight.succeeded" in kinds
    assert "target.preflight.started" in kinds
    assert "target.preflight.succeeded" in kinds
    assert "target.progress" in kinds
    assert "target.result" in kinds
    assert "initiator.result_received" in kinds
    assert {event["root_id"] for event in log["events"]} == {
        client_adapter.local_root_id(),
        server_adapter.local_root_id(),
    }
    assert completed.get("receipt_id")
    assert completed["receipt_id"] != log["receipt_id"]
    assert completed["run_id"]
    assert completed["local_sync"]["synced"] is False

    persisted = operation_log.load(client_adapter.data_root, log["receipt_id"])
    assert persisted == log
    remote_log = operation_log.load(server_adapter.data_root, log["receipt_id"])
    assert remote_log is not None
    assert operation_log.require_extension(remote_log, log) is log
    assert remote_log["events"][-1]["kind"] == "target.result"

    from operon.root_remote import RemoteAdapter

    status = RemoteAdapter(client, client / "data", actor="admin").execute_named(
        "b", "task.progress", {"kind": "capsule-run"}
    )
    assert status["task"]["state"] == "succeeded"
    assert status["operation_log"] == remote_log


def test_remote_run_failure_returns_same_log_in_error_details(tmp_path):
    from tests.test_root_remote import invoke

    client, server, capsule_id, client_adapter, server_adapter = _pair_with_capsule(
        tmp_path, target_installed=False
    )
    result = invoke(
        client,
        ["--json", "remote", "run", "b", "--capsule", capsule_id],
    )
    assert result.code != 0
    error = _error_payload(result)
    assert error["code"] == "slot_not_installed", error
    details = error["details"]
    log = details["operation_log"]
    assert operation_log.validate(log) is log
    kinds = [event["kind"] for event in log["events"]]
    assert "initiator.preflight.started" in kinds
    assert "target.preflight.started" in kinds
    assert "target.preflight.failed" in kinds
    assert "target.preflight.succeeded" not in kinds
    assert "target.result" not in kinds
    assert {event["root_id"] for event in log["events"]} == {
        client_adapter.local_root_id(),
        server_adapter.local_root_id(),
    }
    assert operation_log.load(client_adapter.data_root, log["receipt_id"]) == log
    assert operation_log.load(server_adapter.data_root, log["receipt_id"]) == log



def test_target_rejects_foreign_origin_before_saving_its_log(tmp_path):
    """The target must verify the origin before accepting (and storing) a log."""

    from operon.capsules.build import load_capsule

    client, server, capsule_id, client_adapter, server_adapter = _pair_with_capsule(
        tmp_path, target_installed=True
    )
    document = load_capsule(client / "data", capsule_id)["document"]
    origin_root = client_adapter.local_root_id()
    cases = [
        {"origin_account": "somebody-else", "origin_root_id": origin_root},
        {"origin_account": "admin", "origin_root_id": "root:" + "0" * 32},
    ]
    for index, fields in enumerate(cases):
        foreign = operation_log.new_log(
            delegation_id=f"deleg_foreign_origin_{index}",
            command="run.start",
            capsule_id=capsule_id,
            **fields,
        )
        from operon.root_remote import RemoteAdapter

        submitting = RemoteAdapter(client, client / "data", actor="admin")
        with pytest.raises(RemoteError) as caught:
            submitting.execute_named(
                "b",
                "run.start",
                {
                    "capsule": capsule_id,
                    "capsule_document": document,
                    "_initiator_root_id": origin_root,
                    "_delegation_id": foreign["delegation_id"],
                    "operation_log": foreign,
                },
            )
        assert caught.value.code == "operation_log_identity_mismatch"
        assert operation_log.load(
            server_adapter.data_root, foreign["receipt_id"]
        ) is None


def test_target_rejects_log_for_different_capsule_before_saving(tmp_path):
    """A caller-supplied log cannot name a different capsule than the run."""

    from operon.capsules.build import load_capsule
    from operon.root_remote import RemoteAdapter

    client, server, capsule_id, client_adapter, server_adapter = _pair_with_capsule(
        tmp_path, target_installed=True
    )
    document = load_capsule(client / "data", capsule_id)["document"]
    origin_root = client_adapter.local_root_id()
    mismatched = operation_log.new_log(
        delegation_id="deleg_wrong_capsule",
        command="run.start",
        capsule_id="cap_this_is_not_the_running_capsule",
        origin_account="admin",
        origin_root_id=origin_root,
    )
    submitting = RemoteAdapter(client, client / "data", actor="admin")
    with pytest.raises(RemoteError) as caught:
        submitting.execute_named(
            "b",
            "run.start",
            {
                "capsule": capsule_id,
                "capsule_document": document,
                "_initiator_root_id": origin_root,
                "_delegation_id": mismatched["delegation_id"],
                "operation_log": mismatched,
            },
        )
    assert caught.value.code == "operation_log_identity_mismatch"
    assert operation_log.load(server_adapter.data_root, mismatched["receipt_id"]) is None
