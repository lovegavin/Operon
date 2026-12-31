"""Public navigation and installation under docs/protocol/operator-library.md."""

import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from operonsi import analysis, mcp_server
from operonsi.libraries import LibraryError, list_libraries, official
from scripts import library_channel as channel, library_delivery as delivery, library_logs, library_tree
from scripts import stage_library_set as staging
from scripts.stage_library_set import BUILDERS, keyword_snapshot
from scripts.verify_operator_assets import operators as wheel_operators
from test_root_cli import invoke
from test_studio_account_roles_live import SCENARIO
from test_studio_analysis_live import live_studio, studio_chrome
from test_web_v0 import env, _owner_headers


COMMIT = "a" * 40


class Repository:
    repo = official.DEFAULT_REPOSITORY
    latest = "studio-v1.0.1"

    def __init__(self, releases=()):
        self.releases = releases
        self.files = {}
        self.release = None
        self.requests = []

    def release_by_tag(self, tag):
        assert tag == channel.TAG
        return deepcopy(self.release)

    def get(self, path):
        if path.endswith("/commits/main"):
            return dict(sha=COMMIT), {}
        if path.endswith("/releases/latest"):
            return dict(tag_name=self.latest), {}
        if "?per_page=100&page=" in path:
            start = (int(path.split("=")[-1]) - 1) * 100
            return self.releases[start:start + 100], {}
        assert path.endswith("/releases/123")
        return deepcopy(self.release), {}

    def request(self, verb, path, payload=None):
        if verb == "GET":
            assert path.endswith("/git/ref/tags/" + channel.TAG)
            return 404, {}, b""
        assert payload["make_latest"] == "false" and not payload["prerelease"]
        if verb == "POST":
            assert not self.release and payload["draft"]
            self.release = dict(payload, assets=[], id=123, html_url=official.PAGE)
            return 201, {}, deepcopy(self.release)
        assert verb == "PATCH" and not payload["draft"]
        self.release.update(payload)
        return 200, {}, deepcopy(self.release)

    def json(self, status, raw, expected):
        assert status in expected
        return raw

    def upload(self, release, file, *, attempts):
        assert attempts == 1 and release == 123 and file.name not in self.files
        data = self.files[file.name] = file.read_bytes()
        asset = dict(name=file.name, size=len(data), digest="sha256:" + sha256(data).hexdigest(),
                     state="uploaded", browser_download_url=official.DOWNLOAD + file.name)
        self.release["assets"].append(asset)
        return asset

    def download_digest(self, item, path):
        path.write_bytes(self.files[item["name"]])

    def fetch(self, url, limit):
        self.requests.append(url)
        if url == official.API:
            return json.dumps(self.release).encode()
        assert url.startswith(official.DOWNLOAD)
        data = self.files[url.removeprefix(official.DOWNLOAD)]
        assert len(data) <= limit
        return data


def _publish(repo, directory, wheels, before=None):
    directory.mkdir()
    previous = before["manifest"] if before else delivery.ANCHOR_PIN
    retained = {k: v[7:] for k, v in (before or {}).get("assets", {}).items() if k.endswith(".whl")}
    for path in wheels:
        (directory / path.name).write_bytes(path.read_bytes())
    snapshot = keyword_snapshot()
    data = json.dumps(snapshot).encode()
    (directory / "form-info.json").write_bytes(data)
    report = dict(previous_manifest_sha256=previous, retained=retained,
                  operator_plans=sum(len(list(wheel_operators(path))) for path in wheels),
                  wheels={path.name: sha256(path.read_bytes()).hexdigest() for path in wheels},
                  form_info=dict(file="form-info.json", sha256=sha256(data).hexdigest(),
                                 source_sha256=snapshot["sha256"], active=len(snapshot["active"]),
                                 retired=len(snapshot["retired"])))
    (directory / "inventory.json").write_bytes(json.dumps(report).encode())
    sums = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(directory.iterdir()))
    (directory / channel.SUMS).write_bytes(sums.encode())
    return channel.publish(repo, directory, COMMIT, previous_pin=previous, latest=repo.latest)


