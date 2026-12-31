"""Read-only checks for docs/protocol/README.md and product identification."""

from pathlib import Path
import subprocess
import sys

import pytest

from operonsi import version
from scripts import check_protocol_status as guard


ROOT = Path(__file__).resolve().parents[1]


def test_signed_set_is_readable_without_writing_to_the_directory():
    def snapshot():
        return {path.name: path.read_bytes() for path in (ROOT / "docs/protocol").iterdir()}

    before = snapshot()
    assert guard.check() == []
    result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/check_protocol_status.py")],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "11 fixed protocols" in result.stdout
    assert snapshot() == before


def test_missing_directory_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "PROTOCOL_DIR", tmp_path / "absent")
    assert any("docs/protocol" in error for error in guard.check())


def test_missing_and_unexpected_files_are_reported(monkeypatch):
    entries = list(guard.PROTOCOL_DIR.iterdir())
    monkeypatch.setattr(Path, "iterdir", lambda path: iter(
        [item for item in entries if item.name not in {"capsule.md", "form-info.md"}] + [path / "slot.md"]
    ))
    problems = guard.check()
    assert "missing protocol file: capsule.md" in problems
    assert "missing protocol file: form-info.md" in problems
    assert "unexpected protocol file: slot.md" in problems


@pytest.mark.parametrize("failure", ["empty", "invalid_utf8", "unreadable", "missing_link", "duplicate_link"])
def test_invalid_content_is_reported_in_memory(monkeypatch, failure):
    read = Path.read_text
    filename = "README.md" if failure.endswith("_link") else "graph.md"

    def substitute(path, *args, **kwargs):
        if path == guard.PROTOCOL_DIR / filename:
            if failure == "empty":
                return " \n"
            if failure == "invalid_utf8":
                return b"\xff".decode("utf-8")
            if failure == "unreadable":
                raise PermissionError(filename)
            text = read(path, *args, **kwargs)
            if failure == "missing_link":
                return text.replace("(graph.md)", "(slot.md)")
            return text + "\n- [Graph protocol](graph.md)\n"
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", substitute)
    assert any(filename in problem for problem in guard.check())


@pytest.mark.parametrize("field", ["protocols", "protocol_version", "slot_abi", "interpreter_version"])
def test_identity_rejects_protocol_or_interpreter_fields(monkeypatch, field):
    document = version.identity()
    monkeypatch.setattr(version, "identity", lambda: {**document, field: None})
    assert any("identity" in problem for problem in guard.check())
