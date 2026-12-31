"""Install, upgrade, rollback and launch real OperonSI release archives."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from scripts import install_server
from scripts import package_release


def _snapshot_source(temporary) -> Path:
    source = Path(temporary) / "source"
    source.mkdir(parents=True, exist_ok=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(package_release.repo_root() / name, source / name)
    for name in ("operonsi", "operonsi_sdk", "src", "THIRD_PARTY_NOTICES"):
        shutil.copytree(package_release.repo_root() / name, source / name, ignore=ignore)
    scripts = source / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for name in ("host_entry.py", "install_server.py", "package_release.py", "portable_tables.py", "tables_entry.py"):
        shutil.copy2(package_release.repo_root() / "scripts" / name, scripts / name)
    return source


@pytest.fixture(scope="module")
def archives(tmp_path_factory):
    source = _snapshot_source(tmp_path_factory.mktemp("installer-snapshot"))
    output = tmp_path_factory.mktemp("installer-releases")
    one = package_release.build_release(source=source, build=1, out_dir=output)
    two = package_release.build_release(source=source, build=2, out_dir=output)
    return Path(one["path"]), Path(two["path"])


def _json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check_shims(root, *, windows):
    for name in ("operonsi", "operonsi-host", "tables"):
        cmd = root / "bin" / (name + ".cmd")
        shell = root / "bin" / name
        if windows:
            assert not shell.exists()
            content = cmd.read_bytes()
            assert content.startswith(b"@echo off\r\n")
            assert content == b"\r\n".join(content.splitlines()) + b"\r\n"
            assert b"\r\r" not in content
            assert (b"tables_entry.py" if name == "tables" else b"host_entry.py") in content
        else:
            assert not cmd.exists()
            assert shell.read_bytes().startswith(b"#!/bin/sh\n")
            assert b"\r" not in shell.read_bytes()
            if os.name == "posix":
                assert shell.stat().st_mode & 0o111 == 0o111
    uninstall = root / "uninstall.sh"
    if windows:
        assert not uninstall.exists()
    else:
        content = uninstall.read_bytes()
        assert content.startswith(b"#!/bin/sh\n") and b"\r" not in content
        assert b"exec sudo" not in content
        if os.name == "posix":
            assert uninstall.stat().st_mode & 0o111 == 0o111


def _run_launcher(root, name, *args, expected_error=None):
    launcher = root / "bin" / (name + ".cmd" if os.name == "nt" else name)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHONPATH"))}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    env["PYTHONUTF8"] = "1"
    result = subprocess.run([str(launcher), "--json", *args], cwd=root.parent, env=env,
                            encoding="utf-8", capture_output=True, timeout=30)
    if expected_error:
        assert result.returncode != 0 and not result.stdout
        assert json.loads(result.stderr)["error"]["code"] == expected_error
        return
    assert result.returncode == 0, (result.stdout, result.stderr)
    return json.loads(result.stdout)


def test_install_creates_the_release_layout(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "用户 安装"
    token_out = tmp_path / "token.json"
    report = install_server.install(zip_one, install_root, bootstrap_token_out=token_out,
                                    public_host="Lab.Example.org")
    assert _json(install_root / "data/public-host.json") == {"host": "lab.example.org"}

    assert report["build"] == 1
    assert (install_root / "current.json").is_file()
    assert _json(install_root / "current.json")["build"] == 1
    release = install_root / "releases" / "1"
    assert (release / "operonsi" / "version.py").is_file()
    assert (install_root / "bin" / "host_entry.py").is_file()
    _check_shims(install_root, windows=os.name == "nt")
    assert _run_launcher(install_root, "operonsi", "version")["build"] == report["build"]
    # The installed launcher has no implicit account under docs/protocol/identity.md.
    _run_launcher(install_root, "operonsi-host", "--once", expected_error="not_logged_in")

    data = install_root / "data"
    assert _json(data / "data.json")["schema"] == "data/1"
    marker = _json(data / "root" / "root.json")
    assert marker["schema"] == "data/1"
    identity = (data / "root_id").read_text(encoding="utf-8").strip()
    assert len(identity) == 64
    assert _json(data / "root" / "mode.json") == {"mode": "loopback"}
    token = _json(data / "root" / "bootstrap-token")
    assert token["schema"] == "operonsi-bootstrap-token/1"
    assert token["token"].startswith("bst1_")
    assert token_out.is_file()
    assert _json(token_out)["token"] == token["token"]


def test_install_is_idempotent(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install"
    install_server.install(zip_one, install_root)
    token = _json(install_root / "data" / "root" / "bootstrap-token")["token"]
    report = install_server.install(zip_one, install_root)
    assert report["build"] == 1
    assert _json(install_root / "data" / "root" / "bootstrap-token")["token"] == token


def test_update_upgrades_build_and_keeps_previous_release(archives, tmp_path):
    zip_one, zip_two = archives
    install_root = tmp_path / "install"
    install_server.install(zip_one, install_root)
    report = install_server.update(zip_two, install_root)

    assert report["build"] == 2
    assert report["previous_build"] == 1
    _check_shims(install_root, windows=os.name == "nt")
    assert _run_launcher(install_root, "operonsi", "version")["build"] == 2
    assert _json(install_root / "current.json")["build"] == 2
    assert (install_root / "releases" / "1").is_dir()
    assert (install_root / "releases" / "2").is_dir()
    backup = install_root / "data" / "backup" / "pre-2"
    assert backup.is_dir()
    assert not (install_root / "update-state.json").exists()


def test_update_refuses_downgrade(archives, tmp_path):
    zip_one, zip_two = archives
    install_root = tmp_path / "install"
    install_server.install(zip_two, install_root)
    with pytest.raises(install_server.InstallerError) as excinfo:
        install_server.update(zip_one, install_root)
    assert excinfo.value.code == "update_downgrade"
    assert excinfo.value.exit_code == install_server.EXIT_USAGE


def test_interrupted_update_is_reported_and_rollback_recovers(archives, tmp_path):
    zip_one, zip_two = archives
    install_root = tmp_path / "install"
    install_server.install(zip_two, install_root)
    (install_root / "releases" / "3").mkdir(parents=True)
    marker = {
        "schema": "operonsi-update-state/1", "stage": "switching",
        "target_build": 3, "previous_build": 2, "backup": None,
        "started_at": "2026-12-12T00:00:00+00:00",
    }
    (install_root / "update-state.json").write_text(json.dumps(marker), encoding="utf-8")

    status = install_server.status(install_root)
    assert status["interrupted"] is True
    assert status["marker"]["target_build"] == 3
    with pytest.raises(install_server.InstallerError) as excinfo:
        install_server.update(zip_one, install_root)
    assert excinfo.value.code == "update_in_progress"

    rolled = install_server.rollback(install_root)
    assert rolled["current"] == 2
    assert not (install_root / "update-state.json").exists()
    assert not (install_root / "releases" / "3").exists()


def test_rollback_without_marker_is_rejected(tmp_path):
    with pytest.raises(install_server.InstallerError) as excinfo:
        install_server.rollback(tmp_path / "install")
    assert excinfo.value.code == "no_rollback"


def _installation_snapshot(root):
    return {path.relative_to(root): hashlib.sha256(path.read_bytes()).digest() if path.is_file() else None
            for path in root.rglob("*")}


def _reject_legacy_uninstall(root, **options):
    before = _installation_snapshot(root)
    with pytest.raises(install_server.InstallerError) as excinfo:
        install_server.uninstall(root, **options)
    assert excinfo.value.code == "local_removal_only"
    assert excinfo.value.exit_code == install_server.EXIT_USAGE
    assert _installation_snapshot(root) == before


def test_uninstall_never_removes_legacy_installation(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install"
    install_server.install(zip_one, install_root)
    (install_root / "personal.txt").write_bytes(b"leave untouched")
    _reject_legacy_uninstall(install_root)
    _reject_legacy_uninstall(install_root, confirmed=True)
    _reject_legacy_uninstall(install_root, confirmed=True, purge_data=True)


def test_uninstall_does_not_create_missing_installation(tmp_path):
    install_root = tmp_path / "uninstalled"
    _reject_legacy_uninstall(install_root, confirmed=True)
    assert not install_root.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_bootstrap_token_copy_is_private(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install"
    token_out = tmp_path / "token.json"
    install_server.install(zip_one, install_root, bootstrap_token_out=token_out)
    assert (token_out.stat().st_mode & 0o777) == 0o600


def _studio_zip(directory: Path, build: int = 1, members=("index.html", "app.js", "style.css")) -> Path:
    path = Path(directory) / ("studio-%s-%d.zip" % (install_server.PRODUCT, build))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in members:
            archive.writestr(name, "<!doctype html><title>%s</title>" % name)
    return path


def test_studio_build_parser_reads_the_current_release_archive_name():
    assert install_server._studio_build(Path("studio-1.1.1-129.zip")) == 129


def test_install_ships_studio_bundle(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install"
    studio = _studio_zip(tmp_path, build=1)
    report = install_server.install(zip_one, install_root, studio=studio)

    assert report["studio"]["schema"] == "studio-install/1"
    assert report["studio"]["build"] == 1
    for name in install_server.STUDIO_MEMBERS:
        assert (install_root / "studio" / name).is_file()
    document = _json(install_root / "studio.json")
    assert document["product"] == "studio"
    assert document["entry"] == "index.html"
    assert len(document["sha256"]) == 64
    assert _json(install_root / "installation.json")["studio"]["build"] == 1
    assert install_server.status(install_root)["studio"]["build"] == 1

    _reject_legacy_uninstall(install_root, confirmed=True, username="owner", password="OwnerPass123!")
    assert (install_root / "studio").is_dir()
    assert _json(install_root / "studio.json") == document


def test_install_rejects_invalid_studio_bundle(archives, tmp_path):
    zip_one, _ = archives
    bad = _studio_zip(tmp_path, members=("index.html", "app.js"))
    with pytest.raises(install_server.InstallerError) as info:
        install_server.install(zip_one, tmp_path / "install", studio=bad)
    assert info.value.code == "studio_invalid"


def test_update_refreshes_studio_bundle(archives, tmp_path):
    zip_one, zip_two = archives
    install_root = tmp_path / "install-updated"
    install_server.install(zip_one, install_root)
    first = install_server.install(zip_one, tmp_path / "install-kept", studio=_studio_zip(tmp_path, build=1))

    updated = install_server.update(zip_two, install_root, studio=_studio_zip(tmp_path, build=2))
    assert updated["studio"]["build"] == 2
    assert install_server.status(install_root)["studio"]["build"] == 2

    kept = install_server.update(zip_two, tmp_path / "install-kept")
    assert first["studio"]["build"] == 1
    assert kept["studio"]["build"] == 1


def test_install_can_create_the_owner_account_from_stdin(archives, tmp_path, monkeypatch):
    """Linux install.sh passes the user's chosen password via stdin (not argv)."""
    zip_one, _ = archives
    install_root = tmp_path / "install-owner"
    monkeypatch.setattr(sys, "stdin", io.StringIO("AdminPass123!\n"))

    code = install_server.main([
        "install", "--source", str(zip_one), "--install-root", str(install_root),
        "--admin-user", "opsadmin", "--admin-password-stdin",
    ])

    assert code == 0
    state = _json(install_root / "installation.json")
    assert not (install_root / "data" / "root" / "bootstrap-token").exists()
    from operonsi.accounts import Accounts

    accounts = Accounts(Path(state["data_root"]), Path(state["secrets_root"]))
    account = accounts.verify_password("opsadmin", "AdminPass123!")
    assert account["role"] == "owner"


