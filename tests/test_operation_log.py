"""Focused tests for the transportable operation log (operation-log/1)."""

from __future__ import annotations

import copy

import pytest

from operonsi import operation_log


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


@pytest.mark.parametrize("succeeded", [True, False])
def test_two_stored_histories_preserve_the_last_acknowledged_event(tmp_path, succeeded):
    origin = tmp_path / "a" / "data"
    target = tmp_path / "b" / "data"
    original = _event(_empty())
    receipt = original["receipt_id"]
    delegation = original["delegation_id"]
    operation_log.save_new(origin, original)
    sent = operation_log.append_event(origin, receipt, root_id="root-origin", account="alice",
                                      kind="initiator.preflight.succeeded")
    operation_log.accept_extension(target, sent, receipt_id=receipt, delegation_id=delegation)
    kinds = ["target.preflight.started"]
    if succeeded:
        kinds.extend(["target.preflight.succeeded", "target.progress", "target.result"])
    else:
        kinds.append("target.preflight.failed")
    for kind in kinds:
        operation_log.append_event(target, receipt, root_id="root-target", account="worker", kind=kind)
    reply = operation_log.load(target, receipt)
    assert [row["kind"] for row in reply["events"][2:]] == kinds
    assert operation_log.load(origin, receipt) == sent
    operation_log.accept_extension(origin, reply, receipt_id=receipt, delegation_id=delegation)
    if succeeded:
        final = operation_log.append_event(origin, receipt, root_id="root-origin", account="alice",
                                           kind="initiator.result_received")
        assert operation_log.require_extension(reply, final) == final
    else:
        final = reply
    assert {event["root_id"] for event in final["events"]} == {"root-origin", "root-target"}
    assert operation_log.load(origin, receipt) == final
    assert operation_log.load(target, receipt) == reply
    with pytest.raises(operation_log.OperationLogError) as replay:
        operation_log.accept_extension(origin, sent)
    assert replay.value.code == "operation_log_not_extension"
    assert operation_log.load(origin, receipt) == final


@pytest.mark.parametrize("field", ["origin_account", "origin_root_id", "capsule_id", "command", "delegation_id"])
def test_conflicting_history_never_replaces_persisted_log(tmp_path, field):
    original = _event(_empty())
    receipt = original["receipt_id"]
    operation_log.save_new(tmp_path, original)
    path = operation_log.path(tmp_path, receipt)
    before = path.read_bytes()
    # The second chain is internally valid but cannot belong to this history.
    changed = {**original, field: "different", "events": []}
    other = _event(_event(changed), "target.preflight.started", "root-target", "worker")
    with pytest.raises(operation_log.OperationLogError) as caught:
        operation_log.accept_extension(tmp_path, other, receipt_id=receipt,
                                       delegation_id=original["delegation_id"])
    expected = "operation_log_identity_mismatch" if field == "delegation_id" else "operation_log_metadata_mismatch"
    assert caught.value.code == expected
    assert path.read_bytes() == before
    assert operation_log.load(tmp_path, receipt) == original
