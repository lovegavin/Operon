"""Verify one explicit Studio build without assembling complete portable runtimes."""

import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import zipfile

import pytest

from scripts import build_portable, build_portable_wheel


@pytest.mark.parametrize("windows", [False, True])
def test_rebuilt_archive_preserves_real_files_and_has_no_temporary_launchers(tmp_path, windows):
    archives = []
    for i in (1, 2):
        root = tmp_path / ("scratch" * i) / "OperonSI"
        scripts = root / ("python/Scripts" if windows else "python/bin")
        site = root / ("python/Lib" if windows else "python/lib/python3.12") / "site-packages"
        scripts.mkdir(parents=True)
        record = site / "example-1.dist-info/RECORD"
        record.parent.mkdir(parents=True)
        keep = scripts / ("pip.exe" if windows else "pip")
        drop = scripts / ("agent.exe" if windows else "agent")
        keep.write_bytes(b"original runtime")
        keep.chmod(0o755)
        drop.write_bytes(os.fsencode(root))
        (site / "data,1").write_bytes(b"contents")
        relative = lambda p: Path(os.path.relpath(p, site)).as_posix()
        rows = [[relative(keep), "sha256=aaa", "16"], ["data,1", "sha256=bbb", "8"],
                ["example-1.dist-info/RECORD", "", ""]]
        with record.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([*rows, [relative(drop), "sha256=" + str(i), "88"]])
        untouched = site / "other-1.dist-info/RECORD"
        untouched.parent.mkdir()
        untouched.write_bytes(b"other-1.dist-info/RECORD,,\r\n")
        build_portable._prune_shims(scripts, {keep})
        assert keep.read_bytes() == b"original runtime" and not drop.exists()
        with record.open(newline="", encoding="utf-8") as f:
            assert list(csv.reader(f)) == rows
        assert untouched.read_bytes() == b"other-1.dist-info/RECORD,,\r\n"
        cache = site / "__pycache__"
        cache.mkdir()
        (cache / "volatile.pyc").write_text(str(i))
        os.utime(keep, (i * 1000000000, i * 1000000000))
        archive = root.parent / (str(i) + (".zip" if windows else ".tar.gz"))
        build_portable._archive(root, archive, windows)
        member = keep.relative_to(root.parent).as_posix()
        if windows:
            with zipfile.ZipFile(archive) as z:
                assert z.read(member) == keep.read_bytes()
                assert {item.date_time for item in z.infolist()} == {(1980, 1, 1, 0, 0, 0)}
                names = z.namelist()
        else:
            with tarfile.open(archive) as t:
                assert t.extractfile(member).read() == keep.read_bytes()
                if os.name != "nt":
                    assert t.getmember(member).mode & 0o111
                assert {item.mtime for item in t} == {315532800}
                names = t.getnames()
        assert all("__pycache__" not in name and not name.endswith("/" + drop.name) for name in names)
        archives.append(archive.read_bytes())
    assert archives[0] == archives[1]


def test_linux_resolution_uses_target_libc_even_on_newer_builder():
    options = build_portable._wheel_platforms("linux-x86_64.tar.gz")
    tags = options[1::2]
    assert options[::2] == ["--platform"] * len(tags)
    assert {"manylinux2014_x86_64", "manylinux_2_17_x86_64", "manylinux_2_12_x86_64"} <= set(tags)
    assert not set(tags) & {"linux_x86_64", "manylinux_2_27_x86_64", "manylinux_2_34_x86_64"}
    for platform in ("windows-x86_64.zip", "macos-arm64.tar.gz", "macos-x86_64.tar.gz"):
        assert build_portable._wheel_platforms(platform) == []


