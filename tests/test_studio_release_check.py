"""Published Studio build checks through the update service, without network access."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from operon import github_release as gh, updates, version


TAG = "studio-v1.0.0-build.2026122804"
ROOT = "https://github.com/lovegavin/Operon/releases"
WINDOWS = "operon-1.0.0-setup-windows-x86_64.exe"
LINUX = "operon-1.0.0-portable-linux-x86_64.tar.gz"
FILES = (WINDOWS, LINUX, "operon-1.0.0-portable-windows-x86_64.zip")


class Published:
    repository = "lovegavin/Operon"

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


def _identity(tmp_path, platform, build):
    return updates.Identity(tmp_path, tmp_path / "workspace", "1.0.0", str(build), platform, "x64")


@pytest.mark.parametrize("platform,name", [("windows", WINDOWS), ("linux", LINUX)])
@pytest.mark.parametrize("build,state", [(2026122803, "update_available"), (2026122804, "up_to_date"),
                                         (2026122805, "up_to_date")])
def test_build_order_and_platform(tmp_path, platform, name, build, state):
    identity = _identity(tmp_path, platform, build)
    result = updates.check(identity=identity, client=Published())
    assert result["state"] == state
    assert result["installed_build"] == str(build)
    assert result["latest_build"] == 2026122804
    assert result["release_url"] == ROOT + "/latest" and result["release_tag"] == TAG
    assert result["asset"]["name"] == name
    assert result["asset"]["url"] == f"{ROOT}/download/{TAG}/{name}"
    assert str(build) in result["message"] and "2026122804" in result["message"]


def test_packaged_build_is_used_for_update_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(version, "BUILD", 2026122804)
    monkeypatch.setattr(updates, "_application_version", "1.0.0+unknown")
    result = updates.identity(tmp_path)
    assert result.version == version.PRODUCT and result.build == "2026122804"


@pytest.mark.parametrize("platform,name", [("windows", WINDOWS), ("linux", LINUX)])
def test_manual_artifacts_are_downloadable_without_running_an_older_installer(tmp_path, platform, name, monkeypatch):
    identity = _identity(tmp_path, platform, 2026122803)
    client = Published()
    result = updates.prepare(identity=identity, client=client)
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
    identity = replace(_identity(tmp_path, "linux", 2026122803), arch="arm64")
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

    identity = _identity(tmp_path, "linux", 2026122803)
    with pytest.raises(gh.DigestMismatch):
        updates.prepare(identity=identity, client=InvalidPackage())
    assert updates.status(identity=identity)["state"] == "idle"


@pytest.mark.parametrize("installed", [2026122803, 2026122804, 2026122805])
@pytest.mark.parametrize("disconnected", ["offline", "lost_connection"])
def test_stale_release_cannot_claim_latest_or_offer_old_download(tmp_path, monkeypatch, installed, disconnected):
    identity = _identity(tmp_path, "linux", installed)
    client = gh.Client("lovegavin/Operon", cache_dir=tmp_path / "cache")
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
    assert fresh["state"] == "update_available" and not fresh["stale_cache"]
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
    assert result["asset"]["name"] == asset.replace("1.0.0", "1.0.1")
    assert result["installation"] == "manual" and "build" not in result["message"]
    assert result["state"] == ("update_available" if local == "1.0.0" else "up_to_date")
    if local == "1.0.0":
        saved = updates.prepare(identity=installed, client=client)["download"]
        assert saved["release_tag"] == tag and saved["installation"] == "manual"
        assert saved["sha256"] == result["asset"]["sha256"]
