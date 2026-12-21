"""Runtime regression coverage for Studio language switching.

The JavaScript harness evaluates the real Studio app.js in a Node VM with a
minimal DOM shim. It uses deliberately delayed API promises to assert that
both switching directions render current-language chrome immediately from
cached raw snapshots and that late responses cannot regress the UI.
"""
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).resolve().with_name("studio_i18n_switch_runtime.mjs")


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


def test_studio_language_switch_rerenders_cached_snapshots_without_mixed_language():
    node = _node()
    if node is None:
        import pytest
        pytest.skip("Node.js is required for the Studio language-switch runtime test")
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