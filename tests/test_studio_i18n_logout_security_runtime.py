"""Runtime regression coverage for Studio logout and locale hardening.

The JavaScript harness evaluates the real Studio app.js renderer and handlers
in a Node VM with a minimal DOM shim. Deliberately unresolved API promises
exercise one-time token erasure, generation/operation guards around late
profile and token responses, owner demotion, cached MCP failures, and dynamic
operation messages across Chinese/English switches.
"""
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).resolve().with_name("studio_i18n_logout_security_runtime.mjs")


def _node():
    candidates = [
        shutil.which("node"),
        str(Path.home() / ".local" / "node" / "bin" / "node"),
        "/usr/local/bin/node",
        "/usr/bin/node",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def test_studio_i18n_logout_security_runtime():
    node = _node()
    if node is None:
        import pytest
        pytest.skip("Node.js is required for the Studio i18n logout security runtime test")
    completed = subprocess.run(
        [node, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, (
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )
    assert "Studio i18n logout security runtime:" in completed.stdout
