"""One version vector and one protocol freeze across the tree (design D13/D15)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROTOCOLS = ROOT / "docs" / "design" / "protocols"
DESIGN = ROOT / "docs" / "design" / "sandbox-capsule.md"
STATUS = PROTOCOLS / "PROTOCOL-STATUS.md"


def _text(path):
    return path.read_text(encoding="utf-8")


def _versions():
    pyproject = re.search(r'^version = "([^"]+)"', _text(ROOT / "pyproject.toml"), re.M).group(1)
    package = re.search(r'"version": "([^"]+)"', _text(ROOT / "frontend" / "package.json")).group(1)
    desktop = re.search(r"<Version>([^<]+)</Version>", _text(ROOT / "desktop" / "OperonStudio.csproj")).group(1)
    project = re.search(r"<Version>([^<]+)</Version>", _text(ROOT / "installer" / "OperonSetup.csproj")).group(1)
    return pyproject, package, desktop, project


def test_one_product_version_everywhere():
    versions = _versions()
    assert versions == ("6.0.0",) * 4, versions


def test_version_consistency_script_passes():
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_version_consistency.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "version consistent: 6.0.0" in result.stdout


def test_protocols_are_frozen_at_one_version():
    protocols = sorted(item for item in PROTOCOLS.glob("*-v1.md"))
    assert len(protocols) == 5
    for path in protocols:
        head = _text(path)[:400]
        assert "Status: frozen at 2.5" in head, path.name
    status = _text(STATUS)
    assert "Freeze version: **2.5**" in status
    design_head = _text(DESIGN)[:600]
    assert "Status: revision 2.5" in design_head
    assert "frozen as M0" in design_head


def test_version_script_also_guards_the_protocol_vector():
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_version_consistency.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    import operon.version as version
    assert f"protocols consistent: {version.PROTOCOL_REVISION} (5 frozen)" in result.stdout


def test_strict_mode_verifies_freeze_hashes():
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "check_version_consistency.py"), "--strict"],
        cwd=root, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "strict" in result.stdout


def test_version_module_is_the_single_source_for_protocol_and_slot():
    import sys

    sys.path.insert(0, str(ROOT))
    import operon.version as version

    pyproject = re.search(r'^version = "([^"]+)"', _text(ROOT / "pyproject.toml"), re.M).group(1)
    assert version.APP_VERSION == pyproject
    assert version.PROTOCOL_REVISION == "2.5"
    assert version.PROTOCOL_REVISION in _text(STATUS)
    assert version.SLOT_ABI == 1
    assert version.SLOT_MINORS[version.SLOT_ABI]
    assert version.SLOT_ABI in version.COMPATIBLE_SLOT_ABIS