def test_install_interactive_admin_asks_for_password_twice(archives, tmp_path, monkeypatch):
    zip_one, _ = archives
    install_root = tmp_path / "install-interactive"

    class TTY(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", TTY())
    monkeypatch.setattr("builtins.input", lambda prompt="": "opsadmin")
    answers = iter(["short", "AdminPass123!", "AdminPass123!"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))

    code = install_server.main([
        "install", "--source", str(zip_one), "--install-root", str(install_root),
        "--interactive-admin",
    ])

    assert code == 0
    state = _json(install_root / "installation.json")
    assert not (install_root / "data" / "root" / "bootstrap-token").exists()
    from operonsi.accounts import Accounts

    accounts = Accounts(Path(state["data_root"]), Path(state["secrets_root"]))
    assert accounts.verify_password("opsadmin", "AdminPass123!")["role"] == "owner"


def test_linux_install_wrapper_uses_interactive_admin_only_on_a_terminal():
    from scripts import build_platform_packages

    wrapper = build_platform_packages.INSTALL_SH
    assert "--interactive-admin" in wrapper
    assert "[ -t 0 ]" in wrapper
    assert "exec sudo -- sh" not in wrapper


def test_uninstall_rejects_correct_and_incorrect_owner_passwords(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install-auth"
    install_server.install(zip_one, install_root)
    from operonsi.accounts import Accounts

    state = _json(install_root / "installation.json")
    accounts = Accounts(Path(state["data_root"]), Path(state["secrets_root"]))
    owner = accounts.bootstrap("owner")
    assert owner["account"]["is_owner"] and owner["account"]["role"] == "admin"
    _check_shims(install_root, windows=os.name == "nt")
    for password in ("wrong-password", owner["password"]):
        _reject_legacy_uninstall(install_root, confirmed=True, username="owner", password=password)


@pytest.mark.parametrize("flags", [[], ["--yes", "--purge-data"], ["--yes", "--keep-data", "--silent"]])
def test_uninstall_cli_never_reads_password_or_changes_files(archives, tmp_path, monkeypatch, capsys, flags):
    zip_one, _ = archives
    install_root = tmp_path / "install-cli-auth"
    install_server.install(zip_one, install_root)
    before = _installation_snapshot(install_root)
    secret = io.StringIO("Unconsumed-Test-Password\n")
    monkeypatch.setattr(sys, "stdin", secret)
    capsys.readouterr()
    code = install_server.main([
        "uninstall", "--install-root", str(install_root), *flags, "--username", "owner", "--password-stdin",
    ])
    captured = capsys.readouterr()
    assert code == install_server.EXIT_USAGE and secret.tell() == 0
    assert "Unconsumed-Test-Password" not in captured.out + captured.err
    assert ("local_removal_only" in captured.err) == ("--silent" not in flags)
    assert _installation_snapshot(install_root) == before


def test_bin_shims_are_platform_specific(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install-shims"
    install_server.install(zip_one, install_root)
    for windows in (True, False, True):
        install_server._bin_shims(install_root, windows=windows)
        _check_shims(install_root, windows=windows)
    install_server._bin_shims(install_root)
    _check_shims(install_root, windows=os.name == "nt")
    assert _run_launcher(install_root, "operonsi", "version")["build"] == 1


def test_windows_package_installer_uses_batch_line_endings(archives, tmp_path):
    from scripts import build_platform_packages

    zip_one, _ = archives
    package = build_platform_packages.build_windows(zip_one, tmp_path, 1)
    with zipfile.ZipFile(package) as archive:
        command = archive.read("install.cmd")
        assert command.startswith(b"@echo off\r\n")
        assert command == b"\r\n".join(command.splitlines()) + b"\r\n"
        assert archive.read(zip_one.name) == zip_one.read_bytes()


def test_linux_package_ships_uninstall_wrapper_and_install_creates_entry(archives, tmp_path):
    import tarfile
    from scripts import build_platform_packages

    zip_one, _ = archives
    install_root = tmp_path / "install-wrapper"
    install_server.install(zip_one, install_root)
    install_server._bin_shims(install_root, windows=False)
    _check_shims(install_root, windows=False)
    assert (install_root / "bin" / "install_server.py").is_file()

    target = build_platform_packages.build_linux(zip_one, tmp_path, 1)
    with tarfile.open(target) as handle:
        for name in ("operonsi-1/uninstall.sh", "operonsi-1/install.sh"):
            assert handle.getmember(name).mode == 0o755
            content = handle.extractfile(name).read()
            assert content.startswith(b"#!/bin/sh\n") and b"\r" not in content


def test_install_bundles_runtime_and_docs_for_linux_launchers(archives, tmp_path):
    zip_one, _ = archives
    runtime = tmp_path / "runtime"
    (runtime / "bin").mkdir(parents=True)
    (runtime / "bin" / "python3").write_bytes(b"#!/bin/sh\nexit 0\n")
    (runtime / "bin" / "python3").chmod(0o755)
    (runtime / "lib").mkdir()
    (runtime / "lib" / "marker.txt").write_text("bundled", encoding="utf-8")
    docs = tmp_path / "docs"
    (docs / "user").mkdir(parents=True)
    (docs / "user" / "marker.txt").write_text("guide", encoding="utf-8")

    install_root = tmp_path / "install-bundled"
    report = install_server.install(zip_one, install_root, runtime=runtime, docs=docs)

    assert report["runtime"] == {"path": str(install_root / "python"), "bundled": True}
    assert (install_root / "python" / "bin" / "python3").is_file()
    assert (install_root / "python" / "lib" / "marker.txt").read_text(encoding="utf-8") == "bundled"
    assert (install_root / "docs" / "user" / "marker.txt").read_text(encoding="utf-8") == "guide"
    install_server._bin_shims(install_root, windows=False)
    operonsi = (install_root / "bin" / "operonsi").read_text(encoding="utf-8")
    operonsi_host = (install_root / "bin" / "operonsi-host").read_text(encoding="utf-8")
    uninstall = (install_root / "uninstall.sh").read_text(encoding="utf-8")
    assert 'py="$here/../python/bin/python3"' in operonsi
    assert 'py="$here/../python/bin/python3"' in operonsi_host
    assert 'py="$here/python/bin/python3"' in uninstall
    assert "exec python3" in operonsi and "exec python3" in operonsi_host


def test_linux_tar_embeds_portable_runtime_studio_and_docs(archives, tmp_path):
    import tarfile
    from scripts import build_platform_packages

    zip_one, _ = archives
    runtime = tmp_path / "runtime"
    (runtime / "bin").mkdir(parents=True)
    (runtime / "bin" / "python3").write_bytes(b"#!/bin/sh\nexit 0\n")
    (runtime / "bin" / "python3").chmod(0o755)
    (runtime / "lib").mkdir()
    (runtime / "lib" / "real.py").write_bytes(b"value = 1\n")
    (runtime / "lib" / "alias.py").symlink_to(runtime / "lib" / "real.py")
    outside = tmp_path / "outside.py"
    outside.write_bytes(b"outside")
    (runtime / "lib" / "outside.py").symlink_to(outside)
    (runtime / "lib" / "binary.dat").write_bytes(b"\x00\xff\r\n")
    (runtime / "bin" / "marker.txt").write_bytes(b"not an executable")
    (runtime / "bin" / "python").symlink_to("python3")
    (runtime / "lib" / "__pycache__").mkdir()
    (runtime / "lib" / "__pycache__" / "real.cpython-312.pyc").write_bytes(b"cache")
    studio = tmp_path / f"studio-{install_server.PRODUCT}-1.zip"
    studio.write_bytes(b"studio-bundle")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "marker.txt").write_text("guide", encoding="utf-8")

    target = build_platform_packages.build_linux(
        zip_one, tmp_path, 1, runtime=runtime, studio=studio, docs=docs
    )
    with tarfile.open(target) as handle:
        names = handle.getnames()
        members = {member.name: member for member in handle.getmembers()}
        install = handle.extractfile("operonsi-1/install.sh").read().decode("utf-8")
        alias = handle.extractfile("operonsi-1/python/lib/alias.py").read()
        assert handle.extractfile("operonsi-1/python/lib/binary.dat").read() == b"\x00\xff\r\n"
        assert handle.extractfile("operonsi-1/python/bin/python3").read() == b"#!/bin/sh\nexit 0\n"

    assert "operonsi-1/python/bin/python3" in names
    assert "operonsi-1/python/lib/real.py" in names
    assert "operonsi-1/python/lib/alias.py" in names
    assert "operonsi-1/python/lib/outside.py" not in names
    assert not any("__pycache__" in name for name in names)
    assert f"operonsi-1/studio-{install_server.PRODUCT}-1.zip" in names
    assert "operonsi-1/docs/user/marker.txt" in names
    assert alias == b"value = 1\n"
    assert "--studio" in install and "--runtime" in install and "--docs" in install
    assert 'PY="$here/python/bin/python3"' in install
    assert members["operonsi-1/install.sh"].mode == 0o755
    for name in ("real.py", "alias.py", "binary.dat"):
        assert members["operonsi-1/python/lib/" + name].mode == 0o644
    assert members["operonsi-1/python/bin/python3"].mode == 0o755
    assert members["operonsi-1/python/bin/python"].mode == 0o755
    assert members["operonsi-1/python/bin/marker.txt"].mode == 0o644
    assert members["operonsi-1/python/bin/python3"].mtime == 315532800
    assert members["operonsi-1/python/bin/python3"].uid == 0
