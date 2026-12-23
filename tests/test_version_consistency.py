"""Product identity is independent of the fixed contracts in docs/protocol/README.md."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import operon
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


def test_release_scripts_track_the_standalone_table_distribution(tmp_path):
    project = Path("library/tables/pyproject.toml")
    table = tomllib.loads(_text(ROOT / project))["project"]
    assert table["name"] == "operon-table-library"
    wheel = f"operon_table_library-{table['version']}-py3-none-any.whl"
    scripts = ("scripts/build_windows_setup.py", "scripts/build_release.sh")
    for name in scripts:
        text = _text(ROOT / name)
        assert wheel in text
        assert "operon_library-operon-seed" not in text
        assert "build_slot_package" not in text
    (tmp_path / project).parent.mkdir(parents=True)
    (tmp_path / project).write_text(
        '[project]\nname = "operon-table-library"\nversion = "2.5.3"\n', encoding="utf-8"
    )
    (tmp_path / "scripts").mkdir()
    guard = _guard_module()
    for name in scripts:
        shutil.copyfile(ROOT / name, tmp_path / name)
    _, problems = guard.check(tmp_path)
    assert all(any(name in issue and "operon_table_library-2.5.3" in issue for issue in problems) for name in scripts)
    for name in scripts:
        (tmp_path / name).write_text(_text(tmp_path / name).replace(wheel, wheel.replace(table["version"], "2.5.3")),
                                     encoding="utf-8")
    _, problems = guard.check(tmp_path)
    assert not any("library/tables" in issue or any(name in issue for name in scripts) for issue in problems)


def test_version_consistency_script_passes():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_version_consistency.py")],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"version consistent: {version.PRODUCT}" in result.stdout


def test_strict_mode_checks_active_product_surfaces():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_version_consistency.py"), "--strict"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "strict scan clean" in result.stdout


def test_version_guard_keeps_installer_and_desktop_checks_independent_of_protocols(tmp_path):
    guard = _guard_module()
    _, problems = guard.check(tmp_path)
    assert any("scripts/install_server.py" in problem for problem in problems)
    assert any("desktop/v0/Program.cs" in problem for problem in problems)
    assert not any("docs/" in problem or "slot" in problem for problem in problems)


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


def test_product_identity_contains_no_protocol_versions():
    assert version.identity() == {
        "product": operon.__version__,
        "version": operon.__version__,
        "build": version.build_int(),
        "data_schema": "data/1",
    }


def test_version_module_does_not_advertise_interpreter_compatibility():
    pyproject = re.search(r'^version = "([^"]+)"', _text(ROOT / "pyproject.toml"), re.M).group(1)
    assert version.APP_VERSION == pyproject
    assert version.PRODUCT == pyproject
    assert not {"SLOT_ABI", "SLOT_MINORS", "COMPATIBLE_SLOT_ABIS"}.intersection(vars(version))


def test_strict_roots_come_from_pyproject(tmp_path):
    guard = _guard_module()
    configured = guard._strict_roots(ROOT)
    assert "operon_sdk" in configured and "operon" in configured
    assert {"scripts", "library/tables"} <= set(configured)
    assert not {"slots/python", "library/seed"}.intersection(configured)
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


def test_ui_rehearsal_uses_explicit_release_source():
    demo = _text(ROOT / "scripts" / "demo_trial.ps1")
    driver = _text(ROOT / "scripts" / "run_ui_e2e.py")
    assert "0.0.0" not in demo
    assert "Copy-Item -LiteralPath $releaseWheel -Destination $wheel -Force" in demo
    assert "[Parameter(Mandatory = $true)]" in demo
    assert '"--build", required=True, type=int' in driver
    assert '"--release-dir", default=None' in driver
    assert '"-ReleaseDir", str(release_dir)' in driver


def _windows_runtime_builder():
    spec = importlib.util.spec_from_file_location(
        "build_python_runtime_under_test", ROOT / "scripts" / "build_python_runtime.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    return builder


def _runtime_source(tmp_path):
    source = tmp_path / "python-home"
    site = source / "Lib" / "site-packages"
    (source / "DLLs").mkdir(parents=True)
    site.mkdir(parents=True)
    return source, site


def _runtime_manifest(tmp_path, builder, distributions):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "format": builder.MANIFEST_FORMAT, "distributions": distributions,
    }), encoding="utf-8")
    return manifest


def _fake_distribution(site, name, version, files, extra_record_rows=()):
    import hashlib
    info = site / f"{name}-{version}.dist-info"
    info.mkdir()
    for relative in files:
        path = site / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture:" + relative.encode())
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
    rows = list(files) + [f"{info.name}/METADATA", f"{info.name}/RECORD"]
    rows.extend(extra_record_rows)
    lines = []
    for row in rows:
        lines.append(f"{row},,")
    for row in rows:
        if row == f"{info.name}/METADATA":
            h = hashlib.sha256((info / "METADATA").read_bytes()).digest()
            import base64
            lines[rows.index(row)] = f"{row},sha256={base64.urlsafe_b64encode(h).rstrip(b'=').decode()},23"
    (info / "RECORD").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return info


def test_windows_analysis_runtime_manifest_is_explicitly_pinned():
    builder = _windows_runtime_builder()
    entries = builder.load_manifest(ROOT / "scripts" / "windows_analysis_runtime_manifest.json")
    versions = {builder.canonical_name(entry["name"]): entry["version"] for entry in entries}
    assert len(entries) == 149 == len(versions)
    for name in ("rdkit", "numpy", "pandas", "scipy", "scikit-learn", "torch",
                 "statsmodels", "matplotlib", "mcp", "pywin32", "python-multipart"):
        assert name in versions
    assert all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_-]*", version) for version in versions.values())
    assert any(entry["name"] == "rdkit" for entry in entries)
    assert sum(len(entry["imports"]) for entry in entries) == 176


def test_windows_runtime_builder_copies_only_selected_record_files(tmp_path):
    builder = _windows_runtime_builder()
    source, site = _runtime_source(tmp_path)
    (source / "Lib" / "unittest").mkdir()
    (source / "Lib" / "unittest" / "__init__.py").write_text("# stdlib", encoding="utf-8")
    _fake_distribution(site, "demo_pkg", "1.2.3", [
        "demo_pkg/__init__.py", "demo_pkg/data.bin", "demo_pkg/helper.pyd",
        "demo_pkg/__pycache__/ignored.pyc", "demo.libs/libtiny.dll",
    ], extra_record_rows=("../../escaped.txt",))
    (site / "demo_pkg" / "unlisted.txt").write_bytes(b"must not be copied")
    (site / "unpinned").mkdir()
    (site / "unpinned" / "ignored.py").write_text("ignored", encoding="utf-8")
    (site / "unpinned-9.dist-info").mkdir()
    manifest = _runtime_manifest(tmp_path, builder, [
        {"name": "Demo.Pkg", "version": "1.2.3", "imports": ["demo_pkg"]},
    ])
    output = tmp_path / "runtime"
    builder.build(source, output, manifest)
    copied = output / "Lib" / "site-packages"
    assert (copied / "demo_pkg" / "data.bin").read_bytes() == b"fixture:demo_pkg/data.bin"
    assert (copied / "demo_pkg" / "helper.pyd").read_bytes() == b"fixture:demo_pkg/helper.pyd"
    assert (copied / "demo.libs" / "libtiny.dll").exists()
    assert (copied / "demo_pkg-1.2.3.dist-info" / "METADATA").exists()
    assert not (copied / "demo_pkg" / "unlisted.txt").exists()
    assert not (copied / "unpinned").exists()
    assert not (copied / "demo_pkg" / "__pycache__").exists()
    assert not (output / "escaped.txt").exists()
    assert (copied / "sniffio.py").exists()
    # NumPy's public lazy exports import unittest, so it is part of the runtime.
    assert (output / "Lib" / "unittest" / "__init__.py").exists()


def test_windows_runtime_builder_rejects_bad_pins_without_deleting_existing_output(tmp_path):
    builder = _windows_runtime_builder()
    source, site = _runtime_source(tmp_path)
    _fake_distribution(site, "demo_pkg", "1.2.3", ["demo_pkg/__init__.py"])
    output = tmp_path / "runtime"
    output.mkdir()
    (output / "previous.txt").write_text("keep", encoding="utf-8")
    for pin, message in [
        ({"name": "absent", "version": "1.0", "imports": ["absent"]}, "missing distribution"),
        ({"name": "demo-pkg", "version": "9.9.9", "imports": ["demo_pkg"]}, "version mismatch"),
    ]:
        manifest = _runtime_manifest(tmp_path, builder, [pin])
        import pytest
        with pytest.raises(builder.RuntimeBuildError, match=message):
            builder.build(source, output, manifest)
        assert (output / "previous.txt").read_text(encoding="utf-8") == "keep"
    manifest = tmp_path / "malformed.json"
    manifest.write_text('{"format":"wrong","distributions":[]}', encoding="utf-8")
    import pytest
    with pytest.raises(builder.RuntimeBuildError, match="expected format"):
        builder.build(source, output, manifest)
    assert (output / "previous.txt").exists()



def test_windows_runtime_builder_requires_record_before_deleting_existing_output(tmp_path):
    builder = _windows_runtime_builder()
    source, site = _runtime_source(tmp_path)
    info = _fake_distribution(site, "demo_pkg", "1.2.3", ["demo_pkg/__init__.py"])
    (info / "RECORD").unlink()
    manifest = _runtime_manifest(tmp_path, builder, [
        {"name": "demo-pkg", "version": "1.2.3", "imports": ["demo_pkg"]},
    ])
    output = tmp_path / "runtime"
    output.mkdir()
    (output / "previous.txt").write_text("keep", encoding="utf-8")
    import pytest
    with pytest.raises(builder.RuntimeBuildError, match="has no RECORD"):
        builder.build(source, output, manifest)
    assert sorted(path.name for path in output.iterdir()) == ["previous.txt"]
    assert (output / "previous.txt").read_text(encoding="utf-8") == "keep"


def test_windows_runtime_builder_requires_record_file_before_deleting_existing_output(tmp_path):
    builder = _windows_runtime_builder()
    source, site = _runtime_source(tmp_path)
    _fake_distribution(site, "demo_pkg", "1.2.3", ["demo_pkg/__init__.py"])
    (site / "demo_pkg" / "__init__.py").unlink()
    manifest = _runtime_manifest(tmp_path, builder, [
        {"name": "demo-pkg", "version": "1.2.3", "imports": ["demo_pkg"]},
    ])
    output = tmp_path / "runtime"
    output.mkdir()
    (output / "previous.txt").write_text("keep", encoding="utf-8")
    import pytest
    with pytest.raises(builder.RuntimeBuildError, match="names a missing file"):
        builder.build(source, output, manifest)
    assert sorted(path.name for path in output.iterdir()) == ["previous.txt"]
    assert (output / "previous.txt").read_text(encoding="utf-8") == "keep"
