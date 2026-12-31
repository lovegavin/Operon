from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import operonsi
from operonsi import read_declared_version


def test_version_matches_pyproject_in_source_checkout() -> None:
    root = Path(__file__).resolve().parent.parent
    declared = read_declared_version(root / "pyproject.toml")
    assert declared, "pyproject.toml must declare a version"
    assert operonsi.__version__ == declared


def test_read_declared_version_rejects_missing_file(tmp_path: Path) -> None:
    assert read_declared_version(tmp_path / "absent.toml") is None


def test_read_declared_version_parses_strict_line(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "operonsi-studio"\nversion = "1.2.3"\n', encoding="utf-8")
    assert read_declared_version(pyproject) == "1.2.3"


def test_read_declared_version_ignores_unrelated_versions(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[tool.other]\nversion = "9.9.9"\n', encoding="utf-8")
    assert read_declared_version(pyproject) == "9.9.9"


def test_package_init_keeps_no_literal_version() -> None:
    text = (Path(__file__).resolve().parent.parent / "operonsi" / "__init__.py").read_text(encoding="utf-8")
    assert "__version__ = \"" not in text
    assert "__version__ = _version()" in text


def test_version_consistency_script_passes() -> None:
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "check_version_consistency.py")],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stdout + result.stderr
