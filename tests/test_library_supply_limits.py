"""Check the installed file lengths under docs/protocol/asset-plan.md."""

from copy import deepcopy
import json

import pytest

from operonsi.accounts import Accounts
from operonsi.assets import AssetError, blob_store, fetch, library_files, local_files, plan
from operonsi.assets.sources import supply_files
from operonsi.libraries import fetch_library_assets, install_library
from library_fixtures import legacy_wheel
from sales_library import RUNTIME, asset_bytes
from scripts.build_operator_runtime import FILENAME
from test_asset_install_cli import local_mirror
from test_library_acquisition import _entry, _save, _sha
from test_library_transfers import _serve
from test_selected_library_assets import FILES, NAME, VERSION, _source, _write


@pytest.mark.parametrize("fields,expected", [
    ({"sha256": _sha(b"abc")}, None), ({"sha256": None, "size": 0}, None),
    ({"size": 0}, 0), ({"sha256": _sha(b""), "size": 0}, 0)])
def test_file_lengths_keep_exact_zero_distinct_from_unresolved(fields, expected):
    entry = {"id": "rows", "sources": [{"kind": "https", "url": "https://example.invalid/file"}], **fields}
    files, _ = supply_files(entry)
    assert files[0]["size"] == expected


@pytest.mark.parametrize("location", ["entry", "source"])
def test_exact_zero_never_disappears_during_fetch_or_reuse(tmp_path, local_mirror, location):
    base, data, calls = local_mirror
    data["/rows.csv"] = b"abc"
    entry = _entry("rows", ("/rows.csv", b"abc"), base=base)
    origin = entry["sources"][0]
    entry["sha256"] = origin.pop("sha256")
    origin.pop("size")
    _, old_plan = _save(tmp_path, entry)
    folder = tmp_path / "fetch"
    assert fetch.fetch_assets(old_plan, folder)["verified"]
    (entry if location == "entry" else origin)["size"] = 0
    _, document = _save(tmp_path, entry)
    reply = fetch.fetch_assets(document, folder)
    assert not reply["done"] and reply["failed"] == 1
    assert reply["transfers"][0]["attempts"][0]["code"] == "asset_size_mismatch"
    assert len(calls) == 2
    data["/rows.csv"] = b""
    entry["sha256"] = _sha(b"")
    _, document = _save(tmp_path, entry)
    assert fetch.fetch_assets(document, folder)["verified"]
    assert (folder / "rows/rows.csv").read_bytes() == b""
    assert fetch.fetch_assets(document, folder)["verified"] and len(calls) == 3


def test_zero_length_disagreement_with_source_is_a_conflict():
    entry = _entry("rows", ("/rows", b"abc"))
    with pytest.raises(AssetError, match="asset_plan_conflict"):
        supply_files({**entry, "size": 0, "sha256": _sha(b"abc")})


def _selection(tmp_path, base, changes):
    folder = tmp_path / "source"
    manifest = _source(folder, base, separate=False, union=True)
    path = folder / "asset-plan.json"
    doc = plan.load_plan(path)
    for entry in doc["entries"]:
        if entry["id"] not in changes:
            continue
        raw, limits, size, source_size = changes[entry["id"]]
        entry["sha256"] = _sha(raw)
        entry.pop("size")
        if size is not None:
            entry["size"] = size
        if source_size is not None:
            entry["sources"][0]["size"] = source_size
        for operator in manifest["operators"]:
            for item in operator["assets"]:
                if item["id"] == entry["id"]:
                    item["selector"] = {"sha256": _sha(raw), **limits}
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    _write(path, doc["source"], doc["entries"], operators=doc["operators"])
    return folder, manifest


@pytest.mark.parametrize("length,source_length", [(0, None), (None, 0), (0, 0)])
def test_packaged_size_is_bound_when_the_requirement_only_pins_digest(tmp_path, local_mirror, length, source_length):
    base, files, calls = local_mirror
    raw = files["/prices.csv"] = FILES["prices"]
    folder, manifest = _selection(tmp_path, base, {"prices": (raw, {}, length, source_length)})
    doc = library_files.selection(folder, manifest, ["count"], None)
    entry = next(item for item in doc["entries"] if item["id"] == "prices")
    assert entry["size"] == 0
    relaxed = deepcopy(doc)
    relaxed["entries"][0].pop("size")
    with pytest.raises(AssetError):
        plan.finalize_plan_edit(relaxed, doc)
    data = tmp_path / "data"
    install_library(data, legacy_wheel(folder))
    destination = tmp_path / "fetch"
    reply = fetch_library_assets(data, library=NAME, dest=destination, only=["prices"])
    assert not reply["verified"] and not (destination / "prices/prices.csv").exists()
    assert calls == ["/prices.csv"]