@pytest.mark.parametrize("include_table_data", [False, True])
def test_portable_runtime_uses_native_scratch_and_archive_uses_destination(tmp_path, monkeypatch, include_table_data):
    scratch = tmp_path / "native"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    out = tmp_path / "mounted" / "release"
    wheel = tmp_path / "operonsi_studio-1.0.0-py3-none-any.whl"
    wheel.write_bytes(b"test wheel")
    local = tmp_path / "operonsi_table_library-1.4.2-py3-none-any.whl"
    local.write_bytes(b"private test fixture")
    runtime = tmp_path / "runtime.tar.gz"
    exe = "python/python.exe" if os.name == "nt" else "python/bin/python3"
    with tarfile.open(runtime, "w:gz") as bundle:
        entry = tarfile.TarInfo(exe)
        entry.size = 1
        bundle.addfile(entry, io.BytesIO(b"x"))
    seen = []

    def check(command, *, cwd, **options):
        assert Path(cwd).is_relative_to(scratch.resolve())
        assert Path(command[0]).is_file()
        seen.append(str(command[0]))
        if "download" in command:
            target = build_portable.archive_target(sys.platform, build_portable.platform.machine())
            expected = build_portable._wheel_platforms(target)
            assert [command[i + 1] for i, arg in enumerate(command) if arg == "--platform"] == expected[1::2]
        return subprocess.CompletedProcess(command, 0)

    def replace(path, dest):
        assert path.parent.parent == out and dest.parent == out
        assert path.name == dest.name and path.is_file()
        return original(path, dest)

    monkeypatch.setattr(build_portable, "verify_runtime", lambda command, directory, target: None)
    monkeypatch.setattr(subprocess, "run", check)
    original = Path.replace
    monkeypatch.setattr(Path, "replace", replace)
    report = build_portable.build(runtime, build_portable.digest(runtime), wheel, out,
                                  include_table_data=include_table_data)
    archive = Path(report["archive"])
    expected = {archive}
    if include_table_data:
        expected.add(out / "m49-regions.csv")
        assert report["table_data"]["sha256"] == build_portable.digest(out / "m49-regions.csv")
    else:
        assert "table_data" not in report
    assert "table_library" not in report and local.read_bytes() == b"private test fixture"
    assert seen and not list(scratch.iterdir()) and set(out.iterdir()) == expected
    assert build_portable.digest(archive) == report["sha256"]
    if os.name == "nt":
        with zipfile.ZipFile(archive) as bundle:
            assert bundle.read("OperonSI/" + exe) == b"x"
            assert bundle.getinfo("OperonSI/" + exe).date_time[0] == 1980
    else:
        with tarfile.open(archive) as bundle:
            assert bundle.extractfile("OperonSI/" + exe).read() == b"x"

    def fail(command, **opts):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        build_portable.build(runtime, build_portable.digest(runtime), wheel, out)
    assert not list(scratch.iterdir()) and set(out.iterdir()) == expected
    assert build_portable.digest(archive) == report["sha256"]


@pytest.fixture(scope="module")
def stamped(tmp_path_factory):
    pytest.importorskip("build")
    out = tmp_path_factory.mktemp("portable-wheel")
    source = build_portable_wheel.ROOT / "operonsi/__build__.py"
    before = source.read_bytes() if source.exists() else None
    result = subprocess.run([sys.executable, "-B", "scripts/build_portable_wheel.py", "--build", "37", "--out", out],
                            cwd=build_portable_wheel.ROOT, env=dict(os.environ, OPERONSI_BUILD="123"),
                            capture_output=True, check=True, timeout=150)
    assert (source.read_bytes() if source.exists() else None) == before
    report = json.loads(result.stdout)
    wheel = Path(report["wheel"])
    assert report["build"] == 37 and report["sha256"] == build_portable.digest(wheel)
    return wheel


