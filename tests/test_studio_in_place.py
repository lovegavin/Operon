"""In-app Studio release checks, staging boundaries and UI behavior."""

import io
import json
from pathlib import Path
import time
import tarfile
import zipfile

from fastapi.testclient import TestClient
import pytest

from operonsi import github_release as gh, studio_bootstrap as boot, studio_package as package
from operonsi import studio_update as update, updates
from operonsi.accounts import Accounts
from operonsi.serve import create_gateway
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_portable_package import _archive


class Published:
    repository = gh.DEFAULT_REPOSITORY
    last_fetch_stale = False

    def __init__(self, version="1.1.2", system="linux", digest="a"*64):
        tag = "studio-v" + version
        name = f"operonsi-{version}-portable-{system}-x86_64." + ("zip" if system == "windows" else "tar.gz")
        self.asset = gh.Asset(name, f"{package.RELEASES}/download/{tag}/{name}", 33, digest)
        self.release = gh.Release(tag, assets=(self.asset,))
        self.downloads = 0

    def provide(self, archive):
        from dataclasses import replace
        assert self.asset.name == archive.name
        self.archive = archive
        self.asset = replace(self.asset, sha256=gh.file_digest(archive), size_bytes=archive.stat().st_size)
        self.release.assets = (self.asset,)

    def download(self, asset, dest, *, expected_sha256, progress):
        assert asset == self.asset and expected_sha256 == self.asset.sha256
        self.downloads += 1
        content = self.archive.read_bytes()
        dest.write_bytes(content)
        progress(len(content), asset.size_bytes)

    def latest_release(self, **args):
        assert args == {"channel": "stable", "refresh": True}
        return self.release


@pytest.fixture
def published(monkeypatch, tmp_path):
    monkeypatch.delenv("OPERONSI_UPDATES", raising=False)
    monkeypatch.setattr(gh, "current_platform", lambda: ("linux", "x64"))
    current = Published()
    current.provide(_archive(tmp_path, "1.1.2"))
    monkeypatch.setattr(update, "official_client", lambda: current)
    return current


@pytest.mark.parametrize("case", ["wrong_origin", "missing_digest", "duplicate", "operator-libraries",
                                  "pre", "draft", "stale", "size", "platform", "custom_repository"])
def test_official_release_only(published, case):
    if case in ("missing_digest", "wrong_origin", "size"):
        from dataclasses import replace
        changes = dict(missing_digest={"sha256": ""}, wrong_origin={"url": "https://example.invalid/fixture"},
                       size={"size_bytes": 0})
        published.release.assets = (replace(published.asset, **changes[case]),)
    elif case == "duplicate":
        published.release.assets *= 2
    elif case == "operator-libraries":
        published.release.tag = case
    elif case == "stale":
        published.last_fetch_stale = True
    elif case == "custom_repository":
        published.repository = "example/Other"
    elif case == "platform":
        published.release = Published(system="windows").release
    else:
        setattr(published.release, "prerelease" if case == "pre" else "draft", True)
    with pytest.raises(updates.UpdateError):
        package.latest(published)


@pytest.mark.parametrize("system", ["linux", "windows"])
def test_choose_portable(monkeypatch, system):
    monkeypatch.setattr(gh, "current_platform", lambda: (system, "x64"))
    assert package.latest(Published(system=system)).newer()
    assert not package.latest(Published("1.0.1", system)).newer()
    assert package.latest(Published(system=system)).asset.name.endswith(
        ".zip" if system == "windows" else ".tar.gz")


BASE = "/api/studio/update"


def _finish(client):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        status = client.get(BASE)
        assert status.status_code == 200
        body = status.json()
        if body["state"] not in ("checking", "downloading", "uploading", "verifying", "switching"):
            return body
        time.sleep(.02)
    raise AssertionError("Update operation did not settle")


