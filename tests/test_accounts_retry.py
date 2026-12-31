"""Transient Windows sharing violations around account state are retried."""

from __future__ import annotations

import json
import os
from pathlib import PurePosixPath, PureWindowsPath

import pytest

from operonsi import accounts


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


@pytest.mark.parametrize("path, expected", [
    (PureWindowsPath("//wsl.localhost/Ubuntu/data"), True),
    (PureWindowsPath("//WSL$/Ubuntu/data"), True),
    (PureWindowsPath("//?/UNC/Wsl.Localhost/Ubuntu/data"), True),
    (PureWindowsPath("//?/UNC/wsl$/Ubuntu/data"), True),
    (PureWindowsPath("//wsl.localhost.example/Ubuntu/data"), False),
    (PureWindowsPath("//server/wsl$/data"), False),
    (PureWindowsPath("C:/wsl.localhost/Ubuntu/data"), False),
    (PurePosixPath("//wsl.localhost/Ubuntu/data"), False),
])
def test_wsl_share_detection(path, expected):
    assert accounts._wsl_share(path) is expected


@pytest.mark.parametrize("as_json", [True, False])
def test_account_lock_timeout_reports_storage_error_and_can_retry(tmp_path, monkeypatch, as_json):
    from operonsi.engine.fs import FileLock
    from test_root_cli import invoke, mint_token

    root = tmp_path / "private-root"
    token = mint_token(root)
    command = ["account", "bootstrap", "--token-file", str(token)]

    def busy(lock):
        assert lock.path == root / "data/accounts/accounts.lock" and lock.timeout == 15
        raise TimeoutError(f"Engine file is busy: {lock.path}")

    with monkeypatch.context() as patch:
        patch.setattr(FileLock, "__enter__", busy)
        result = invoke(root, ["--json", *command] if as_json else command)
    assert result.code == 4 and not result.out
    if as_json:
        error = json.loads(result.err)["error"]
        assert error["code"] == "storage_error"
        assert "lock" in error["message"]
    else:
        assert result.err.startswith("error: storage_error:")
    assert "private-root" not in result.err and "WSL" not in result.err
    assert token.is_file() and not (root / "data/accounts/accounts.json").exists()
    assert invoke(root, command).code == 0


def test_timeout_after_lock_acquisition_is_not_lock_contention(tmp_path, monkeypatch):
    store = accounts.Accounts(tmp_path / "data", tmp_path / "secrets")

    def slow_read():
        raise TimeoutError("read timed out")

    monkeypatch.setattr(store, "_load_accounts", slow_read)
    with pytest.raises(TimeoutError, match="read timed out"):
        store._save_accounts({})
