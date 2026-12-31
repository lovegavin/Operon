"""Local file links only carry verified sources per docs/protocol/asset-plan.md."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from operonsi.assets import AssetError, local_files, resolver
from test_frozen_file_assets import _FILENAME, _plan, _SHA, lookup_files, sample


def test_current_file_links_do_not_produce_or_parse_alternate_plan_formats(sample, monkeypatch):
    def unused(*args, **kwargs):
        pytest.fail("linking selected bytes went through the retired asset resolver")

    for function in ("finalize_plan", "validate_resolved", "plan_id", "content_sha256"):
        monkeypatch.setattr(resolver, function, unused, raising=False)
    workspace, capsule, requirements, source = sample
    binding = _plan(sample)
    assert set(binding) == {"created_by", "requirements", "entries", "capsule_id"}
    assert binding["capsule_id"] == capsule
    assert binding["requirements"] == requirements["requirements"]
    assert not (workspace.data / "assets").exists()
    before = json.dumps(binding)
    row, = local_files.link(workspace.data, "alice", requirements, binding)
    assert json.dumps(binding) == before
    assert row["sha256"] == _SHA and (workspace.data / "assets/blobs" / _SHA).samefile(source)
    assert not list((workspace.data / "assets").glob("**/*plan*.json"))


@pytest.mark.parametrize("change", ["empty", "legacy", "duplicate", "alias", "owner", "requirement", "missing",
                                     "source", "mapping", "record", "bad_name", "malformed",
                                     "capsule", "generation"])
def test_link_rechecks_the_exact_source_and_requirements_without_storing_a_plan(sample, change):
    workspace, _, requirements, source = sample
    original = deepcopy(requirements)
    binding = _plan(sample)
    if change == "empty":
        binding = None
    elif change == "legacy":
        binding.update(schema="asset-plan/1", plan_id="asp1_" + "0" * 32)
    elif change == "duplicate":
        binding["entries"].append(binding["entries"][0])
    elif change == "alias":
        binding["entries"][0]["sources"][0]["path"] += ".other"
    elif change == "owner":
        binding["created_by"]["username"] = "another"
    elif change == "requirement":
        requirements["requirements"][0]["selector"]["min_bytes"] = 0
    elif change == "missing":
        binding["entries"].clear()
    elif change == "source":
        source.write_bytes(source.read_bytes().replace(b"North", b"South"))
    elif change == "mapping":
        binding["created_by"] = []
    elif change == "record":
        binding["entries"] = [None]
    elif change == "capsule":
        binding["capsule_id"] = "draft"
    elif change == "generation":
        binding["created_by"]["account_created_at"] = False
    elif change == "bad_name":
        binding["entries"][0]["requirement_id"] = []
    else:
        binding["entries"][0]["path"] = 123
    with pytest.raises(AssetError):
        local_files.link(workspace.data, "alice", requirements, binding)
    assert not (workspace.data / "assets").exists()
    if change == "requirement":
        assert binding.get("requirements") == original["requirements"]


def test_local_binding_uses_the_same_workspace_with_a_relative_data_root(sample, monkeypatch):
    workspace, capsule, requirements, source = sample
    monkeypatch.chdir(workspace.data.parent)
    relative = Path(workspace.data.name)
    binding = local_files.link_plan(relative, "alice", requirements, {_SHA: _FILENAME}, capsule_id=capsule)
    assert binding == _plan(sample)
    row, = local_files.link(relative, "alice", requirements, binding)
    assert row["sha256"] == _SHA and (workspace.data / "assets/blobs" / _SHA).samefile(source)


@pytest.mark.parametrize("key,value", [("capsule_id", []), ("capsule_id", "cap_1"), ("created_at", 3),
                                       ("created_at", "")])
def test_local_binding_rejects_malformed_identity_before_source_access(sample, monkeypatch, key, value):
    workspace, _, requirements, _ = sample
    monkeypatch.setattr(local_files, "_local_entry", lambda *_: pytest.fail("unexpected file read"))
    with pytest.raises(AssetError) as error:
        local_files.link_plan(workspace.data, "alice", requirements, {_SHA: _FILENAME}, **{key: value})
    assert error.value.code == "asset_plan_invalid"
    assert not (workspace.data / "assets").exists()
