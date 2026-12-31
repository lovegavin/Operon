"""Resume and stall behaviour of the large-resource download loop.

The downloader must keep a ``.part`` file across a cancel so the next start can
continue with ``Range`` instead of restarting from zero, and it must not block
forever on a host that accepts the connection but never sends bytes.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from pathlib import Path

import pytest

from src.web import resource_api


BODY = bytes(range(256)) * 8192  # 2 MiB


class Response:
    def __init__(self, body: bytes, offset: int, honor_range: bool, state: dict):
        self._body = body
        self._offset = offset
        self._honor = honor_range
        self._state = state
        self._closed = False
        self._pos = offset if (offset and honor_range) else 0
        self.status = 206 if (offset and honor_range) else 200

    def read(self, size: int = -1) -> bytes:
        time.sleep(self._state.get("delay", 0.0))
        if self._closed:
            raise OSError("response closed by watchdog")
        if self._state.get("cancel_after_first_read") and self._pos > (self._offset or 1):
            self._state["event"].set()
        end = self._pos + size if size is not None and size >= 0 else len(self._body)
        chunk = self._body[self._pos:end]
        self._pos += len(chunk)
        return chunk

    def close(self) -> None:
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _opener(body=BODY, honor_range=True, state=None):
    state = state if state is not None else {}

    def opener(url, token_env="", offset=0):
        state.setdefault("offsets", []).append(offset)
        return Response(body, offset, honor_range, state)

    return opener, state


def _entry(tmp_path: Path, body: bytes) -> dict:
    return {
        "url": ["https://example.invalid/file.bin"],
        "path": "file.bin",
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    }


def test_cancel_keeps_partial_and_resume_uses_range(tmp_path: Path) -> None:
    opener, state = _opener()
    event = threading.Event()
    state["event"] = event
    state["cancel_after_first_read"] = True
    job = {"completed_bytes": 0}

    with pytest.raises(resource_api._Cancelled):
        resource_api._download(_entry(tmp_path, BODY), tmp_path, overwrite=False,
                               event=event, job=job, opener=opener)

    partial = tmp_path / "file.bin.part"
    assert partial.is_file() and partial.stat().st_size > 0
    kept = partial.stat().st_size

    state["cancel_after_first_read"] = False
    event.clear()
    result = resource_api._download(_entry(tmp_path, BODY), tmp_path, overwrite=False,
                                    event=event, job={"completed_bytes": 0}, opener=opener)

    assert state["offsets"][-1] == kept
    assert result["status"] == "downloaded"
    assert (tmp_path / "file.bin").read_bytes() == BODY


def test_server_ignoring_range_restarts_cleanly(tmp_path: Path) -> None:
    opener, state = _opener(honor_range=False)
    event = threading.Event()
    state["event"] = event
    state["cancel_after_first_read"] = True
    with pytest.raises(resource_api._Cancelled):
        resource_api._download(_entry(tmp_path, BODY), tmp_path, overwrite=False,
                               event=event, job={"completed_bytes": 0}, opener=opener)
    assert (tmp_path / "file.bin.part").stat().st_size > 0

    state["cancel_after_first_read"] = False
    event.clear()
    result = resource_api._download(_entry(tmp_path, BODY), tmp_path, overwrite=False,
                                    event=event, job={"completed_bytes": 0}, opener=opener)
    assert result["status"] == "downloaded"
    assert (tmp_path / "file.bin").read_bytes() == BODY


def test_stalled_response_is_aborted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPERONSI_RESOURCE_STALL_SECONDS", "1")
    opener, state = _opener()
    state["delay"] = 2.5
    with pytest.raises(ValueError, match="stalled without receiving bytes"):
        resource_api._download(_entry(tmp_path, BODY), tmp_path, overwrite=False,
                               event=threading.Event(), job={"completed_bytes": 0}, opener=opener)
