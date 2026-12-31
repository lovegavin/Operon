"""Retired startup paths under docs/protocol/remote-connection.md."""

from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("command", [
    ["scripts/studio.py", "--port", "0"],
    ["-m", "operonsi.remote.server"],
    ["-m", "operonsi.remote.server", "--serve"],
    ["-m", "operonsi.mcp_server"],
])
def test_retired_launchers_exit_before_workspace_creation(tmp_path, command):
    folder = tmp_path / "absent"
    result = subprocess.run([sys.executable, "-B", *command, "--workspace", str(folder)],
                            cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 2 and "service URL" in result.stderr, result.stderr
    assert not folder.exists() and not result.stdout
