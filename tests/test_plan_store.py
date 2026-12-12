"""Plan store: content-addressed plans, multi-version coexistence, TTL and revoke."""

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from operon.plan_store import (
    MAX_PLAN_BYTES,
    PlanError,
    PlanStore,
    parse_plan_id,
    plan_sha256,
)

TREE = "tf-0123456789abcdef0123456789abcdef"
BASE = datetime(2026, 12, 11, 10, 0, 0, tzinfo=timezone.utc)


def store(root, *, now=None, ttl=None):
    clock = (lambda: now) if now is not None else None
    return PlanStore(root, default_ttl_seconds=ttl, clock=clock)


def publish(plans, payload, **kwargs):
    kwargs.setdefault("created_by", TREE)
    return plans.publish(TREE, "asset", payload, **kwargs)


# -- publish / paths ---------------------------------------------------------

def test_publish_writes_record_and_latest_pointer(tmp_path):
    plans = store(tmp_path)
    record = publish(plans, {"asset": "human/brca1"})
    digest = record["plan_sha256"]
    assert record["plan_id"] == f"{TREE}/asset/{digest[:16]}"
    assert record["tree_fp"] == TREE and record["scope"] == "asset"
    assert record["stale"] is False and record["revoked_at"] is None
    record_path = plans.record_path(TREE, "asset", digest)
    assert record_path.is_file()
    latest = json.loads(plans.latest_path(TREE, "asset").read_text(encoding="utf-8"))
    assert latest["plan_sha256"] == digest
    assert latest["plan_id"] == record["plan_id"]


def test_get_accepts_full_digest_prefix_and_default(tmp_path):
    plans = store(tmp_path)
    record = publish(plans, {"asset": "human/brca1"})
    digest = record["plan_sha256"]
    assert plans.get(TREE, "asset", digest)["plan_id"] == record["plan_id"]
    assert plans.get(TREE, "asset", digest[:16])["plan_id"] == record["plan_id"]
    assert plans.get(TREE, "asset")["plan_id"] == record["plan_id"]
    assert plans.latest(TREE, "asset")["plan_id"] == record["plan_id"]


def test_republishing_identical_content_is_idempotent(tmp_path):
    plans = store(tmp_path, now=BASE)
    first = publish(plans, {"asset": "a"})
    second = publish(plans, {"asset": "a"})
    assert second["plan_id"] == first["plan_id"]
    assert second["created_at"] == first["created_at"]
    assert len(plans.list(TREE, "asset")) == 1


def test_explicit_digest_must_match_the_payload(tmp_path):
    plans = store(tmp_path)
    with pytest.raises(PlanError) as caught:
        publish(plans, {"asset": "a"}, plan_sha256="f" * 64)
    assert caught.value.code == "plan_sha_mismatch"
    assert caught.value.details["provided"] == "f" * 64
    assert caught.value.details["computed"] == plan_sha256({"asset": "a"})


def test_identical_content_has_the_same_digest_regardless_of_key_order(tmp_path):
    assert plan_sha256({"a": 1, "b": [2, 3]}) == plan_sha256({"b": [2, 3], "a": 1})
    plans = store(tmp_path)
    publish(plans, {"a": 1, "b": 2})
    publish(plans, {"b": 2, "a": 1})
    assert len(plans.list(TREE, "asset")) == 1


# -- multiple versions -------------------------------------------------------

def test_versions_coexist_and_latest_points_at_the_newest(tmp_path):
    plans = store(tmp_path)
    first = publish(plans, {"asset": "a"})
    second = publish(plans, {"asset": "b"})
    assert first["plan_sha256"] != second["plan_sha256"]
    records = plans.list(TREE, "asset")
    assert {row["plan_sha256"] for row in records} == {first["plan_sha256"],
                                                       second["plan_sha256"]}
    assert plans.latest(TREE, "asset")["plan_sha256"] == second["plan_sha256"]
    assert plans.get(TREE, "asset", first["plan_sha256"])["plan_sha256"] == first["plan_sha256"]
    assert plans.get(TREE, "asset")["plan_sha256"] == second["plan_sha256"]


def test_latest_does_not_cross_scopes(tmp_path):
    plans = store(tmp_path)
    plans.publish(TREE, "asset", {"asset": "a"})
    plans.publish(TREE, "capsule-run", {"capsule": {"id": "c1"}})
    assert plans.latest(TREE, "asset")["scope"] == "asset"
    assert plans.latest(TREE, "capsule-run")["scope"] == "capsule-run"
    assert len(plans.list(TREE, "asset")) == 1


