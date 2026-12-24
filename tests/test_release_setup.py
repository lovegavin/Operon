"""Offline build boundaries for docs/protocol/{README,operator-library}.md."""

from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

from scripts import build_windows_setup as setup, package_release, package_studio, portable_tables


ROOT = Path(__file__).resolve().parents[1]
BUILD = 901
APP = f"operon-1.0.0-{BUILD}.zip"
STUDIO = f"studio-1.0.0-{BUILD}.zip"
WHEEL = Path("packages") / setup.TABLE_WHEEL


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    out = tmp_path_factory.mktemp("setup-inputs")
    with pytest.MonkeyPatch.context() as env:
        env.setenv("SOURCE_DATE_EPOCH", "0")
        env.setenv("PIP_NO_INDEX", "1")
        env.setenv("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        setup.build_table_wheel(out)
        package_release.build_release(build=BUILD, out_dir=out)
        package_studio.build_studio(build=BUILD, out_dir=out)
    return out


def test_only_the_verified_table_wheel_is_distributed_separately(inputs, tmp_path):
    assert list((inputs / "packages").iterdir()) == [inputs / WHEEL]
    files = portable_tables._verified(inputs / WHEEL)
    assert set(files) == portable_tables.layout(portable_tables.ALL)
    for member, content in files.items():
        assert content == (ROOT / "library/tables" / member).read_bytes()
    with zipfile.ZipFile(inputs / APP) as archive:
        assert "operon/capsules/interpreter.py" in archive.namelist()
        assert not any(name.startswith("library/") or name.lower().endswith((".whl", ".opslot"))
                       for name in archive.namelist())
    portable_tables.install(inputs / WHEEL, tmp_path / "tables")
    assert (tmp_path / "tables/table.m49_region/operator.py").is_file()
    portable_tables.remove(tmp_path / "tables")
    assert not (tmp_path / "tables").exists()


def test_incomplete_table_source_cannot_produce_a_release_wheel(tmp_path, monkeypatch):
    source = tmp_path / "source"
    tables = shutil.copytree(ROOT / "library/tables", source / "library/tables",
                             ignore=shutil.ignore_patterns("table.m49_region"))
    monkeypatch.setattr(setup, "ROOT", source)
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    out = tmp_path / "release"
    out.mkdir()
    with pytest.raises(ValueError, match="complete table library"):
        setup.build_table_wheel(out)
    assert not list(out.iterdir())
    assert not (tables / "build").exists()


@pytest.fixture
def candidate(inputs, tmp_path, monkeypatch):
    source = tmp_path / "checkout"
    release = shutil.copytree(inputs, tmp_path / "candidate")
    monkeypatch.setattr(setup, "ROOT", source)
    monkeypatch.setattr(setup, "CSC", source / "csc.exe")
    # The staging checks stop before compilation. No synthetic executable is distributed.
    for name in ("build/python-runtime/python.exe", "build/desktop/Operon Studio.exe", "csc.exe"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test input only")
    monkeypatch.setattr(setup, "_compile", lambda *args: pytest.fail("compiler unexpectedly invoked"))
    return release


@pytest.mark.parametrize("missing", [APP, STUDIO, WHEEL, "build/python-runtime/python.exe",
                                     "build/desktop/Operon Studio.exe", "csc.exe"])
def test_missing_inputs_fail_before_setup_compilation(candidate, missing):
    path = candidate / missing if missing in (APP, STUDIO, WHEEL) else setup.ROOT / missing
    path.unlink()
    with pytest.raises(ValueError, match="missing or empty") as failure:
        setup.build(candidate / APP, candidate, BUILD)
    assert path.name in str(failure.value)
    assert not list(candidate.glob("*.exe"))


@pytest.mark.parametrize("location", [APP, STUDIO, WHEEL, "runtime", "packages", "output"])
def test_reject_retired_packages_without_deleting_existing_files(candidate, location):
    name = "stale.OpSLOT"
    if location in (APP, STUDIO, WHEEL):
        path = candidate / location
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("nested/" + name, b"retired")
    else:
        base = {"runtime": setup.ROOT / "build/python-runtime", "packages": candidate / "packages",
                "output": candidate}[location]
        path = base / name
        path.write_bytes(b"retired")
    original = path.read_bytes()
    with pytest.raises(ValueError):
        setup.build(candidate / APP, candidate, BUILD)
    assert path.read_bytes() == original
    assert not list(candidate.glob("*.exe"))


def test_retired_seed_wheel_in_output_directory_is_not_redistributed(candidate):
    old = candidate / "operon_library-operon-seed-1.0.0-py3-none-any.whl"
    old.write_bytes(b"retired")
    with pytest.raises(ValueError, match="unexpected package"):
        setup.build(candidate / APP, candidate, BUILD)
    assert old.read_bytes() == b"retired"
    assert not list(candidate.glob("*.exe"))


def test_setup_stages_only_requested_inputs_and_leaves_siblings_alone(candidate, tmp_path, monkeypatch):
    out = tmp_path / "windows"
    stale = candidate / "old.opslot"
    stale.write_bytes(b"retired")
    (candidate / "old.whl").write_bytes(b"unrelated")
    staged = []

    def inspect(staging, source, target, *options):
        staged.append(staging)
        payload = staging / "payload"
        assert {p.relative_to(payload).as_posix() for p in payload.rglob("*") if p.is_file()} == {
            APP, STUDIO, "desktop/Operon Studio.exe", "python-runtime/python.exe",
        }
        raise ValueError("stop before compilation")

    monkeypatch.setattr(setup, "_compile", inspect)
    with pytest.raises(ValueError, match="stop before compilation"):
        setup.build(candidate / APP, out, BUILD)
    assert staged and not staged[0].exists()
    assert stale.read_bytes() == b"retired"
    assert not list(out.iterdir())


def test_renamed_archive_cannot_be_mixed_with_another_build(candidate):
    renamed = candidate / f"operon-1.0.0-{BUILD + 1}.zip"
    (candidate / APP).rename(renamed)
    with pytest.raises(ValueError, match="manifest build mismatch"):
        setup.build(renamed, candidate, BUILD + 1)


def test_compiler_must_actually_produce_the_binary(tmp_path, monkeypatch):
    def empty_output(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", empty_output)
    with pytest.raises(ValueError, match="missing or empty"):
        setup._compile(tmp_path, "Uninstaller.cs", tmp_path / "uninstaller.exe")


@pytest.mark.skipif(sys.platform != "win32" or not setup.CSC.is_file(), reason="Windows .NET Framework compiler")
def test_compile_setup_sources_without_creating_an_installer(tmp_path):
    for name in ("Setup", "Uninstaller"):
        target = tmp_path / (name + ".dll")
        setup._compile(tmp_path, name + ".cs", target, "/target:library", "/r:System.Drawing.dll",
                       "/r:System.IO.Compression.FileSystem.dll")
        assert target.read_bytes()[:2] == b"MZ"


@pytest.mark.skipif(sys.platform == "win32", reason="WSL release coordinator")
def test_release_coordinator_reports_missing_inputs_before_writing_archives(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = shutil.copyfile(ROOT / "scripts/build_release.sh", scripts / "build_release.sh")
    subprocess.run(["bash", "-n", script], check=True)
    result = subprocess.run(["bash", script, str(BUILD), "out"], cwd=tmp_path, capture_output=True,
                            text=True, timeout=15)
    assert result.returncode == 1
    for name in ("build/python-runtime-linux/bin/python3", "build/python-runtime/python.exe",
                 "build/desktop/Operon Studio.exe", "library/tables/pyproject.toml", "assets/tables/m49-regions.csv"):
        assert name in result.stderr
    assert not list((tmp_path / "out").iterdir())
    checksums = script.read_text(encoding="utf-8").split("=== SHA256SUMS ===", 1)[1].split("> SHA256SUMS", 1)[0]
    assert {WHEEL.name, "m49-regions.csv"} <= set(checksums.split())
