"""Public navigation and installation under docs/protocol/operator-library.md."""

import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import httpx
import pytest

from operonsi import analysis
from operonsi.libraries import LibraryError, list_libraries, official
from scripts import library_channel as channel, library_delivery as delivery, library_logs, library_tree
from scripts import stage_library_set as staging
from scripts.stage_library_set import BUILDERS, keyword_snapshot
from scripts.verify_operator_assets import operators as wheel_operators
from test_studio_account_roles_live import SCENARIO, _cli
from test_studio_analysis_live import _studio_ca, live_studio, studio_chrome
from test_workspace_contract_review import site


COMMIT = "a" * 40
SHARED = "@root/operator-packages/"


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

    def attachment(self, name):
        item, = (asset for asset in self.release["assets"] if asset["name"] == name)
        return item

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
    sums = channel.names(updated["manifest"])[channel.SUMS]
    repo.release["assets"].remove(repo.attachment(sums))
    with pytest.raises(ValueError, match="Incomplete"):
        channel.current(repo.release)


@pytest.fixture
def admin_api(site):
    return site.headers(site.call("api-token.issue", auth=site.owner, scope="@all")["key"])


def test_three_command_surfaces_share_link_and_files(distribution, site, admin_api, record_property):
    web = site.client
    page = web.get("/api/libraries/release", headers=site.owner, follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == official.PAGE
    assert site.cli("library-installer", "list", owner=True)["result"]["release_url"] == official.PAGE
    assert web.get("/api/libraries", headers=site.owner).json()["result"]["release_url"] == official.PAGE
    assert "release_url" not in web.get("/api/libraries", headers=site.alice).json()["result"]
    for path in ("/api/libraries/release", "/api/libraries?official=true"):
        assert web.get(path, headers=site.alice, follow_redirects=False).status_code == 403
    assert site.request("library-installer.list", official=True).status_code == 403
    assert not distribution.requests

    async def fetch():
        async with site.mcp_session(owner=True) as session:
            return await session.call_tool("library_installer__list", {"official": True})

    result = asyncio.run(fetch())
    assert not result.isError and result.content[1].type == "resource_link"
    assert str(result.content[1].uri) == official.PAGE
    cli = site.cli("library-installer", "list", "--args", '{"official":true}', owner=True)
    listing = web.get("/api/libraries?official=true", headers=site.owner).raise_for_status().json()["result"]
    api = site.call("library-installer.list", auth=admin_api, official=True)
    assert listing == api == cli["result"] == json.loads(result.content[0].text)
    item = listing["official"]["groups"][0]["libraries"][0]["versions"][0]["files"][0]
    assert "library_installer__install" not in site.mcp(owner=True)
    assert not {"library__review", "library__apply"} & site.mcp()
    retired = site.request("library-installer.install", auth=admin_api, file=item["install"])
    assert retired.json()["error"]["code"] == "unknown_command"
    assert site.request("library.review", auth=admin_api, file=item["install"]).status_code == 403
    raw = distribution.files[item["name"]]
    assert sha256(raw).hexdigest() == item["sha256"]
    assert site.upload(item["name"], raw, SHARED).status_code == 403
    assert site.upload(item["name"], raw, SHARED, admin_api).status_code == 201
    file = SHARED + item["name"]
    ordinary_api = site.headers(site.call("api-token.issue", scope="@all")["key"])
    for auth in (site.alice, ordinary_api):
        assert site.request("library.review", auth=auth, file=file).status_code == 403
        assert site.request("library.apply", auth=auth, file=file, sha256=item["sha256"]).status_code == 403
    _cli("--url", str(site.client.base_url), "--ca-file", site.root / "data/OperonSI-Trust.cer",
         "--user", "alice", "--password-stdin", "library", "apply", "--args",
         json.dumps({"file": file, "sha256": item["sha256"]}), secret="alice-Test-12345\n", error="permission_denied")
    review = site.cli("library", "review", "--args", json.dumps({"file": file}), owner=True)["result"]
    assert review["origin"] == file and review["sha256"] == item["sha256"] and review["operators"]
    missing = site.request("library.apply", auth=admin_api, file=file)
    assert missing.status_code == 400 and missing.json()["error"]["code"] == "invalid_argument"
    stale = site.request("library.apply", auth=admin_api, file=file, sha256="0" * 64)
    assert stale.status_code == 400 and stale.json()["error"]["code"] == "library_digest_mismatch"
    assert not list_libraries(site.accounts.data_root)
    installed = site.mcp("library__apply", owner=True, file=file, sha256=review["sha256"])
    assert installed["digest"] == installed["sha256"] == item["sha256"]
    assert installed["origin"] == file and installed["operators"] == review["operators"]
    assert [r["digest"] for r in list_libraries(site.accounts.data_root)] == [item["sha256"]]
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
        repo.attachment(wheel["name"])["browser_download_url"] = "https://example.org"
    elif fault == "bad_name":
        url = "https://example.org/file.whl"
    elif fault == "bad_pin":
        repo.release["body"] = repo.release["body"].replace(tree["manifest_sha256"], "e" * 64)
    elif fault == "wrong_file":
        url = url[:-1] + ("0" if url[-1] != "0" else "1")
    elif fault == "missing":
        repo.release["assets"].remove(repo.attachment(wheel["name"]))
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


def test_log_maintenance_can_resume_and_cannot_replace_files(distribution, wheels, tmp_path, monkeypatch):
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
    repo.attachment(wheels[0].name)["digest"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="Original attachment changed"):
        refresh()


def test_keyword_changes_and_retirements():
    previous = dict(active={"a": 1, "b": 2, "c": 3}, retired={"d": 4})
    updated = dict(active={"a": 1, "b": 3, "e": 5}, retired={"c": 3, "d": 4})
    assert library_logs._keyword_delta(updated, previous) == [
        "新增 / Added — `e`", "定义更新 / Definitions updated — `b`", "废弃 / Retired — `c`"]


def test_only_whl_is_eligible_for_local_import(wheels, site, admin_api, monkeypatch):
    from operonsi.libraries import installer

    def unexpected(*args, **kwargs):
        pytest.fail("Non-wheel reached package hashing")

    raw = wheels[0].read_bytes()
    digest = sha256(raw).hexdigest()
    blocked = ["library" + suffix for suffix in (".md", ".whl.json", ".zip", ".txt", ".WHL", "")]
    for name in [*blocked, wheels[0].name]:
        assert site.upload(name, raw, SHARED, admin_api).status_code == 201
    picker = site.call("workspace.list", auth=admin_api, kind="library")
    assert [entry["name"] for entry in picker["entries"]] == [wheels[0].name]
    assert site.upload(wheels[0].name, raw, auth=admin_api).status_code == 201
    staged = site.client.post("/api/packages/stage", params={"name": wheels[0].name},
                              headers=site.owner, content=raw)
    assert staged.status_code in (404, 405)
    assert site.upload("wrong-name.whl", raw, SHARED, admin_api).status_code == 201
    invalid = site.request("library.review", auth=admin_api, file=SHARED + "wrong-name.whl")
    assert invalid.status_code == 400 and invalid.json()["error"]["code"] == "library_wheel_invalid"
    monkeypatch.setattr(installer, "file_sha256", unexpected)
    for file in (str(wheels[0]), "~/data/" + wheels[0].name):
        assert site.request("library.review", auth=admin_api, file=file).status_code == 403
        assert site.request("library.apply", auth=admin_api, file=file, sha256=digest).status_code == 403
    for name in blocked:
        args = {"file": SHARED + name, "sha256": digest}
        for result in (site.request("library.review", auth=admin_api, file=args["file"]),
                       site.request("library.apply", auth=admin_api, **args)):
            assert result.status_code == 400 and result.json()["error"]["code"] == "invalid_argument"
        _cli("--url", str(site.client.base_url), "--ca-file", site.root / "data/OperonSI-Trust.cer",
             "--user", "owner", "--password-stdin", "library", "apply", "--args", json.dumps(args),
             secret=site.password + "\n", error="invalid_argument")

    async def reject_non_wheels():
        async with site.mcp_session(owner=True) as session:
            for name in blocked:
                result = await session.call_tool("library__apply", {"file": SHARED + name, "sha256": digest})
                assert result.isError and json.loads(result.content[0].text)["error"]["code"] == "invalid_argument"

    asyncio.run(reject_non_wheels())
    assert not list_libraries(site.accounts.data_root)
    assert not (site.accounts.data_root / "package-uploads").exists()


SHARED_INSTALLER = SCENARIO + r"""
  const install = q('#library-install'), browse = q('#library-browse');
  const status = () => q('#library-status').textContent;
  const count = () => doc.querySelectorAll('#library-rows [data-uninstall]').length;
  const calls = [], send = win.fetch.bind(win);
  win.fetch = (url, options) => {
    if (url === '/api/execute') {
      const {command,args} = JSON.parse(options.body);
      if (command.startsWith('library.')) calls.push([command, args.file, args.sha256 || null]);
    }
    return send(url, options);
  };
  const choose = async (index, total) => {
    check(install.disabled && !q('#library-file').value, 'review before install');
    browse.click();
    const modal = '#server-input-picker[open]';
    await wait('shared wheel picker', () => q(modal + ' .asset-file-name'));
    check(q(modal+' [data-address]').value.replace(/\/$/,'') === '@root/operator-packages', 'shared only');
    check(!q(modal+' input[type=file]'), 'no host file chooser');
    const entries = [...doc.querySelectorAll(modal+' .asset-file-name')];
    entries.sort((a,b) => a.textContent.localeCompare(b.textContent));
    check(entries.length === total && entries.every(el => el.textContent.endsWith('.whl')), 'wheel filter');
    const entry = entries[index], name = entry.textContent, before = count();
    entry.click();
    await wait('review '+name, () => !q(modal) && !browse.disabled && !install.disabled);
    const file = '@root/operator-packages/' + name;
    const digest = q('#library-sha256').textContent.match(/[a-f0-9]{64}/)?.[0];
    const operators = [...doc.querySelectorAll('#library-reviewed-operators li')].map(el => el.textContent);
    check(count() === before && q('#library-file').value === file && q('#library-origin').textContent === file &&
          visible(q('#library-review')) && digest && operators.length, 'review before confirmation '+name);
    return {name, digest, operators};
  };
  await workspacePage('libraries');
  check(q('#library-installer').hidden && !visible(browse), 'ordinary users see installed libraries only');
  await logout();
  win.location.hash = '#/canvas';
  await login('Owner', 'canvas');
  await workspacePage('libraries');
  await wait('shared packages', () => visible(browse) && !browse.disabled);
  check(!q('#library-store-toggle,#library-store-tree,[data-official-install]'), 'no direct store installation');
  check(install.disabled && !count(), 'no automatic installation');
"""


@pytest.fixture
def released_wheels(request, wheels, monkeypatch, tmp_path):
    # Complete any optional public downloads before Chromium starts its bounded UI waits.
    if os.getenv("OPERONSI_TEST_LIVE_STORE"):
        monkeypatch.setattr(analysis, "TABLES", tmp_path / "absent")
    else:
        request.getfixturevalue("distribution")
    tree = official.catalog()
    libraries = [lib for group in tree["groups"] for lib in group["libraries"]]
    assert all(lib["changelog"].endswith(".md") for lib in libraries)
    assert len(libraries) + len(tree["history"][0]["logs"]) >= 12
    available = {item["name"]: item for lib in libraries for row in lib["versions"]
                 for item in row["files"] if "install" in item}
    for wheel in wheels:
        item = available[wheel.name]
        content = official._checked(wheel.name, item["size"], item["sha256"])
        assert content == wheel.read_bytes()
    return {wheel.name: available[wheel.name]["sha256"] for wheel in wheels}


def _scenario(request):
    request.getfixturevalue("released_wheels")
    return SHARED_INSTALLER + r"""
  await observe({probe:'prepare'});
  const reviewed = [];
  for (let index=0; index<WHEEL_COUNT; index++) {
    const lang = index % 2 ? 'en' : 'zh';
    language(lang);
    check(browse.textContent === (lang === 'zh' ? '选择共享算子库包' : 'Choose shared wheel'), 'picker language');
    const row = await choose(index, WHEEL_COUNT);
    check(install.textContent === (lang === 'zh' ? '确认安装' : 'Confirm installation'), 'confirmation language');
    if (index < 2) fit('shared review',lang);
    check(calls.length === index*2+1 && calls.at(-1)[0] === 'library.review', 'review is separate');
    reviewed.push(row);
    install.click();
    await wait('installed '+row.name, () => !browse.disabled && count() === index+1);
    check(status().includes(lang === 'zh' ? '安装完成' : 'Installed') && !q('#library-file').value &&
          q('#library-detail').textContent.includes(row.digest), 'receipt for '+row.name);
  }
  await observe({reviewed, calls, widths, count:count()});
""".replace("WHEEL_COUNT", str(len(request.getfixturevalue("wheels"))))


def _login(web):
    reply = web.post("/api/auth/login", json={"account": "owner", "password": "Owner-Test-12345"})
    web.headers["Authorization"] = "Bearer " + reply.raise_for_status().json()["token"]


@pytest.mark.parametrize("live_studio", [_scenario], indirect=True, ids=["release-shared-review"])
def test_browser_install_all_from_shared_release(wheels, released_wheels, live_studio, tmp_path, record_property):
    public = bool(os.getenv("OPERONSI_TEST_LIVE_STORE"))
    observed, resume, _, url = live_studio
    ready = observed.get(timeout=60)
    assert ready == {"probe": "prepare"}, ready
    with httpx.Client(base_url=url, verify=_studio_ca(tmp_path), trust_env=False, timeout=120) as web:
        _login(web)
        page = web.get("/api/libraries/release", follow_redirects=False)
        assert page.status_code == 303 and page.headers["location"] == official.PAGE
        for wheel in wheels:
            assert web.post("/api/workspace/upload", params={"directory": SHARED, "name": wheel.name},
                            content=wheel.read_bytes()).status_code == 201
        for name in ("CHANGELOG.whl.md", "example.zip", "example.WHL"):
            assert web.post("/api/workspace/upload", params={"directory": SHARED, "name": name},
                            content=b"not a wheel").status_code == 201
    resume.set()
    report = observed.get(timeout=120)
    assert report.get("count") == len(wheels) and len(report["widths"]) == 6, report
    assert sorted(r["name"] for r in report["reviewed"]) == [p.name for p in wheels]
    expected_calls = []
    for row in report["reviewed"]:
        name, digest = row["name"], row["digest"]
        assert digest == released_wheels[name]
        wheel = next(p for p in wheels if p.name == name)
        expected = [f"{op['operator_id']} · {op['library_id']}@{op['library_version']}"
                    for op, _ in wheel_operators(wheel)]
        assert sorted(row["operators"]) == sorted(expected)
        expected_calls.extend([["library.review", SHARED + name, None], ["library.apply", SHARED + name, digest]])
    assert report["calls"] == expected_calls
    assert {row["digest"] for row in list_libraries(tmp_path / "data")} == {
        sha256(p.read_bytes()).hexdigest() for p in wheels}
    assert len(analysis.discover(data=tmp_path / "data")["operators"]) == 81
    record_property("shared_install", json.dumps(dict(report, public=public)))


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


def test_only_exact_archive_has_a_read_only_status(monkeypatch, site, tmp_path):
    archive = _archive(monkeypatch)
    requests = []

    def fetch(url, limit):
        requests.append(url)
        return json.dumps(archive).encode()

    monkeypatch.setattr(official, "_get", fetch)
    listing = site.client.get("/api/libraries?official=true", headers=site.owner).raise_for_status().json()["result"]
    assert listing["official"] == dict(status="archive_only", groups=[], history=[], archive_history=[],
                                       manifest_sha256=official.ARCHIVE_PIN)
    assert listing["release_url"] == official.PAGE
    cli = site.cli("library-installer", "list", "--args", '{"official":true}', owner=True)
    assert cli["result"] == listing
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
def test_catalog_problem_reaches_studio(monkeypatch, site, admin_api, status, headers, code):
    def handle(request):
        assert str(request.url) == official.API
        assert "authorization" not in request.headers and "cookie" not in request.headers
        if not status:
            raise httpx.ConnectTimeout("test failure")
        return httpx.Response(status, headers=headers, content=b"{}")

    # Only the simulated release host is offline. All calls to the local gateway use real TLS.
    def catalog_client(**kwargs):
        return httpx.Client(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(official, "httpx", SimpleNamespace(Client=catalog_client, HTTPError=httpx.HTTPError))
    assert site.client.get("/api/libraries?official=true", headers=site.alice).status_code == 403
    for reply in (site.client.get("/api/libraries?official=true", headers=site.owner),
                  site.request("library-installer.list", auth=admin_api, official=True)):
        result = reply.raise_for_status().json()
        assert not result["ok"] and result["error"]["code"] == code
    assert site.client.get("/api/libraries", headers=site.owner).raise_for_status().json()["ok"]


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


def test_public_tree_groups_every_independent_library_and_retains_the_earlier_matrix(tmp_path):
    repo = Repository()
    current = {staging._wheel(builder) for builder in BUILDERS}
    matrix = next(name for name in current if official.identity(name)[0] == "operonsi-matrix")
    old = staging.wheel_filename("operonsi-matrix", "1.3.1")
    initial = current - {matrix} | {old}
    digests = {}
    for name in initial | current:
        (tmp_path / name).write_bytes(name.encode())
        digests[name] = sha256(name.encode()).hexdigest()
    retained = {name: digests[name] for name in initial}
    tree = library_tree.build(repo, tmp_path, dict(wheels=retained, retained={}), delivery.FIRST_PIN, COMMIT)
    assert [len(group["libraries"]) for group in tree["groups"]] == [5, 9, 7, 2]
    name = official.tree_name(delivery.FIRST_PIN)
    raw = repo.files[name] = json.dumps(tree).encode()
    previous = dict(assets=[dict(name=name, digest="sha256:" + sha256(raw).hexdigest())],
                    body=f"<!-- operonsi-set:{delivery.FIRST_PIN} -->")
    report = dict(wheels=digests, retained=retained, previous_manifest_sha256=delivery.FIRST_PIN)
    appended = library_tree.build(repo, tmp_path, report, "b" * 64, COMMIT, previous)
    rows = [library for group in appended["groups"] for library in group["libraries"]]
    assert len(rows) == len(current) == 23
    assert {row["id"] for row in rows} == {builder.LIBRARY["name"] for builder in BUILDERS}
    assert {f["name"]: f["sha256"] for row in rows for v in row["versions"] for f in v["files"]} == digests
    assert appended["history"][1:] == tree["history"]
    assert appended["history"][0]["added"] == [" ".join(official.identity(matrix))]
    versions = next(row["versions"] for row in rows if row["id"] == "operonsi-matrix")
    assert [v["version"] for v in versions] == [official.identity(matrix)[1], "1.3.1"]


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
    return SHARED_INSTALLER + r"""
  await observe({probe:'catalog'});
  const messages = [];
  for (const lang of ['zh','en']) {
    language(lang);
    const row = await choose(0,1);
    await observe({probe:lang, digest:row.digest});
    install.click();
    await wait('changed file', () => !browse.disabled && q('#library-status').classList.contains('error'));
    check(!count() && install.disabled && !q('#library-file').value, 'discard outdated review');
    messages.push(status());
    fit('review error',lang);
  }
  await logout();
  await login('Owner','canvas');
  await workspacePage('libraries');
  await wait('available after sign-in', () => visible(browse) && !browse.disabled && install.disabled);
  check(!q('#library-status').textContent && !count(), 'fresh review required after login');
  await observe({messages,widths});
"""


@pytest.mark.parametrize("live_studio", [_unavailable], indirect=True, ids=["archive-and-errors"])
def test_shared_review_diagnostics_in_both_languages(live_studio, wheels, tmp_path):
    observations, resume, accounts, url = live_studio
    ready = observations.get(timeout=60)
    assert ready == {"probe": "catalog"}, ready
    with httpx.Client(base_url=url, verify=_studio_ca(tmp_path), trust_env=False) as web:
        for expected in ("archive_only", "library_rate_limited", "library_offline", "library_catalog_invalid",
                         "archive_only"):
            if expected == "archive_only":
                _login(web)
            result = web.get("/api/libraries?official=true").raise_for_status().json()
            if expected == "archive_only":
                tree = result["result"]["official"]
                assert tree["status"] == expected and not tree["groups"]
            else:
                assert not result["ok"] and result["error"]["code"] == expected
            assert web.get("/api/libraries").raise_for_status().json()["ok"]
        wheel = wheels[0]
        assert web.post("/api/workspace/upload", params={"directory": SHARED, "name": wheel.name},
                        content=wheel.read_bytes()).status_code == 201
    shared = accounts.data_root / "root-workspace/operator-packages" / wheel.name
    resume.set()
    for lang in ("zh", "en"):
        report = observations.get(timeout=60)
        assert report == {"probe": lang, "digest": sha256(shared.read_bytes()).hexdigest()}, report
        # A host administrator replaces the reviewed material before the separate confirmation.
        with ZipFile(shared, mode="a") as changed:
            changed.comment = lang.encode()
        assert sha256(shared.read_bytes()).hexdigest() != report["digest"]
        resume.set()
    result = observations.get(timeout=60)
    assert result.get("messages") == ["算子库包已变更。请重新选择并核对。",
                                      "The wheel changed. Select it again for review."], result
    assert len(result["widths"]) == 6
    assert not list_libraries(accounts.data_root)
