import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ["产品", "版本", "产物", "sha256", "大小", "发行指针"]


def _load_renderer():
    spec = importlib.util.spec_from_file_location(
        "render_release_readme", ROOT / "scripts" / "render_release_readme.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_manifest_schema():
    manifest = json.loads((ROOT / "docs" / "release-manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["release"]["version"] == "6.0.0"
    root = manifest["products"]["root"]
    assert root["version"] == "6.0.0"
    assert root["artifacts"]
    assert manifest["products"]["slots"]
    assert manifest["products"]["libraries"]
    seen = set()
    for item in [*manifest["products"]["slots"], *manifest["products"]["libraries"]]:
        key = (item["name"], item["version"])
        assert key not in seen
        seen.add(key)
    acceptance = manifest["acceptance"]
    assert acceptance == {"operations": 66, "preparation_records": 4, "platform_gates": 3}


def test_every_artifact_has_pointer_and_digest_slot():
    manifest = json.loads((ROOT / "docs" / "release-manifest.json").read_text(encoding="utf-8"))
    artifacts = list(manifest["products"]["root"]["artifacts"])
    artifacts += manifest["products"]["slots"] + manifest["products"]["libraries"]
    assert artifacts
    for item in artifacts:
        assert item["pointer"].startswith("releases/")
        assert item["pointer"].endswith(item["file"])
        assert "sha256" in item and "size" in item


def test_readme_catalog_matches_manifest():
    renderer = _load_renderer()
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    start = text.index("<!-- release-catalog:start -->")
    end = text.index("<!-- release-catalog:end -->")
    block = text[start:end]
    header = [cell.strip() for cell in block.splitlines() if cell.startswith("| ")]
    header_cells = [cell.strip("| ").strip() for cell in header[0].split("|")[1:-1]]
    assert header_cells == CONTRACT
    assert "66 次操作" in block and "发行指针" in block
    assert renderer.main(["--check"]) == 0
