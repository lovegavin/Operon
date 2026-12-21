"""Transient Windows sharing violations around account state are retried."""

from __future__ import annotations

import os

from operon import accounts


def test_read_json_retries_permission_error(tmp_path, monkeypatch):
    path = tmp_path / "sessions.json"
    path.write_text('{"sessions": {}}', encoding="utf-8")
    real_open = open
    calls = {"n": 0}

    def flaky_open(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "file is busy", str(path))
        return real_open(*args, **kwargs)

    monkeypatch.setattr("builtins.open", flaky_open)
    assert accounts._read_json(path, {}) == {"sessions": {}}
    assert calls["n"] == 3


def test_write_bytes_retries_replace_permission_error(tmp_path, monkeypatch):
    path = tmp_path / "sessions.json"
    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(source, destination):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "file is busy", str(destination))
        return real_replace(source, destination)

    monkeypatch.setattr(accounts.os, "replace", flaky_replace)
    accounts._write_bytes(path, b'{"ok": true}\n')
    assert path.read_bytes() == b'{"ok": true}\n'
    assert calls["n"] == 3
