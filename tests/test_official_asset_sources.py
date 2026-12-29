"""Public acquisition and private overrides for docs/protocol/asset-plan.md."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

import httpx
import pytest

from operon.assets import AssetError, fetch, library_files, local_files, official, plan, saved
from operon.assets.inspection import reference
from operon.libraries import LibraryError, deploy_assets
from scripts import verify_operator_assets
from test_asset_file_selection import SOURCE, selection


ROOT = Path(__file__).parents[1]
TABLE = ROOT / "library/tables/table.m49_region/asset-plan.json"
REGION = json.loads(TABLE.read_bytes())["entries"][1]
PUBLIC, API = [item["url"] for item in REGION["sources"]]
ATTACHMENT = ("https://release-assets.githubusercontent.com/github-production-release-asset/"
              "1409071179/8e54e8e9-a861-46d0-a015-2993927f9f9c?signature=temporary")


def test_all_current_operator_plans_have_only_reviewed_downloads(record_property):
    library = ROOT / "library"
    paths = [p for p in library.glob("*/*.asset-plan.json") if p.parent.name != "seed"]
    paths.extend((library / "tables").glob("*/asset-plan.json"))
    rows = {}
    for path in sorted(paths):
        raw = path.read_bytes()
        document = plan.validate_plan(json.loads(raw))
        official.check_plan(document)
        rows[path.relative_to(library).as_posix()] = sha256(raw).hexdigest()
        runtime = [entry for entry in document["entries"] if entry["sha256"] == official.SHA256]
        assert len(runtime) == 1
        assert len(document["entries"]) == (2 if path == TABLE else 1)
        for entry in document["entries"]:
            assert all(set(s) == {"kind", "url"} and s["kind"] == "https" for s in entry["sources"])
            assert len(set(s["url"] for s in entry["sources"])) >= 2
    assert len(rows) == 117
    record_property("operator_plans", json.dumps(rows, sort_keys=True))


@pytest.mark.parametrize("change", [
    "local", "one", "duplicate", "other", "reordered", "pin", "extra", "empty", "source_path",
    "legacy", "requires", "manifest", "root_path", "source_extra",
])
def test_cannot_distribute_local_or_unreviewed_sources(change):
    document = json.loads(TABLE.read_bytes())
    entry = document["entries"][1]
    sources = entry["sources"]
    if change == "local":
        sources.append(dict(kind="local", path="my-file.csv", mode="hardlink"))
    elif change == "one":
        sources.pop()
    elif change == "duplicate":
        sources[1] = sources[0]
    elif change == "other":
        sources[1]["url"] = "https://other.invalid/region"
    elif change == "reordered":
        sources.reverse()
    elif change == "pin":
        entry["sha256"] = "1" * 64
    elif change == "empty":
        document["entries"].clear()
    elif change == "source_path":
        sources[0]["path"] = "private.zip"
    elif change == "legacy":
        entry["urls"] = [dict(url="file:///private.zip")]
    elif change == "requires":
        entry["requires"] = [dict(kind="local", path="private.zip")]
    elif change == "manifest":
        document["manifest"] = dict(seq=1, key_id="private.zip")
    elif change == "root_path":
        document["path"] = "private.zip"
    elif change == "source_extra":
        document["source"]["path"] = "private.zip"
    else:
        entry["path"] = "private.csv"
    with pytest.raises(ValueError):
        official.check_plan(document)


def test_official_endpoints_are_alternatives_even_in_a_raw_operator_plan(tmp_path):
    document = json.loads(TABLE.read_bytes())
    files, links = fetch._plan_files(document["entries"], tmp_path, limits=fetch._file_limits(document))
    assert links == 0 and len(files) == len(document["entries"]) == 2
    for item, entry in zip(files, document["entries"], strict=True):
        assert item["sha256"] == entry["sha256"] and item["size"] == entry["size"]
        assert [item["url"], *item["mirrors"]] == [source["url"] for source in entry["sources"]]


def test_independent_fallback_verifies_api_bytes_and_range_headers(monkeypatch, tmp_path):
    calls = []
    payload = SOURCE.read_bytes()

    def reply(request):
        url = str(request.url)
        calls.append(url)
        if url == PUBLIC:
            return httpx.Response(503)
        if url == API:
            assert request.headers["accept"] == "application/octet-stream"
            return httpx.Response(302, headers={"Location": ATTACHMENT})
        assert url == ATTACHMENT
        if request.headers.get("Range"):
            assert request.headers["Range"] == "bytes=4-"
            return httpx.Response(206, content=payload[4:], headers={"Content-Range": "bytes 4-67/68"})
        return httpx.Response(200, content=payload)

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    target = tmp_path / "region.csv"
    library_files._download(REGION, [PUBLIC, API], target, REGION["size"])
    assert target.read_bytes() == payload and calls == [PUBLIC, API, ATTACHMENT]
    with httpx.Client() as session:
        with official.stream(session, REGION, API, {"Range": "bytes=4-"}) as response:
            assert response.read() == payload[4:]
    assert calls == [PUBLIC, API, ATTACHMENT, API, ATTACHMENT]


@pytest.mark.parametrize("target", [
    ATTACHMENT.replace("https:", "http:"), ATTACHMENT.replace(".com/", ".com.invalid/"),
    ATTACHMENT.replace("1409071179", "123"), ATTACHMENT.replace("8e54e8e9", "8e54e8e0"),
    ATTACHMENT + "#other", ATTACHMENT,
])
def test_only_one_exact_release_redirect_is_allowed(target):
    calls = []

    def redirect(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": target})

    with httpx.Client(transport=httpx.MockTransport(redirect)) as client, pytest.raises(AssetError) as exc:
        official.open_response(client, REGION, PUBLIC, {})
    assert exc.value.code == "asset_url_rejected"
    assert calls == ([PUBLIC, ATTACHMENT] if target == ATTACHMENT else [PUBLIC])
    assert "temporary" not in str(exc.value)


def test_edited_workspace_file_is_private_and_never_silently_downloaded(selection, monkeypatch):
    data, owner, workspace, access, doc = selection
    path = plan.publish_plan(data, doc)
    original = plan.load_plan(path)
    changed = deepcopy(original)
    changed["entries"][0]["sources"].insert(0, dict(kind="local", path="missing.zip", mode="hardlink"))
    edited = saved.save_plan(data, changed, access)
    monkeypatch.setattr(library_files, "_download", lambda *args: pytest.fail("unexpected network"))
    with pytest.raises(LibraryError) as missing:
        deploy_assets(data, plan=str(path), account=owner, expected_plan=reference(edited))
    assert missing.value.code in {"asset_path_denied", "asset_source_missing", "asset_not_found", "asset_unavailable"}
    files, links = fetch._plan_files(edited["entries"], data / "offline", limits=fetch._file_limits(edited))
    assert links == 1 and len(files) == 1 and files[0]["entry"] == "m49_regions"
    assert workspace.asset_plan(access.creator(), version="1.4.1", names=["table.m49_region"])["entries"] == doc["entries"]
    for mutate in (lambda sources: sources.reverse(), lambda sources: sources.pop(),
                   lambda sources: sources[1].update(url="https://other.invalid/changed")):
        candidate = deepcopy(edited)
        mutate(candidate["entries"][1]["sources"])
        with pytest.raises(AssetError):
            saved.save_plan(data, candidate, access)
    reset = saved.save_plan(data, {**edited, "entries": original["entries"]}, access)
    assert reset["entries"] == doc["entries"]
    with pytest.raises(LibraryError) as stale:
        deploy_assets(data, plan=str(path), account=owner, expected_plan=reference(edited))
    assert stale.value.code == "asset_plan_changed"
    with pytest.raises(LibraryError) as denied:
        deploy_assets(data, plan=str(path), account=owner)
    assert denied.value.code == "permission_denied"


def test_verify_every_operator_exercises_acquisition_once_per_digest(tmp_path, monkeypatch):
    from scripts.build_windows_setup import build_table_wheel
    from runtime_assets import runtime_path

    table = build_table_wheel(tmp_path)
    transfers = []

    def copy(entry, urls, target, limit):
        transfers.append((entry["id"], urls))
        source = runtime_path() if entry["sha256"] == official.SHA256 else SOURCE
        assert source.stat().st_size <= limit
        target.write_bytes(source.read_bytes())

    monkeypatch.setattr(library_files, "_download", copy)
    report = verify_operator_assets.verify(table.parent)
    assert report["operators"] == 4 and report["references"] == 5 and report["network_downloads"] == 2
    assert len(report["shared"]) == len(report["cold_links"]) == 4 and report["reused"] == 3
    assert [len(urls) for _, urls in transfers] == [2, 2, 1, 1, 1, 1]
    assert len(report["urls"]) == 4
    assert len(report["cold_offline"]) == 4
    assert all(item["offline_directory"] and not item["local_selection"] and
               item["plan_id"] == item["content_sha256"] for item in report["cold_offline"])
    assert all(item["local_selection"] and not item["offline_directory"] and
               item["plan_id"] != item["content_sha256"] for item in report["cold_links"])
    cold = report["cold_links"] + report["cold_offline"]
    assert all(not item["reused"] and not item["network_downloads"] for item in cold)
    assert all(check["state"] == plan.STATUS_READY and check["observed"]["pinned"]
               for item in report["shared"] + cold for check in item["after"])
