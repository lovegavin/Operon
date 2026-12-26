"""Unpack and use the standalone Studio release without a system Python on PATH."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile

import pytest

from scripts import build_portable, portable_tables
from test_install_wheels import check_installed_gateway, check_portable_resources, wheels


@pytest.mark.parametrize("system,machine,target", [
    ("linux", "x86_64", "linux-x86_64.tar.gz"),
    ("win32", "AMD64", "windows-x86_64.zip"),
    ("darwin", "arm64", "macos-arm64.tar.gz"),
    ("darwin", "x86_64", "macos-x86_64.tar.gz"),
])
def test_archive_name_distinguishes_platform_and_cpu(system, machine, target):
    assert build_portable.archive_target(system, machine) == target


@pytest.mark.parametrize("system,machine", [("darwin", "unknown"), ("win32", "arm64"), ("other", "x86_64")])
def test_unknown_archive_target_is_never_assumed_linux(system, machine):
    with pytest.raises(ValueError):
        build_portable.archive_target(system, machine)


def test_build_checks_the_actual_runtime_and_rejects_a_foreign_target(tmp_path):
    import platform

    target = build_portable.archive_target(sys.platform, platform.machine())
    command = [sys.executable, "-I", "-B"]
    build_portable.verify_runtime(command, tmp_path, target)
    wrong = "macos-x86_64.tar.gz" if target == "macos-arm64.tar.gz" else "macos-arm64.tar.gz"
    with pytest.raises(ValueError, match="differs from build target"):
        build_portable.verify_runtime(command, tmp_path, wrong)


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
        for change in ("extra", "missing", "modified", "duplicate", "legacy", "library_id", "operator_id",
                       "library_version", "distribution_version", "missing_description", "missing_plan",
                       "missing_evidence", "altered_description", "swapped_plan", "swapped_evidence",
                       "incorrect_deviation", "mismatched_source", "mismatched_declaration"):
            bad = tmp_path / (change + ".whl")
            with zipfile.ZipFile(bad, "w") as item:
                for name in wheel.namelist():
                    payload = wheel.read(name)
                    if name == "library/tables/table.group/operator.py":
                        if change == "missing":
                            continue
                        if change == "modified":
                            payload += b"\n# changed"
                    if name == "library/tables/table.group/operator.md":
                        if change == "missing_description":
                            continue
                        if change == "altered_description":
                            payload = payload.replace(b"count, sum and mean", b"variance and standard deviation")
                    if name == "library/tables/table.group/asset-plan.json":
                        if change == "missing_plan":
                            continue
                        if change == "swapped_plan":
                            payload = wheel.read("library/tables/report.summary/asset-plan.json")
                    if name == "library/tables/table.group/validation.json":
                        if change == "missing_evidence":
                            continue
                        if change == "swapped_evidence":
                            payload = wheel.read("library/tables/report.summary/validation.json")
                        if change in ("incorrect_deviation", "mismatched_source", "mismatched_declaration"):
                            evidence = json.loads(payload)
                            if change == "incorrect_deviation":
                                evidence["cases"][0]["deviation"] = 1
                            else:
                                field = "source_sha256" if change == "mismatched_source" else "metadata_sha256"
                                evidence[field] = "0" * 64
                            payload = json.dumps(evidence).encode()
                    if name == "library/tables/table.group/operator.json":
                        if change == "duplicate":
                            payload = payload.replace(b"{", b'{"operator_id":"duplicate",', 1)
                        elif change == "legacy":
                            meta = json.loads(payload)
                            meta["name"] = meta.pop("operator_id")
                            meta["version"] = meta.pop("library_version")
                            del meta["library_id"]
                            payload = json.dumps(meta).encode()
                        elif change in ("library_id", "operator_id", "library_version"):
                            value = {"library_id": "other", "operator_id": "chart.bar", "library_version": "1.0.1"}
                            payload = json.dumps({**json.loads(payload), change: value[change]}).encode()
                    if change == "distribution_version":
                        name = name.replace("-1.3.0.dist-info/", "-1.0.3.dist-info/")
                        if name.endswith("/METADATA"):
                            payload = payload.replace(b"Version: 1.3.0", b"Version: 1.0.3")
                    item.writestr(name, payload)
                if change == "extra":
                    item.writestr("library/tables/data.csv", "x,y\n")
            with pytest.raises(ValueError):
                portable_tables.install(bad, target)
            assert not target.exists()
    portable_tables.install(library, target)
    for bad in tmp_path.glob("*.whl"):
        with pytest.raises(ValueError):
            portable_tables.repair(bad, target)
    with zipfile.ZipFile(library) as wheel:
        installed = {path.relative_to(target).as_posix(): path.read_bytes() for path in target.glob("*/*")}
        assert set(installed) == portable_tables.layout(portable_tables.ALL)
        for name, raw in installed.items():
            assert raw == wheel.read("library/tables/" + name)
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


def _snapshot(root):
    return {path.relative_to(root): path.read_bytes() if path.is_file() else None for path in root.rglob("*")}


def test_repair_restores_missing_files_and_directories_without_rewriting_good_files(wheels, tmp_path):
    app, wheel, _ = wheels
    target = tmp_path / "library/tables"
    portable_tables.repair(wheel, target)
    original = _snapshot(target)
    kept = target / "report.summary/operator.py"
    unchanged = kept.stat()
    (target / "table.group/operator.py").unlink()
    (target / "chart.bar/operator.json").write_bytes(b"broken")
    (target / "report.summary/operator.md").write_bytes(b"incomplete")
    (target / "table.group/asset-plan.json").unlink()
    (target / "chart.bar/validation.json").write_bytes(b"{}")
    shutil.rmtree(target / "table.m49_region")
    damaged = _snapshot(target)
    with pytest.raises(ValueError):
        portable_tables.repair(app, target)
    with pytest.raises(ValueError):
        portable_tables.remove(target)
    assert _snapshot(target) == damaged
    portable_tables.repair(wheel, target)
    portable_tables.repair(wheel, target)
    assert _snapshot(target) == original
    assert kept.stat().st_ino == unchanged.st_ino and kept.stat().st_mtime_ns == unchanged.st_mtime_ns
    portable_tables.remove(target)
    assert not target.exists()


@pytest.mark.parametrize("entry", ["unknown", "directory", "hardlink", "junction" if os.name == "nt" else "symlink"])
def test_repair_and_remove_refuse_foreign_entries(wheels, tmp_path, entry):
    _, wheel, _ = wheels
    target = tmp_path / "library/tables"
    portable_tables.install(wheel, target)
    outside = tmp_path / "assets"
    outside.mkdir()
    source = outside / "operator.py"
    source.write_bytes(b"external")
    (target / "chart.bar/operator.py").unlink()
    path = target / "table.group/operator.py"
    if entry == "unknown":
        (target / "report.summary/raw.csv").write_text("preserve")
    elif entry == "directory":
        path.unlink()
        path.mkdir()
    elif entry == "hardlink":
        path.unlink()
        path.hardlink_to(source)
    else:
        shutil.rmtree(path.parent)
        if entry == "symlink":
            path.parent.symlink_to(outside, target_is_directory=True)
        else:
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(path.parent), str(outside)],
                           check=True, timeout=10)
    before = _snapshot(target)
    with pytest.raises(ValueError, match="unexpected"):
        portable_tables.repair(wheel, target)
    with pytest.raises(ValueError, match="unexpected"):
        portable_tables.remove(target)
    assert _snapshot(target) == before and source.read_bytes() == b"external"


def test_repair_rolls_back_each_published_file_on_io_failure(wheels, tmp_path, monkeypatch):
    _, wheel, _ = wheels
    target = tmp_path / "library/tables"
    portable_tables.install(wheel, target)
    shutil.rmtree(target / "chart.bar")
    (target / "report.summary/operator.py").write_bytes(b"damaged")
    (target / "table.group/operator.json").unlink()
    before = _snapshot(target.parent)
    replace = Path.replace

    def fail_last(path, destination):
        if destination == target / "table.group/operator.json":
            assert (target / "chart.bar/operator.py").is_file()
            assert (target / "report.summary/operator.py").read_bytes() != b"damaged"
            raise PermissionError("publication refused")
        return replace(path, destination)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_last)
        with pytest.raises(PermissionError, match="publication refused"):
            portable_tables.repair(wheel, target)
    assert _snapshot(target.parent) == before
    portable_tables.repair(wheel, target)
    portable_tables.remove(target)


def test_three_operator_repair_cannot_drop_an_installed_region_operator(wheels, tmp_path):
    _, wheel, _ = wheels
    small = tmp_path / "small.whl"
    linked = tmp_path / "linked.whl"
    with zipfile.ZipFile(wheel) as source, zipfile.ZipFile(small, "w") as base, zipfile.ZipFile(linked, "w") as bad:
        for item in source.infolist():
            data = source.read(item)
            if not item.filename.startswith("library/tables/table.m49_region/"):
                base.writestr(item.filename, data)
            if item.filename.endswith("table.group/operator.py"):
                item.external_attr = 0o120777 << 16
            bad.writestr(item, data)
    target = tmp_path / "library/tables"
    portable_tables.install(small, target)
    file = target / "table.group/operator.py"
    file.unlink()
    portable_tables.repair(small, target)
    assert file.is_file() and not (target / "table.m49_region").exists()
    portable_tables.repair(wheel, target)
    original = _snapshot(target)
    with pytest.raises(ValueError, match="every installed operator"):
        portable_tables.repair(small, target)
    with pytest.raises(ValueError, match="unexpected link"):
        portable_tables.repair(linked, target)
    assert _snapshot(target) == original


def test_retains_backup_if_rollback_itself_fails(wheels, tmp_path, monkeypatch):
    _, wheel, _ = wheels
    target = tmp_path / "library/tables"
    portable_tables.install(wheel, target)
    source = target / "chart.bar/operator.py"
    source.write_bytes(b"restore this")
    failed = target / "report.summary/operator.json"
    failed.unlink()
    replace = Path.replace

    def refuse_rollback(path, destination):
        if destination == failed or (destination == source and path.read_bytes() == b"restore this"):
            raise PermissionError("file in use")
        return replace(path, destination)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", refuse_rollback)
        with pytest.raises(OSError, match="rollback incomplete") as error:
            portable_tables.repair(wheel, target)
    backup, = target.parent.glob(".tables-originals-*")
    assert str(backup) in str(error.value)
    assert (backup / source.relative_to(target)).read_bytes() == b"restore this"
    portable_tables.repair(wheel, target)
    portable_tables.remove(target)
    assert (backup / source.relative_to(target)).read_bytes() == b"restore this"


def test_install_repair_and_removal_share_a_process_lock(wheels, tmp_path):
    _, wheel, _ = wheels
    target = tmp_path / "library/tables"
    portable_tables.install(wheel, target)
    (target / "chart.bar/operator.py").unlink()
    before = _snapshot(target)
    script = """