def _upload(client, archive, digest=None):
    folder = "@root/root-packages/"
    response = client.post("/api/workspace/upload", params={"name": archive.name, "directory": folder},
                           content=archive.read_bytes())
    if response.status_code != 409:
        assert response.status_code == 201, response.text
    payload = {"path": folder + archive.name}
    if digest is not None:
        payload["sha256"] = digest
    return client.post(BASE + "/import", json=payload)


@pytest.fixture
def gateway(tmp_path, monkeypatch, published):
    root = tmp_path / "workspace"
    accounts = Accounts(root / "data", root / "secrets")
    app = create_gateway(root)
    controller = app.state.studio_update
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 1024)) as client:
        def login(user, role):
            if role == "owner":
                accounts.mint_bootstrap_token()
                first = accounts.bootstrap(user)
                accounts.change_password(user, first["password"], "User-Test-12345")
            else:
                accounts.create(user, password="User-Test-12345")
                if role == "admin":
                    accounts.set_role(accounts.list(only="owner")[0], user, "admin")
            session = client.post("/api/auth/login", json={"account": user, "password": "User-Test-12345"})
            return {"authorization": "Bearer " + session.json()["token"]}

        assert client.get(BASE).status_code == 401
        client.headers.update(login("owner", "owner"))
        assert not client.get(BASE).json()["in_place"]
        controller.folder = controller.selected = tmp_path
        controller.config = {"root": str(root)}
        monkeypatch.setattr(package, "verify", lambda *a: pytest.fail("Must not launch a fixture"))
        yield client, controller, login
    assert not (tmp_path / "executed").exists()
    assert boot.active(tmp_path) == tmp_path


@pytest.mark.parametrize("source", ["repository", "private", "wrong_folder", "host", "direct"])
def test_only_shared_packages_are_available(gateway, published, monkeypatch, source):
    client, controller, _ = gateway
    monkeypatch.setattr(published, "latest_release", lambda **kw: pytest.fail("Tried to acquire a package"))
    archive = published.archive
    if source == "repository":
        reply = client.post(BASE + "/check", json={})
    elif source == "direct":
        reply = client.post(BASE + "/import", content=archive.read_bytes(),
                            headers={"content-type": "application/octet-stream",
                                     "X-OperonSI-Filename": archive.name})
    else:
        if source == "host":
            path = str(archive)
        else:
            directory = "~/data/" if source == "private" else "@root/operator-packages/"
            upload = client.post("/api/workspace/upload", params={"directory": directory, "name": archive.name},
                                 content=archive.read_bytes())
            assert upload.status_code == 201
            path = upload.json()["path"]
        reply = client.post(BASE + "/import", json={"path": path})
    assert reply.status_code == (400 if source == "host" else 403)
    assert controller.package is None and not controller.temporary and published.downloads == 0
    assert _upload(client, published.archive).status_code == 200
    status = _finish(client)
    assert status["state"] == "available" and status["origin"] == "@root/root-packages/" + archive.name


