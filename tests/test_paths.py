"""C1.9: one module decides where a root keeps mutable state."""

from __future__ import annotations

from pathlib import Path

from operon import paths


def test_default_root_prefers_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("OPERON_ROOT", str(tmp_path / "chosen"))
    assert paths.default_root() == tmp_path / "chosen"


def test_default_root_falls_back_to_home(monkeypatch):
    monkeypatch.delenv("OPERON_ROOT", raising=False)
    monkeypatch.delenv("OPERON_DATA", raising=False)
    assert paths.default_root() == Path.home() / ".operon"


def test_data_and_secrets_are_children_of_the_root(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERON_DATA", raising=False)
    monkeypatch.delenv("OPERON_SECRETS", raising=False)
    assert paths.data_dir(tmp_path) == tmp_path / "data"
    assert paths.secrets_dir(tmp_path) == tmp_path / "secrets"


def test_environment_can_move_data_and_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("OPERON_DATA", str(tmp_path / "elsewhere" / "data"))
    monkeypatch.setenv("OPERON_SECRETS", str(tmp_path / "elsewhere" / "secrets"))
    assert paths.data_dir(tmp_path) == tmp_path / "elsewhere" / "data"
    assert paths.secrets_dir(tmp_path) == tmp_path / "elsewhere" / "secrets"


def test_standard_subdirectories(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERON_DATA", raising=False)
    data = paths.data_dir(tmp_path)
    assert paths.mailbox_dir(tmp_path) == data / "mailbox"
    assert paths.receipts_dir(tmp_path) == data / "receipts"
    assert paths.workspaces_dir(tmp_path) == data / "workspaces"
    assert paths.slots_dir(tmp_path) == tmp_path / "data" / "slots"
    assert paths.libraries_dir(tmp_path) == tmp_path / "data" / "libraries"
