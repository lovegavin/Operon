"""Static preview checks against scripts/build_portable.py's layout."""

from dataclasses import FrozenInstanceError
from email.parser import BytesHeaderParser
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import tarfile
from types import SimpleNamespace
import zipfile

import pytest

from operonsi import github_release as gh, studio_package as packages, updates, version


TARGETS = {
    ("linux", "x64"): "linux-x86_64.tar.gz",
    ("windows", "x64"): "windows-x86_64.zip",
    ("darwin", "x64"): "macos-x86_64.tar.gz",
    ("darwin", "arm64"): "macos-arm64.tar.gz",
}
PRODUCT = "1.12.3"
METADATA = f"operonsi_studio-{PRODUCT}.dist-info/METADATA"
SITE = "python/lib/python3.12/site-packages/"
EMBEDDED = Path(packages.__file__).parent / "capsules/interpreter.py"


def test_default_calendar_requires_no_system_database_and_respects_explicit_zone(monkeypatch):
    from datetime import datetime, timezone
    from operonsi import analysis, transfer_usage

    def missing(zone):
        raise transfer_usage.ZoneInfoNotFoundError(zone)

    monkeypatch.setattr(transfer_usage, "ZoneInfo", missing)
    monkeypatch.delenv("OPERONSI_TIMEZONE", raising=False)
    instant = datetime(2031, 3, 1, 0, 0, tzinfo=timezone.utc)
    assert transfer_usage.month(instant) == "2031-03"
    monkeypatch.setenv("OPERONSI_TIMEZONE", "America/Los_Angeles")
    with pytest.raises(analysis.AnalysisError) as error:
        transfer_usage.month(instant)
    assert error.value.code == "state_corrupt"


def _runtime(suffix):
    if suffix.endswith(".zip"):
        return b"MZ".ljust(60, b"\0") + b"\x40\0\0\0PE\0\0\x64\x86"
    if suffix.startswith("macos-"):
        cpu = b"\x0c" if "arm64" in suffix else b"\x07"
        return (b"\xcf\xfa\xed\xfe" + cpu + b"\0\0\x01").ljust(64, b"\0")
    return (b"\x7fELF\x02\x01\x01".ljust(18, b"\0") + b"\x3e\x00").ljust(64, b"\0")


def _archive(tmp_path, product=PRODUCT, *, build=None, changes=None, links=None):
    """Use native header bytes and deliberately non-runnable application files."""
    suffix = packages.portable_suffix()
    windows = suffix.endswith(".zip")
    name = tmp_path / f"operonsi-{product}-portable-{suffix}"
    stamp = version.release_stamp(product) if build is None else build
    site = "python/Lib/site-packages/" if windows else SITE
    sentinel = tmp_path / "executed"
    trap = f'from pathlib import Path\nPath({str(sentinel)!r}).touch()\n'.encode()
    entries = {
        "LICENSE": b"test license", "NOTICE": b"test notice",
        "studio.cmd" if windows else "studio": trap,
        "operonsi.cmd" if windows else "operonsi": trap,
        "python/python.exe" if windows else "python/bin/python3": _runtime(suffix),
        site + "operonsi/__init__.py": trap,
        site + "operonsi/entry.py": trap,
        site + "operonsi/__build__.py": f"BUILD = {stamp}\n".encode(),
        site + "operonsi/version.py": trap + f'PRODUCT = "{product}"\nDATA_SCHEMA = "{version.DATA_SCHEMA}"\n'.encode(),
        site + "src/web/v0/app.py": trap,
        site + "operonsi/capsules/interpreter.py": EMBEDDED.read_bytes(),
        site + f"operonsi_studio-{product}.dist-info/METADATA":
            f"Metadata-Version: 2.4\nName: operonsi-studio\nVersion: {product}\n\n".encode(),
    }
    if not windows:
        entries["workspace/bin/operonsi"] = trap
    entries.update(changes or {})
    if windows:
        with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as bundle:
            for path, body in entries.items():
                if body is not None:
                    bundle.writestr("OperonSI/" + path, body)
            for path, target in (links or {}).items():
                item = zipfile.ZipInfo("OperonSI/" + path)
                item.external_attr = (stat.S_IFLNK | 0o777) << 16
                bundle.writestr(item, target.encode())
    else:
        with tarfile.open(name, "w:gz") as bundle:
            for path, body in entries.items():
                if body is not None:
                    item = tarfile.TarInfo("OperonSI/" + path)
                    item.size, item.mode = len(body), 0o755
                    bundle.addfile(item, io.BytesIO(body))
            for path, target in (links or {}).items():
                item = tarfile.TarInfo("OperonSI/" + path)
                item.type, item.linkname = tarfile.SYMTYPE, target
                bundle.addfile(item)
    return name


