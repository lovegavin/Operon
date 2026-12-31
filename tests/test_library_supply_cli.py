"""Public CLI observations for docs/protocol/{asset-plan,asset-library}.md."""

import io
import json
import os
import subprocess
import sys

import pytest

from operonsi.accounts import Accounts
from operonsi.assets import blob_store
from operonsi.assets.plan import prepare_store_plan
from sales_library import RUNTIME, asset_bytes
from scripts.build_operator_runtime import FILENAME
from test_asset_install_cli import local_mirror
from test_library_acquisition import _entry, _save
from test_mixed_library_supply import _fixture, _link
from test_selected_library_assets import FILES, NAME, VERSION, _install, _requirement, _resolve


@pytest.fixture
def cli(tmp_path):
    root = tmp_path / "test root"
    accounts = Accounts(root / "data", root / "secrets")
    password = "Supply-Test-12345"
    accounts.create("curator", "admin", password=password)
    command = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    env["PYTHONIOENCODING"] = "utf-8"
    subprocess.run([*command, "login", "--user", "curator", "--password-stdin"], env=env,
                   input=password + "\n", encoding="utf-8", capture_output=True, timeout=20, check=True)

    def run(verb, *args, code=0, machine=False, approve=True):
        options = dict(env)
        if "OPERONSI_ASSET_CA_BUNDLE" in os.environ:
            options["OPERONSI_ASSET_CA_BUNDLE"] = os.environ["OPERONSI_ASSET_CA_BUNDLE"]
        if approve and verb == "deploy-assets" and "--help" not in args:
            options["OPERONSI_TICKET"] = accounts.issue_elevated("curator", "library-installer.deploy-assets")["token"]
        flags = ["--json"] if machine else []
        result = subprocess.run([*command, *flags, "library-installer", verb, *map(str, args)],
                                env=options, capture_output=True, encoding="utf-8", timeout=30)
        assert result.returncode == code
        output = result.stdout or result.stderr
        return json.loads(output) if machine else output

    return root, run


def test_download_directory_is_separate_from_installation(tmp_path, cli, local_mirror, record_property):
    root, run = cli
    doc, downloaded, links, calls, path = _fixture(tmp_path, local_mirror)
    target = tmp_path / "下载 文件"
    source = ["--plan", path]
    fetch = [*source, "--dest", target]
    deploy = [*source, "--fetched-dir", target, "--mode", "link"]
    preview = run("fetch-assets", *fetch, "--dry-run")
    assert "Dry run" in preview and "2 transfers planned" in preview
    assert not target.exists() and not calls
    first = run("fetch-assets", *fetch)
    assert "2 downloaded" in first and "2/2 SHA-256 matches" in first
    repeat = run("fetch-assets", *fetch)
    assert "0 downloaded" in repeat and "2 reused" in repeat and "0/0" not in repeat
    status = run("fetch-status", *fetch)
    assert "2/2 recorded files intact" in status
    checked = run("verify-assets", *fetch)
    for text in (preview, first, repeat, status, checked):
        assert str(path) in text and str(target) in text
        assert "2 local links required separately" in text and "installation not checked" in text
    for text in (status, checked):
        assert "2/2 SHA-256 matches" in text
    assert sorted(calls) == sorted(downloaded)
    store = root / "data/assets"
    assert not store.exists()
    assert "ticket_required" in run("deploy-assets", *deploy, code=3, approve=False)
    preview = run("deploy-assets", *deploy, "--dry-run")
    assert "Dry run" in preview and "3 entries selected" in preview and "installed now" not in preview
    assert not store.exists()
    installed = run("deploy-assets", *deploy)
    assert "3 installed now" in installed and str(store) in installed and str(target) in installed
    assert "Asset store" in installed and "Root file library" not in installed
    assert prepare_store_plan(doc, store)["status"] == "plan_ready"
    again = run("deploy-assets", *deploy)
    assert "0 installed now" in again and "3 already installed" in again and "0 skipped" in again
    assert sorted(calls) == sorted(downloaded)
    assert doc == json.loads(path.read_bytes())
    record_property("supply", json.dumps({"downloads": len(downloaded), "links": len(links),
                                          "entries": len(doc["entries"]), "requests": len(calls)}))


