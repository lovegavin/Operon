"""C1.12: install, upgrade, rollback and uninstall the 0.0.0 release layout.

The installer is the only component allowed to replace the application tree
(model section 10). These tests drive the real release archive produced by
``scripts/package_release.py`` and assert the on-disk contract.
"""

from __future__ import annotations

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
    assert (install_root / "bin" / "operon.cmd").is_file()
    assert (install_root / "bin" / "host_entry.py").is_file()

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
    report = install_server.uninstall(install_root, confirmed=True)
    assert report["purged_data"] is False
    assert not (install_root / "releases").exists()
    assert not (install_root / "current.json").exists()
    assert (install_root / "data" / "root" / "root.json").is_file()

    install_server.install(zip_one, install_root)
    report = install_server.uninstall(install_root, purge_data=True, confirmed=True)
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
    path = Path(directory) / ("studio-0.0.0-%d.zip" % build)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in members:
            archive.writestr(name, "<!doctype html><title>%s</title>" % name)
    return path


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

    install_server.uninstall(install_root, confirmed=True)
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
