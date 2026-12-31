"""Independent table file distribution. See docs/protocol/asset-library.md."""

import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from operonsi import analysis
from operonsi.serve import create_gateway
from test_release_setup import WHEEL, inputs
from test_studio_analysis_live import live_studio, studio_chrome


REFERENCE = Path(__file__).parents[1] / 'assets/tables/m49-regions.csv'
NAME = REFERENCE.name


@pytest.fixture
def release(tmp_path, monkeypatch):
    folder = tmp_path / '独立 下载'
    folder.mkdir()
    monkeypatch.delenv('OPERONSI_RELEASES_DIR', raising=False)
    root = tmp_path / 'host'
    with TestClient(create_gateway(root, releases_dir=folder)) as client:
        yield client, folder


def listing(client):
    return client.get('/api/downloads').raise_for_status().json()['files']


def test_index_lists_the_reference_and_application_but_omits_test_wheels(release, monkeypatch, inputs):
    client, folder = release
    operator, = analysis.discover(operator_id='table.m49_region')['operators']
    runtime, item = operator['assets']
    assert operator['python_runtime']['asset'] == runtime['id']
    assert NAME == item['mount']
    selector = item['selector']
    content = REFERENCE.read_bytes()
    assert selector['min_bytes'] == selector['max_bytes'] == len(content)
    assert selector['sha256'] == hashlib.sha256(content).hexdigest()
    package = 'operonsi-1.0.0-portable-linux-x86_64.tar.gz'
    (folder / package).write_bytes(package.encode())
    (folder / WHEEL.name).write_bytes((inputs / WHEEL).read_bytes())
    assert [row['name'] for row in listing(client)] == [package]
    assert client.get('/downloads/' + WHEEL.name).status_code == 404
    assert client.get('/downloads/' + NAME).status_code == 404
    (folder / NAME).write_bytes(content)
    # A distribution host need not have a locally installed operator or asset library.
    monkeypatch.setattr(analysis, 'TABLES', folder / 'missing')
    result = {row['name']: row for row in listing(client)}
    assert set(result) == {package, NAME}
    assert result[NAME] == {'name': NAME, 'bytes': len(content), 'platform': 'any',
                            'sha256': selector['sha256'], 'build': 0}
    page = client.get('/downloads?lang=zh').raise_for_status().text
    assert f'href="/downloads/{NAME}"' in page and selector['sha256'] in page
    assert 'table.m49_region' not in page and 'M49' in page and './tables' not in page
    assert 'lang="zh-CN"' in page and 'href="?lang=en"' in page
    assert client.get('/downloads', headers={'Accept-Language': 'zh-Hans,zh;q=0.9'}).text == page
    english = client.get('/downloads?lang=en', headers={'Accept-Language': 'zh-CN'}).text
    assert 'lang="en"' in english and 'href="?lang=zh"' in english
    assert 'table.m49_region' not in english and 'M49 region lookup' in english and 'Download OperonSI Studio' in english
    assert '大区对照表' not in english and f'href="/downloads/{NAME}"' in english
    assert client.get('/downloads', headers={'Accept-Language': 'en-US,zh;q=0.8'}).text == english
    reply = client.get('/downloads/' + NAME).raise_for_status()
    assert reply.content == content and int(reply.headers['content-length']) == len(content)
    assert reply.headers['content-type'] == 'application/octet-stream'
    assert 'attachment' in reply.headers['content-disposition'] and NAME in reply.headers['content-disposition']
    assert set(p.name for p in folder.iterdir()) == {package, WHEEL.name, NAME}


def test_release_links_and_switch_work_even_without_local_files(release):
    from html.parser import HTMLParser

    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.hrefs = []

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                self.hrefs.append(dict(attrs)["href"])

    client, _ = release
    assert not listing(client)
    latest = "https://github.com/lovegavin/OperonSI/releases/latest"
    url = "/downloads"
    for locale, preferred, switch, title in (
        ("en", "en-US", "zh", "Download OperonSI Studio"),
        ("zh-CN", "en-US", "en", "下载 OperonSI Studio"),
        ("en", "zh-CN", "zh", "Download OperonSI Studio"),
    ):
        html = client.get(url, headers={"Accept-Language": preferred}).raise_for_status().text
        assert f'<html lang="{locale}">' in html and f"<h1>{title}</h1>" in html
        assert all(name not in html for name in ("试用", "Trial", "MVP"))
        links = Links()
        links.feed(html)
        assert links.hrefs == ["?lang=" + switch, latest, latest.removesuffix("latest") + "tag/operator-libraries"]
        assert "Quickstart" not in html and "/latest/download/" not in html
        url = "/downloads" + links.hrefs[0]
        explicit = "en-US" if locale == "en" else "zh-CN"
        direct = client.get("/downloads?lang=" + explicit, headers={"Accept-Language": preferred})
        assert direct.raise_for_status().text == html


