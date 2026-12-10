"""Protocol 4 asset-plan enforcement in refresh and source-library paths."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from operon.assets.errors import AssetError
from operon import source_library

REPO = Path(__file__).resolve().parents[1]


def test_refresh_maps_missing_plan_to_asset_plan_incomplete(monkeypatch):
    import operon.registry as registry
    from scripts import build_builtin_packages

    report = {"errors": [
        {"source": "src/task/step/steps/order_axis.py",
         "error": "missing protocol 4.0 asset plan src/task/step/steps/order_axis.asset-plan.json",
         "code": "asset_plan_incomplete"},
    ]}
    monkeypatch.setattr(registry, "maintain", lambda *args, **kwargs: report)
    with pytest.raises(AssetError) as caught:
        build_builtin_packages.refresh()
    assert caught.value.code == "asset_plan_incomplete"


def test_refresh_keeps_non_plan_errors_as_value_error(monkeypatch):
    import operon.registry as registry
    from scripts import build_builtin_packages

    report = {"errors": [{"source": "src/task/step/steps/broken.py", "error": "syntax error"}]}
    monkeypatch.setattr(registry, "maintain", lambda *args, **kwargs: report)
    with pytest.raises(ValueError, match="syntax error"):
        build_builtin_packages.refresh()


def test_source_refresh_requires_operator_asset_plans(tmp_path):
    root = tmp_path / "sources"
    steps = root / "src/task/step/steps"
    steps.mkdir(parents=True)
    (root / "src/reader/readers").mkdir(parents=True)
    (root / "operon").mkdir()
    (root / "operon/builtin_packages.json").write_text(
        json.dumps({"schema_version": 1, "protocol_version": 4, "packages": []}),
        encoding="utf-8")
    for name in ("order_axis.py", "order_axis.parameters.json",
                 "order_axis.OrderAxisStep.md"):
        shutil.copy(REPO / "library/seed/src/task/step/steps" / name, steps)
    manager = SimpleNamespace(source_root=str(root), directory=str(tmp_path / "profile"),
                              managed_sources=False, manifest_only=False)
    current = {"packages": [], "descriptors": [], "source_library": None}
    with pytest.raises(ValueError, match="asset plan"):
        source_library.prepare(manager, current, tmp_path / "temporary")
    assert not (tmp_path / "profile").exists()


def test_generated_adapters_use_the_current_protocol():
    from operon import dropins, script_operators

    assert dropins.PROTOCOL_VERSION == 4
    assert script_operators.PROTOCOL_VERSION == 4
    assert script_operators.PROTOCOL_REVISION == "4.0"
    # Compatibility aliases must not drift back to the legacy protocol.
    assert dropins.LEGACY_PROTOCOL_VERSION == 4
    assert script_operators.LEGACY_PROTOCOL_VERSION == 4
    assert script_operators.LEGACY_PROTOCOL_REVISION == "4.0"