@pytest.mark.parametrize("limits,size,source_size", [
    ({"min_bytes": 1}, 0, None), ({}, 0, 3), ({"min_bytes": 1, "max_bytes": 1}, 0, None)])
def test_packaged_zero_cannot_override_a_nonzero_requirement(tmp_path, limits, size, source_size):
    folder, manifest = _selection(tmp_path, "https://example.invalid",
                                  {"prices": (b"a", limits, size, source_size)})
    with pytest.raises(AssetError, match="asset_plan_conflict"):
        library_files.selection(folder, manifest, ["count"], None)


@pytest.mark.parametrize("invalid", ["prices", "totals"])
def test_shared_digest_with_different_length_limits_checks_each_member(tmp_path, local_mirror, invalid):
    base, files, calls = local_mirror
    raw = files["/prices.csv"] = files["/totals.csv"] = b"abc"
    valid = "totals" if invalid == "prices" else "prices"
    folder, _ = _selection(tmp_path, base, {invalid: (raw, {"max_bytes": 2}, None, None),
                                             valid: (raw, {"min_bytes": 2}, None, None)})
    data = tmp_path / "data"
    install_library(data, legacy_wheel(folder))
    dest = tmp_path / "fetch"
    options = {"library": NAME, "version": VERSION, "dest": dest}
    result = fetch_library_assets(data, **options)
    assert not result["done"] and result["failed"] == 1
    assert (dest / valid / (valid + ".csv")).read_bytes() == raw
    assert not (dest / invalid / (invalid + ".csv")).exists()
    calls.clear()
    assert fetch_library_assets(data, only=[valid], **options)["verified"] and not calls
    assert not fetch_library_assets(data, only=[invalid], **options)["verified"]


def test_invalid_resumed_prefix_retries_from_start_on_same_mirror(tmp_path, local_mirror):
    base, files, calls = local_mirror
    raw = b"abcde"
    offsets = []

    def serve(handler):
        header = handler.headers.get("Range")
        start = int(header[6:-1]) if header else None
        offsets.append(start)
        _serve(handler, raw[start or 0:], start=start, total=len(raw))

    files["/items.csv"] = serve
    entry = _entry("rows", ("/items.csv", raw), base=base)
    _, doc = _save(tmp_path, entry)
    dest = tmp_path / "fetch"
    items, _ = fetch._plan_files([entry], dest)
    part = fetch._stage(items[0], 1)
    part.parent.mkdir(parents=True)
    part.write_bytes(b"xx")
    reply = fetch.fetch_assets(doc, dest)
    assert reply["verified"] and calls == ["/items.csv", "/items.csv"]
    assert offsets == [2, None] and not part.exists()
    assert (dest / "rows/items.csv").read_bytes() == raw


def test_compatible_ranges_share_mirrors_and_reuse_verified_bytes(tmp_path, local_mirror):
    base, files, calls = local_mirror
    raw = files["/totals.csv"] = b"abc"
    files["/prices.csv"] = b"bad"
    folder, _ = _selection(tmp_path, base, {
        "prices": (raw, {"min_bytes": 2, "max_bytes": 4}, None, None),
        "totals": (raw, {"min_bytes": 1, "max_bytes": 3}, None, None),
    })
    data = tmp_path / "data"
    install_library(data, legacy_wheel(folder))
    dest = tmp_path / "fetch"
    options = {"library": NAME, "dest": dest}
    result = fetch_library_assets(data, **options)
    assert result["verified"] and result["fetched"] == result["linked"] == 1
    assert calls == ["/prices.csv", "/totals.csv"]
    first, second = dest / "prices/prices.csv", dest / "totals/totals.csv"
    assert first.read_bytes() == second.read_bytes() == raw
    first.unlink()
    calls.clear()
    assert fetch_library_assets(data, **options, only=["prices"])["verified"]
    assert not calls and first.read_bytes() == raw