from pathlib import Path
from scripts.portable_tables import install, repair, remove
import sys
wheel, target = map(Path, sys.argv[1:])
for operation, args in ((install, (wheel, target)), (repair, (wheel, target)), (remove, (target,))):
    try:
        operation(*args)
    except ValueError as exc:
        assert "in progress" in str(exc)
    else:
        raise AssertionError("operation was not excluded")
"""
    with portable_tables._exclusive(target):
        subprocess.run([sys.executable, "-B", "-c", script, wheel, target], check=True, timeout=30,
                       cwd=Path(__file__).resolve().parents[1])
    assert _snapshot(target) == before
    portable_tables.repair(wheel, target)
    portable_tables.remove(target)


def _download_installers(tmp_path, archive, library, reference, record_property):
    import socket
    import ssl
    import httpx
    from operon.root_maintenance import tls_rotate
    from operon.serve import create_gateway
    from test_studio_analysis_live import _serve_studio

    release = archive.parent
    assert (release / library.name).read_bytes() == library.read_bytes()
    out = tmp_path / "下载"
    out.mkdir()
    root = tmp_path / "发布根"
    tls_rotate(root / "data")
    tls = root / "data/tls"
    verify = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    app = create_gateway(root, releases_dir=release)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"https://127.0.0.1:{sock.getsockname()[1]}"
        with (_serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"), ssl_keyfile=str(tls / "server.key")),
              httpx.Client(base_url=url, verify=verify, trust_env=False, timeout=30) as web):
            with pytest.raises(httpx.ConnectError):
                httpx.get(url + "/downloads", trust_env=False, timeout=10)
            rows = web.get("/api/downloads").raise_for_status().json()["files"]
            names = {archive.name, library.name, reference["name"]}
            assert {row["name"] for row in rows} == names
            assert {**reference, "platform": "any", "build": 0} in rows
            page = web.get("/downloads").raise_for_status().text
            for row in rows:
                name = row["name"]
                assert f'href="/downloads/{name}"' in page
                source = release / name
                dest = out / name
                with web.stream("GET", "/downloads/" + name) as reply, dest.open("xb") as handle:
                    reply.raise_for_status()
                    for block in reply.iter_bytes():
                        handle.write(block)
                assert row["bytes"] == dest.stat().st_size == source.stat().st_size
                assert row["sha256"] == build_portable.digest(dest) == build_portable.digest(source)
            record_property("http_downloads", json.dumps(rows))
            record_property("verified_tls", True)
    return out / archive.name, out / library.name, out / reference["name"]


@pytest.mark.skipif(not os.getenv("OPERON_TEST_PORTABLE_RUNTIME"),
                    reason="Provide the standalone runtime archive and its upstream SHA256")
def test_unpacked_studio_without_host_python(wheels, tmp_path, record_property):
    app, library, stage = wheels
    runtime = Path(os.environ["OPERON_TEST_PORTABLE_RUNTIME"])
    digest = os.environ["OPERON_TEST_PORTABLE_SHA256"]
    offline = os.getenv("OPERON_TEST_PORTABLE_WHEELHOUSE")
    report = build_portable.build(runtime, digest, app, tmp_path / "dist", Path(offline) if offline else None,
                                  include_table_data=True)
    for key in ("runtime_sha256", "app_sha256", "sha256", "bytes"):
        record_property(key, report[key])
    assert report["table_library"] == {"name": library.name, "bytes": library.stat().st_size,
                                       "sha256": build_portable.digest(library)}
    archive = Path(report["archive"])
    import platform
    target = build_portable.archive_target(sys.platform, platform.machine())
    assert report["target"] == target and archive.name.endswith("-portable-" + target)
    record_property("target", target)
    archive, library, reference = _download_installers(tmp_path, archive, library, report["table_data"], record_property)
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
    workspace = directory / "workspace"
    if os.name == "nt":
        assert not workspace.exists()
    else:
        assert sorted(p.relative_to(workspace).as_posix() for p in workspace.rglob("*")) == ["bin", "bin/operon"]
        assert os.access(workspace / "bin/operon", os.X_OK)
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

    check_portable_resources(directory, wheels, env, record_property)
    check_installed_gateway([operon], env, tmp_path, stage, directory / "workspace", record_property,
                            lambda: manage("install", library), lambda: manage("remove"), reference=reference)
    assert (directory / "workspace/data").is_dir()
    if os.name != "nt":
        from operon.root_remote import _ssh_remote_command
        from operon.root_state import root_fingerprint
        import shlex

        # Use the unmodified command the SSH client will send to the login shell.
        request = json.dumps({"method": "root.info", "params": {}}).encode()
        command = _ssh_remote_command({"remote_root": str(workspace)})
        peer = subprocess.run(shlex.split(command), cwd=tmp_path, env={**env, "PATH": os.environ["PATH"]},
                              input=request, capture_output=True, timeout=30, check=True)
        assert json.loads(peer.stdout)["result"]["root_id"] == root_fingerprint(workspace)
    assert not (home / ".operon").exists()

    def analysis_cli(*args):
        result = subprocess.run([operon, "--json", "analysis", *args], cwd=tmp_path, env=env,
                                check=True, timeout=30, capture_output=True)
        return json.loads(result.stdout)

    # The flow above removed the library and linked a real M49 asset. Repair
    # from an empty installation, then restore a partial copy with a bad member.
    match = analysis_cli("list", "--group", "门店", "--value", "收入")["matches"][0]
    flags = ("--capsule", match["capsule_id"], "--run", match["run_id"])
    bundle = analysis_cli("export", *flags)
    root = directory / "workspace/data"
    assets, analysis = _snapshot(root / "assets"), _snapshot(root / "analysis")
    assert assets and analysis
    manage("repair", library)
    group, = (directory / "python").glob("**/site-packages/library/tables/table.group/operator.py")
    original = _snapshot(group.parents[1])
    group.unlink()
    (group.parent / "operator.json").write_bytes(b"broken")
    manage("repair", library)
    assert _snapshot(group.parents[1]) == original
    assert _snapshot(root / "assets") == assets and _snapshot(root / "analysis") == analysis
    assert len(analysis_cli("discover")["operators"]) == 4
    assert analysis_cli("export", *flags) == bundle
    manage("remove")
    assert analysis_cli("export", *flags) == bundle