def test_pure_local_links_do_not_announce_download_success(tmp_path, cli):
    root, run = cli
    raw = b"rows\n2\n"
    entry = _entry("only")
    entry["sources"] = [_link("only.csv", raw)]
    path, doc = _save(tmp_path, entry)
    args = ["--plan", path]
    for verb, code in (("fetch-status", 0), ("verify-assets", 4)):
        text = run(verb, *args, code=code)
        assert "No download files" in text and "1 local link required separately" in text
        assert "0/0" not in text and "SHA-256 matches" not in text
    assert "fetch-status" in run("fetch-assets", *args, code=4)
    assert run("fetch-assets", *args, code=4, machine=True)["error"]["code"] == "asset_plan_empty"
    assert not (root / "data/asset-files").exists()
    (tmp_path / "only.csv").write_bytes(raw)
    summary = run("deploy-assets", *args, "--mode", "link")
    assert "1 installed now" in summary
    assert prepare_store_plan(doc, root / "data/assets")["status"] == "plan_ready"


def test_unchecked_unpinned_damaged_and_filtered_files(tmp_path, cli, local_mirror):
    _, run = cli
    url, data, calls = local_mirror
    data.update({"/rows": b"abc", "/totals": b"123", "/prices": b"987"})
    entries = [_entry(route[1:], (route, raw), base=url) for route, raw in data.items()]
    entries[-1]["sources"][0].pop("sha256")
    path, _ = _save(tmp_path, *entries)
    dest = tmp_path / "downloads"
    args = ["--plan", path, "--dest", dest]
    assert "1/1 SHA-256 matches" in run("fetch-assets", *args, "--only", "rows")
    assert calls == ["/rows"]
    assert "1/3 recorded files intact" in run("fetch-status", *args)
    text = run("fetch-assets", *args)
    assert "SHA-256 verification incomplete" in text and "3/3 SHA-256 matches" not in text
    status = run("fetch-status", *args)
    assert "3/3 recorded files intact" in status and "2/3 SHA-256 matches" in status
    limited = run("verify-assets", *args, "--digest-limit", "1", code=4)
    assert "1/3 SHA-256 matches" in limited and "1 unchecked" in limited and "1 without SHA-256" in limited
    assert "3 ok" not in limited
    (dest / "rows/rows").write_bytes(b"bad")
    (dest / "totals/totals").unlink()
    (dest / "prices/prices").write_bytes(b"0")
    damaged = run("verify-assets", *args, code=4)
    assert "0/3 SHA-256 matches" in damaged
    assert all(str(dest / name / name) in damaged for name in ("rows", "totals", "prices"))
    assert all(term in damaged for term in ("1 missing", "1 size mismatch", "1 digest mismatch"))
    status = run("fetch-status", *args)
    assert "0/3 recorded files intact" in status and "3 failed" in status
    original = run("verify-assets", *args, code=4, machine=True)
    assert not original["verified"] and original["digest_checked"] == 1 and len(original["failures"]) == 3
    assert len(calls) == 3


def test_copied_files_without_download_records_can_be_checked(tmp_path, cli):
    _, run = cli
    path, _ = _save(tmp_path, _entry("rates", ("/rates.csv", b"abc")))
    dest = tmp_path / "copied"
    (dest / "rates").mkdir(parents=True)
    (dest / "rates/rates.csv").write_bytes(b"abc")
    args = ["--plan", path, "--dest", dest]
    status = run("fetch-status", *args)
    assert "0/1 recorded files intact" in status and "verify-assets" in status
    assert "1/1 SHA-256 matches" in run("verify-assets", *args)
    assert not (dest / ".fetch-state.json").exists()


