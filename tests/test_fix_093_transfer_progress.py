"""Downloads are watched as file growth, not as console output (FIX-093).

The esm2 environment sat for forty-five minutes on ``pip install torch`` because
the stall watchdog counted kernel I/O for its "still working" signal: a
download that trickles bytes kept resetting it forever.  These tests pin the
replacement contract -- a private watched cache per pip run, byte aware
signatures, and an abort when nothing grows.
"""
from __future__ import annotations

import sys
import textwrap
import time

import pytest

from operonsi import environment_install


class Log:
    """Minimal log sink; ``_run`` only appends lines to it."""

    def __init__(self):
        self.lines = []

    def __call__(self, message):
        self.lines.append(str(message))


def test_activity_signature_sees_a_growing_file(tmp_path):
    payload = tmp_path / 'payload.part'
    payload.write_bytes(b'x' * 10)
    first = environment_install._activity_signature([payload])
    payload.write_bytes(b'x' * 4096)
    assert environment_install._activity_signature([payload]) != first


def test_activity_signature_sees_growth_inside_a_directory(tmp_path):
    cache = tmp_path / 'cache'
    cache.mkdir()
    first = environment_install._activity_signature([cache])
    (cache / 'wheel.part').write_bytes(b'x' * 4096)
    second = environment_install._activity_signature([cache])
    assert second != first
    assert environment_install._activity_signature([cache]) == second


def test_activity_signature_reports_a_missing_path(tmp_path):
    signature = environment_install._activity_signature([tmp_path / 'gone'])
    assert signature == ((str(tmp_path / 'gone'), -1),)


def test_pip_runs_get_a_private_temp_and_a_shared_cache(tmp_path, monkeypatch):
    monkeypatch.setenv('OPERONSI_PIP_CACHE_DIR', str(tmp_path / 'shared-cache'))
    env, watched, scratch = environment_install._pip_progress_environment(
        [sys.executable, '-m', 'pip', 'install', 'setuptools'], {'TEMP': str(tmp_path)})
    assert scratch is watched[0]
    assert env['PIP_CACHE_DIR'] == str(tmp_path / 'shared-cache')
    assert env['TEMP'] == env['TMP'] == env['TMPDIR'] == str(scratch / 'tmp')
    assert (tmp_path / 'shared-cache').is_dir()
    assert (scratch / 'tmp').is_dir()
    assert env['TEMP'] != str(tmp_path)


def test_other_commands_keep_the_environment_untouched(tmp_path):
    inherited = {'TEMP': str(tmp_path)}
    env, watched, scratch = environment_install._pip_progress_environment(
        [sys.executable, '-m', 'venv', 'staging'], inherited)
    assert (env, watched, scratch) == (inherited, [], None)


def test_a_silent_pip_run_is_aborted_once_the_window_expires(tmp_path):
    log = Log()
    started = time.monotonic()
    with pytest.raises(RuntimeError) as error:
        environment_install._run(
            [sys.executable, '-c',
             "import sys, time; print('resolving'); sys.stdout.flush(); time.sleep(10)", 'pip'],
            log=log, stall=1.5, startup=1.5, timeout=120)
    assert 'made no file progress or output' in str(error.value)
    assert time.monotonic() - started < 9.0


def test_a_download_that_keeps_writing_is_not_aborted(tmp_path):
    script = textwrap.dedent(
        """
        import os, time
        target = os.path.join(os.environ['TEMP'], 'chunk')
        for _ in range(8):
            with open(target, 'ab') as handle:
                handle.write(b'x' * 4096)
            time.sleep(0.4)
        print('kept going')
        """)
    output = environment_install._run(
        [sys.executable, '-c', script, 'pip'],
        log=Log(), stall=1.5, startup=10.0, timeout=60)
    assert 'kept going' in output

def test_a_write_six_levels_down_still_counts_as_progress(tmp_path: Path) -> None:
    watched = tmp_path / "scratch"
    deep = watched / "tmp" / "pip-unpack" / "a" / "b" / "c"
    deep.mkdir(parents=True)
    before = environment_install._activity_signature([watched])
    (deep / "torch-2.3.1.whl").write_bytes(b"x" * 9)
    after = environment_install._activity_signature([watched])
    assert before != after, "a deep unpack directory must not look idle"


def test_the_transfer_window_tolerates_a_slow_cuda_download() -> None:
    assert environment_install.TRANSFER_STALL_SECONDS >= 600

def test_the_wheel_cache_is_shared_between_environments(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv('OPERONSI_PIP_CACHE_DIR', str(tmp_path / 'cache'))
    env, watched, scratch = environment_install._pip_progress_environment(
        ['python', '-m', 'pip', 'install', 'torch==2.3.1'], None)
    assert env['PIP_CACHE_DIR'] == str(tmp_path / 'cache')
    assert (tmp_path / 'cache').is_dir()
    assert any(str(tmp_path / 'cache') == str(path) for path in watched)
    assert str(scratch / 'cache') not in [str(path) for path in watched]

def test_a_busy_solver_with_a_quiet_watch_tree_is_not_aborted(tmp_path):
    """micromamba solves before it writes; CPU activity must keep it alive."""
    watched = tmp_path / 'solver-cache'
    watched.mkdir()
    (watched / 'repodata.json').write_text('{}', encoding='utf-8')
    script = textwrap.dedent(
        """
        import sys, time
        print('resolving'); sys.stdout.flush()
        end = time.time() + 6
        total = 0
        while time.time() < end:
            total += sum(range(100000))
        print('solved', total > 0)
        """)
    output = environment_install._run(
        [sys.executable, '-c', script, 'micromamba'],
        log=Log(), stall=2.0, startup=10.0, timeout=120, watch=[watched])
    assert 'solved True' in output


def test_a_hung_solver_still_aborts_and_says_why(tmp_path):
    watched = tmp_path / 'solver-cache'
    watched.mkdir()
    with pytest.raises(RuntimeError) as error:
        environment_install._run(
            [sys.executable, '-c',
             "import sys, time; print('resolving'); sys.stdout.flush(); time.sleep(10)",
             'micromamba'],
            log=Log(), stall=1.5, startup=10.0, timeout=0, watch=[watched])
    message = str(error.value)
    assert 'made no file progress or output' in message
    assert 'aborted after' in message
    assert '0s limit' not in message


def test_solver_window_is_generous_and_independent_of_the_transfer_window() -> None:
    assert environment_install.SOLVE_STALL_SECONDS >= 600
    assert environment_install.SOLVE_STALL_SECONDS >= environment_install.BUILD_STALL_SECONDS

