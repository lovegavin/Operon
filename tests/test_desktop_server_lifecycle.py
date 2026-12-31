"""The desktop host must always learn why a backend did not start."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def desktop_server():
    sys.path.insert(0, str(ROOT / "scripts"))
    import desktop_server as module

    return module


def test_status_lines_are_machine_readable(capsys) -> None:
    desktop_server().status("加载中", step=1)
    line = capsys.readouterr().out.strip()
    assert line.startswith("OPERONSI_STATUS ")
    assert json.loads(line[len("OPERONSI_STATUS "):]) == {"message": "加载中", "step": 1}


def test_startup_errors_are_machine_readable(capsys) -> None:
    desktop_server().startup_error("管道关闭", "host_pipe_closed", pid=7)
    line = capsys.readouterr().err.strip()
    assert line.startswith("OPERONSI_STARTUP_ERROR ")
    assert json.loads(line[len("OPERONSI_STARTUP_ERROR "):]) == {
        "message": "管道关闭", "code": "host_pipe_closed", "pid": 7}


def test_legacy_desktop_cannot_start_a_private_backend(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "desktop_server.py"), "--wait-for-host",
         "--workspace", str(tmp_path / "workspace")],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180)
    assert result.returncode == 2, result.stderr[-2000:]
    payload = json.loads(result.stderr.split("OPERONSI_STARTUP_ERROR ", 1)[1].splitlines()[0])
    assert payload["code"] == "entry_retired"
    assert not (tmp_path / "workspace").exists()