def test_downloads_and_duplicate_bytes_are_counted_separately(tmp_path, cli, local_mirror):
    _, run = cli
    base, data, calls = local_mirror
    data["/rows"] = b"bad"
    path, _ = _save(tmp_path, *[_entry(name, ("/rows", b"abc"), base=base) for name in ("one", "two")])
    failure = run("fetch-assets", "--plan", path, code=4)
    assert "0 downloaded, 0 reused, 2 failed" in failure and "SHA-256 verification incomplete" in failure
    calls.clear()
    data["/rows"] = b"abc"
    result = run("fetch-assets", "--plan", path)
    assert "1 downloaded" in result and "1 reused" in result and "2/2 SHA-256 matches" in result
    assert "local link" not in result and calls == ["/rows"]


def _workspace_with_local_file(root, username="curator"):
    workspace = Accounts.workspace_directory(root / "data", username)
    source = workspace / "现有/regions.csv"
    source.parent.mkdir(exist_ok=True, parents=True)
    source.write_bytes(FILES["regions"])
    (workspace / FILENAME).write_bytes(asset_bytes(RUNTIME))
    return workspace


def test_library_version_and_help_match_actual_options(cli, local_mirror):
    root, run = cli
    url, _, calls = local_mirror
    _workspace_with_local_file(root)
    for version in ("1.9.0", "1.10.0"):
        _install(root, url, version=version, separate=False, union=True)
    for version in ("1.9.0", "1.10.0"):
        args = ["--library", NAME, "--version", version]
        for verb, flags, code in (("fetch-assets", ["--dry-run"], 0), ("verify-assets", [], 4),
                                  ("fetch-status", [], 0), ("deploy-assets", ["--dry-run"], 0)):
            text = run(verb, *args, *flags, code=code)
            assert f"{NAME} {version}" in text
    assert f"{NAME} 1.10.0" in run("fetch-status", "--library", NAME)
    assert "library_not_installed" in run("fetch-status", "--library", NAME, "--version", "3.0.0", code=4)
    assert not calls
    help_text = " ".join(run("--help").split())
    assert "download directory" in help_text and "local links" in help_text
    for verb in ("fetch-assets", "deploy-assets"):
        detail = " ".join(run(verb, "--help").split())
        assert "--fetched-dir" in detail and "your workspace" in detail


def test_budget_skips_are_not_existing_assets(tmp_path, cli):
    _, run = cli
    row = _entry("totals")
    row["sources"] = [_link("totals.csv", b"abc")]
    row["size"] = 3
    path, _ = _save(tmp_path, row)
    result = run("deploy-assets", "--plan", path, "--budget-bytes", "0")
    assert "0 installed now" in result and "0 already installed" in result and "1 skipped" in result
    assert "asset_over_budget" in result and "totals" in result


@pytest.mark.parametrize("role", ["owner", "admin"])
def test_remote_library_deployment_stays_unavailable(tmp_path, local_mirror, role):
    url, _, calls = local_mirror
    root = tmp_path / "remote root"
    data = root / "data"
    accounts = Accounts(data, root / "secrets")
    created = accounts.create("supplier", role)
    session = accounts.login_remote("supplier", created["password"])["session_token"]
    _install(root, url, separate=False, union=True)
    workspace = _workspace_with_local_file(root, "supplier")
    dest = workspace / "下载"
    for name in ("prices", "totals"):
        (dest / name).mkdir(parents=True)
        (dest / name / f"{name}.csv").write_bytes(FILES[name])

    def snapshot():
        return {path: path.read_bytes() for path in workspace.rglob("*") if path.is_file()}

    before = snapshot()
    request = {"method": "library.deploy_assets", "params": {
        "remote_session": session, "library": NAME, "version": VERSION, "mode": "link", "fetched_dir": str(dest)}}
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    proc = subprocess.run([sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root), "__remote-exec"],
                          env=env, input=json.dumps(request).encode(), capture_output=True, timeout=20, check=True)
    answer = json.loads(proc.stdout)
    assert not answer["ok"] and answer["error"]["code"] == "remote_method_forbidden"
    assert accounts.verify_remote_session(session)["sub"] == "supplier"
    assert snapshot() == before and not (data / "assets").exists() and not calls