def test_current_windows_installer_is_listed_alongside_portable_downloads(release):
    client, folder = release
    name = "operonsi-1.0.0-setup-windows-x86_64.exe"
    portable = "operonsi-1.0.0-portable-windows-x86_64.zip"
    old = ["operonsi-0.9.0-123-windows-x64-setup.exe", "operonsi-1.0.0-123-windows-x64-setup.exe"]
    data = b"fixture only"
    for filename in (name, portable, *old):
        (folder / filename).write_bytes(data)
    unsupported = ("operonsi-1.0.0-setup-linux-x86_64.exe", "operonsi-1.0.0-setup-windows-x86_64.zip",
                   "operonsi-1.0.0-setup-windows-x86_64.exe.txt")
    for filename in unsupported:
        (folder / filename).write_bytes(data)
        assert client.get("/downloads/" + filename).status_code == 404
    rows = {item["name"]: item for item in listing(client)}
    assert rows.keys() == {name, portable}
    assert rows[name]["platform"] == "windows" and rows[name]["sha256"] == hashlib.sha256(data).hexdigest()
    for lang, title in [("zh", "Windows 安装程序"), ("en", "Windows installer")]:
        html = client.get("/downloads?lang=" + lang).raise_for_status().text
        assert title in html and f'href="/downloads/{name}"' in html
        assert not any(previous in html for previous in old)
    assert client.get("/downloads/" + name).raise_for_status().content == data


def test_runtime_download_rechecks_exact_bytes_and_rejects_links(release, tmp_path):
    from operonsi.operator_runtime_asset import FILENAME, SHA256, SIZE
    from runtime_assets import runtime_path
    from scripts.build_operator_runtime import publish

    client, folder = release
    url = '/downloads/' + FILENAME
    assert client.get(url).status_code == 404
    publish(runtime_path(), folder)
    original = folder / FILENAME
    assert listing(client) == [dict(name=FILENAME, platform='any', sha256=SHA256, bytes=SIZE, build=0)]
    response = client.get(url).raise_for_status()
    assert hashlib.sha256(response.content).hexdigest() == SHA256
    assert FILENAME in response.headers['content-disposition'] and response.headers['cache-control'] == 'no-store'
    alias = tmp_path / 'linked.zip'
    os.link(original, alias)
    assert client.get(url).status_code == 404 and not listing(client)
    alias.unlink()
    with original.open('r+b') as stream:
        stream.write(b'wrong')
    assert original.stat().st_size == SIZE
    assert client.get(url).status_code == 404 and not listing(client)


@pytest.mark.parametrize('case', ['wrong-name', 'wrong-bytes', 'too-long', 'missing', 'directory', 'hardlink', 'link'])
def test_reference_download_is_rechecked_before_each_read(release, case, tmp_path):
    from test_analysis_sync_recovery import directory_link

    client, folder = release
    content = REFERENCE.read_bytes()
    path = folder / NAME
    path.write_bytes(content)
    assert [row['name'] for row in listing(client)] == [NAME]
    path.unlink()
    if case == 'wrong-name':
        path = folder / 'personal.csv'
        path.write_bytes(content)
    elif case == 'wrong-bytes':
        path.write_bytes(b'!' + content[1:])
    elif case == 'too-long':
        path.write_bytes(content + b'!')
    elif case == 'directory':
        path.mkdir()
    elif case == 'hardlink':
        source = tmp_path / 'existing.csv'
        source.write_bytes(content)
        os.link(source, path)
    elif case == 'link':
        directory_link(path, tmp_path)
    reply = client.get('/downloads/' + path.name)
    assert reply.status_code == 404 and content not in reply.content
    assert not listing(client)
    assert '/downloads/' + path.name not in client.get('/downloads').text
    assert client.get('/downloads/' + NAME).status_code == 404


