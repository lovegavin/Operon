"""C1.12: install, upgrade, rollback and uninstall the 0.0.0 release layout.

The installer is the only component allowed to replace the application tree
(model section 10). These tests drive the real release archive produced by
``scripts/package_release.py`` and assert the on-disk contract.
"""

from __future__ import annotations

import io
import json
import os
import shutil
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
    for name in ("operon", "operon_sdk", "src"):
        shutil.copytree(package_release.repo_root() / name, source / name, ignore=ignore)
    scripts = source / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for name in ("host_entry.py", "install_server.py", "package_release.py"):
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


def test_install_creates_the_release_layout(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install"
    token_out = tmp_path / "token.json"
    report = install_server.install(zip_one, install_root, bootstrap_token_out=token_out)

    assert report["build"] == 1
    assert (install_root / "current.json").is_file()
    assert _json(install_root / "current.json")["build"] == 1
    release = install_root / "releases" / "1"
    assert (release / "operon" / "version.py").is_file()
    assert (install_root / "bin" / "operon").is_file()
    assert (install_root / "bin" / "host_entry.py").is_file()
    assert not (install_root / "bin" / "operon.cmd").exists()

    data = install_root / "data"
    assert _json(data / "data.json")["schema"] == "data/1"
    marker = _json(data / "root" / "root.json")
    assert marker["schema"] == "data/1"
    identity = (data / "root_id").read_text(encoding="utf-8").strip()
    assert len(identity) == 64
    assert _json(data / "root" / "mode.json") == {"mode": "loopback"}
    token = _json(data / "root" / "bootstrap-token")
    assert token["schema"] == "operon-bootstrap-token/1"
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
        "schema": "operon-update-state/1", "stage": "switching",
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


def test_uninstall_keeps_data_by_default_and_purges_on_request(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install"
    install_server.install(zip_one, install_root)
    install_server.create_admin(install_root, "owner", "OwnerPass123!")
    report = install_server.uninstall(install_root, confirmed=True,
                                      username="owner", password="OwnerPass123!")
    assert report["purged_data"] is False
    assert not (install_root / "releases").exists()
    assert not (install_root / "current.json").exists()
    assert (install_root / "data" / "root" / "root.json").is_file()

    install_server.install(zip_one, install_root)
    report = install_server.uninstall(install_root, purge_data=True, confirmed=True,
                                      username="owner", password="OwnerPass123!")
    assert report["purged_data"] is True
    assert not (install_root / "data").exists()


def test_uninstall_requires_confirmation(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install"
    install_server.install(zip_one, install_root)
    with pytest.raises(install_server.InstallerError) as excinfo:
        install_server.uninstall(install_root)
    assert excinfo.value.code == "confirmation_required"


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
    assert install_server._studio_build(Path("studio-1.0.0-129.zip")) == 129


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

    install_server.create_admin(install_root, "owner", "OwnerPass123!")
    install_server.uninstall(install_root, confirmed=True,
                             username="owner", password="OwnerPass123!")
    assert not (install_root / "studio").exists()
    assert not (install_root / "studio.json").exists()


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
    from operon.accounts import Accounts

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
    from operon.accounts import Accounts

    accounts = Accounts(Path(state["data_root"]), Path(state["secrets_root"]))
    assert accounts.verify_password("opsadmin", "AdminPass123!")["role"] == "owner"


def test_linux_install_wrapper_uses_interactive_admin_only_on_a_terminal():
    from scripts import build_platform_packages

    wrapper = build_platform_packages.INSTALL_SH
    assert "--interactive-admin" in wrapper
    assert "[ -t 0 ]" in wrapper
    assert "exec sudo -- sh" not in wrapper


def test_uninstall_requires_a_root_administrator_login(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install-auth"
    install_server.install(zip_one, install_root)
    install_server.create_admin(install_root, "owner", "OwnerPass123!")
    wrapper = (install_root / "uninstall.sh").read_text(encoding="utf-8")
    assert "exec sudo -- python3" not in wrapper

    with pytest.raises(install_server.InstallerError) as excinfo:
        install_server.uninstall(install_root, confirmed=True)
    assert excinfo.value.code == "uninstall_admin_required"
    assert (install_root / "releases").is_dir()

    with pytest.raises(install_server.InstallerError) as excinfo:
        install_server.uninstall(install_root, confirmed=True,
                                 username="owner", password="wrong-password")
    assert excinfo.value.exit_code == 10
    assert (install_root / "releases").is_dir()

    report = install_server.uninstall(install_root, confirmed=True,
                                      username="owner", password="OwnerPass123!")
    assert report["purged_data"] is False
    assert not (install_root / "releases").exists()


def test_uninstall_rejects_a_non_admin_account(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install-agent"
    install_server.install(zip_one, install_root)
    install_server.create_admin(install_root, "owner", "OwnerPass123!")
    state = _json(install_root / "installation.json")
    from operon.accounts import Accounts

    Accounts(Path(state["data_root"]), Path(state["secrets_root"])).create(
        "agent", role="agent", password="AgentPass123!"
    )
    with pytest.raises(install_server.InstallerError) as excinfo:
        install_server.uninstall(install_root, confirmed=True,
                                 username="agent", password="AgentPass123!")
    assert excinfo.value.exit_code == 13
    assert (install_root / "releases").is_dir()


def test_uninstall_cli_reads_the_password_from_stdin(archives, tmp_path, monkeypatch):
    zip_one, _ = archives
    install_root = tmp_path / "install-cli-auth"
    install_server.install(zip_one, install_root)
    install_server.create_admin(install_root, "owner", "OwnerPass123!")
    monkeypatch.setattr(sys, "stdin", io.StringIO("OwnerPass123!\n"))

    code = install_server.main([
        "uninstall", "--install-root", str(install_root), "--yes",
        "--username", "owner", "--password-stdin",
    ])
    assert code == 0
    assert not (install_root / "releases").exists()



def test_bin_shims_are_platform_specific(archives, tmp_path):
    zip_one, _ = archives
    install_root = tmp_path / "install-windows-shims"
    install_server.install(zip_one, install_root)
    assert (install_root / "uninstall.sh").is_file()
    assert (install_root / "bin" / "operon").is_file()
    assert (install_root / "bin" / "operon-host").is_file()
    assert not (install_root / "bin" / "operon.cmd").exists()

    install_server._bin_shims(install_root, windows=True)

    assert not (install_root / "uninstall.sh").exists()
    assert not (install_root / "bin" / "operon").exists()
    assert not (install_root / "bin" / "operon-host").exists()
    assert (install_root / "bin" / "operon.cmd").is_file()
    assert (install_root / "bin" / "operon-host.cmd").is_file()

    install_server._bin_shims(install_root, windows=False)
    assert (install_root / "uninstall.sh").is_file()
    assert not (install_root / "bin" / "operon.cmd").exists()
    assert not (install_root / "bin" / "operon-host.cmd").exists()

def test_linux_package_ships_uninstall_wrapper_and_install_creates_entry(archives, tmp_path):
    import tarfile
    from scripts import build_platform_packages

    zip_one, _ = archives
    install_root = tmp_path / "install-wrapper"
    install_server.install(zip_one, install_root)
    assert (install_root / "uninstall.sh").is_file()
    assert (install_root / "bin" / "install_server.py").is_file()

    target = build_platform_packages.build_linux(zip_one, tmp_path, 1)
    with tarfile.open(target) as handle:
        names = handle.getnames()
    assert "operon-1/uninstall.sh" in names
    assert "operon-1/install.sh" in names

def test_install_bundles_runtime_and_docs_for_linux_launchers(archives, tmp_path):
    zip_one, _ = archives
    runtime = tmp_path / "runtime"
    (runtime / "bin").mkdir(parents=True)
    (runtime / "bin" / "python3").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (runtime / "bin" / "python3").chmod(0o755)
    (runtime / "lib").mkdir()
    (runtime / "lib" / "marker.txt").write_text("bundled", encoding="utf-8")
    docs = tmp_path / "docs"
    (docs / "user").mkdir(parents=True)
    (docs / "user" / "TRIAL-GUIDE-1.0.0.md").write_text("guide", encoding="utf-8")

    install_root = tmp_path / "install-bundled"
    report = install_server.install(zip_one, install_root, runtime=runtime, docs=docs)

    assert report["runtime"] == {"path": str(install_root / "python"), "bundled": True}
    assert (install_root / "python" / "bin" / "python3").is_file()
    assert (install_root / "python" / "lib" / "marker.txt").read_text(encoding="utf-8") == "bundled"
    assert (install_root / "docs" / "user" / "TRIAL-GUIDE-1.0.0.md").read_text(encoding="utf-8") == "guide"
    operon = (install_root / "bin" / "operon").read_text(encoding="utf-8")
    operon_host = (install_root / "bin" / "operon-host").read_text(encoding="utf-8")
    uninstall = (install_root / "uninstall.sh").read_text(encoding="utf-8")
    assert 'py="$here/../python/bin/python3"' in operon
    assert 'py="$here/../python/bin/python3"' in operon_host
    assert 'py="$here/python/bin/python3"' in uninstall
    assert "exec python3" in operon and "exec python3" in operon_host


def test_linux_tar_embeds_portable_runtime_studio_and_docs(archives, tmp_path):
    import tarfile
    from scripts import build_platform_packages

    zip_one, _ = archives
    runtime = tmp_path / "runtime"
    (runtime / "bin").mkdir(parents=True)
    (runtime / "bin" / "python3").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (runtime / "bin" / "python3").chmod(0o755)
    (runtime / "lib").mkdir()
    (runtime / "lib" / "real.py").write_text("value = 1\n", encoding="utf-8")
    (runtime / "lib" / "alias.py").symlink_to(runtime / "lib" / "real.py")
    (runtime / "lib" / "outside.py").symlink_to("/etc/hostname")
    (runtime / "lib" / "__pycache__").mkdir()
    (runtime / "lib" / "__pycache__" / "real.cpython-312.pyc").write_bytes(b"cache")
    studio = tmp_path / f"studio-{install_server.PRODUCT}-1.zip"
    studio.write_bytes(b"studio-bundle")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "TRIAL-GUIDE-1.0.0.md").write_text("guide", encoding="utf-8")

    target = build_platform_packages.build_linux(
        zip_one, tmp_path, 1, runtime=runtime, studio=studio, docs=docs
    )
    with tarfile.open(target) as handle:
        names = handle.getnames()
        members = {member.name: member for member in handle.getmembers()}
        install = handle.extractfile("operon-1/install.sh").read().decode("utf-8")
        alias = handle.extractfile("operon-1/python/lib/alias.py").read()

    assert "operon-1/python/bin/python3" in names
    assert "operon-1/python/lib/real.py" in names
    assert "operon-1/python/lib/alias.py" in names
    assert "operon-1/python/lib/outside.py" not in names
    assert not any("__pycache__" in name for name in names)
    assert f"operon-1/studio-{install_server.PRODUCT}-1.zip" in names
    assert "operon-1/docs/user/TRIAL-GUIDE-1.0.0.md" in names
    assert alias == b"value = 1\n"
    assert "--studio" in install and "--runtime" in install and "--docs" in install
    assert 'PY="$here/python/bin/python3"' in install
    assert members["operon-1/install.sh"].mode == 0o755
    assert members["operon-1/python/bin/python3"].mode == 0o755
    assert members["operon-1/python/bin/python3"].mtime == 315532800
    assert members["operon-1/python/bin/python3"].uid == 0