def test_whole_library_downloads_are_rechecked_and_supplied(cli, local_mirror, record_property):
    root, run = cli
    url, content, calls = local_mirror
    content.update({f"/{name}.csv": raw for name, raw in FILES.items()})
    _install(root, url, separate=False, union=True)
    dest = _workspace_with_local_file(root) / "下载 文件"
    args = ["--library", NAME, "--version", VERSION]
    preview = run("deploy-assets", *args, "--dry-run")
    assert "Root file library" in preview and "2 downloads" in preview
    assert f"asset resolve --library {NAME} --version {VERSION} --operators" in preview and "Studio" in preview
    assert "permission_denied" in run("deploy-assets", *args, code=4)
    assert not calls and not (root / "data/assets/store.json").exists()
    fetch = [*args, "--dest", dest]
    assert "2 downloaded" in run("fetch-assets", *fetch)
    assert "2/2 recorded files intact" in run("fetch-status", *fetch)
    assert "2/2 SHA-256 matches" in run("verify-assets", *fetch)
    assert sorted(calls) == ["/prices.csv", "/totals.csv"]
    calls.clear()
    deploy = [*args, "--fetched-dir", dest, "--mode", "link"]
    dry = run("deploy-assets", *deploy, "--dry-run")
    assert "4 entries selected" in dry and "0 downloads" in dry
    assert "asset_path_denied" in run("deploy-assets", *args, "--fetched-dir", root, code=4)
    local = dest / "prices/prices.csv"
    local.write_bytes(b"!" * len(FILES["prices"]))
    assert "asset_mismatch" in run("deploy-assets", *deploy, code=4)
    assert not (root / "data/assets/store.json").exists() and not calls
    local.write_bytes(FILES["prices"])
    first = run("deploy-assets", *deploy)
    assert "4 installed now" in first and str(dest) in first and "Root file library" in first
    assert "4 already installed" in run("deploy-assets", *deploy)
    reuse = run("deploy-assets", *args, "--dry-run")
    assert "4 entries selected" in reuse and "4 already installed" in reuse and "0 downloads" in reuse
    assert "Studio" not in reuse
    replay = run("deploy-assets", *args, "--budget-bytes", "0", machine=True)
    assert replay["store_kind"] == "root_files" and replay["network_downloads"] == 0
    assert not replay["installed"] and len(replay["skipped"]) == len(FILES) + 1
    for name in [*FILES, RUNTIME]:
        expected = asset_bytes(name)
        actual = io.BytesIO()
        blob_store.supply(root / "data", _requirement(name)["selector"], actual)
        assert actual.getvalue() == expected
    assert not calls
    record_property("root_supply", json.dumps({"installed": len(FILES) + 1, "verified": len(FILES) + 1,
                                               "reused": len(replay["skipped"]), "extra_requests": len(calls)}))


def test_saved_selection_preview_identifies_the_root_file_library(cli, local_mirror):
    root, run = cli
    url, _, calls = local_mirror
    _install(root, url, separate=False, union=True)
    _workspace_with_local_file(root)
    Accounts(root / "data", root / "secrets").create("alice", "agent")
    selected = _resolve(root, operators="count")
    source = ["--plan", selected["plan_path"]]
    preview = run("deploy-assets", *source, "--dry-run")
    assert selected["plan_path"] in preview and "Root file library" in preview and "1 download planned" in preview
    assert "Studio" in preview and "asset resolve" not in preview
    assert "permission_denied" in run("fetch-assets", *source, code=4)
    assert "permission_denied" in run("deploy-assets", *source, code=4)
    assert not calls and not (root / "data/assets/store.json").exists()