@pytest.fixture(scope="module")
def wheels(tmp_path_factory):
    if directory := os.getenv("OPERONSI_TEST_WORKSPACE_LIBRARIES"):
        folder = Path(directory)
    else:
        folder = tmp_path_factory.mktemp("wheels")
        grouped = {"operonsi-" + name for group in staging.GROUPS.values() for name in group}
        for builder in BUILDERS:
            if builder.LIBRARY["name"] not in grouped:
                builder.build(folder)
    files = sorted(folder.glob("*.whl"))
    assert len(files) == 9 and all(official.identity(p.name)[0].startswith("operonsi-") for p in files)
    staging._plan({p.name for p in files})
    return files


@pytest.fixture
def distribution(wheels, tmp_path, monkeypatch):
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "absent")
    # The delivery evidence gate is tested on independent builds. Here exercise the transport and update loop.
    monkeypatch.setattr(delivery, "check_ready", lambda *_: None)
    if previous := os.getenv("OPERONSI_TEST_PUBLIC_HISTORY"):
        rows = json.loads(Path(previous).read_bytes())["releases"]
    else:
        name = "operonsi_library-operonsi-seed-2.6.0-py3-none-any.whl"
        old = dict(name=name, size=8, state="uploaded", digest="sha256:" + "2" * 64,
                   browser_download_url=official.RELEASES + "/download/legacy/" + name)
        rows = [dict(draft=True, tag_name="unreleased"),
                dict(tag_name="legacy", published_at="2026-12-01", assets=[old], draft=False, prerelease=False)]
    repo = Repository(rows)
    _publish(repo, tmp_path / "first", wheels)
    monkeypatch.setattr(official, "_get", repo.fetch)
    return repo


def test_cumulative_publications_preserve_every_attachment(wheels, distribution, tmp_path, monkeypatch):
    repo = distribution
    before = dict(repo.files)
    previous = channel.current(repo.release)[0]
    monkeypatch.setattr(staging, "CANDIDATE", "1.5.0")
    spatial = next(m for m in BUILDERS if m.LIBRARY["name"] == "operonsi-spatial")
    extra, _ = staging._combine(tmp_path, tmp_path / "fixtures", "operonsi-spatial", [spatial])
    updated = _publish(repo, tmp_path / "next", [*wheels, extra],
                       dict(manifest=previous, assets={a["name"]: a["digest"] for a in repo.release["assets"]}))
    assert repo.files.items() > before.items()
    additions = repo.files.keys() - before.keys()
    assert len(additions) == 9 and updated["latest"] == delivery.ANCHOR
    assert {k for k in additions if not k.endswith(".md")} == {
        extra.name, official.tree_name(updated["manifest"]), *channel.names(updated["manifest"]).values()}
    assert len([k for k in additions if k.endswith(".md")]) == 4
    tree = official.catalog()
    assert [h["manifest"] for h in tree["history"]] == [updated["manifest"], previous]
    assert tree["history"][0]["added"] == ["operonsi-spatial 1.5.0"]
    library = next(lib for g in tree["groups"] for lib in g["libraries"] if lib["id"] == "operonsi-spatial")
    versions = library["versions"]
    assert versions[0]["version"] == "1.5.0" and versions[1]["version"] == "1.4.1"
    history = repo.files[library["changelog"].split("/")[-1]].decode()
    assert history.index("## 1.5.0") < history.index("## 1.4.1")
    current = tree["history"][0]["logs"]
    assert "无变更 / No changes" in repo.files[current["form-info"].split("/")[-1]].decode()
    assert all(event["manifest"][:16] in repo.files[current["CHANGELOG"].split("/")[-1]].decode()
               for event in tree["history"])
    assert all("install" not in f for v in versions[2:] for f in v["files"])
    assert library_tree.render(tree, repo.files) in repo.release["body"] and repo.release["body"].count(channel.HISTORY) == 1
    assert repo.release["body"].count("Change log") == sum(len(g["libraries"]) for g in tree["groups"])
    repo.release["assets"].pop()
    with pytest.raises(ValueError, match="Incomplete"):
        channel.current(repo.release)