def test_shared_wheel_supplies_studio_build_without_environment(stamped, tmp_path, record_property):
    with zipfile.ZipFile(stamped) as archive:
        assert archive.read("operonsi/__build__.py") == b"BUILD = 37\n"
        record, = (p for p in archive.namelist() if p.endswith(".dist-info/RECORD"))
        assert b"operonsi/__build__.py,sha256=" in archive.read(record)
        assert not any(p.startswith(("library/", ".git/", "tests/")) for p in archive.namelist())
        archive.extractall(tmp_path)
    env = {k: v for k, v in os.environ.items() if k not in ("OPERONSI_BUILD", "PYTHONPATH")}
    probe = """
import json
from pathlib import Path
import operonsi
from src.web.v0.status import product
assert Path(operonsi.__file__).resolve().is_relative_to(Path.cwd())
print(json.dumps(product()))
"""
    product = json.loads(subprocess.check_output([sys.executable, "-B", "-c", probe],
                                                 cwd=tmp_path, env=env, timeout=30))
    assert product["build"] == 37 and product["version"] == stamped.name.split("-")[1]
    record_property("wheel_identity", json.dumps({**product, "wheel_sha256": build_portable.digest(stamped)}))


def test_check_reads_installed_module_in_zip_and_tar(stamped, tmp_path):
    with zipfile.ZipFile(stamped) as wheel:
        stamp = wheel.read("operonsi/__build__.py")
    windows = tmp_path / "windows.zip"
    linux = tmp_path / "linux.tar.gz"
    module = "site-packages/operonsi/__build__.py"
    with zipfile.ZipFile(windows, "w") as bundle:
        bundle.writestr("OperonSI/python/Lib/" + module, stamp)
    with tarfile.open(linux, "w:gz") as bundle:
        info = tarfile.TarInfo("OperonSI/python/lib/python3.12/" + module)
        info.size = len(stamp)
        bundle.addfile(info, io.BytesIO(stamp))
    result = subprocess.check_output([sys.executable, "-B", "scripts/build_portable_wheel.py", "--build", "37",
                                      "--check", stamped, windows, linux], cwd=build_portable_wheel.ROOT, timeout=30)
    assert json.loads(result) == {"build": 37, "verified": {
        str(stamped): "operonsi/__build__.py", str(windows): "OperonSI/python/Lib/" + module,
        str(linux): "OperonSI/python/lib/python3.12/" + module}}
    for path in (stamped, windows, linux):
        with pytest.raises(ValueError, match="build mismatch"):
            build_portable.verify_build(path, 38)


@pytest.mark.parametrize("bad", [0, -1, True])
def test_only_positive_explicit_builds(tmp_path, bad):
    with pytest.raises(ValueError, match="positive"):
        build_portable_wheel.build_wheel(tmp_path / "output", bad)
    assert not (tmp_path / "output").exists()


def test_missing_build_rejected_only_when_requested(tmp_path):
    app = tmp_path / "operonsi_studio-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(app, "w") as wheel:
        wheel.writestr("operonsi/version.py", "BUILD = 37")
    runtime = tmp_path / "bad.tar.gz"
    runtime.write_bytes(b"invalid")
    args = (runtime, "0" * 64, app, tmp_path / "out")
    with pytest.raises(ValueError, match="missing or duplicate"):
        build_portable.build(*args, build=37)
    with pytest.raises(ValueError, match="SHA256"):
        build_portable.build(*args)
    assert not (tmp_path / "out").exists()


def test_studio_wheel_defaults_to_product_version(tmp_path):
    from operonsi.version import PRODUCT, release_stamp

    out = tmp_path / "version"
    command = [sys.executable, "-B", "scripts/build_portable_wheel.py"]
    result = subprocess.run([*command, "--out", out], cwd=build_portable_wheel.ROOT,
                            env=dict(os.environ, OPERONSI_BUILD="123"), check=True,
                            capture_output=True, text=True, timeout=150)
    report = json.loads(result.stdout)
    wheel = Path(report["wheel"])
    assert wheel.name == f"operonsi_studio-{PRODUCT}-py3-none-any.whl"
    assert report["build"] == release_stamp(PRODUCT)
    data = subprocess.check_output([*command, "--check", wheel], cwd=build_portable_wheel.ROOT)
    assert json.loads(data)["verified"] == {str(wheel): "operonsi/__build__.py"}
    assert release_stamp("1.0.99") < release_stamp("1.1.0") < release_stamp("2.0.0")
    for invalid in ("01.0.1", "1.65536.0", "1.0.-1", "1.0.1.2"):
        with pytest.raises(ValueError):
            release_stamp(invalid)
