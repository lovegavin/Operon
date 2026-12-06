"""The bundled base library must never block the first start.

A fresh Windows install used to spend up to fifteen minutes inside
``_bootstrap_base_library`` while the HTTP server was not listening, so the
desktop shim reported a stalled start.  The import now runs in a daemon
thread: the server answers ``/health`` immediately and the palette fills in
once the base library is imported.
"""
from __future__ import annotations

import threading
import time

from src.web.service import JobService


def _bare_service():
    return object.__new__(JobService)


def test_the_base_library_import_does_not_block_startup():
    service = _bare_service()
    done = threading.Event()

    def slow_bootstrap():
        time.sleep(0.6)
        done.set()

    service._bootstrap_base_library = slow_bootstrap
    started = time.monotonic()
    service._start_base_library_bootstrap()
    elapsed = time.monotonic() - started

    assert elapsed < 0.3, elapsed
    assert done.wait(5.0)
    assert service._base_bootstrap_thread.daemon is True


def test_the_bootstrap_runs_only_once():
    service = _bare_service()
    calls = []
    service._bootstrap_base_library = lambda: calls.append(1)

    service._start_base_library_bootstrap()
    service._start_base_library_bootstrap()
    service._base_bootstrap_thread.join(5.0)

    assert calls == [1]


def test_a_failing_bootstrap_never_kills_startup(capsys):
    service = _bare_service()

    def broken():
        raise RuntimeError('bundled library is missing')

    service._bootstrap_base_library = broken
    service._start_base_library_bootstrap()
    service._base_bootstrap_thread.join(5.0)

    assert 'could not install the bundled base library' in capsys.readouterr().err
