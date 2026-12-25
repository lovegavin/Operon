"""The protocol directory is the sole specification; no prose docs may return."""
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_docs.py"


def test_protocol_only_documentation_policy():
    result = subprocess.run([sys.executable, str(SCRIPT), "--strict"], cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "sole product specification" in result.stdout


def test_protocol_bytes_are_exactly_the_eight_signed_files():
    names = {p.name for p in (ROOT / "docs/protocol").iterdir() if p.is_file()}
    assert names == {"README.md", "operator.md", "operator-library.md", "graph.md", "capsule.md", "asset-library.md", "asset-plan.md", "capsule-run.md"}
    assert hashlib.sha256((ROOT / "docs/protocol/README.md").read_bytes()).hexdigest() == "eaaf724c50a454a5362bb38d656db0eb0cfe66a651748cc8d6003bf5192e1114"


def test_agent_policy_forbids_recreating_deleted_documents():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "Do not add any other" in text
    assert "Do not edit, rewrite, reformat, translate or add" in text
    assert "Old commits" in text and "no authority" in text
