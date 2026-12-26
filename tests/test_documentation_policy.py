"""The protocol directory is the sole specification; no prose docs may return."""
import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.check_docs import form_info_projection

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_docs.py"


def test_protocol_only_documentation_policy():
    result = subprocess.run([sys.executable, str(SCRIPT), "--strict"], cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "sole product specification" in result.stdout


def test_protocol_bytes_are_exactly_the_nine_signed_files():
    names = {p.name for p in (ROOT / "docs/protocol").iterdir() if p.is_file()}
    assert names == {"README.md", "operator.md", "form-info.md", "operator-library.md", "graph.md",
                     "capsule.md", "asset-library.md", "asset-plan.md", "capsule-run.md"}
    assert hashlib.sha256((ROOT / "docs/protocol/README.md").read_bytes()).hexdigest() == "e7ad166b0969798bb31b7d20d73f9fbded7a39eb326c207614d9c047c4718557"


def test_agent_policy_forbids_recreating_deleted_documents():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "Do not add any other" in text
    assert "Do not edit, rewrite, reformat, translate or add" in text
    assert "Old commits" in text and "no authority" in text


def test_keyword_reference_and_conflicting_definitions():
    path = ROOT / "docs/protocol/form-info.md"
    source = path.read_text(encoding="utf-8")
    for name in ("README.md", "operator.md"):
        assert "(form-info.md)" in (path.parent / name).read_text(encoding="utf-8")
    assert form_info_projection(source) == (ROOT / "operon/_form_info.py").read_bytes()
    with pytest.raises(ValueError, match="duplicate.*spot"):
        form_info_projection(source + "| `spot` | - | Another meaning | 同名冲突 |\n")
    with pytest.raises(ValueError, match="Invalid Form info row"):
        form_info_projection(source + "| `new_key` | sample | | |\n")
