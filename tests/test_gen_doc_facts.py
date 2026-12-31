"""Tests for the generated library facts page (design D38 / R43)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gen_doc_facts.py"


def _module():
    spec = importlib.util.spec_from_file_location("gen_doc_facts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _seed(root: Path) -> Path:
    seed = root / "seed"
    (seed / "operonsi").mkdir(parents=True)
    (seed / "routes" / "alpha").mkdir(parents=True)
    (seed / "routes" / "beta").mkdir()
    (seed / "operator_index.json").write_text(json.dumps([{"id": "a"}, {"id": "b"}]), encoding="utf-8")
    (seed / "reader_index.json").write_text(json.dumps([{"id": "r"}]), encoding="utf-8")
    (seed / "operonsi" / "builtin_packages.json").write_text(json.dumps({
        "packages": [
            {"name": "core", "descriptors": [{"id": "a"}]},
            {"name": "extra", "descriptors": [{"id": "b"}, {"id": "r"}]},
        ]
    }), encoding="utf-8")
    (seed / "operonsi" / "environments.json").write_text(json.dumps({
        "environments": {
            "core": {"resources": ["python", "numpy"]},
            "extra": {"resources": ["numpy", "scanpy"]},
        }
    }), encoding="utf-8")
    (seed / "operonsi" / "environment_assignments.json").write_text(json.dumps({
        "operators": {"a": "core", "b": "extra", "r": "core"}
    }), encoding="utf-8")
    (seed / "asset-plan.json").write_text(json.dumps({
        "entries": [{"id": "one"}], "operators": {"a": [], "b": []}
    }), encoding="utf-8")
    return seed


def test_collect_and_render_synthetic_seed(tmp_path):
    module = _module()
    facts = module.collect(_seed(tmp_path))
    assert facts == {
        "operators": 2,
        "descriptors": 3,
        "readers": 1,
        "environments": 2,
        "resources": 3,
        "packages": 2,
        "route_directories": 2,
        "asset_plan_entries": 1,
        "asset_plan_operators": 2,
        "environment_assignments": 3,
    }
    text = module.render(facts)
    assert "| 算子 (Operator) | 2 |" in text
    assert "| Descriptor (算子 + Reader) | 3 |" in text
    assert "operonsi.doc-facts/1" in text


def test_generator_is_idempotent_and_check_detects_staleness(tmp_path):
    module = _module()
    seed = _seed(tmp_path)
    output = seed / "generated" / "counts.md"

    assert module.main(["--seed", str(seed)]) == 0
    first = output.read_text(encoding="utf-8")
    assert module.main(["--seed", str(seed)]) == 0
    assert output.read_text(encoding="utf-8") == first
    assert module.main(["--seed", str(seed), "--check"]) == 0

    (seed / "operator_index.json").write_text(json.dumps([{"id": "a"}, {"id": "b"}, {"id": "c"}]), encoding="utf-8")
    assert module.main(["--seed", str(seed), "--check"]) == 1


def test_check_reports_missing_output(tmp_path, capsys):
    module = _module()
    assert module.main(["--seed", str(_seed(tmp_path)), "--check"]) == 1
    assert "missing" in capsys.readouterr().err


def test_invalid_seed_is_an_error(tmp_path, capsys):
    module = _module()
    seed = tmp_path / "seed"
    assert module.main(["--seed", str(seed)]) == 2
    assert "cannot read operator_index.json" in capsys.readouterr().err


def test_repository_page_is_current():
    module = _module()
    assert (ROOT / "library" / "seed" / "generated" / "counts.md").is_file()
    assert module.main(["--seed", str(ROOT / "library" / "seed"), "--check"]) == 0