def test_check_auth_confirmation_busy_and_disable(tmp_path, monkeypatch, published, gateway):
    client, controller, login = gateway
    admin, user = login("manager", "admin"), login("guest", "user")
    assert client.get(BASE).json()["in_place"]
    assert client.get(BASE, headers=admin).json()["in_place"]
    assert client.get(BASE, headers=user).status_code == 403
    for route in ("check", "install", "import"):
        assert client.post(BASE + "/" + route, json={}, headers=user).status_code == 403
    assert client.post(BASE + "/install", headers={"forwarded": "for=example"}, json={}).status_code == 409
    assert client.post(BASE + "/check", json={"repository": "alt"}).status_code == 403
    assert _upload(client, published.archive).status_code == 200
    answer = _finish(client)
    assert answer["state"] == "available" and answer["latest"] == "1.1.2"
    assert answer["source"] == "shared" and answer["sha256"] == published.asset.sha256
    assert published.downloads == 0
    assert answer["releases"] == "https://github.com/lovegavin/OperonSI/releases/latest"
    confirmation = package.latest(published).confirmation()
    other = client.get(BASE, headers=admin).json()
    assert other["state"] == "another_account" and not other["in_place"] and "sha256" not in other
    assert client.post(BASE + "/install", headers=admin, json=confirmation).status_code == 409
    for invalid in ({}, {**confirmation, "tag": "studio-v1.1.1"}, {**confirmation, "sha256": "b"*64}):
        assert client.post(BASE + "/install", json=invalid).status_code == 409
    folder = tmp_path / boot.UPDATES
    folder.mkdir()
    with update.try_file_lease(folder / "update.lock") as held:
        assert held
        assert client.post(BASE + "/install", json=confirmation).status_code == 200
        assert _finish(client)["state"] == "jobs_running"
    monkeypatch.setenv("OPERONSI_UPDATES", "off")
    assert client.get(BASE).json()["state"] == "disabled"
    assert client.post(BASE + "/install", json=confirmation).status_code == 409
    assert client.post(BASE + "/check", json={}).status_code == 403
    assert _upload(client, published.archive).status_code == 409


@pytest.mark.parametrize("product", ["1.0.1", "1.0.2", "1.1.0", "1.1.1"])
def test_non_upgrade_is_never_downloaded_or_staged(tmp_path, published, gateway, product):
    client, controller, _ = gateway
    archive = _archive(tmp_path, product, build=99_999_999_999)
    result = _upload(client, archive).json()
    assert result["state"] == "current" and result["latest"] == product
    assert published.downloads == 0
    assert controller.package is None and controller.temporary is None
    assert client.post(BASE + "/install", json={}).status_code == 409


def test_offline_static_import_and_recheck_before_execution(published, gateway, monkeypatch, tmp_path):
    client, controller, _ = gateway
    monkeypatch.setattr(update, "official_client", lambda: pytest.fail("Offline import used a network client"))
    archive = published.archive
    assert client.post(BASE + "/import", json={}).status_code == 400
    for digest in ("not-a-digest", "f"*64):
        assert _upload(client, archive, digest).status_code == 200
        assert _finish(client)["state"] == "digest_mismatch"
        assert controller.package is None
    for digest in (None, published.asset.sha256.upper()):
        assert _upload(client, archive, digest).status_code == 200
        result = _finish(client)
        assert result["state"] == "available" and result["source"] == "shared"
        assert result["checksum_supplied"] is bool(digest)
        assert result["sha256"] == published.asset.sha256
    staged = Path(controller.temporary.name) / archive.name
    staged.write_bytes(archive.read_bytes() + b"changed")
    assert client.post(BASE + "/install", json=controller.package.confirmation()).status_code == 200
    assert _finish(client)["state"] in ("digest_mismatch", "unverified_release")
    assert controller.temporary is None and not staged.exists()


def test_acquisition_digest_and_revalidation(published, gateway, tmp_path):
    client, controller, _ = gateway
    archive = published.archive
    archive.write_bytes(b"x" * published.asset.size_bytes)
    assert _upload(client, archive, published.asset.sha256).status_code == 200
    assert _finish(client)["state"] == "digest_mismatch"
    assert not controller.package and not controller.temporary
    with pytest.raises(gh.DigestMismatch):
        package.prepare(published, package.latest(published), tmp_path / "workspace", lambda *args: None)


@pytest.mark.parametrize("name", ["OperonSI/python/../a", "OperonSI/workspace/data/a", "/unrelated",
                                  "OperonSI/python/a:bad", "OperonSI/python/dir\\a", "OperonSI/python/CON"])
