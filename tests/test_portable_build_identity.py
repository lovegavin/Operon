"""Verify one explicit Studio build without assembling complete portable runtimes."""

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


def test_portable_runtime_uses_native_scratch_and_archive_uses_destination(tmp_path, monkeypatch):
    scratch = tmp_path / "native"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    out = tmp_path / "mounted" / "release"
    wheel = tmp_path / "operon_studio-1.0.0-py3-none-any.whl"
    wheel.write_bytes(b"test wheel")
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
        return subprocess.CompletedProcess(command, 0)

    def replace(path, dest):
        assert path.parent.parent == out and dest.parent == out
        assert path.name == dest.name and path.is_file()
        return original(path, dest)

    monkeypatch.setattr(build_portable, "verify_runtime", lambda command, directory, target: None)
    monkeypatch.setattr(subprocess, "run", check)
    original = Path.replace
    monkeypatch.setattr(Path, "replace", replace)
    report = build_portable.build(runtime, build_portable.digest(runtime), wheel, out)
    archive = Path(report["archive"])
    assert seen and not list(scratch.iterdir()) and list(out.iterdir()) == [archive]
    assert build_portable.digest(archive) == report["sha256"]
    if os.name == "nt":
        with zipfile.ZipFile(archive) as bundle:
            assert bundle.read("Operon/" + exe) == b"x"
            assert bundle.getinfo("Operon/" + exe).date_time[0] == 1980
    else:
        with tarfile.open(archive) as bundle:
            assert bundle.extractfile("Operon/" + exe).read() == b"x"

    def fail(command, **opts):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        build_portable.build(runtime, build_portable.digest(runtime), wheel, out)
    assert not list(scratch.iterdir()) and list(out.iterdir()) == [archive]
    assert build_portable.digest(archive) == report["sha256"]


@pytest.fixture(scope="module")
def stamped(tmp_path_factory):
    pytest.importorskip("build")
    out = tmp_path_factory.mktemp("portable-wheel")
    source = build_portable_wheel.ROOT / "operon/__build__.py"
    before = source.read_bytes() if source.exists() else None
    result = subprocess.run([sys.executable, "-B", "scripts/build_portable_wheel.py", "--build", "37", "--out", out],
                            cwd=build_portable_wheel.ROOT, env=dict(os.environ, OPERON_BUILD="123"),
                            capture_output=True, check=True, timeout=150)
    assert (source.read_bytes() if source.exists() else None) == before
    report = json.loads(result.stdout)
    wheel = Path(report["wheel"])
    assert report["build"] == 37 and report["sha256"] == build_portable.digest(wheel)
    return wheel


def test_shared_wheel_supplies_studio_build_without_environment(stamped, tmp_path, record_property):
    with zipfile.ZipFile(stamped) as archive:
        assert archive.read("operon/__build__.py") == b"BUILD = 37\n"
        record, = (p for p in archive.namelist() if p.endswith(".dist-info/RECORD"))
        assert b"operon/__build__.py,sha256=" in archive.read(record)
        assert not any(p.startswith(("library/", ".git/", "tests/")) for p in archive.namelist())
        archive.extractall(tmp_path)
    env = {k: v for k, v in os.environ.items() if k not in ("OPERON_BUILD", "PYTHONPATH")}
    probe = """
import json
from pathlib import Path
import operon
from src.web.v0.status import product
assert Path(operon.__file__).resolve().is_relative_to(Path.cwd())
print(json.dumps(product()))
"""
    product = json.loads(subprocess.check_output([sys.executable, "-B", "-c", probe],
                                                 cwd=tmp_path, env=env, timeout=30))
    assert product["build"] == 37 and product["version"] == stamped.name.split("-")[1]
    record_property("wheel_identity", json.dumps({**product, "wheel_sha256": build_portable.digest(stamped)}))


def test_check_reads_installed_module_in_zip_and_tar(stamped, tmp_path):
    with zipfile.ZipFile(stamped) as wheel:
        stamp = wheel.read("operon/__build__.py")
    windows = tmp_path / "windows.zip"
    linux = tmp_path / "linux.tar.gz"
    module = "site-packages/operon/__build__.py"
    with zipfile.ZipFile(windows, "w") as bundle:
        bundle.writestr("Operon/python/Lib/" + module, stamp)
    with tarfile.open(linux, "w:gz") as bundle:
        info = tarfile.TarInfo("Operon/python/lib/python3.12/" + module)
        info.size = len(stamp)
        bundle.addfile(info, io.BytesIO(stamp))
    result = subprocess.check_output([sys.executable, "-B", "scripts/build_portable_wheel.py", "--build", "37",
                                      "--check", stamped, windows, linux], cwd=build_portable_wheel.ROOT, timeout=30)
    assert json.loads(result) == {"build": 37, "verified": {
        str(stamped): "operon/__build__.py", str(windows): "Operon/python/Lib/" + module,
        str(linux): "Operon/python/lib/python3.12/" + module}}
    for path in (stamped, windows, linux):
        with pytest.raises(ValueError, match="build mismatch"):
            build_portable.verify_build(path, 38)


@pytest.mark.parametrize("bad", [0, -1, True])
def test_only_positive_explicit_builds(tmp_path, bad):
    with pytest.raises(ValueError, match="positive"):
        build_portable_wheel.build_wheel(tmp_path / "output", bad)
    assert not (tmp_path / "output").exists()


def test_missing_build_rejected_only_when_requested(tmp_path):
    app = tmp_path / "operon_studio-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(app, "w") as wheel:
        wheel.writestr("operon/version.py", "BUILD = 37")
    runtime = tmp_path / "bad.tar.gz"
    runtime.write_bytes(b"invalid")
    args = (runtime, "0" * 64, app, tmp_path / "out")
    with pytest.raises(ValueError, match="missing or duplicate"):
        build_portable.build(*args, build=37)
    with pytest.raises(ValueError, match="SHA256"):
        build_portable.build(*args)
    assert not (tmp_path / "out").exists()