# -- revoke / expire ---------------------------------------------------------

def test_revoke_retires_one_version_and_moves_latest_back(tmp_path):
    plans = store(tmp_path)
    first = publish(plans, {"asset": "a"})
    second = publish(plans, {"asset": "b"})
    revoked = plans.revoke(TREE, "asset", second["plan_sha256"])
    assert revoked["revoked_at"]
    assert revoked["stale"] is True
    assert plans.latest(TREE, "asset")["plan_sha256"] == first["plan_sha256"]
    with pytest.raises(PlanError) as caught:
        plans.get(TREE, "asset", second["plan_sha256"])
    assert caught.value.code == "plan_not_found"
    kept = plans.get(TREE, "asset", second["plan_sha256"], include_stale=True)
    assert kept["revoked_at"]


def test_revoke_without_digest_retires_the_latest_version(tmp_path):
    plans = store(tmp_path)
    first = publish(plans, {"asset": "a"})
    publish(plans, {"asset": "b"})
    plans.revoke(TREE, "asset")
    assert plans.latest(TREE, "asset")["plan_sha256"] == first["plan_sha256"]


def test_expired_plans_are_stale_not_found(tmp_path):
    plans = store(tmp_path, now=BASE)
    record = publish(plans, {"asset": "a"}, ttl_seconds=60)
    future = BASE + timedelta(minutes=5)
    later = store(tmp_path, now=future)
    assert later.latest(TREE, "asset") is None
    with pytest.raises(PlanError) as caught:
        later.get(TREE, "asset", record["plan_sha256"])
    assert caught.value.code == "plan_stale"
    assert caught.value.details["plan_id"] == record["plan_id"]
    stale_view = later.get(TREE, "asset", record["plan_sha256"], include_stale=True)
    assert stale_view["stale"] is True


def test_expire_marks_and_lists_expired_plans(tmp_path):
    plans = store(tmp_path, now=BASE)
    first = publish(plans, {"asset": "a"}, ttl_seconds=60)
    second = publish(plans, {"asset": "b"}, ttl_seconds=3600)
    future = BASE + timedelta(minutes=5)
    expired = store(tmp_path, now=future).expire()
    assert expired == [first["plan_id"]]
    later = store(tmp_path, now=future)
    assert later.get(TREE, "asset", second["plan_sha256"])["stale"] is False
    assert later.get(TREE, "asset", first["plan_sha256"], include_stale=True)["stale"] is True


# -- limits and validation ---------------------------------------------------

def test_payload_over_the_limit_is_rejected(tmp_path):
    plans = store(tmp_path)
    with pytest.raises(PlanError) as caught:
        publish(plans, {"blob": "x" * MAX_PLAN_BYTES})
    assert caught.value.code == "plan_payload_too_large"
    assert caught.value.details["limit"] == MAX_PLAN_BYTES


def test_unknown_scope_and_escaping_components_are_rejected(tmp_path):
    plans = store(tmp_path)
    with pytest.raises(PlanError):
        plans.publish(TREE, "bogus", {})
    with pytest.raises(PlanError):
        plans.publish("../escape", "asset", {})
    with pytest.raises(PlanError):
        plans.publish(TREE, "asset", "not an object")


def test_plan_id_round_trip(tmp_path):
    digest = "a" * 64
    assert parse_plan_id(f"{TREE}/asset/{digest[:16]}") == (TREE, "asset", digest[:16])
    for bad in ("", "nope", f"{TREE}/asset", f"{TREE}/asset/xyz"):
        with pytest.raises(PlanError):
            parse_plan_id(bad)


def test_tree_is_known_tracks_published_records(tmp_path):
    plans = store(tmp_path)
    assert plans.tree_is_known(TREE) is False
    publish(plans, {"asset": "a"})
    assert plans.tree_is_known(TREE) is True
    assert TREE in plans.known_trees()


# -- concurrency -------------------------------------------------------------

def test_concurrent_publishers_keep_one_record_per_version(tmp_path):
    plans = store(tmp_path)
    errors = []

    def work(index):
        try:
            PlanStore(tmp_path).publish(TREE, "asset", {"index": index})
        except Exception as error:  # noqa: BLE001 - surface in the assertion below
            errors.append(error)

    threads = [threading.Thread(target=work, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    records = plans.list(TREE, "asset")
    assert len(records) == 8
    latest = plans.latest(TREE, "asset")
    assert latest["plan_sha256"] in {row["plan_sha256"] for row in records}
    assert json.loads(plans.latest_path(TREE, "asset").read_text(encoding="utf-8"))["plan_id"] == latest["plan_id"]