def test_three_command_surfaces_share_link_and_files(distribution, env, record_property):
    root, accounts, web = env
    headers = _owner_headers(web)
    key = accounts.issue_mcp_key("owner")["key"]
    args = ["--token", headers["Authorization"].split()[1], "library-installer", "list"]
    page = web.get("/api/libraries/release", headers=headers, follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == official.PAGE
    assert official.PAGE in invoke(root, args).out
    assert web.get("/api/libraries", headers=headers).json()["result"]["release_url"] == official.PAGE
    assert not distribution.requests

    async def fetch():
        async with create_connected_server_and_client_session(mcp_server.build_server(root, key)) as session:
            return await session.call_tool("library_installer__list", {"official": True})

    result = asyncio.run(fetch())
    assert not result.isError and result.content[1].type == "resource_link"
    assert str(result.content[1].uri) == official.PAGE
    cli = invoke(root, ["--json", *args, "--official"])
    assert cli.code == 0, cli.err
    listing = web.get("/api/libraries?official=true", headers=headers).raise_for_status().json()["result"]
    assert listing == json.loads(cli.out) == json.loads(result.content[0].text)
    item = listing["official"]["groups"][0]["libraries"][0]["versions"][0]["files"][0]
    grant = web.post("/api/elevated", headers=headers, json={"purpose": "library-installer.install",
                     "password": "owner-pass-1"}).raise_for_status().json()["ticket"]
    installed = mcp_server.dispatch_tool(root, key, "library-installer.install", dict(file=item["install"], ticket=grant))
    assert installed["digest"] == item["sha256"]
    record_property("release_url", listing["release_url"])


@pytest.mark.parametrize("fault", ["draft", "replaced", "redirect", "bad_name", "bad_pin", "wrong_file", "missing"])
def test_reject_changed_selection_or_download(distribution, tmp_path, fault):
    repo = distribution
    tree = official.catalog()
    wheel = tree["groups"][0]["libraries"][0]["versions"][0]["files"][0]
    url = wheel["install"]
    if fault == "draft":
        repo.release["draft"] = True
    elif fault == "replaced":
        repo.files[wheel["name"]] = b"x" * wheel["size"]
    elif fault == "redirect":
        repo.release["assets"][0]["browser_download_url"] = "https://example.org"
    elif fault == "bad_name":
        url = "https://example.org/file.whl"
    elif fault == "bad_pin":
        repo.release["body"] = repo.release["body"].replace(tree["manifest_sha256"], "e" * 64)
    elif fault == "wrong_file":
        url = url[:-1] + ("0" if url[-1] != "0" else "1")
    elif fault == "missing":
        repo.release["assets"].pop()
    with pytest.raises(LibraryError):
        official.install(tmp_path / "data", url)
    assert not list_libraries(tmp_path / "data")


def test_release_documents_are_read_only_and_complete(distribution, wheels, tmp_path):
    repo = distribution
    tree = official.catalog()
    libraries = [library for group in tree["groups"] for library in group["libraries"]]
    docs = tree["history"][0]["logs"]
    assert docs.keys() == official.LOG_BASES
    keywords = repo.files[docs["form-info"].split("/")[-1]].decode()
    for key, row in keyword_snapshot()["active"].items():
        assert f"### `{key}`" in keywords and row["zh"] in keywords and row["en"] in keywords
    assert "`operonsi-spatial@1.4.1`" in keywords and "`spatial.smooth`" in keywords
    assert repo.release["body"].count("Read changes") == len(wheels)
    assert "6 个算子 / operators · 8/8" in repo.release["body"]
    linked = {url.split("/")[-1] for url in docs.values()}
    available = set()
    for library in libraries:
        file = library["changelog"].split("/")[-1]
        linked.add(file)
        log = repo.files[file].decode()
        assert f"`{library['id']}`" in log and library["changelog"] in repo.release["body"]
        for row in library["versions"]:
            assert f"## {row['version']} · {row['date']}" in log
            for item in row["files"]:
                assert item["sha256"] in log and item["url"] in log
                if "install" in item:
                    assert item["name"].endswith(".whl") and item["tag"] == channel.TAG
                    available.add(item["name"])
    assert available == {w.name for w in wheels}
    assert linked == {name for name in repo.files if name.endswith(".md")}
    assert len(linked) == len(libraries) + 3
    assert not linked.intersection(channel.current(repo.release)[1])
    repo.requests.clear()
    for name in repo.files.keys() - available:
        with pytest.raises(LibraryError, match="pinned official"):
            official.install(tmp_path, official.DOWNLOAD + name + "#sha256=" + sha256(repo.files[name]).hexdigest())
    assert not repo.requests
    doc = next(a for a in repo.release["assets"] if a["name"] in linked)
    doc["digest"] = "sha256:" + "1" * 64
    with pytest.raises(ValueError, match="altered release log"):
        channel.current(repo.release)
    clean = official.catalog()
    assert "logs" not in clean["history"][0]
    assert {item["name"] for g in clean["groups"] for lib in g["libraries"] for row in lib["versions"]
            for item in row["files"] if "install" in item} == available


def test_log_maintenance_can_resume_and_cannot_replace_files(distribution, tmp_path, monkeypatch):
    repo = distribution
    before = deepcopy(repo.release)
    before["assets"] = [a for a in before["assets"] if not a["name"].endswith(".md")]
    before["body"] = channel.HISTORY + "\n<!-- operonsi-set:" + channel.current(repo.release)[0] + " -->"
    expected = dict(repo.files)
    repo.release = deepcopy(before)
    repo.files = {k: v for k, v in repo.files.items() if not k.endswith(".md")}
    original = repo.upload

    def interrupted(*args, **kwargs):
        if len(repo.files) == len(before["assets"]) + 2:
            raise OSError("connection lost")
        return original(*args, **kwargs)

    def refresh():
        return channel.refresh_logs(repo, tmp_path / "first", baseline=before, latest=repo.latest, archives=None)

    monkeypatch.setattr(repo, "upload", interrupted)
    with pytest.raises(OSError, match="connection lost"):
        refresh()
    assert repo.release["body"] == before["body"]
    monkeypatch.setattr(repo, "upload", original)
    result = refresh()
    assert repo.files == expected and refresh() == result and result["release"] == before["id"]
    assert result["manifest"] == official.catalog()["manifest_sha256"]
    repo.release["assets"][0]["digest"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="Original attachment changed"):
        refresh()


def test_keyword_changes_and_retirements():
    previous = dict(active={"a": 1, "b": 2, "c": 3}, retired={"d": 4})
    updated = dict(active={"a": 1, "b": 3, "e": 5}, retired={"c": 3, "d": 4})
    assert library_logs._keyword_delta(updated, previous) == [
        "新增 / Added — `e`", "定义更新 / Definitions updated — `b`", "废弃 / Retired — `c`"]


def test_only_whl_is_eligible_for_local_import(wheels, env, tmp_path, monkeypatch):
    from operonsi.libraries import installer

    root, accounts, web = env
    headers = _owner_headers(web)
    key = accounts.issue_mcp_key("owner")["key"]
    command = "library-installer.install"

    def grant():
        return web.post("/api/elevated", headers=headers, json={"purpose": command, "password": "owner-pass-1"}
                        ).raise_for_status().json()["ticket"]

    def unexpected(*args, **kwargs):
        pytest.fail("Non-wheel reached package hashing")

    monkeypatch.setattr(installer, "file_sha256", unexpected)
    raw = wheels[0].read_bytes()
    for suffix in (".md", ".whl.json", ".zip", ".txt", ".WHL", ""):
        package = tmp_path / ("library" + suffix)
        package.write_bytes(raw)
        staged = web.post("/api/packages/stage", params={"name": package.name}, headers=headers, content=raw)
        assert staged.status_code == 400 and staged.json()["error"]["code"] == "invalid_argument"
        body = dict(command=command, args=dict(file=str(package)), ticket=grant())
        result = web.post("/api/execute", headers=headers, json=body).raise_for_status().json()
        assert result["error"]["code"] == "library_wheel_invalid"
        args = ["--json", "--token", headers["Authorization"].split()[1], "--ticket", grant(),
                "library-installer", "install", "--file", str(package)]
        cli = invoke(root, args)
        assert cli.code and json.loads(cli.err)["error"]["code"] == "library_wheel_invalid", cli.err
        result = mcp_server.dispatch_tool(root, key, command, dict(file=str(package), ticket=grant()))
        assert result["error"]["code"] == "library_wheel_invalid", result
    assert not list_libraries(root / "data")
    assert not (root / "data/package-uploads").exists()


def _scenario(request):
    if not os.getenv("OPERONSI_TEST_LIVE_STORE"):
        request.getfixturevalue("distribution")
    return "/* canvas */" + SCENARIO + r"""
  await workspacePage('libraries');
  const tree = q('#library-store-tree');
  const toggle = () => q('#library-store-toggle').click();
  const status = () => q('#library-store-status').textContent;
  const ready = async predicate => {
    const deadline = Date.now() + 120000;
    while (!predicate()) {
      if (Date.now() > deadline || /could not|无法|未安装|not installed/i.test(status())) throw Error(status());
      await new Promise(resolve => setTimeout(resolve, 80));
    }
  };
  check(!visible(q('#library-store-toggle')) && !visible(q('#library-release')), 'ordinary users see installed libraries only');
  toggle();
  check(q('#library-store-panel').hidden && !tree.childElementCount, 'hidden store cannot be opened');
  await logout();
  win.location.hash = '#/canvas';
  await login('Owner', 'canvas');
  await workspacePage('libraries');
  check(!tree.childElementCount && q('#library-release').target === '_blank', 'lazy store');
  const page = q('#library-release').href;
  toggle();
  const buttons = () => [...tree.querySelectorAll('[data-official-install]')];
  await ready(() => buttons().length);
  check(visible(q('#library-browse')) && visible(q('#library-install')), 'keep local import');
  const files = buttons().map(b => b.dataset.officialInstall);
  check(files.every(name => name.endsWith('.whl')), 'wheel buttons only');
  check([...tree.querySelectorAll('a[href$=".md"]')].length >= 12, 'readable log links');
  check(!q('input[type=file]'), 'server file picker');
  q('#library-file').value = 'CHANGELOG.whl.md';
  q('#library-install').click();
  check(!q('#credential-dialog').open && !q('#library-file').value &&
        q('#library-status').textContent.includes('.whl'), 'reject document before approval');
  q('#library-browse').click();
  await wait('wheel browser', () => q('#server-input-picker[open]')?.innerText.includes('.whl'));
  q('#server-input-picker [data-dismiss]').click();
  const filter = q('#library-store-filter');
  function search(text) {filter.value=text;filter.dispatchEvent(new win.Event('input',{bubbles:true}));}
  language('zh');
  search('operonsi-seed');
  check(buttons().length === 1 && visible(buttons()[0]) && buttons()[0].textContent === '安装', 'filter and locale');
  fit('store','zh');
  search('');
  language('en');
  fit('store','en');
  const count = () => doc.querySelectorAll('#library-rows [data-uninstall]').length;
  for (const [index,name] of files.entries()) {
    search(name);
    const button = buttons()[0];
    check(buttons().length === 1 && visible(button) && button.textContent === 'Install', 'selection ' + name);
    button.click();
    await wait('confirm', () => q('#credential-dialog').open);
    check(q('#credential-dialog').textContent.includes(name), 'exact filename in authorization');
    approve('Owner');
    await ready(() => count() === index + 1 && !buttons().length && status().includes('Installed'));
    check(!q('#library-file').value, 'local selection stays independent');
  }
  search('');
  await observe({names:files, page, widths, approvals, count:count(), remaining:buttons().length});
"""


@pytest.mark.parametrize("live_studio", [_scenario], indirect=True, ids=["release-store"])
def test_browser_install_all_from_store(wheels, live_studio, tmp_path, record_property):
    observed, _, _, _ = live_studio
    report = observed.get(timeout=600 if os.getenv("OPERONSI_TEST_LIVE_STORE") else 75)
    assert report.get("page") == official.PAGE, report
    assert sorted(report["names"]) == [p.name for p in wheels]
    assert report["count"] == len(wheels) and not report["remaining"]
    assert report["approvals"] == ["library-installer.install"] * len(wheels)
    assert {row["digest"] for row in list_libraries(tmp_path / "data")} == {
        sha256(p.read_bytes()).hexdigest() for p in wheels}
    assert len(analysis.discover(data=tmp_path / "data")["operators"]) == 81
    record_property("store", json.dumps(dict(report, public=bool(os.getenv("OPERONSI_TEST_LIVE_STORE")))))


def _archive(monkeypatch):
    name = "operon_table_library-1.4.1-py3-none-any.whl"
    body = f"{channel.HISTORY}\n<!-- operon-set:{official.ARCHIVE_PIN} -->"
    asset = dict(name=name, digest="sha256:" + "c" * 64, state="uploaded",
                 browser_download_url=official.DOWNLOAD + name)
    lines = f"{asset['digest'][7:]}  {name}\n"
    monkeypatch.setattr(official, "_ARCHIVE_BODY", sha256(body.encode()).hexdigest())
    monkeypatch.setattr(official, "_ARCHIVE_ASSETS", sha256(lines.encode()).hexdigest())
    return dict(tag_name=channel.TAG, name="Operon 算子库 · Operator Libraries", draft=False,
                prerelease=False, html_url=official.PAGE, assets=[asset], body=body)


def test_only_exact_archive_has_a_read_only_status(monkeypatch, env, tmp_path):
    root, _, web = env
    headers = _owner_headers(web)
    archive = _archive(monkeypatch)
    requests = []

    def fetch(url, limit):
        requests.append(url)
        return json.dumps(archive).encode()

    monkeypatch.setattr(official, "_get", fetch)
    listing = web.get("/api/libraries?official=true", headers=headers).raise_for_status().json()["result"]
    assert listing["official"] == dict(status="archive_only", groups=[], history=[], archive_history=[],
                                       manifest_sha256=official.ARCHIVE_PIN)
    assert listing["release_url"] == official.PAGE
    assert "No installable OperonSI" in invoke(root, [
        "--token", headers["Authorization"].split()[1], "library-installer", "list", "--official"]).out
    selection = official.DOWNLOAD + "operonsi_library-operonsi-seed-2.7.1-py3-none-any.whl#sha256=" + "c" * 64
    with pytest.raises(LibraryError, match="verified file"):
        official.install(tmp_path, selection)
    assert not list_libraries(tmp_path)
    for change in ("digest", "malformed", "mixed", "title", "duplicate"):
        archive = _archive(monkeypatch)
        if change == "digest":
            archive["assets"][0]["digest"] = "sha256:" + "d" * 64
        elif change == "malformed":
            archive["body"] += "!"
        elif change == "mixed":
            archive["body"] += "\n<!-- operonsi-set:" + "9" * 64 + " -->"
        elif change == "title":
            archive["name"] = channel.TITLE
        else:
            archive["assets"] *= 2
        with pytest.raises(LibraryError) as failure:
            official.catalog()
        assert failure.value.code == "library_catalog_invalid"
    assert set(requests) == {official.API}


@pytest.mark.parametrize("status,headers,code", [
    (403, {"X-RateLimit-Remaining": "0"}, "library_rate_limited"),
    (403, {"Retry-After": "20"}, "library_rate_limited"),
    (429, {}, "library_rate_limited"),
    (403, {"X-RateLimit-Remaining": "30"}, "library_access_denied"),
    (404, {}, "library_release_missing"),
    (503, {}, "library_offline"),
    (0, {}, "library_offline"),
    (200, {}, "library_catalog_invalid"),
])
def test_catalog_problem_reaches_studio(monkeypatch, env, status, headers, code):
    _, _, web = env
    auth = _owner_headers(web)
    original = httpx.Client

    def handle(request):
        assert str(request.url) == official.API
        assert "authorization" not in request.headers and "cookie" not in request.headers
        if not status:
            raise httpx.ConnectTimeout("test failure")
        return httpx.Response(status, headers=headers, content=b"{}")

    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handle), **kw))
    result = web.post("/api/execute", headers=auth, json=dict(command="library-installer.list",
                                                              args={"official": True})).raise_for_status().json()
    assert not result["ok"] and result["error"]["code"] == code
    assert web.get("/api/libraries", headers=auth).raise_for_status().json()["ok"]


