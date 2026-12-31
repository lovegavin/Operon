"""Published Studio build checks through the update service, without network access."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from operonsi import github_release as gh, updates, version


TAG = "studio-v1.0.0-build.2026122804"
ROOT = "https://github.com/lovegavin/OperonSI/releases"
WINDOWS = "operonsi-1.0.0-setup-windows-x86_64.exe"
LINUX = "operonsi-1.0.0-portable-linux-x86_64.tar.gz"
FILES = (WINDOWS, LINUX, "operonsi-1.0.0-portable-windows-x86_64.zip")


class Published:
    repository = "lovegavin/OperonSI"

    def __init__(self, tag=TAG, files=FILES):
        self.tag = tag
        self.files = files

    def latest_release(self, **kwargs):
        return gh._release_from_json(dict(
            tag_name=self.tag, draft=False, prerelease=False,
            assets=[dict(name=name, browser_download_url=f"{ROOT}/download/{self.tag}/{name}",
                         size=len(name), digest="sha256:" + sha256(name.encode()).hexdigest())
                    for name in self.files]))

    def download(self, asset, destination, **kwargs):
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(asset.name.encode())
        return path


def _identity(tmp_path, platform, build, *, product="1.0.0"):
    return updates.Identity(tmp_path, tmp_path / "workspace", product, str(build), platform, "x64")


@pytest.mark.parametrize("platform", ["windows", "linux"])
@pytest.mark.parametrize("build", [2026122803, 2026122804, 2026122805])
def test_build_order_and_platform(tmp_path, platform, build):
    identity = _identity(tmp_path, platform, build)
    result = updates.check(identity=identity, client=Published())
    assert result["state"] == "up_to_date" and result["latest_version"] == identity.version
    assert result["installed_build"] == str(build)
    assert result["latest_build"] == 2026122804
    assert result["release_url"] == ROOT + "/latest" and result["release_tag"] == TAG
    assert not {"asset", "download"} & result.keys()
    assert str(build) in result["message"] and "2026122804" in result["message"]
    with pytest.raises(updates.UpdateError) as error:
        updates.prepare(identity=identity, client=Published())
    assert error.value.detail == "up_to_date"


def test_packaged_build_is_used_for_update_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(version, "BUILD", 2026122804)
    monkeypatch.setattr(updates, "_application_version", "1.0.0+unknown")
    result = updates.identity(tmp_path)
    assert result.version == version.PRODUCT and result.build == "2026122804"


@pytest.mark.parametrize("platform,name", [("windows", WINDOWS), ("linux", LINUX)])
def test_manual_artifacts_are_downloadable_without_running_an_older_installer(tmp_path, platform, name, monkeypatch):
    identity = _identity(tmp_path, platform, 2026122803, product="0.9.9")
    client = Published()
    result = updates.prepare(identity=identity, client=client)
    assert result["asset"]["name"] == name
    assert result["asset"]["url"] == f"{ROOT}/download/{TAG}/{name}"
    download = result["download"]
    assert download["installation"] == "manual"
    assert download["sha256"] == sha256(name.encode()).hexdigest()
    assert Path(download["path"]).read_bytes() == name.encode()
    assert updates.check(identity=identity, client=client)["download"] == download
    assert updates.check(identity=identity, client=Published(TAG[:-1] + "5"))["download"] is None
    monkeypatch.setattr(updates.subprocess, "run", lambda *a, **kw: pytest.fail("automatic launch"))
    with pytest.raises(updates.UpdateError, match="manual"):
        updates.apply(identity=identity)


def test_a_different_architecture_is_never_selected(tmp_path):
    identity = replace(_identity(tmp_path, "linux", 2026122803, product="0.9.9"), arch="arm64")
    assert updates.check(identity=identity, client=Published())["state"] == "unsupported_platform"


def test_product_version_takes_precedence_over_build_number(tmp_path):
    identity = _identity(tmp_path, "windows", 2026122804)
    client = Published("studio-v1.1.0-build.3", (WINDOWS.replace("1.0.0", "1.1.0"),))
    assert updates.check(identity=identity, client=client)["state"] == "update_available"


def test_rate_limit_keeps_the_public_entry_point_available(tmp_path):
    class Limited(Published):
        def latest_release(self, **kwargs):
            raise gh.RateLimited("rate limited")

    result = updates.check(identity=_identity(tmp_path, "linux", 2026122803), client=Limited())
    assert result["state"] == "offline"
    assert result["release_url"] == ROOT + "/latest" and result["release_url"] in result["message"]
    assert "asset" not in result


@pytest.mark.parametrize("failure", ["unknown_digest", "different_bytes"])
def test_portable_download_requires_the_published_digest(tmp_path, failure):
    class InvalidPackage(Published):
        def latest_release(self, **kwargs):
            release = super().latest_release(**kwargs)
            if failure == "unknown_digest":
                release.assets = tuple(replace(asset, sha256="") for asset in release.assets)
            return release

        def download(self, asset, destination, **kwargs):
            assert failure == "different_bytes"
            path = super().download(asset, destination, **kwargs)
            path.write_bytes(b"0" * asset.size_bytes)
            return path

    identity = _identity(tmp_path, "linux", 2026122803, product="0.9.9")
    with pytest.raises(gh.DigestMismatch):
        updates.prepare(identity=identity, client=InvalidPackage())
    assert updates.status(identity=identity)["state"] == "idle"


@pytest.mark.parametrize("installed", [2026122803, 2026122804, 2026122805])
@pytest.mark.parametrize("disconnected", ["offline", "lost_connection"])
def test_stale_release_cannot_claim_latest_or_offer_old_download(tmp_path, monkeypatch, installed, disconnected):
    identity = _identity(tmp_path, "linux", installed)
    client = gh.Client("lovegavin/OperonSI", cache_dir=tmp_path / "cache")
    payload = dict(tag_name=TAG, draft=False, prerelease=False,
                   assets=[dict(name=LINUX, browser_download_url=f"{ROOT}/download/{TAG}/{LINUX}")])
    monkeypatch.setattr(client, "_get_json", lambda path: (200, {}, payload))
    assert updates.check(identity=identity, client=client)["release_tag"] == TAG

    def disconnected_request(path):
        assert disconnected == "lost_connection"
        raise gh.Offline("no connection")

    client.offline = disconnected == "offline"
    monkeypatch.setattr(client, "_get_json", disconnected_request)
    monkeypatch.setattr(client, "download", lambda *a, **kw: pytest.fail("cached release download"))
    result = updates.check(identity=identity, client=client)
    assert result["state"] == "offline" and result["stale_cache"]
    assert result["cached_release_tag"] == TAG and result["cache_age"] >= 0
    assert not {"asset", "download", "release_tag", "latest_version", "latest_build"} & result.keys()
    assert result["release_url"] == ROOT + "/latest" and result["release_url"] in result["message"]
    with pytest.raises(updates.UpdateError) as error:
        updates.prepare(identity=identity, client=client)
    assert error.value.detail == "offline"

    client.offline = False
    replacement = dict(payload, tag_name=TAG[:-1] + "6", assets=[dict(
        name=LINUX, browser_download_url=f"{ROOT}/download/{TAG[:-1]}6/{LINUX}")])
    monkeypatch.setattr(client, "_get_json", lambda path: (200, {}, replacement))
    fresh = updates.check(identity=identity, client=client)
    assert fresh["state"] == "up_to_date" and not fresh["stale_cache"]
    assert not {"asset", "download"} & fresh.keys()
    assert fresh["latest_build"] == 2026122806 and "cached_release_tag" not in fresh


@pytest.mark.parametrize("reason", [gh.Offline, gh.GitHubError])
def test_unavailable_check_still_offers_the_public_release_page(tmp_path, reason):
    class Unreachable(Published):
        def latest_release(self, **kwargs):
            raise reason("unreachable")

    result = updates.check(identity=_identity(tmp_path, "windows", 2026122803), client=Unreachable())
    assert result["state"] == "offline" and result["release_url"] == ROOT + "/latest"
    assert result["release_url"] in result["message"] and "asset" not in result


@pytest.mark.parametrize("platform,asset", [("windows", WINDOWS), ("linux", LINUX)])
@pytest.mark.parametrize("local", ["1.0.0", "1.0.1", "1.0.2"])
def test_version_only_studio_update(tmp_path, platform, asset, local):
    tag = "studio-v1.0.1"
    client = Published(tag, tuple(name.replace("1.0.0", "1.0.1") for name in FILES))
    installed = replace(_identity(tmp_path, platform, 2026122805), version=local)
    result = updates.check(identity=installed, client=client)
    assert result["latest_version"] == "1.0.1" and "latest_build" not in result
    assert result["installation"] == "manual" and "build" not in result["message"]
    assert result["state"] == ("update_available" if local == "1.0.0" else "up_to_date")
    if local == "1.0.0":
        assert result["asset"]["name"] == asset.replace("1.0.0", "1.0.1")
        saved = updates.prepare(identity=installed, client=client)["download"]
        assert saved["release_tag"] == tag and saved["installation"] == "manual"
        assert saved["sha256"] == result["asset"]["sha256"]
    else:
        assert not {"asset", "download"} & result.keys()


@pytest.mark.parametrize("installed", ["1.0.2", "1.0.3", "1.1.0"])
@pytest.mark.parametrize("tag", ["studio-v1.0.2", "studio-v1.0.2-build.99999999999"])
def test_historical_published_names_never_trigger_download(tmp_path, installed, tag, monkeypatch):
    old = "operon-1.0.2-portable-linux-x86_64.tar.gz"
    client = Published(tag, (old,))
    identity = _identity(tmp_path, "linux", 1, product=installed)
    monkeypatch.setattr(client, "download", lambda *args: pytest.fail("historical asset downloaded"))
    monkeypatch.setattr(updates, "_manual_asset", lambda *args: pytest.fail("historical asset selected"))
    monkeypatch.setattr(updates, "read_state", lambda *args: pytest.fail("old download reused"))
    result = updates.check(identity=identity, client=client)
    assert result["state"] == "up_to_date" and result["latest_version"] == "1.0.2"
    assert not {"asset", "download"} & result.keys()
    with pytest.raises(updates.UpdateError) as error:
        updates.prepare(identity=identity, client=client)
    assert error.value.detail == "up_to_date" and not identity.workspace.exists()


@pytest.mark.parametrize("platform,name", [
    ("linux", "operon-1.0.0-portable-linux-x86_64.tar.gz"),
    ("windows", "operon-1.0.0-setup-windows-x86_64.exe"),
    ("linux", LINUX.replace("1.0.0", "1.0.1")),
    ("windows", WINDOWS.replace("1.0.0", "1.0.1")),
    ("windows", "setup.exe"),
])
def test_new_release_requires_current_product_and_target_in_filename(tmp_path, platform, name):
    identity = _identity(tmp_path, platform, 4, product="0.9.9")
    client = Published(files=(name,))
    result = updates.check(identity=identity, client=client)
    assert result["state"] == "unsupported_platform"
    assert not {"asset", "download"} & result.keys()
    with pytest.raises(updates.UpdateError):
        updates.prepare(identity=identity, client=client)
    assert not identity.workspace.exists()


@pytest.mark.parametrize("case", ["origin", "duplicate", "size", "draft", "prerelease", "repository",
                                  "invalid_version", "invalid_build"])
def test_unverified_studio_release_cannot_be_installed(tmp_path, case, monkeypatch):
    identity = _identity(tmp_path, "windows", 4, product="0.9.9")
    client = Published()
    release = client.latest_release()
    if case == "origin":
        release.assets = (replace(release.assets[0], url="https://example.invalid/asset"),)
    elif case == "size":
        release.assets = (replace(release.assets[0], size_bytes=updates.STUDIO_MAX_DOWNLOAD + 1),)
    elif case == "duplicate":
        release.assets *= 2
    elif case == "repository":
        client.repository = "example/Other"
    elif case == "invalid_version":
        release.tag = "studio-v01.0.0"
    elif case == "invalid_build":
        release.tag = "studio-v1.0.0-build.0"
    else:
        setattr(release, case, True)
    monkeypatch.setattr(client, "latest_release", lambda **kwargs: release)
    with pytest.raises(updates.UpdateError):
        updates.prepare(identity=identity, client=client)
    assert not identity.workspace.exists()
