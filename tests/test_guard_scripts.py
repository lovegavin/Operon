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

def test_guards_contain_real_check_evidence():
    """Gutting a guard down to `sys.exit(0)` must make this test fail.

    The guards are only useful when they check something; these markers prove the
    checking code is still there, so the suite goes red when a guard is hollowed out.
    """
    api = (SCRIPTS / "guard_api.py").read_text(encoding="utf-8")
    assert "control_api" in api and ("def main" in api or "ROUTES" in api), "guard_api has no route checking"
    adversary = (SCRIPTS / "guard_adversarial.py").read_text(encoding="utf-8")
    assert "pytest" in adversary and "fixtures" in adversary, "guard_adversarial has no fixture/pytest checks"
    release = (SCRIPTS / "release_gate.py").read_text(encoding="utf-8")
    for marker in ("check_version_consistency", "check_protocol_status", "guard_api", "guard_adversarial", "guard_release"):
        assert marker in release, f"release_gate no longer runs {marker}"