def _offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Offline preview attempted process or network access")

    for module, name in ((subprocess, "run"), (subprocess, "Popen"), (os, "system"),
                         (socket.socket, "connect"), (socket, "getaddrinfo"), (gh, "Client")):
        monkeypatch.setattr(module, name, forbidden)


@pytest.mark.parametrize("target", TARGETS)
def test_static_preview_never_launches_or_fetches(tmp_path, monkeypatch, target, record_property):
    monkeypatch.setattr(gh, "current_platform", lambda: target)
    _offline(monkeypatch)
    assert packages.portable_suffix() == TARGETS[target]
    archive = _archive(tmp_path)
    assert packages.check_archive_name(archive.name) == PRODUCT
    digest = sha256(archive.read_bytes()).hexdigest()
    dest = tmp_path / "new"
    package = packages.inspect_archive(archive, dest)
    assert package.asset == gh.Asset(archive.name, "", archive.stat().st_size, digest)
    assert package.product == PRODUCT and package.build == version.release_stamp(PRODUCT)
    assert package.confirmation() == {"tag": "studio-v" + PRODUCT, "sha256": digest}
    assert not (dest / "workspace").exists()
    assert (dest / "python").is_dir()
    upload = archive.rename(tmp_path / "upload.tmp")
    assert packages.inspect_local(upload, archive.name, digest) == package
    assert packages.inspect_local(upload, archive.name) == package
    assert not (tmp_path / "executed").exists()
    record_property("static_preview", json.dumps(dict(acceptance=False, synthetic=True, target=target,
                    filename=archive.name, size=package.asset.size_bytes, **package.confirmation())))


@pytest.mark.parametrize("name", [
    None, "operonsi-1.2.3-setup-windows-x86_64.exe", "../operonsi-1.2.3-portable-linux-x86_64.tar.gz",
    "D:\\operonsi-1.2.3-portable-windows-x86_64.zip", "operonsi-1.2.3-portable-linux-x86_64.tar.gz\n",
    "operonsi-01.2.3-portable-linux-x86_64.tar.gz", "operonsi-65536.2.3-portable-linux-x86_64.tar.gz",
    "operonsi-1.2.3-beta-portable-linux-x86_64.tar.gz", "operonsi-1.2.3-portable-linux-x86_64.zip",
])
def test_invalid_names_are_not_platform_errors(name):
    with pytest.raises(updates.UpdateError) as caught:
        packages.check_archive_name(name)
    assert type(caught.value) is updates.UpdateError


def test_wrong_or_unknown_target_is_rejected_before_reading(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "current_platform", lambda: ("linux", "x64"))
    for suffix in ("windows-x86_64.zip", "macos-arm64.tar.gz", "linux-arm64.tar.gz"):
        with pytest.raises(updates.UnsupportedPlatform):
            packages.inspect_local(tmp_path / "missing", f"operonsi-1.2.3-portable-{suffix}")
    monkeypatch.setattr(gh, "current_platform", lambda: ("linux", "arm64"))
    with pytest.raises(updates.UnsupportedPlatform):
        packages.portable_suffix()


def test_build_number_cannot_make_same_or_older_product_newer(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "current_platform", lambda: ("linux", "x64"))
    build = 99_999_999_999
    archive = _archive(tmp_path, version.PRODUCT, build=build)
    local = packages.inspect_local(archive, archive.name)
    tag = f"studio-v{version.PRODUCT}-build.{build}"
    asset = gh.Asset(archive.name, f"{packages.RELEASES}/download/{tag}/{archive.name}",
                     archive.stat().st_size, gh.file_digest(archive))
    client = SimpleNamespace(repository=gh.DEFAULT_REPOSITORY,
                             latest_release=lambda **kwargs: gh.Release(tag, assets=(asset,)))
    online = packages.latest(client)
    assert online.confirmation() == local.confirmation()
    for candidate in (local, online):
        assert candidate.build == build and not candidate.newer()
        assert not candidate.newer(version.PRODUCT)
        assert not candidate.newer("65535.65535.65535")
    newer = _archive(tmp_path, build=1)
    assert packages.inspect_local(newer, newer.name).newer("1.9.99")


