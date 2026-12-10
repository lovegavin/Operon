"""FIX-054: a dead connect/install worker must not block later attempts.

``RemoteManager.connect`` answers "此服务器正在连接或准备环境。" while a
worker for the same profile is running.  When that thread dies between SSH
setup and the ``finally`` block the event is never cleared, so every later
connect and ensure fails with 422 until the desktop restarts.  Attempts older
than the ceiling are now treated as stale and replaced.
"""
from __future__ import annotations

import threading
import time

import pytest

from src.web.remote_service import CONNECT_CEILING, RemoteManager


class _Service:
    def __init__(self, directory):
        self.directory = directory

    def local_build(self):
        return {"build_id": "local", "application": {}, "library": {}}


def _manager(tmp_path):
    manager = RemoteManager(_Service(tmp_path))
    manager.profile = lambda key: {"id": key, "host": "127.0.0.1", "username": "u",
                                   "environment": "existing", "app_dir": "/a",
                                   "workspace": "/w", "python": "python3"}
    manager.persist = lambda: None
    return manager


def test_a_fresh_worker_blocks_a_second_connect(tmp_path):
    manager = _manager(tmp_path)
    manager.connecting["abc"] = threading.Event()
    manager.progress["abc"] = {"running": True, "lines": [], "error": "",
                               "started": time.time()}
    with pytest.raises(Exception) as error:
        manager.connect("abc", {})
    assert "正在连接或准备环境" in str(error.value)


def test_a_stale_worker_is_replaced_instead_of_blocking(tmp_path):
    manager = _manager(tmp_path)
    manager.connecting["abc"] = threading.Event()
    manager.progress["abc"] = {"running": True, "lines": [], "error": "",
                               "started": time.time() - CONNECT_CEILING - 1}
    with pytest.raises(Exception) as error:
        manager.connect("abc", {})
    assert "正在连接或准备环境" not in str(error.value)
