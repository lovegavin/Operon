"""Operator-plan scaffolding, completeness and library union."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from operonsi.assets.errors import AssetError
from operonsi.assets.plan import (
    build_library_plan,
    finalize_plan,
    load_plan,
    scaffold_operator_plan,
    sync_operator_plans,
    verify_operator_plans,
    write_library_plan,
)


def _library(tmp_path: Path, operators=("acf", "ada_boost")):
    root = tmp_path / "library"
    seed = root / "seed"
    (seed / "src" / "steps").mkdir(parents=True)
    index = [
        {"id": name, "doc": f"src/steps/{name}.Step.md", "version": "1.0.0"}
        for name in operators
    ]
    (seed / "operator_index.json").write_text(json.dumps(index), encoding="utf-8")
    (seed / "operonsi").mkdir()
    (seed / "operonsi" / "environment_assignments.json").write_text(
        json.dumps({"operators": {operators[0]: "acf"}}), encoding="utf-8")
    (seed / "operonsi" / "environments.json").write_text(
        json.dumps({"environments": {"acf": {"python": "3.11", "requirements": ["numpy"],
                                             "weights": [{"path": "w.bin", "url": "https://x/w.bin"}]}}}),
        encoding="utf-8")
    return root


def test_sync_creates_declaration_plans_and_verifies(tmp_path):
    root = _library(tmp_path)
    result = sync_operator_plans(root)
    assert result["count"] == 2
    plan = load_plan(root / "seed" / "src" / "steps" / "acf.asset-plan.json")
    assert plan["source"]["operator"] == "acf"
    assert "environment" not in plan and "numpy" not in json.dumps(plan)
    assert len(plan["entries"]) == 1
    entry, = plan["entries"]
    assert entry["id"].startswith("weights-w-")
    assert entry["sources"] == [{"kind": "http", "url": "https://x/w.bin"}]
    report = verify_operator_plans(root)
    assert report == {"operators": 2, "missing": 0, "invalid": 0}


def test_scaffold_preserves_digest_size_and_mirrors_of_required_file(tmp_path):
    root = _library(tmp_path)
    catalog = root / "seed" / "operonsi" / "environments.json"
    metadata = json.loads(catalog.read_text())
    metadata["environments"]["acf"]["weights"][0].update(
        sha256="f" * 64, bytes=17, url=["https://a/w.bin", "https://b/w.bin"])
    catalog.write_text(json.dumps(metadata))
    path = scaffold_operator_plan(root, "acf", doc_path="src/steps/acf.Step.md")
    plan = load_plan(path)
    entry, = plan["entries"]
    assert entry["sha256"] == "f" * 64
    assert entry["size"] == plan["bytes_total"] == 17
    assert [s["url"] for s in entry["sources"]] == ["https://a/w.bin", "https://b/w.bin"]
    assert "environment" not in plan
    assert sync_operator_plans(root)["updated"] == []


def test_missing_plan_fails_verification(tmp_path):
    root = _library(tmp_path)
    sync_operator_plans(root)
    (root / "seed" / "src" / "steps" / "ada_boost.asset-plan.json").unlink()
    with pytest.raises(AssetError) as caught:
        verify_operator_plans(root)
    assert caught.value.code == "asset_plan_incomplete"


def test_union_records_only_operator_asset_references(tmp_path):
    root = _library(tmp_path)
    sync_operator_plans(root)
    union = write_library_plan(root)
    document = json.loads((root / "asset-plan.json").read_text(encoding="utf-8"))
    assert document["source"]["type"] == "library"
    assert set(document["operators"]) == {"acf", "ada_boost"}
    assert "environments" not in document and "python" not in json.dumps(document)
    entry, = document["entries"]
    assert document["operators"] == {"acf": [entry["id"] + "@any@1.0.0"], "ada_boost": []}
    assert union["plan_id"] == document["plan_id"]


def test_conflicting_asset_declarations_fail_build(tmp_path):
    root = _library(tmp_path, operators=("a", "b"))
    seed = root / "seed" / "src" / "steps"
    for name, sha in (("a", "1" * 64), ("b", "2" * 64)):
        plan = {
            "schema": "asset-plan",
            "source": {"type": "operator", "operator": name, "version": "1.0.0"},
            "platform": "any",
            "manifest": None,
            "entries": [{"id": "shared", "version": "1.0.0", "kind": "dependency-set", "platform": "any",
                         "sha256": sha, "size": 10, "unpack": "zip",
                         "urls": [{"url": "https://x/shared.zip", "sha256": sha, "size": 10}]}],
            "bytes_total": 10,
        }
        (seed / f"{name}.asset-plan.json").write_text(
            json.dumps(finalize_plan(plan)), encoding="utf-8")
    with pytest.raises(AssetError) as caught:
        build_library_plan(root)
    assert caught.value.code == "asset_plan_conflict"