@pytest.mark.parametrize("name", [
    "operonsi_table_library-1.4.2", "operon_table_library-1.4.1", "operonsi_library-tables-1.4.2",
    "operonsi_library-operonsi-tables-1.4.2", "operonsi_library-seed-2.7.1",
    "operonsi_library-operonsi-analysis-1.0.0-rc.2", "operonsi_library-operonsi--1.0.0",
    "operonsi_library-operonsi-seed-02.7.1",
])
def test_only_final_official_names_reach_installation(monkeypatch, tmp_path, name):
    name += "-py3-none-any.whl"
    monkeypatch.setattr(official, "_get", lambda *_: pytest.fail("Unlisted wheel reached GitHub"))
    with pytest.raises(ValueError, match="official package"):
        official.identity(name)
    with pytest.raises(LibraryError, match="pinned official"):
        official.install(tmp_path, official.DOWNLOAD + name + "#sha256=" + "b" * 64)
    assert not list_libraries(tmp_path)


def test_archives_do_not_reintroduce_test_packages():
    names = ["operonsi_table_library-1.4.2", "operon_table_library-1.4.1",
             "operon_library-operon-seed-2.7.1", "operonsi_library-operonsi-tables-1.4.2"]
    repo = Repository([dict(draft=False, tag_name="studio-v1.0.1",
                            assets=[dict(name=name + "-py3-none-any.whl") for name in names])])
    assert library_tree._archives(repo) == []


