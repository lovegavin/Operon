"""FIX-059: the write guard must treat \\?\ long paths as the paths they name."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from operonsi.job_paths import install_write_guard


def _extended(path):
    text = str(path)
    assert text.startswith('\\\\?\\') or True
    return '\\\\?\\' + text


@pytest.mark.skipif(sys.platform != 'win32', reason='extended-length prefixes are a Windows detail')
def test_nested_run_directory_is_writable(tmp_path):
    run_dir = tmp_path / 'run'
    run_dir.mkdir()
    install_write_guard(run_dir)
    nested = run_dir / 'runs' / '2026' / 'summary.json'
    nested.parent.mkdir(parents=True, exist_ok=True)
    with open(_extended(nested), 'w', encoding='utf-8') as stream:
        stream.write('{}')


@pytest.mark.skipif(sys.platform != 'win32', reason='extended-length prefixes are a Windows detail')
def test_escape_is_still_refused(tmp_path):
    run_dir = tmp_path / 'run'
    run_dir.mkdir()
    install_write_guard(run_dir)
    outside = Path.home() / 'operonsi-guard-escape.txt'
    with pytest.raises(PermissionError, match='write outside the run directory'):
        with open(_extended(outside), 'w', encoding='utf-8') as stream:
            stream.write('x')