@pytest.mark.parametrize("installed", ["1.0.2", "1.0.3", "1.1.0"])
@pytest.mark.parametrize("build", [None, 99_999_999_999])
def test_non_upgrade_is_an_immutable_version_without_package(monkeypatch, installed, build):
    _offline(monkeypatch)
    tag = "studio-v1.0.2" + (f"-build.{build}" if build else "")

    class VersionOnly:
        draft = prerelease = False

        @property
        def assets(self):
            pytest.fail("Matched an asset before comparing versions")

    release = VersionOnly()
    release.tag = tag

    def fetch(**kwargs):
        assert kwargs == {"channel": "stable", "refresh": True}
        return release

    client = SimpleNamespace(repository=gh.DEFAULT_REPOSITORY, latest_release=fetch)
    monkeypatch.setattr(gh, "current_platform", lambda: pytest.fail("Selected a platform for a non-upgrade"))
    result = packages.latest(client, installed=installed)
    assert result.product == "1.0.2" and result.tag == tag
    assert result.build == (build or version.release_stamp("1.0.2"))
    assert not result.newer(installed)
    assert not hasattr(result, "asset") and not hasattr(result, "confirmation")
    with pytest.raises(FrozenInstanceError):
        result.build = 1


@pytest.mark.parametrize("case", ["draft", "prerelease", "repository", "stale", "tag", "version", "installed"])
def test_non_upgrade_still_requires_verified_release(case):
    release = gh.Release("studio-v1.0.2")
    client = SimpleNamespace(repository=gh.DEFAULT_REPOSITORY, latest_release=lambda **kwargs: release)
    if case == "stale":
        client.last_fetch_stale = True
    elif case == "repository":
        client.repository = "example/Other"
    elif case == "tag":
        release.tag = "library-v1.0.2"
    elif case == "version":
        release.tag = "studio-v01.0.2"
    elif case != "installed":
        setattr(release, case, True)
    with pytest.raises(updates.UpdateError):
        packages.latest(client, installed="1.0.2+unknown" if case == "installed" else "1.0.2")


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("brand", ["operon", "operonai"])
def test_historical_names_only_classify_non_upgrades(tmp_path, monkeypatch, target, brand):
    monkeypatch.setattr(gh, "current_platform", lambda: target)
    suffix = TARGETS[target]
    name = f"{brand}-1.0.2-portable-{suffix}"
    tag = "studio-v1.0.2"
    url = f"{packages.RELEASES}/download/{tag}/"
    asset = gh.Asset(name, url + name, 123, "a" * 64)
    release = gh.Release(tag, assets=(asset,))
    client = SimpleNamespace(repository=gh.DEFAULT_REPOSITORY, latest_release=lambda **kwargs: release)
    for installed in ("1.0.2", "1.0.3", "1.1.0"):
        assert packages.check_archive_name(name, installed=installed) == "1.0.2"
        assert not packages.latest(client, installed=installed).newer(installed)
    for installed in (None, "1.0.1"):
        with pytest.raises(updates.UpdateError):
            packages.check_archive_name(name, installed=installed)
        with pytest.raises(updates.UnsupportedPlatform):
            packages.latest(client, installed=installed)
    for invalid in ("../" + name, name.replace("1.0.2", "01.0.2"), name + "\n"):
        with pytest.raises(updates.UpdateError):
            packages.check_archive_name(invalid, installed="1.0.2")
    with pytest.raises(updates.UpdateError, match="filename"):
        packages.inspect_local(tmp_path / "missing", name)
    current = f"operonsi-1.0.2-portable-{suffix}"
    release.assets = (gh.Asset(current, url + current, 123, "a" * 64),)
    upgrade = packages.latest(client, installed="1.0.1")
    assert upgrade == packages.latest(client) and upgrade.newer("1.0.1")
    assert upgrade.asset.name == current and upgrade.confirmation()["sha256"] == "a" * 64


