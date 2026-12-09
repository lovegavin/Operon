"""The protocol guards named by the release docs must exist and pass on a clean tree."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _run(name: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / name)], cwd=ROOT,
                          capture_output=True, text=True, timeout=600)


def test_guards_exist():
    for name in ("guard_api.py", "guard_adversarial.py", "guard_release.py"):
        assert (SCRIPTS / name).is_file(), name


def test_guards_pass_on_a_clean_tree():
    for name in ("guard_api.py", "guard_adversarial.py"):
        result = _run(name)
        assert result.returncode == 0, f"{name} failed:\n{result.stdout}\n{result.stderr}"


def test_release_scripts_invoke_both_guards():
    text = (SCRIPTS / "guard_release.py").read_text(encoding="utf-8")
    assert "check_version_consistency" in text
    assert "check_protocol_status" in text
    release = (SCRIPTS / "release_gate.py").read_text(encoding="utf-8")
    assert "guard_api" in release and "guard_release" in release, "release_gate must run both guards"