@pytest.mark.parametrize("windows", [False, True])
def test_layout(tmp_path, name, windows):
    path = tmp_path / ("a.zip" if windows else "a.tar.gz")
    if windows:
        with zipfile.ZipFile(path, "w") as z:
            # ZipInfo normalizes separators on Windows. Keep the test's exact input.
            item = zipfile.ZipInfo(name)
            item.filename = name
            z.writestr(item, b"content")
        with zipfile.ZipFile(path) as z:
            assert z.infolist()[0].orig_filename == name
    else:
        with tarfile.open(path, "w:gz") as z:
            record = tarfile.TarInfo(name)
            record.size = 1
            z.addfile(record, io.BytesIO(b"x"))
    with pytest.raises(ValueError):
        package.unpack(path, tmp_path / "staged")


def test_immutable_selection_boundary(tmp_path):
    directory = tmp_path / boot.UPDATES
    directory.mkdir()
    for name in ("../workspace", "release-1", "/python"):
        (directory / boot.ACTIVE).write_text(json.dumps(dict(directory=name)))
        with pytest.raises(ValueError):
            boot.active(tmp_path)
    path = tmp_path / "a.tar.gz"
    with tarfile.open(path, "w:gz") as z:
        record = tarfile.TarInfo("OperonSI/python/f")
        record.type = tarfile.SYMTYPE
        record.linkname = "../../other"
        z.addfile(record)
    with pytest.raises(ValueError):
        package.unpack(path, tmp_path / "staged")


BROWSER = r"""
  const btn = id => doc.querySelector('#studio-' + id);
  doc.querySelector('#profile-menu-toggle').click();
  check(doc.querySelector('#menu-update').hidden && doc.querySelector('#menu-accounts').hidden, 'ordinary role');
  doc.querySelector('#profile-menu-toggle').click();
  await logout();
  await login('Owner', "canvas");
  doc.querySelector('#profile-menu-toggle').click();
  check(!doc.querySelector('#menu-update').hidden && !doc.querySelector('#menu-accounts').hidden, 'owner role');
  doc.querySelector('#menu-update').click();
  await wait('update card', () => !doc.querySelector('#page-update').hidden &&
    btn('release-title').textContent.includes('1.1.1'));
  check(!btn('repository') && btn('release-status').dataset.state === 'idle', 'only shared packages');
  btn('check').click();
  await wait('refresh finished', () => !btn('check').disabled && btn('release-status').dataset.state === 'idle');
  check(btn('install').hidden, 'no install in checkout');
  const details = btn('package-details');
  await selectImport(btn('import'), __SAME__);
  await wait('same version', () => btn('release-status').dataset.state === 'current');
  check(btn('install').hidden && details.hidden && btn('release-status').textContent === '已是当前版本', 'same version');
  await selectImport(btn('import'), __NEW__);
  await wait('offline import', () => btn('release-status').dataset.state === 'available');
  check(!details.hidden && details.textContent.includes('studio-v1.1.2') &&
    details.textContent.includes('__SHA__') && details.textContent.includes('未提供') &&
    details.textContent.includes(__NEW__) && btn('install').hidden, 'shared package preview');
  await observe({release:details.textContent});
"""


def _browser(request):
    published = request.getfixturevalue("published")
    shared = request.getfixturevalue("tmp_path") / "data/root-workspace/root-packages"
    shared.mkdir(parents=True, exist_ok=True)
    same = _archive(shared, "1.1.1")
    (shared / published.archive.name).write_bytes(published.archive.read_bytes())
    return (BROWSER.replace("__SHA__", published.asset.sha256)
            .replace("__SAME__", json.dumps("@root/root-packages/" + same.name))
            .replace("__NEW__", json.dumps("@root/root-packages/" + published.archive.name)))


@pytest.mark.parametrize("live_studio", [_browser], indirect=True, ids=["personal-menu-release"])
def test_update_menu_release_check(published, live_studio):
    observations, _, _, _ = live_studio
    result = observations.get(timeout=50)
    assert "studio-v1.1.2" in result.get("release", ""), result
    assert published.downloads == 0
