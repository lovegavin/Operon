"""Mixed supply checks for docs/protocol/{asset-plan,asset-library}.md."""

import hashlib
import json
from pathlib import Path

import pytest

from operon.assets import plan
from operon.assets.fetch import fetch_assets
from operon.libraries import LibraryError, deploy_assets, fetch_status, verify_library_assets
from test_asset_install_cli import local_mirror
from test_library_acquisition import _entry


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _link(path, raw):
    return {"kind": "local", "path": path, "mode": "link", "sha256": _sha(raw), "size": len(raw)}


def _mixed(url, *, one_group=False):
    price = b"item,price\nA,12\n"
    area = b"area,code\nEast,1\n"
    tax = b"area,tax\nEast,2\n"
    stock = b"item,count\nA,15\n"
    downloaded = {"/main/price.csv": price, "/tax.csv": tax}
    links = {"local/area.csv": area, "local/stock.csv": stock}
    goods = _entry("goods", ("/main/price.csv", price), ("/backup/price.csv", price), base=url)
    goods["sources"].append(_link("local/area.csv", area))
    goods["size"] = len(price) + len(area)
    entries = [goods]
    if not one_group:
        rest = _entry("units")
        rest["sources"] = [_link("local/stock.csv", stock)]
        entries.extend([_entry("sales", ("/tax.csv", tax), base=url), rest])
    doc = plan.finalize_plan({"schema": "asset-plan/1",
        "source": {"type": "library", "name": "sample-sales", "library_version": "1.0.0"},
        "entries": entries, "operators": {"count": [item["id"] + "@any@1" for item in entries], "list": []}})
    return doc, downloaded, links


def _fixture(tmp_path, local_mirror, *, one_group=False):
    url, files, calls = local_mirror
    document, downloaded, links = _mixed(url, one_group=one_group)
    files.update(downloaded)
    files["/backup/price.csv"] = downloaded["/main/price.csv"]
    folder = tmp_path / "项目目录"
    path = folder / "资产计划.json"
    (folder / "local").mkdir(parents=True)
    for name, raw in links.items():
        (folder / name).write_bytes(raw)
    path.write_text(json.dumps(document), encoding="utf-8")
    return document, downloaded, links, calls, path


def test_mixed_download_and_existing_files_are_separate(tmp_path, local_mirror, record_property):
    doc, downloaded, links, calls, path = _fixture(tmp_path, local_mirror)
    before = path.read_bytes()
    root, dest = tmp_path / "root", tmp_path / "fetched"
    for name in links:
        (path.parent / name).unlink()
    args = {"plan": str(path), "dest": dest}
    first = fetch_assets(doc, dest)
    assert sorted(calls) == sorted(downloaded)
    assert first["files_total"] == first["link_files"] == first["fetched"] == 2
    assert first["done"] and first["verified"]
    again = fetch_assets(doc, dest)
    assert again["verified"] and again["skipped"] == 2 and not again["fetched"]
    assert sorted(calls) == sorted(downloaded)
    status = fetch_status(root, **args)
    assert status["files_verified"] == status["files_expected"] == status["link_files"] == 2
    checks = verify_library_assets(root, **args)
    assert checks["verified"] and checks["files"] == checks["digest_checked"] == checks["link_files"] == 2
    assert checks["entries"] == 3 and len(checks["results"]) == 2
    assert {item["path"] for item in checks["results"]} == {"price.csv", "tax.csv"}
    assert "area.csv" not in str(checks) and "stock.csv" not in str(checks)
    calls.clear()
    for name, raw in links.items():
        (path.parent / name).write_bytes(raw)
    args = {"plan": str(path), "fetched_dir": dest, "mode": "link"}
    result = deploy_assets(root, **args)
    size = sum(map(len, [*downloaded.values(), *links.values()]))
    assert result["bytes_installed"] == size and not result["unverified"]
    assert result["plan_id"] == doc["plan_id"] and result["network_downloads"] == 0
    installed = {row["id"]: Path(row["path"]) for row in result["installed"]}
    assert installed["goods"].is_dir() and {p.name for p in installed["goods"].iterdir()} == {"price.csv","area.csv"}
    assert (installed["goods"] / "price.csv").samefile(dest / "goods/price.csv")
    assert (installed["goods"] / "area.csv").samefile(path.parent / "local/area.csv")
    assert installed["units"].samefile(path.parent / "local/stock.csv")
    assert installed["sales"].samefile(dest / "sales/tax.csv")
    assert plan.prepare_store_plan(doc, root / "assets")["status"] == "plan_ready"
    repeat = deploy_assets(root, **args)
    assert not repeat["installed"] and len(repeat["skipped"]) == 3
    assert repeat["bytes_skipped"] == size and not calls and path.read_bytes() == before
    record_property("mixed", json.dumps({"files": first["files_total"], "links": first["link_files"],
        "bytes": size, "reused": len(repeat["skipped"]), "plan_id": doc["plan_id"]}))


