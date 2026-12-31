"""FIX-073: engine bridge scratch under the job temp root is a legal write.

The worker installs the write guard with ``run_dir`` = the results request
directory, while ``envbridge-*`` scratch directories are created in the job
temp directory (``TEMP``/``TMP``/``TMPDIR``).  Those writes used to raise
``write outside the run directory`` and the job looped in ``preparing``.
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi.job_paths import install_write_guard


@pytest.fixture
def guarded(tmp_path, monkeypatch):
    results = tmp_path / "job" / "results" / "req-1"
    scratch = tmp_path / "job" / "tmp"
    results.mkdir(parents=True)
    scratch.mkdir(parents=True)
    monkeypatch.setenv("TEMP", str(scratch))
    monkeypatch.setenv("TMP", str(scratch))
    monkeypatch.setenv("TMPDIR", str(scratch))
    monkeypatch.setenv("OPERONSI_WRITE_GUARD", "strict")
    install_write_guard(results, allow=(os.environ.get("TEMP"),))
    yield results, scratch
    # Audit hooks cannot be removed; disable enforcement for later tests.
    monkeypatch.setenv("OPERONSI_WRITE_GUARD", "off")


def test_scratch_bridge_write_is_allowed(guarded):
    results, scratch = guarded
    target = scratch / "envbridge-abc" / "payload.txt"
    target.parent.mkdir()
    target.write_text("ok", encoding="utf-8")
    assert target.read_text(encoding="utf-8") == "ok"


def test_results_write_still_allowed(guarded):
    results, _ = guarded
    (results / "table.csv").write_text("a,b\n", encoding="utf-8")
