"""Unpack and use the standalone Studio release without a system Python on PATH."""

import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import time
import zipfile

import pytest

from scripts import build_portable, portable_tables
from test_install_wheels import check_installed_gateway, wheels


def test_runtime_mismatch_aborts_before_extracting(tmp_path):
    invalid = tmp_path / "broken.tar.gz"
    invalid.write_bytes(b"incomplete transfer")
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="SHA256"):
        build_portable.build(invalid, "0" * 64, tmp_path / "unused.whl", out)
    assert not out.exists()


def test_untrusted_or_incomplete_tables_never_replace_a_library(wheels, tmp_path):
    app, library, _ = wheels
    target = tmp_path / "library/tables"
    with pytest.raises(ValueError):
        portable_tables.install(app, target)
    with zipfile.ZipFile(library) as wheel:
        for change in ("extra", "missing", "modified", "duplicate"):
            bad = tmp_path / (change + ".whl")
            with zipfile.ZipFile(bad, "w") as item:
                for name in wheel.namelist():
                    payload = wheel.read(name)
                    if name == "library/tables/table.group/operator.py":
                        if change == "missing":
                            continue
                        if change == "modified":
                            payload += b"\n# changed"
                    if change == "duplicate" and name == "library/tables/table.group/operator.json":
                        payload = payload.replace(b"{", b'{"name":"duplicate",', 1)
                    item.writestr(name, payload)
                if change == "extra":
                    item.writestr("library/tables/data.csv", "x,y\n")
            with pytest.raises(ValueError):
                portable_tables.install(bad, target)
            assert not target.exists()
    portable_tables.install(library, target)
    with zipfile.ZipFile(library) as wheel:
        for file in target.glob("*/operator.*"):
            assert file.read_bytes() == wheel.read("library/tables/" + file.relative_to(target).as_posix())
    with pytest.raises(ValueError, match="already exists"):
        portable_tables.install(library, target)
    extra = target / "notes.txt"
    extra.write_text("keep me", encoding="utf-8")
    with pytest.raises(ValueError):
        portable_tables.remove(target)
    assert extra.read_text(encoding="utf-8") == "keep me"
    extra.unlink()
    portable_tables.remove(target)
    assert not target.exists()


@pytest.mark.skipif(not os.getenv("OPERON_TEST_PORTABLE_RUNTIME"),
                    reason="Provide the standalone runtime archive and its upstream SHA256")
def test_unpacked_studio_without_host_python(wheels, tmp_path, record_property):
    app, library, stage = wheels
    runtime = Path(os.environ["OPERON_TEST_PORTABLE_RUNTIME"])
    digest = os.environ["OPERON_TEST_PORTABLE_SHA256"]
    offline = os.getenv("OPERON_TEST_PORTABLE_WHEELHOUSE")
    report = build_portable.build(runtime, digest, app, tmp_path / "dist", Path(offline) if offline else None)
    for key in ("runtime_sha256", "app_sha256", "sha256", "bytes"):
        record_property(key, report[key])
    archive = Path(report["archive"])
    clean = tmp_path / "独立 安装"
    started = time.monotonic()
    if os.name == "nt":
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(clean)
    else:
        with tarfile.open(archive) as bundle:
            bundle.extractall(clean, filter="data")
    directory = clean / "Operon"
    record_property("install_seconds", round(time.monotonic() - started, 2))
    assert not (directory / "workspace").exists()
    assert not list(directory.rglob("m49-regions.csv"))
    assert not list(directory.rglob("operon_studio-*.dist-info/direct_url.json"))
    for name in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES"):
        assert (directory / name).exists()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERON_", "PYTHON", "VIRTUAL_ENV"))}
    home = tmp_path / "home"
    home.mkdir()
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONPATH=str(stage), PYTHONHOME=str(home / "invalid"))
    if os.name == "nt":
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    else:
        path = tmp_path / "bin"
        path.mkdir()
        (path / "dirname").symlink_to(shutil.which("dirname"))
        env["PATH"] = str(path)
    assert all(shutil.which(name, path=env["PATH"]) is None for name in ("python", "python3", "pip"))
    suffix = ".cmd" if os.name == "nt" else ""
    operon = directory / ("operon" + suffix)
    tables = directory / ("tables" + suffix)
    assert (directory / ("studio" + suffix)).is_file()

    def manage(*args):
        subprocess.run([tables, *args], cwd=tmp_path, env=env, check=True, timeout=30)

    check_installed_gateway([operon], env, tmp_path, stage, directory / "workspace", record_property,
                            lambda: manage("install", library), lambda: manage("remove"))
    assert (directory / "workspace/data").is_dir()
    assert not (home / ".operon").exists()