def test_delivery_checks_every_retained_package(wheels):
    from operonsi.libraries.manifest import operator_entries
    from operonsi.libraries.package import read_library_wheel

    package = read_library_wheel(wheels[0])
    rows = [dict(candidate=[meta["library_id"], meta["library_version"], item["id"]], fresh_execution=True)
            for meta, _, item in operator_entries(package["manifest"], package["files"])]
    sums = {p.name: sha256(p.read_bytes()).hexdigest() for p in wheels}
    report = dict(make_latest=False, published=False, release_ready=True, acceptance=False,
                  previous_manifest_sha256="c" * 64, wheels=sums,
                  regrouped={wheels[0].name: rows}, retained={p.name: sums[p.name] for p in wheels[1:]})
    delivery.check_ready(report, wheels[0].parent)
    for name in ("operonsi_table_library-1.4.2", "operonsi_library-tables-1.4.2",
                 "operonsi_library-operonsi-tables-1.4.2"):
        injected = {name + "-py3-none-any.whl": "0" * 64}
        with pytest.raises(ValueError):
            delivery.check_ready(dict(report, wheels=sums | injected, retained=report["retained"] | injected),
                                 wheels[0].parent)
    broken = {wheels[-1].name: "0" * 64}
    with pytest.raises(ValueError, match="inventory"):
        delivery.check_ready(dict(report, wheels=sums | broken, retained=report["retained"] | broken), wheels[0].parent)