@pytest.mark.parametrize("mode", ["workspace", "download", "existing"])
@pytest.mark.parametrize("raw", [b"abc", b""])
def test_packages_recheck_zero_on_every_supply_path(tmp_path, local_mirror, mode, raw):
    base, files, calls = local_mirror
    files["/prices.csv"] = raw
    folder, _ = _selection(tmp_path, base, {"prices": (raw, {"max_bytes": 5}, 0, None)})
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    accounts.create("owner", "owner")
    admin = accounts.create("admin", "admin")["account"]
    workspace = Accounts.workspace_directory(data, "admin")
    install_library(data, legacy_wheel(folder))
    doc = library_files.installed_selection(data, NAME, VERSION, ["count"], None)
    target = workspace / "现有/regions.csv"
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_bytes(FILES["regions"])
    (workspace / FILENAME).write_bytes(asset_bytes(RUNTIME))
    directory = workspace / "fetched"
    prices = directory / "prices/prices.csv"
    prices.parent.mkdir(exist_ok=True, parents=True)
    prices.write_bytes(raw)
    if mode == "existing":
        blob_store.add_asset(data, str(prices))
    options = {"dry_run": False, "max_bytes": None, "budget_bytes": None,
               "approved": mode == "download", "fetched_dir": directory if mode == "workspace" else None}
    if raw:
        with pytest.raises(AssetError) as exc:
            local_files.deploy_selection(data, admin, doc, **options)
        assert exc.value.code in {"asset_quota_exceeded", "asset_mismatch"}
        assert len(blob_store.list_assets(data)) == int(mode == "existing")
        checks = local_files.verify_selection(data / "assets", doc)
        assert checks[0]["state"] == (plan.STATUS_MISMATCH if mode == "existing" else plan.STATUS_MISSING)
    else:
        result = local_files.deploy_selection(data, admin, doc, **options)
        assert len(result["installed"]) + len(result["skipped"]) == 3
        assert plan.prepare_store_plan(doc, data / "assets")["status"] == plan.STATUS_READY
        assert (data / "assets/blobs" / doc["entries"][0]["sha256"]).read_bytes() == b""
    assert calls == (["/prices.csv"] if mode == "download" else [])


@pytest.mark.parametrize("alternative", ["valid", "tampered", "unapproved"])
def test_approved_library_retries_a_broken_response_only_on_its_declared_mirror(
        tmp_path, local_mirror, alternative):
    base, files, calls = local_mirror
    raw = FILES["prices"]

    def interrupt(handler):
        handler.send_response(200)
        handler.send_header("Content-Length", str(len(raw)))
        handler.end_headers()
        handler.wfile.write(b"!")
        handler.close_connection = True

    def redirect(handler):
        handler.send_response(302)
        handler.send_header("Location", base + "/unapproved.csv")
        handler.end_headers()

    files["/prices.csv"] = interrupt
    files["/backup.csv"] = {"valid": raw, "tampered": b"!" * len(raw), "unapproved": redirect}[alternative]
    files["/unapproved.csv"] = raw
    folder, _ = _selection(tmp_path, base, {})
    path = folder / "asset-plan.json"
    package = plan.load_plan(path)
    prices = next(entry for entry in package["entries"] if entry["id"] == "prices")
    prices["sources"].append({"kind": "https", "url": base + "/backup.csv"})
    _write(path, package["source"], package["entries"], operators=package["operators"])
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    accounts.create("owner", "owner")
    admin = accounts.create("admin", "admin")["account"]
    local = Accounts.workspace_directory(data, "admin") / "现有/regions.csv"
    local.parent.mkdir(exist_ok=True, parents=True)
    local.write_bytes(FILES["regions"])
    (local.parents[1] / FILENAME).write_bytes(asset_bytes(RUNTIME))
    install_library(data, legacy_wheel(folder))
    doc = library_files.installed_selection(data, NAME, VERSION, ["count"], None)
    options = {"dry_run": False, "max_bytes": None, "budget_bytes": None, "approved": True}
    if alternative == "valid":
        result = local_files.deploy_selection(data, admin, doc, **options)
        assert len(result["installed"]) == 3 and result["network_downloads"] == 1
        assert (data / "assets/blobs" / doc["entries"][0]["sha256"]).read_bytes() == raw
    else:
        with pytest.raises(AssetError) as exc:
            local_files.deploy_selection(data, admin, doc, **options)
        assert exc.value.code == ("asset_signature_invalid" if alternative == "tampered" else "asset_url_rejected")
        assert not (data / "assets/store.json").exists()
    assert calls == ["/prices.csv", "/backup.csv"]
    assert not list(data.glob(".acquire-*"))
