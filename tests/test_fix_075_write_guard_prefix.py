"""FIX-075: the write guard must normalise the allow-list roots too.

A worker's TEMP is an extended-length path (``\\\\?\\D:\\...``) while ordinary
code asks to write the plain spelling of the same directory.  Normalising only
the candidate made every such scratch write look like a violation.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _run(tmp_path, code):
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=str(tmp_path),
        env={**os.environ, "PYTHONPATH": str(REPO)},
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_prefixed_allow_root_accepts_plain_candidate(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    run = tmp_path / "run"
    run.mkdir()
    allow_repr = repr("\\\\?\\" + str(scratch))
    result = _run(
        tmp_path,
        f"""
        from operonsi.job_paths import install_write_guard
        install_write_guard({str(run)!r}, allow=[{allow_repr}])
        with open({str(scratch / 'ok.txt')!r}, 'w', encoding='utf-8') as stream:
            stream.write('fine')
        print('ACCEPTED')
        """,
    )
    assert result.returncode == 0, result.stderr
    assert "ACCEPTED" in result.stdout
    assert (scratch / "ok.txt").read_text(encoding="utf-8") == "fine"


def test_outside_both_roots_is_still_rejected(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    run = tmp_path / "run"
    run.mkdir()
    outside = Path.home() / "fix-075-outside-probe.txt"
    allow_repr = repr("\\\\?\\" + str(scratch))
    result = _run(
        tmp_path,
        f"""
        from operonsi.job_paths import install_write_guard
        install_write_guard({str(run)!r}, allow=[{allow_repr}])
        try:
            open({str(outside)!r}, 'w', encoding='utf-8').close()
        except PermissionError:
            print('REJECTED')
        """,
    )
    assert result.returncode == 0, result.stderr
    assert "REJECTED" in result.stdout
    assert not outside.exists()
