"""Read-only historical pool inventory. See docs/protocol/asset-plan.md."""

from datetime import timedelta
import json

import pytest

from operonsi.plan_store import MAX_PLAN_BYTES, PlanError, PlanStore, parse_plan_id, plan_sha256
from pool_history import BASE, history, snapshot

TREE = "tf-0123456789abcdef0123456789abcdef"


def test_read_identical_pinned_records_without_exposing_private_metadata(tmp_path):
    payload = {"b": [2, 3], "a": 1}
    item = history(tmp_path, TREE, "asset", payload)
    digest = item["plan_sha256"]
    assert plan_sha256({"a": 1, "b": [2, 3]}) == digest
    assert parse_plan_id(item["plan_id"]) == (TREE, "asset", digest[:16])
    plans = PlanStore(tmp_path)
    before = snapshot(tmp_path)
    record = plans.get(TREE, "asset", digest)
    assert record == plans.get(TREE, "asset", digest[:16]) == plans.get(TREE, "asset")
    assert record == plans.latest(TREE, "asset") == plans.list()[0]
    assert record == {"plan_id": item["plan_id"], "plan_sha256": digest, "tree_fp": TREE,
                      "scope": "asset", "stale": False, "revoked": False, "latest": True,
                      "created_at": BASE.isoformat(), "expires_at": None}
    with pytest.raises(PlanError, match="unavailable"):
        plans.get(TREE, "asset", digest[:16] + "0" * 48)
    assert snapshot(tmp_path) == before


def test_no_historical_write_surface_even_with_valid_content(tmp_path):
    plans = PlanStore(tmp_path)
    history(tmp_path, TREE, "asset", {"asset": "old"})
    before = snapshot(tmp_path)
    for name in ("publish", "revoke", "expire", "_repair_latest", "_point_latest", "_write", "_write_json"):
        assert not hasattr(plans, name)
    assert snapshot(tmp_path) == before


def test_separate_scope_and_stale_filter_without_rolling_back_latest(tmp_path):
    plans = PlanStore(tmp_path, clock=lambda: BASE + timedelta(days=1))
    first = history(tmp_path, TREE, "asset", {"asset": "first"})
    second = history(tmp_path, TREE, "asset", {"asset": "second"},
                     created=BASE + timedelta(seconds=1), expires=BASE + timedelta(seconds=2))
    third = history(tmp_path, TREE, "capsule-run", {"interpreter": "sensitive"}, revoked=BASE)
    before = snapshot(tmp_path)
    assert [item["plan_id"] for item in plans.list()] == [first["plan_id"]]
    assert plans.latest(TREE, "asset") is None and plans.latest(TREE, "capsule-run") is None
    pinned = plans.list(TREE, "asset", include_stale=True)
    assert [item["plan_id"] for item in pinned] == [second["plan_id"], first["plan_id"]]
    assert pinned[0]["latest"] and not pinned[1]["latest"]
    for item, code in [(second, "plan_stale"), (third, "plan_not_found")]:
        with pytest.raises(PlanError) as caught:
            plans.get(TREE, item["scope"], item["plan_sha256"])
        assert caught.value.code == code
        stale = plans.latest(TREE, item["scope"], include_stale=True)
        assert stale["stale"] and stale["revoked"] == bool(item["revoked_at"])
        assert stale == plans.get(TREE, item["scope"], item["plan_sha256"], include_stale=True)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("dangling", [True, False])
def test_reading_missing_or_dangling_pointers_never_selects_another_record(tmp_path, dangling):
    plans = PlanStore(tmp_path)
    original = history(tmp_path, TREE, "asset", {"asset": "original"}, latest=False)
    if dangling:
        deleted = history(tmp_path, TREE, "asset", {"asset": "deleted"})
        plans.record_path(TREE, "asset", deleted["plan_sha256"]).unlink()
    before = snapshot(tmp_path)
    assert plans.latest(TREE, "asset") is None
    assert plans.list() == [plans.get(TREE, "asset", original["plan_sha256"])]
    assert not plans.list()[0]["latest"]
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("field,value", [
    ("created_at", "sensitive"), ("expires_at", False), ("revoked_at", ""),
    ("notes", {}), ("created_by", 1), ("schema", "plan/2"), ("protocol", "other"),
    ("tree_fp", "other"), ("scope", "capsule-run"), ("plan_id", "other"),
    ("plan_sha256", "0" * 64), ("payload", {"asset": "other"}), ("payload", []),
    ("missing", None), ("large", None),
])
def test_damaged_records_cannot_be_read_or_listed(tmp_path, field, value):
    plans = PlanStore(tmp_path)
    body = {"asset": "sample"} if field != "large" else {"data": "a" * MAX_PLAN_BYTES}
    item = history(tmp_path, TREE, "asset", body)
    digest = item["plan_sha256"]
    path = plans.record_path(TREE, "asset", digest)
    if field == "missing":
        del item["revoked_at"]
    elif field != "large":
        item[field] = value
    path.write_text(json.dumps(item), encoding="utf-8")
    before = snapshot(tmp_path)
    for fn, args in [(plans.get, (TREE, "asset", digest)), (plans.list, ()), (plans.latest, (TREE, "asset"))]:
        with pytest.raises(PlanError) as caught:
            fn(*args, include_stale=True)
        assert caught.value.code == "plan_invalid" and "sensitive" not in str(caught.value.as_dict())
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("component", ["record", "pointer"])
@pytest.mark.parametrize("raw", [b'[]', b'{}', b'\xff', b'{', b'{"a":NaN}', b'{"a":1e999}', b'duplicate'])
def test_invalid_and_duplicate_json_never_triggers_repair(tmp_path, component, raw):
    plans = PlanStore(tmp_path)
    item = history(tmp_path, TREE, "asset", {"id": "sample"})
    target = (plans.latest_path(TREE, "asset") if component == "pointer"
              else plans.record_path(TREE, "asset", item["plan_sha256"]))
    if raw == b'duplicate':
        raw = b'{"tree_fp":"sensitive",' + target.read_bytes()[1:]
    target.write_bytes(raw)
    before = snapshot(tmp_path)
    with pytest.raises(PlanError, match="Invalid"):
        plans.latest(TREE, "asset")
    with pytest.raises(PlanError, match="Invalid"):
        plans.list()
    assert snapshot(tmp_path) == before


def test_malformed_identity_is_not_normalized_and_missing_history_stays_missing(tmp_path):
    plans = PlanStore(tmp_path / "missing")
    assert plans.list() == [] and plans.latest(TREE, "asset") is None
    prefix = "a" * 16
    for tree, scope, digest in [("../escape", "asset", prefix), ("a.", "asset", prefix),
                                (TREE, "other", prefix), (TREE, "asset", "a" * 17),
                                (TREE, "asset", "../escape"), (TREE, "asset", prefix + "\n"),
                                (TREE, "asset", prefix.upper()), (" x", "asset", prefix)]:
        with pytest.raises(PlanError):
            parse_plan_id(f"{tree}/{scope}/{digest}")
        with pytest.raises(PlanError):
            plans.get(tree, scope, digest)
    for bad in ("", "a", None, TREE + "/asset", [], 123):
        with pytest.raises(PlanError):
            parse_plan_id(bad)
    assert not list(tmp_path.iterdir())
