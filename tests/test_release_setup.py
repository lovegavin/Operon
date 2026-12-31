"""Offline build boundaries for docs/protocol/{README,operator-library}.md."""

import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest

from scripts import build_operator_runtime, build_platform_packages, install_server
from scripts import build_windows_setup as setup, package_release, package_studio, portable_tables
from test_install_wheels import check_table_members


ROOT = Path(__file__).resolve().parents[1]
BUILD = 901
APP = f"operonsi-1.1.1-{BUILD}.zip"
STUDIO = f"studio-1.1.1-{BUILD}.zip"
WHEEL = Path("packages") / setup.TABLE_WHEEL


def test_archived_transfer_preserves_exact_published_names():
    from scripts.assemble_release_asset import load_transfer

    raw = (ROOT / ".github/release-transfer.json").read_bytes()
    manifest, setup_name = load_transfer(raw)
    assert manifest["filename"] == "Operon-5.3.0-rc3-acceptance.zip"
    assert setup_name == "Operon_Setup.exe"
    assert sum(p["bytes"] for p in manifest["parts"]) == manifest["bytes"]
    with pytest.raises(ValueError, match="Archived transfer"):
        load_transfer(raw.replace(b"operon-rc", b"operonsi-rc"))

    candidate = {"release_id": 1, "parts": [{"name": "operonsi-rc1234-transfer-000.part"}]}
    assert load_transfer(json.dumps(candidate).encode()) == (candidate, "OperonSI_Setup.exe")
    with pytest.raises(ValueError, match="part name"):
        load_transfer(json.dumps(candidate).replace("operonsi-rc", "operon-rc").encode())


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


def test_standalone_table_fixture_is_valid_and_excluded_from_the_application(inputs, tmp_path):
    assert list((inputs / "packages").iterdir()) == [inputs / WHEEL]
    files = portable_tables._verified(inputs / WHEEL)
    assert set(files) == portable_tables.layout(portable_tables.ALL)
    check_table_members(files, ROOT / "library/tables")
    with zipfile.ZipFile(inputs / APP) as archive:
        assert "operonsi/capsules/interpreter.py" in archive.namelist()
        assert not any(name.startswith("library/") or name.lower().endswith((".whl", ".opslot"))
                       for name in archive.namelist())
    portable_tables.install(inputs / WHEEL, tmp_path / "tables")
    assert (tmp_path / "tables/table.m49_region/operator.py").is_file()
    portable_tables.remove(tmp_path / "tables")
    assert not (tmp_path / "tables").exists()


def test_current_setup_iris_uses_a_private_fixture_outside_the_release(tmp_path, monkeypatch):
    from operonsi.version import release_stamp
    from test_studio_windows_setup import _studio_wheel

    monkeypatch.delenv("OPERONSI_TEST_TABLE_WHEEL", raising=False)
    monkeypatch.delenv("OPERONSI_TEST_STUDIO_TABLE_SHA256", raising=False)
    release = tmp_path / "studio"
    release.mkdir()
    wheel, version = _studio_wheel(release, release_stamp(), tmp_path)
    assert not list(release.iterdir())
    assert wheel == tmp_path / WHEEL and version == WHEEL.name.split("-")[1]
    assert set(portable_tables._verified(wheel)) == portable_tables.layout(portable_tables.ALL)