@pytest.mark.parametrize("path,body", [
    ("python/bin/python3", None), ("python/bin/python3", _runtime("macos-arm64.tar.gz")),
    ("studio", None), ("LICENSE", None), (SITE + "operonsi/entry.py", None),
    (SITE + "operonsi/__build__.py", b"BUILD = 4\nraise RuntimeError\n"),
    (SITE + "operonsi/__build__.py", b"BUILD = 0\n"), (SITE + "operonsi/__build__.py", b"BUILD = 04\n"),
    (SITE + "operonsi/capsules/interpreter.py", b"different"),
    (SITE + "operonsi/version.py", b'PRODUCT = "1.2.3"\nDATA_SCHEMA = "data/1"\n'),
    (SITE + "operonsi/version.py", b'PRODUCT = "1.12.3"\nDATA_SCHEMA = "other"\n'),
    (SITE + "operonsi/version.py", b'PRODUCT = "1.12.3"\nPRODUCT = "1.2.3"\nDATA_SCHEMA = "data/1"\n'),
    (SITE + "operonsi/version.py", b'PRODUCT = get_version()\nDATA_SCHEMA = "data/1"\n'),
    (SITE + "operonsi/_version.txt", b"1.2.3\n"), (SITE + "pyproject.toml", b'version = "1.2.3"\n'),
    (SITE + METADATA, b"Name: operonsi-studio\nVersion: 1.2.3\n"),
    (SITE + METADATA, b"Name: another-product\nVersion: 1.12.3\n"),
    (SITE + METADATA, b"Name: operonsi-studio\nVersion: 1.12.3\nVersion: 1.2.3\n"),
    (SITE + "operonsi_studio-1.2.3.dist-info/METADATA", b"Version: 1.2.3\n"),
    ("python/lib/python3.13/site-packages/other", b"duplicate site"),
    ("workspace/data/fake", b"workspace"), ("python/../outside", b"outside"),
])
def test_changed_or_incomplete_identity_is_rejected(tmp_path, monkeypatch, path, body):
    monkeypatch.setattr(gh, "current_platform", lambda: ("linux", "x64"))
    _offline(monkeypatch)
    archive = _archive(tmp_path, changes={path: body})
    with pytest.raises(updates.UpdateError):
        packages.inspect_local(archive, archive.name)
    assert not (tmp_path / "executed").exists()


@pytest.mark.parametrize("target", [("linux", "x64"), ("windows", "x64")])
def test_archive_identity_limits_and_corruption(tmp_path, monkeypatch, target):
    monkeypatch.setattr(gh, "current_platform", lambda: target)
    archive = _archive(tmp_path)
    data = archive.read_bytes()
    with monkeypatch.context() as scoped:
        scoped.setattr(packages, "_unpack", lambda *args: pytest.fail("unverified data extracted"))
        with pytest.raises(gh.DigestMismatch):
            packages.inspect_local(archive, archive.name, "0" * 64)
        scoped.setattr(packages, "MAX_DOWNLOAD", len(data) - 1)
        with pytest.raises(updates.UpdateError):
            packages.inspect_local(archive, archive.name)
    with monkeypatch.context() as scoped:
        scoped.setattr(packages, "MAX_UNPACKED", 32)
        with pytest.raises(updates.UpdateError):
            packages.inspect_local(archive, archive.name)
    with pytest.raises(updates.UpdateError):
        packages.inspect_archive(archive, tmp_path)
    assert archive.read_bytes() == data
    archive.write_bytes(data[:-5])
    with pytest.raises(updates.UpdateError):
        packages.inspect_local(archive, archive.name)


@pytest.mark.skipif(os.name == "nt", reason="Native Unix runtime links")
def test_only_internal_runtime_file_links_are_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "current_platform", lambda: ("linux", "x64"))
    archive = _archive(tmp_path, changes={"python/bin/python3": None, "python/bin/python3.12": _runtime("linux-")},
                       links={"python/bin/python3": "python3.12"})
    assert packages.inspect_local(archive, archive.name).product == PRODUCT
    alias = tmp_path / "alias"
    alias.symlink_to(archive)
    with pytest.raises(updates.UpdateError):
        packages.inspect_local(alias, archive.name)
    for link in ("/outside", "../../LICENSE", "../missing", "self", "../lib"):
        archive = _archive(tmp_path, links={"python/bin/self": link})
        with pytest.raises(updates.UpdateError):
            packages.inspect_local(archive, archive.name)


def test_windows_duplicate_names_and_links(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "current_platform", lambda: ("windows", "x64"))
    for args in ({"changes": {"python/PYTHON.exe": b"different"}}, {"links": {"python/f": "python.exe"}}):
        archive = _archive(tmp_path, **args)
        with pytest.raises(updates.UpdateError):
            packages.inspect_local(archive, archive.name)


