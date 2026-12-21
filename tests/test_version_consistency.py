"""One product identity and the namespaced protocol vector (design D13/D15)."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import operon
from operon import protocols as protocol_registry
from operon import version


def _text(path):
    return path.read_text(encoding="utf-8")


def test_one_product_version_everywhere():
    assert version.PRODUCT == "1.0.0"
    assert version.APP_VERSION == version.PRODUCT
    assert operon.__version__ == version.PRODUCT

    pyproject = re.search(r'^version = "([^"]+)"', _text(ROOT / "pyproject.toml"), re.M).group(1)
    assert pyproject == version.PRODUCT

    from src.web.v0 import status

    assert status.PRODUCT_VERSION == version.PRODUCT

    index = _text(ROOT / "src" / "web" / "v0" / "studio" / "index.html")
    assert f"<title>Operon {version.PRODUCT}</title>" in index
    assert f'<span class="muted"> {version.PRODUCT}</span>' in index
    app = _text(ROOT / "src" / "web" / "v0" / "studio" / "app.js")
    assert f"· Operon {version.PRODUCT}" in app
    assert f'brandVersion.textContent = "{version.PRODUCT}"' in app
    assert f'status.product?.version || "{version.PRODUCT}"' in app
    program = _text(ROOT / "desktop" / "v0" / "Program.cs")
    assert f'internal const string Version = "{version.PRODUCT}";' in program
    desktop = _text(ROOT / "desktop" / "v0" / "OperonStudio.Desktop.csproj")
    assert f"<Version>{version.PRODUCT}</Version>" in desktop

    seed = json.loads(_text(ROOT / "library" / "seed" / "library.json"))
    assert seed["library"]["version"] == version.PRODUCT
    slot = json.loads(_text(ROOT / "slots" / "python" / "slot-manifest.json"))
    assert slot["version"] == version.PRODUCT
    assert slot["built_by"] == f"operon-reference-slot/{version.PRODUCT}"
    assert slot["protocol"] == 1


def test_version_consistency_script_passes():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_version_consistency.py")],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"version consistent: {version.PRODUCT}" in result.stdout


def test_strict_mode_checks_active_surfaces_and_current_docs():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_version_consistency.py"), "--strict"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "strict scan clean" in result.stdout
    for relative in (
        "docs/design/OPERON-1.0.0-GOALS.md",
        "docs/design/OPERON-MODEL-1.0.0.md",
        "docs/design/OPERON-POOLS-1.0.0.md",
        "docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md",
        "docs/user/TRIAL-GUIDE-1.0.0.md",
        "docs/user/QUICKSTART-ZH-1.0.0.md",
        "docs/user/RELEASE-NOTES-1.0.0.md",
        "docs/user/GATEWAY-AND-ASSETS-1.0.0.md",
        "docs/RELEASE-NOTES-1.0.0.md",
    ):
        assert (ROOT / relative).is_file(), relative
    assert not (ROOT / "docs" / "design" / "OPERON-0.0.0-GOALS.md").exists()
    assert not (ROOT / "docs" / "design" / "OPERON-MODEL-0.0.0.md").exists()


def test_guard_detects_active_surface_drift(tmp_path):
    shutil.copytree(ROOT / "src", tmp_path / "src")
    index = tmp_path / "src" / "web" / "v0" / "studio" / "index.html"
    text = index.read_text(encoding="utf-8").replace("<title>Operon 1.0.0</title>", "<title>Operon 1.0.1</title>")
    assert "1.0.1" in text
    index.write_text(text, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_version_consistency.py"), "--root", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert "Studio <title> is '1.0.1', expected '1.0.0'" in result.stderr


def _guard_module():
    spec = importlib.util.spec_from_file_location(
        "check_version_consistency_under_test", ROOT / "scripts" / "check_version_consistency.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_stale_product_literal_is_detected(tmp_path):
    guard = _guard_module()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ui.js").write_text('const version = "0.0.0";\n', encoding="utf-8")
    assert guard.stale_surfaces(tmp_path) == ["src/ui.js:1"]


def test_guard_accepts_a_current_manifest_and_rejects_a_stale_one(tmp_path):
    guard = _guard_module()
    current = tmp_path / "release.json"
    current.write_text(json.dumps({"product": "operon", "version": version.PRODUCT}), encoding="utf-8")
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps({"product": "operon", "version": "0.0.0"}), encoding="utf-8")
    assert guard.check_manifest(current) == []
    assert "expected '1.0.0'" in guard.check_manifest(stale)[0]


def test_protocols_are_namespaced_at_major_one():
    assert protocol_registry.PROTOCOLS
    assert all(isinstance(major, int) and major >= 1 for major in protocol_registry.PROTOCOLS.values())
    assert protocol_registry.protocol_id("operator-sdk") == "operator-sdk/1"
    assert "operator-sdk" in protocol_registry.PROTOCOL_IDS
    assert "operator-sdk/1" in {protocol_registry.protocol_id(name) for name in protocol_registry.PROTOCOL_IDS}
    identity = json.dumps(version.identity())
    assert "protocol_revision" not in identity
    assert '"2.5"' not in identity


def test_version_module_is_the_single_source_for_protocol_and_slot():
    pyproject = re.search(r'^version = "([^"]+)"', _text(ROOT / "pyproject.toml"), re.M).group(1)
    assert version.APP_VERSION == pyproject
    assert version.PRODUCT == pyproject
    assert version.SLOT_ABI == 1
    assert version.SLOT_MINORS[version.SLOT_ABI] == (version.PRODUCT,)
    assert version.SLOT_ABI in version.COMPATIBLE_SLOT_ABIS

def test_strict_roots_come_from_pyproject(tmp_path):
    guard = _guard_module()
    configured = guard._strict_roots(ROOT)
    assert "operon_sdk" in configured and "operon" in configured
    assert "scripts" in configured
    text = _text(ROOT / "pyproject.toml")
    assert "[tool.operon-version-guard]" in text
    assert 'roots = ["operon", "operon_sdk", "src"' in text
    (tmp_path / "pyproject.toml").write_text(
        '[tool.operon-version-guard]\nroots = ["custom"]\n', encoding="utf-8")
    (tmp_path / "custom").mkdir()
    (tmp_path / "custom" / "probe.py").write_text('OLD = "0.0.0"\n', encoding="utf-8")
    assert guard._strict_roots(tmp_path) == ("custom",)
    assert guard.stale_surfaces(tmp_path) == ["custom/probe.py:1"]
    # A root that names a path outside the repository is rejected, not silently followed.
    (tmp_path / "pyproject.toml").write_text(
        '[tool.operon-version-guard]\nroots = ["../outside"]\n', encoding="utf-8")
    import pytest
    with pytest.raises(SystemExit):
        guard._strict_roots(tmp_path)


def test_strict_exemptions_are_explicit_and_narrow(tmp_path):
    guard = _guard_module()
    configured = guard._strict_exemptions(ROOT)
    assert "scripts/verify_server_cli.py" in configured
    assert "scripts/demo_cli.ps1" in configured
    assert "scripts/demo_trial.ps1" not in configured
    assert "scripts/run_ui_e2e.py" not in configured
    (tmp_path / "pyproject.toml").write_text(
        '[tool.operon-version-guard]\nroots = ["custom"]\nexempt = ["custom/old.ps1"]\n', encoding="utf-8")
    (tmp_path / "custom").mkdir()
    (tmp_path / "custom" / "old.ps1").write_text('OLD = "0.0.0"\n', encoding="utf-8")
    (tmp_path / "custom" / "active.ps1").write_text('OLD = "0.0.0"\n', encoding="utf-8")
    assert guard._strict_exemptions(tmp_path) == ("custom/old.ps1",)
    assert guard.stale_surfaces(tmp_path) == ["custom/active.ps1:1"]
    (tmp_path / "pyproject.toml").write_text(
        '[tool.operon-version-guard]\nroots = ["custom"]\nexempt = ["../outside.ps1"]\n', encoding="utf-8")
    import pytest
    with pytest.raises(SystemExit):
        guard._strict_exemptions(tmp_path)


def test_ui_rehearsal_uses_current_wheel_and_explicit_release_source():
    demo = _text(ROOT / "scripts" / "demo_trial.ps1")
    driver = _text(ROOT / "scripts" / "run_ui_e2e.py")
    assert "operon_library-operon-seed-1.0.0-py3-none-any.whl" in demo
    assert "0.0.0" not in demo
    assert "Copy-Item -LiteralPath $releaseWheel -Destination $wheel -Force" in demo
    assert "[Parameter(Mandatory = $true)]" in demo
    assert '"--build", required=True, type=int' in driver
    assert '"--release-dir", default=None' in driver
    assert '"-ReleaseDir", str(release_dir)' in driver


def test_windows_runtime_bundle_keeps_package_dll_directories(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "build_python_runtime_under_test", ROOT / "scripts" / "build_python_runtime.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    # python-dateutil imports six at import time; pandas imports dateutil.
    assert "six.py" in builder.PACKAGES
    source = tmp_path / "python-home"
    site = source / "Lib" / "site-packages"
    (source / "DLLs").mkdir(parents=True)
    for name in ("numpy", "numpy.libs", "pandas.libs"):
        (site / name).mkdir(parents=True)
    (site / "numpy.libs" / "libscipy_openblas64_.dll").write_bytes(b"dll")
    (site / "pandas.libs" / "msvcp140.dll").write_bytes(b"dll")
    output = builder.build(source, tmp_path / "runtime")
    copied = output / "Lib" / "site-packages"
    assert (copied / "numpy.libs" / "libscipy_openblas64_.dll").read_bytes() == b"dll"
    assert (copied / "pandas.libs" / "msvcp140.dll").read_bytes() == b"dll"