def test_table_build_repeats_across_file_modes_and_honors_explicit_epoch(inputs, tmp_path, monkeypatch,
                                                                       record_property):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    first = setup.build_table_wheel(tmp_path)
    source = tmp_path / "source"
    copy = shutil.copytree(ROOT / "library/tables", source / "library/tables",
                           ignore=shutil.ignore_patterns("*.egg-info", "build", "dist", "__pycache__"))
    for member in copy.glob("*/*"):
        if member.is_file():
            member.chmod(0o755)
    monkeypatch.setattr(setup, "ROOT", source)
    second = setup.build_table_wheel(source)
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as archive, zipfile.ZipFile(inputs / WHEEL) as explicit:
        assert archive.namelist() == explicit.namelist()
        record, = (name for name in archive.namelist() if name.endswith(".dist-info/RECORD"))
        rows = list(csv.reader(archive.read(record).decode().splitlines()))
        assert [row[0] for row in rows] == archive.namelist()
        assert rows[-1] == [record, "", ""]
        for name, digest, size in rows[:-1]:
            data = archive.read(name)
            encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            assert digest == "sha256=" + encoded and int(size) == len(data)
        for item in archive.infolist():
            name = item.filename
            assert item.date_time == (2025, 1, 1, 0, 0, 0)
            assert explicit.getinfo(name).date_time == (1980, 1, 1, 0, 0, 0)
            assert item.create_system == 3
            assert item.external_attr >> 16 == (0o100664 if name == record else 0o100644)
            assert archive.read(name) == explicit.read(name)
            if name.endswith(".dist-info/METADATA"):
                assert b"\r" not in archive.read(name)
        generator, = (name for name in archive.namelist() if name.endswith(".dist-info/WHEEL"))
        backend = archive.read(generator).decode().splitlines()
    reference = os.getenv("OPERONSI_TEST_TABLE_REBUILD_REFERENCE")
    if reference:
        assert first.read_bytes() == Path(reference).read_bytes()
    report = dict(backend=backend, wheel=first.name, sha256=hashlib.sha256(first.read_bytes()).hexdigest(),
                  builds=2, members=len(rows), compared_to_archive=bool(reference))
    record_property("table_rebuild", json.dumps(report))