def _unavailable(request):
    monkeypatch = request.getfixturevalue("monkeypatch")
    archive = _archive(monkeypatch)
    replies = iter([archive, "library_rate_limited", "library_offline", {}, archive])

    def fetch(url, limit):
        assert url == official.API
        response = next(replies)
        if isinstance(response, str):
            raise LibraryError(response, "diagnostic")
        return json.dumps(response).encode()

    monkeypatch.setattr(official, "_get", fetch)
    return SCENARIO + r"""
  await workspacePage('libraries');
  check(!visible(q('#library-store-toggle')) && !visible(q('#library-release')), 'user has no store');
  await logout();
  await login('Owner', 'canvas');
  await workspacePage('libraries');
  language('zh');
  const status = () => q('#library-store-status').textContent;
  const refresh = () => q('#library-store-refresh').click();
  const empty = () => !q('#library-store-tree').childElementCount && !visible(q('#library-store-filter'));
  q('#library-store-toggle').click();
  await wait('archive read only', () => status().includes('旧版 Operon 归档'));
  check(empty() && visible(q('#library-browse')) && visible(q('#library-release')), 'read only archive');
  language('en');
  check(status().includes('legacy Operon archive'), 'English archive notice');
  refresh();
  await wait('rate limit', () => status().includes('rate-limited'));
  check(empty() && visible(q('#library-install')), 'retain offline installation');
  language('zh');
  check(status().includes('请求次数'), 'localized rate limit');
  refresh();
  await wait('offline', () => status().includes('检查网络'));
  refresh();
  await wait('invalid', () => status().includes('未通过校验'));
  await logout();
  await login('Owner', 'canvas');
  await workspacePage('libraries');
  language('zh');
  q('#library-store-toggle').click();
  await wait('archive on new session', () => status().includes('仅有旧版'));
  check(empty() && visible(q('#library-install')) && visible(q('#library-browse')), 'local import available');
  fit('archive', 'zh');
  await observe({archive:true, widths});
"""


@pytest.mark.parametrize("live_studio", [_unavailable], indirect=True, ids=["archive-and-errors"])
def test_store_diagnostics_in_both_languages(live_studio):
    observations, _, _, _ = live_studio
    result = observations.get(timeout=60)
    assert result.get("archive") and len(result["widths"]) == 3, result