@pytest.mark.parametrize("name", ["area.csv", "stock.csv"])
@pytest.mark.parametrize("defect", ["missing", "same-size", "short"])
def test_local_link_requires_preflight_of_all_members(tmp_path, local_mirror, name, defect):
    doc, _, _, calls, path = _fixture(tmp_path, local_mirror)
    root, dest = tmp_path / "root", tmp_path / "fetched"
    assert fetch_assets(doc, dest)["done"]
    calls.clear()
    member = path.parent / "local" / name
    original = member.read_bytes()
    if defect == "missing":
        member.unlink()
    else:
        member.write_bytes(original[:1] if defect == "short" else b"X" + original[1:])
    for dry_run in (True, False):
        with pytest.raises(LibraryError) as failure:
            deploy_assets(root, plan=str(path), fetched_dir=dest, mode="link", dry_run=dry_run)
        assert failure.value.code == {"missing": "asset_source_missing", "short": "asset_size_mismatch",
                                      "same-size": "asset_signature_invalid"}[defect]
        assert not (root / "assets").exists() and not calls
    member.write_bytes(original)
    assert len(deploy_assets(root, plan=str(path), fetched_dir=dest, mode="link")["installed"]) == 3


def test_one_multi_file_entry_preserves_both_sources_and_size(tmp_path, local_mirror):
    doc, _, _, calls, path = _fixture(tmp_path, local_mirror, one_group=True)
    root, dest = tmp_path / "root", tmp_path / "fetched"
    report = fetch_assets(doc, dest)
    assert report["verified"] and report["link_files"] == report["files_total"] == 1
    assert calls == ["/main/price.csv"]
    good = deploy_assets(root, plan=str(path), fetched_dir=dest, mode="link")
    assert good["bytes_installed"] == doc["bytes_total"]
    assert plan.prepare_store_plan(doc, root / "assets")["status"] == "plan_ready"


def test_pure_link_has_no_download_success(tmp_path):
    raw = b"group,cost\nA,3\n"
    row = _entry("only")
    row["sources"] = [_link("local/only.csv", raw)]
    document = plan.finalize_plan({"schema": "asset-plan/1", "source": {"type": "library"}, "entries": [row]})
    path = tmp_path / "only.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    dest = tmp_path / "fetched"
    with pytest.raises(plan.AssetError):
        fetch_assets(document, dest)
    report = verify_library_assets(tmp_path, plan=str(path), dest=dest)
    assert not report["verified"] and report["files"] == report["digest_checked"] == 0
    assert report["link_files"] == 1 and not report["counts"]["no_source"]
    assert not dest.exists()


def test_one_registered_file_does_not_satisfy_a_later_multi_file_plan(tmp_path):
    data = tmp_path / "data"
    first, second = b"price\n8\n", b"count\n4\n"
    (tmp_path / "price.csv").write_bytes(first)
    (tmp_path / "count.csv").write_bytes(second)
    row = _entry("items")
    row["sources"] = [_link("price.csv", first)]
    path = tmp_path / "plan.json"
    raw = {"schema": "asset-plan/1", "source": {"type": "library"}, "entries": [row]}
    path.write_text(json.dumps(plan.finalize_plan(raw)), encoding="utf-8")
    assert len(deploy_assets(data, plan=str(path), mode="link")["installed"]) == 1
    row["sources"].append(_link("count.csv", second))
    required = plan.finalize_plan(raw)
    path.write_text(json.dumps(required), encoding="utf-8")
    assert plan.prepare_store_plan(required, data / "assets")["status"] == plan.STATUS_MISMATCH
    assert plan.prepare_authored_plan(required, data / "assets")["needs_assets"] == ["items"]
    with pytest.raises(LibraryError) as existing:
        deploy_assets(data, plan=str(path), mode="link")
    assert existing.value.code == "asset_install_target_exists"
    repaired = deploy_assets(data, plan=str(path), mode="link", force=True)
    assert repaired["bytes_installed"] == len(first) + len(second)
    assert plan.prepare_store_plan(required, data / "assets")["status"] == plan.STATUS_READY


def test_url_aliases_and_link_alternatives_never_add_files_or_drop_pins(tmp_path, local_mirror):
    url, content, calls = local_mirror
    price = content["/price.csv"] = b"price\n9\n"
    area = b"area\neast\n"
    row = _entry("sales")
    row["sources"] = [_link("unused/price.csv", price), _link("missing/area.csv", area),
                      _link("existing/area.csv", area)]
    row["urls"] = [{"url": url + "/price.csv"}]
    (tmp_path / "existing").mkdir()
    existing = tmp_path / "existing/area.csv"
    existing.write_bytes(area)
    doc = plan.finalize_plan({"schema": "asset-plan/1", "source": {"type": "library"}, "entries": [row]})
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    dest = tmp_path / "download"
    got = fetch_assets(doc, dest)
    assert got["files_total"] == got["link_files"] == got["fetched"] == 1
    assert got["verified"] and calls == ["/price.csv"]
    data = tmp_path / "data"
    supply = deploy_assets(data, plan=str(path), fetched_dir=dest, mode="link")
    assert not supply["unverified"]
    folder = Path(supply["installed"][0]["path"])
    assert (folder / "area.csv").samefile(existing)
    assert (folder / "price.csv").samefile(dest / "sales/price.csv")
    assert plan.prepare_store_plan(doc, data / "assets")["status"] == plan.STATUS_READY
    for source in row["sources"][1:]:
        source.pop("sha256")
    missing = plan.finalize_plan({"schema": "asset-plan/1", "source": {"type": "library"}, "entries": [row]})
    path.write_text(json.dumps(missing), encoding="utf-8")
    second = deploy_assets(tmp_path / "new", plan=str(path), fetched_dir=dest, mode="link")
    assert second["unverified"] and calls == ["/price.csv"]