def test_source_distribution_rebuilds_the_same_wheel_offline(inputs, tmp_path):
    stage = shutil.copytree(ROOT / "library/tables", tmp_path / "tables",
                            ignore=shutil.ignore_patterns("*.egg-info", "build", "dist", "__pycache__"))
    env = {key: value for key, value in os.environ.items() if not key.startswith(("PYTHONPATH", "OPERONSI_"))}
    env.update(SOURCE_DATE_EPOCH="0", PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    build = [sys.executable, "-B", "-m", "build", "--no-isolation"]
    subprocess.run([*build, "--sdist"], env={**env, "OPERONSI_TABLE_BUILD_ROOT": str(ROOT)},
                   cwd=stage, check=True, timeout=120, stdout=subprocess.DEVNULL)
    source, = (stage / "dist").glob("*.tar.gz")
    with tarfile.open(source) as archive:
        archive.extractall(tmp_path / "rebuild", filter="data")
    standalone, = (tmp_path / "rebuild").iterdir()
    subprocess.run([*build, "--wheel", "--outdir", tmp_path], env=env,
                   cwd=standalone, check=True, timeout=120, stdout=subprocess.DEVNULL)
    assert (tmp_path / WHEEL.name).read_bytes() == (inputs / WHEEL).read_bytes()
    assert not list(stage.rglob("*.md")) and not list(standalone.rglob("*.md"))
    (standalone / "chart.bar/validation.json").unlink()
    rejected = subprocess.run([*build, "--wheel"], env=env, cwd=standalone, timeout=120, capture_output=True)
    assert rejected.returncode and not list((standalone / "dist").glob("*.whl"))


def test_platforms_carry_original_attributions_once_in_the_root_zip(inputs, tmp_path):
    release = inputs / APP
    notices = (ROOT / "THIRD_PARTY_NOTICES").rglob("*")
    expected = {p.relative_to(ROOT).as_posix(): p.read_bytes()
                for p in (ROOT / "LICENSE", ROOT / "NOTICE", *notices) if p.is_file()}
    assert {"LICENSE", "NOTICE"} < expected.keys()
    manifest = install_server.read_manifest(release)
    digests = {entry["path"]: entry["sha256"] for entry in manifest["files"]}
    install_server.verify_archive(release, manifest)
    extracted = tmp_path / "release"
    install_server.extract_release(release, manifest, extracted)
    with zipfile.ZipFile(release) as archive:
        for name, data in expected.items():
            assert archive.namelist().count(name) == 1
            assert archive.read(name) == (extracted / name).read_bytes() == data
            assert digests[name] == hashlib.sha256(data).hexdigest()
    windows = build_platform_packages.build_windows(release, tmp_path, BUILD)
    with zipfile.ZipFile(windows) as wrapper:
        assert wrapper.namelist().count(APP) == 1 and wrapper.read(APP) == release.read_bytes()
        assert expected.keys().isdisjoint(wrapper.namelist())
    linux = build_platform_packages.build_linux(release, tmp_path, BUILD)
    with tarfile.open(linux) as wrapper:
        prefix = f"operonsi-{BUILD}/"
        assert wrapper.getnames().count(prefix + APP) == 1
        assert wrapper.extractfile(prefix + APP).read() == release.read_bytes()
        assert expected.keys().isdisjoint(name.removeprefix(prefix) for name in wrapper.getnames())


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
    shutil.copytree(ROOT / "THIRD_PARTY_NOTICES", source / "THIRD_PARTY_NOTICES")
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(ROOT / name, source / name)
    release = shutil.copytree(inputs, tmp_path / "candidate", ignore=shutil.ignore_patterns("packages"))
    monkeypatch.setattr(setup, "ROOT", source)
    monkeypatch.setattr(setup, "CSC", source / "csc.exe")
    # The staging checks stop before compilation. No synthetic executable is distributed.
    for name in ("build/python-runtime/python.exe", "build/desktop/OperonSI Studio.exe", "csc.exe"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test input only")
    monkeypatch.setattr(setup, "_compile", lambda *args: pytest.fail("compiler unexpectedly invoked"))
    return release


@pytest.mark.parametrize("missing", [APP, STUDIO, "build/python-runtime/python.exe",
                                     "build/desktop/OperonSI Studio.exe", "csc.exe"])
def test_missing_inputs_fail_before_setup_compilation(candidate, missing):
    path = candidate / missing if missing in (APP, STUDIO) else setup.ROOT / missing
    path.unlink()
    with pytest.raises(ValueError, match="missing or empty") as failure:
        setup.build(candidate / APP, candidate, BUILD)
    assert path.name in str(failure.value)
    assert not list(candidate.glob("*.exe"))


@pytest.mark.parametrize("location", [APP, STUDIO, "runtime", "packages", "output"])
def test_reject_retired_packages_without_deleting_existing_files(candidate, location):
    name = "stale.OpSLOT"
    if location in (APP, STUDIO):
        path = candidate / location
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("nested/" + name, b"retired")
    else:
        base = {"runtime": setup.ROOT / "build/python-runtime", "packages": candidate / "packages",
                "output": candidate}[location]
        base.mkdir(exist_ok=True)
        path = base / name
        path.write_bytes(b"retired")
    original = path.read_bytes()
    with pytest.raises(ValueError):
        setup.build(candidate / APP, candidate, BUILD)
    assert path.read_bytes() == original
    assert not list(candidate.glob("*.exe"))


@pytest.mark.parametrize("filename", ["operonsi_library-operonsi-seed-1.0.0-py3-none-any.whl", WHEEL.name])
def test_retired_wheel_in_output_directory_is_not_redistributed(candidate, filename):
    old = candidate / filename
    old.write_bytes(b"retired")
    with pytest.raises(ValueError, match="unexpected package"):
        setup.build(candidate / APP, candidate, BUILD)
    assert old.read_bytes() == b"retired"
    assert not list(candidate.glob("*.exe"))


def test_setup_rejects_stale_test_packages_and_runtime_copies(candidate, inputs, tmp_path):
    assert not (candidate / "packages").exists()
    (candidate / "packages").mkdir()
    old = shutil.copyfile(inputs / WHEEL, candidate / WHEEL)
    with pytest.raises(ValueError, match="existing build output"):
        setup.build(candidate / APP, candidate, BUILD)
    assert old.read_bytes() == (inputs / WHEEL).read_bytes()
    runtime = setup.ROOT / "build/python-runtime"
    for path in (runtime / WHEEL.name, runtime / "site-packages/library/tables/operator.py"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"stale")
        with pytest.raises(ValueError, match="unexpected package in runtime"):
            setup.build(candidate / APP, tmp_path / "out", BUILD)
        assert path.read_bytes() == b"stale"
        path.unlink()


def test_setup_rejects_a_self_consistent_root_missing_a_notice(candidate):
    path = candidate / APP
    with zipfile.ZipFile(path) as archive:
        document = json.loads(archive.read("release.json"))
        omitted = next(p.name for p in (ROOT / "THIRD_PARTY_NOTICES").iterdir() if p.is_file())
        document["files"] = [row for row in document["files"] if row["path"] != "THIRD_PARTY_NOTICES/" + omitted]
        members = [(row["path"], archive.read(row["path"])) for row in document["files"]]
    path.write_bytes(package_release._zip_bytes(members, document))
    with pytest.raises(ValueError, match="attribution"):
        setup.build(path, candidate, BUILD)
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
            APP, STUDIO, "desktop/OperonSI Studio.exe", "python-runtime/python.exe",
        }
        assert (payload / APP).read_bytes() == (candidate / APP).read_bytes()
        raise ValueError("stop before compilation")

    monkeypatch.setattr(setup, "_compile", inspect)
    with pytest.raises(ValueError, match="stop before compilation"):
        setup.build(candidate / APP, out, BUILD)
    assert staged and not staged[0].exists()
    assert stale.read_bytes() == b"retired"
    assert not list(out.iterdir())


def test_renamed_archive_cannot_be_mixed_with_another_build(candidate):
    renamed = candidate / f"operonsi-1.1.1-{BUILD + 1}.zip"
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
def test_release_coordinator_reports_missing_inputs_before_writing_archives(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_OPERATOR_RUNTIME", raising=False)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = shutil.copyfile(ROOT / "scripts/build_release.sh", scripts / "build_release.sh")
    subprocess.run(["bash", "-n", script], check=True)
    result = subprocess.run(["bash", script, str(BUILD), "out"], cwd=tmp_path, capture_output=True,
                            text=True, timeout=15)
    assert result.returncode == 1
    for name in ("build/python-runtime-linux/bin/python3", "build/python-runtime/python.exe",
                 "build/desktop/OperonSI Studio.exe", "assets/tables/m49-regions.csv",
                 "build/operator-assets/" + build_operator_runtime.FILENAME):
        assert name in result.stderr
    assert "library/tables" not in result.stderr
    assert not list((tmp_path / "out").iterdir())
    checksums = script.read_text(encoding="utf-8").split("=== SHA256SUMS ===", 1)[1].split("> SHA256SUMS", 1)[0]
    assert {"m49-regions.csv", '"$RUNTIME_FILE"'} <= set(checksums.split())
    assert ".whl" not in checksums and "packages/" not in checksums


def test_publish_runtime_only_by_digest_as_a_separate_file(tmp_path):
    from runtime_assets import runtime_path

    wrong = tmp_path / "wrong.zip"
    wrong.write_bytes(b"uncertified archive")
    target = tmp_path / build_operator_runtime.FILENAME
    with pytest.raises(ValueError):
        build_operator_runtime.publish(wrong, tmp_path)
    assert not target.exists()
    original = runtime_path()
    receipt = build_operator_runtime.publish(original, tmp_path)
    assert receipt == {"filename": target.name, "sha256": build_operator_runtime.SHA256,
                       "size": build_operator_runtime.SIZE}
    assert hashlib.sha256(target.read_bytes()).hexdigest() == receipt["sha256"]
    with pytest.raises(FileExistsError):
        build_operator_runtime.publish(original, tmp_path)
    assert original.read_bytes() == target.read_bytes()