def test_prepare_checks_dynamic_identity_only_after_download(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "current_platform", lambda: ("linux", "x64"))
    archive = _archive(tmp_path)
    package = packages.inspect_local(archive, archive.name)
    calls = []

    def download(asset, target, expected_sha256, progress):
        assert asset == package.asset and expected_sha256 == gh.file_digest(archive)
        shutil.copyfile(archive, target)

    def probe(command, **kwargs):
        calls.append(command)
        assert command[1:6] == ["-I", "-B", "-X", "utf8", "-c"]
        assert "OPERONSI_BUILD" not in kwargs["env"]
        result = dict(product=PRODUCT, version=PRODUCT, build=package.build, data_schema=version.DATA_SCHEMA)
        return SimpleNamespace(stdout=json.dumps([PRODUCT, result]))

    monkeypatch.setenv("OPERONSI_BUILD", "100")
    monkeypatch.setattr(subprocess, "run", probe)
    directory = tmp_path / "download"
    directory.mkdir()
    dest = packages.prepare(SimpleNamespace(download=download), package, directory, lambda *args: None)
    assert dest == directory / "staged" and len(calls) == 1
    (dest / SITE / "operonsi/__build__.py").write_bytes(b"BUILD = 1\n")
    with pytest.raises(updates.UpdateError):
        packages.verify(dest, package)
    assert len(calls) == 1


def test_local_bytes_must_remain_unchanged_during_preview(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "current_platform", lambda: ("windows", "x64"))
    archive = _archive(tmp_path)
    original = packages._unpack

    def changed(stream, dest, windows):
        original(stream, dest, windows)
        info = archive.stat()
        os.utime(archive, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))

    monkeypatch.setattr(packages, "_unpack", changed)
    with pytest.raises(updates.UpdateError, match="archive changed"):
        packages.inspect_local(archive, archive.name, gh.file_digest(archive))


def test_pinned_portable_layout_and_immutable_interpreter(tmp_path, monkeypatch, record_property):
    pins = {
        "linux-x86_64.tar.gz": "55f58050820a222f73965952ed138dc26f21e6b7d1c17a11e5881d58ed28574e",
        "windows-x86_64.zip": "abbf49382911ff96f0f86340c1b4fdc220144f3aa103db846842a71acb04d46f",
    }
    if not os.environ.get("OPERONSI_TEST_STUDIO_ARCHIVE"):
        pytest.skip("Set OPERONSI_TEST_STUDIO_ARCHIVE to this platform's pinned Studio 1.0.2 archive")
    archive = Path(os.environ["OPERONSI_TEST_STUDIO_ARCHIVE"])
    target = packages.portable_suffix()
    pin = pins[target]
    assert gh.file_digest(archive) == pin
    assert packages.check_archive_name(archive.name, installed="1.0.2") == "1.0.2"
    _offline(monkeypatch)
    with pytest.raises(updates.UpdateError, match="filename"):
        packages.inspect_local(archive, archive.name, pin)
    with pytest.raises(updates.UpdateError, match="filename"):
        packages.inspect_archive(archive, tmp_path / "staged")
    assert not (tmp_path / "staged").exists()
    with pytest.raises(updates.UpdateError, match="Invalid Studio portable archive"):
        packages.inspect_local(archive, f"operonsi-1.0.2-portable-{target}", pin)

    # Independently read the pinned archive without extracting or executing its historical code.
    windows = target.endswith(".zip")
    site = "Operon/" + ("python/Lib/site-packages/" if windows else SITE)
    with (zipfile.ZipFile(archive) if windows else tarfile.open(archive, "r:gz")) as bundle:
        def read(member):
            with (bundle.open(site + member) if windows else bundle.extractfile(site + member)) as source:
                return source.read()

        assert read("operon/__build__.py") == b"BUILD = 4294967298\n"
        headers = BytesHeaderParser().parsebytes(read("operon_studio-1.0.2.dist-info/METADATA"))
        assert headers["Name"] == "operon-studio" and headers["Version"] == "1.0.2"
        embedded_sha = sha256(read("operon/capsules/interpreter.py")).hexdigest()
        assert embedded_sha == "54974d5561c7c61a3dadacdfc567dbf84b778045787ca85012eedea10082c1e1"
    assert gh.file_digest(archive) == pin
    record_property("pinned_layout", json.dumps(dict(acceptance=False, target=target, archive=archive.name,
                    archive_sha256=pin, bytes=archive.stat().st_size, original_interpreter=embedded_sha,
                    current_interpreter=gh.file_digest(EMBEDDED), original_compatible=False,
                    product=headers["Version"], build=4294967298, renamed_upload_rejected=True,
                    interpreter_replaced_in_test_copy=False, code_executed=False)))