def test_reference_is_never_discovered_in_private_storage(tmp_path, monkeypatch):
    monkeypatch.delenv('OPERONSI_RELEASES_DIR', raising=False)
    for directory in [tmp_path, tmp_path / 'data/workspaces/owner', tmp_path / 'data/assets']:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / NAME).write_bytes(REFERENCE.read_bytes())
    with TestClient(create_gateway(tmp_path)) as web:
        assert not listing(web)
        assert web.get('/downloads/' + NAME).status_code == 404


def test_optional_build_file_is_separate_reusable_and_never_overwritten(tmp_path):
    from scripts import build_portable

    out = tmp_path / "发布"
    out.mkdir()
    metadata = build_portable.publish_table_data(out)
    dest = out / NAME
    assert metadata == {"name": NAME, "bytes": len(REFERENCE.read_bytes()), "sha256": build_portable.digest(REFERENCE)}
    assert dest.read_bytes() == REFERENCE.read_bytes() and not dest.samefile(REFERENCE)
    before = dest.stat().st_mtime_ns
    assert build_portable.publish_table_data(out) == metadata
    assert dest.stat().st_mtime_ns == before
    dest.write_bytes(b"my file")
    with pytest.raises(FileExistsError):
        build_portable.publish_table_data(out)
    assert dest.read_bytes() == b"my file"
    assert list(out.iterdir()) == [dest]


def test_build_rejects_a_changed_distribution_source_before_publication(tmp_path, monkeypatch):
    from scripts import build_portable

    out = tmp_path / "out"
    out.mkdir()
    source = tmp_path / "assets/tables" / NAME
    source.parent.mkdir(parents=True)
    source.write_bytes(REFERENCE.read_bytes().replace(b"Africa", b"AFRICA"))
    operator = Path("library/tables/table.m49_region/operator.json")
    (tmp_path / operator).parent.mkdir(parents=True)
    (tmp_path / operator).write_bytes((build_portable.ROOT / operator).read_bytes())
    monkeypatch.setattr(build_portable, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="table"):
        build_portable.publish_table_data(out)
    assert not list(out.iterdir())


@pytest.fixture
def published(tmp_path, monkeypatch):
    from scripts import build_portable

    folder = tmp_path / "发布"
    folder.mkdir()
    entry = build_portable.publish_table_data(folder)
    monkeypatch.setenv("OPERONSI_RELEASES_DIR", str(folder))
    return entry


_PICK = """
  const releasePage = document.createElement('iframe');
  releasePage.height = '900';
  const mounted = new Promise(ok => releasePage.onload = ok);
  releasePage.src = '/downloads';
  document.body.append(releasePage);
  await mounted;
  const view = releasePage.contentDocument;
  const actions = Array.from(view.querySelectorAll('nav a'), a => a.getAttribute('href'));
  const latest = 'https://github.com/lovegavin/OperonSI/releases/latest';
  check(actions.length === 2 && actions[0] === latest &&
    actions[1] === latest.replace('/latest','/tag/operator-libraries'), 'separate release links');
  const widths = [];
  for (const width of [1280, 390, 320]) {
    releasePage.width = String(width);
    const root = view.documentElement;
    check(root.scrollWidth === root.clientWidth && root.clientWidth === width, 'layout ' + width);
    widths.push(root.clientWidth);
  }
  const link = view.querySelector('a[href="/downloads/m49-regions.csv"]');
  check(link && link.getBoundingClientRect().height > 0, 'download link');
  const digest = link.closest('li').querySelector('code').textContent;
  link.click();
  await observe({digest, widths});
"""


@pytest.mark.parametrize("live_studio", [_PICK], indirect=True, ids=["data-file"])
def test_browser_downloads_the_verified_bytes(published, live_studio, tmp_path, record_property):
    import time

    observations, _, accounts, _ = live_studio
    reply = observations.get(timeout=30)
    assert reply == {"digest": published["sha256"], "widths": [1280, 390, 320]}
    downloaded = tmp_path / "Downloads" / published["name"]
    deadline = time.monotonic() + 15
    while not downloaded.is_file() and time.monotonic() < deadline:
        time.sleep(.05)
    assert downloaded.read_bytes() == REFERENCE.read_bytes()
    assert not (accounts.data_root / "assets/blobs").exists()
    record_property("browser_download", json.dumps({**published, "widths": reply["widths"]}))
