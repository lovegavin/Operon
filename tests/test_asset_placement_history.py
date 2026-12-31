"""Verify storage independence and immutable old files under docs/protocol/{asset-plan,capsule}.md."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from operonsi.assets import AssetError, blob_store, fetch, inspection, plan, saved
from operonsi.assets.sources import supply_files
from operonsi.capsules import exchange, frozen
from operonsi.libraries import deploy_assets
from runtime_assets import install, select_links, stage_runtime
from scripts.build_operator_runtime import SHA256, SIZE
from test_asset_file_selection import SOURCE
from test_asset_install_cli import _http_entry, _plan, local_mirror
from test_compute_asset_requests import _build
from test_frozen import canonical, digest, repack
from test_frozen_asset_plan import FILE, _resolve, _sales, actors


def _historical(body):
    old = deepcopy(body)
    for entry in old["entries"]:
        assert "placement" not in entry
        entry["placement"] = "assets/blobs/" + entry["sha256"]
    return old


def test_local_store_owns_links_for_both_frozen_layouts(actors, tmp_path, monkeypatch, record_property):
    accounts, user, admin, ws = actors
    access = saved.PlanAccess(accounts, user, saved.local_identity(tmp_path, ws.data))
    current = _build(ws)
    original = exchange.unpack(exchange.decode(ws.export_capsule(current)["files"][exchange.NAME]["content"]))
    files = json.loads(original)["files"]
    body = json.loads(files[FILE])
    old = repack({**files, FILE: canonical(_historical(body))})
    prior = old["capsule_id"]
    assert prior != current
    serialized = canonical(old)
    assert ws.inspect_capsule(exchange.pack(serialized.encode()))["capsule_id"] == prior
    ws.import_capsule(exchange.pack(serialized.encode()), prior)
    path = ws.capsules / prior / "plan.json"
    before = path.read_bytes()
    assert before == serialized.encode()
    runtime, item = body["entries"]
    runtime_file, requirement = body["source"]["files"]
    assert runtime["sha256"] == runtime_file["selector"]["sha256"] == SHA256
    assert item["id"] == requirement["id"] == "m49_regions"
    sha = item["sha256"]
    source = ws.data / "workspaces/admin/历史素材/自选.csv"
    source.parent.mkdir(parents=True)
    source.write_bytes(SOURCE.read_bytes())
    staged = stage_runtime(source.parents[1])
    assert source.name != requirement["mount"]

    # This test library uses another internal filename for the same digest.
    previous = blob_store._blob_path(ws.data, sha)
    target = previous.with_name("verified-" + sha)
    monkeypatch.setattr(blob_store, "_blob_path", lambda data, key: Path(data) / "assets/blobs" / ("verified-" + key))
    receipts = []
    for cap in (prior, current):
        resolved = _resolve(tmp_path, cap, save=True)
        doc = resolved["plan"]
        assert not resolved["local_edits"]
        assert ("placement" in doc["entries"][0]) == (cap == prior)
        assert doc["source"]["files"] == [runtime_file, requirement]
        assert resolved["frozen_asset_plan"]["sha256"] == digest(resolved["frozen_asset_plan"]["content"])
        saved_path = Path(resolved["plan_path"])
        material = saved_path.read_bytes()
        forbidden = deepcopy(doc)
        if cap == prior:
            for entry in forbidden["entries"]:
                del entry["placement"]
        else:
            forbidden = _historical(doc)
        with pytest.raises(AssetError):
            saved.save_plan(ws.data, forbidden, access)
        with pytest.raises(AssetError, match="asset_plan_changed"):
            saved.import_plan(ws.data, plan.finalize_plan(forbidden), access)
        assert saved_path.read_bytes() == material
        edited = select_links(doc)
        edited["entries"][1]["sources"][0]["path"] = "历史素材/自选.csv"
        edited = saved.save_plan(ws.data, edited, access)
        edited_bytes = saved_path.read_bytes()
        assert edited["plan_id"] == doc["plan_id"] and edited["content_sha256"] != doc["plan_id"]
        assert _resolve(tmp_path, cap, save=True)["plan"] == edited
        approval = inspection.reference(edited)
        supply = deploy_assets(ws.data, plan=str(saved_path), account=admin, expected_plan=approval)
        assert all("placement" not in row for row in supply["entries"])
        assert target.samefile(source) and not previous.exists()
        assert supply["network_downloads"] == 0
        assert blob_store._blob_path(ws.data, SHA256).samefile(staged)
        assert supply["bytes_installed" if cap == prior else "bytes_skipped"] == source.stat().st_size + SIZE
        assert inspection.verify(ws.data, **approval, authorize=lambda: access)["verified_count"] == 2
        assert saved_path.read_bytes() == edited_bytes
        record = ws.run(cap)
        assert record["status"] == "succeeded" and len(record["steps"]) == 3
        receipts.append(dict(capsule=cap, historical=cap == prior, plan_ref=approval, run=record["run_id"],
                             result_sha256=record["result_sha256"], installed=supply["bytes_installed"]))
    assert receipts[0]["result_sha256"] == receipts[1]["result_sha256"]
    assert path.read_bytes() == before
    assert ws.export_capsule(prior)["files"][exchange.NAME] == exchange.attachment(serialized.encode())
    assert ws.export_capsule(current)["files"][exchange.NAME] == exchange.attachment(original)
    assert len(blob_store.list_assets(ws.data)) == 2 and not list((ws.base / "cache").iterdir())
    record_property("storage_independence", json.dumps(dict(acceptance=False, receipts=receipts,
                    reused_verified_asset=sha, original_bytes_retained=True, library_chose_path=True)))


def test_only_exact_historical_values_survive_repacking(actors, tmp_path):
    _, _, _, ws = actors
    files = json.loads(_sales(tmp_path, ws).read_bytes())["files"]
    body = _historical(json.loads(files[FILE]))
    bundle = repack({**files, FILE: canonical(body)})
    frozen.verify(bundle)
    original = plan.finalize_plan({**body, "capsule_id": bundle["capsule_id"]})
    assert plan.validate_plan(original) == original
    fixed = body["entries"][0]["placement"]
    for wrong in (None, 0, {}, [], fixed.upper(), fixed + "/", fixed + "/../other", "/tmp/example",
                  "C:/another/location", body["entries"][1]["placement"]):
        document = deepcopy(body)
        document["entries"][0]["placement"] = wrong
        bad = repack({**files, FILE: canonical(document)})
        with pytest.raises(ValueError):
            frozen.verify(bad)
        with pytest.raises(AssetError):
            plan.finalize_plan({**document, "capsule_id": bad["capsule_id"]})
    partial = deepcopy(body)
    del partial["entries"][1]["placement"]
    bad = repack({**files, FILE: canonical(partial)})
    with pytest.raises(ValueError):
        frozen.verify(bad)
    with pytest.raises(AssetError):
        plan.finalize_plan({**partial, "capsule_id": bad["capsule_id"]})
    assert not (ws.data / "assets/store.json").exists()


def test_original_download_does_not_apply_historical_locations(actors, tmp_path, local_mirror):
    _, _, admin, ws = actors
    base, files, calls = local_mirror
    files["/download.csv"] = SOURCE.read_bytes()
    attachment = ws.export_capsule(_build(ws))["files"][exchange.NAME]
    current = json.loads(exchange.unpack(exchange.decode(attachment["content"])))["files"]
    body = _historical(json.loads(current[FILE]))
    assert body["entries"][1]["id"] == "m49_regions"
    body["entries"][1]["sources"] = [{"kind": "https", "url": base + "/download.csv"}]
    install(ws.data)
    old = repack({**current, FILE: canonical(body)})
    capsule = old["capsule_id"]
    ws.import_capsule(exchange.pack(canonical(old).encode()), capsule)
    selected = _resolve(tmp_path, capsule, save=True)
    approval = inspection.reference(selected["plan"])
    options = dict(account=admin, expected_plan=approval, plan=selected["plan_path"])
    assert deploy_assets(ws.data, **options, dry_run=True)["network_downloads"] == 1 and not calls
    result = deploy_assets(ws.data, **options)
    assert calls == ["/download.csv"] and [row["mode"] for row in result["installed"]] == ["download"]
    assert all("placement" not in row for row in result["entries"] + result["installed"])
    assert not deploy_assets(ws.data, **options)["installed"] and calls == ["/download.csv"]
    assert ws.run(capsule)["status"] == "succeeded"
    assert ws.export_capsule(capsule)["files"][exchange.NAME] == exchange.attachment(canonical(old).encode())


@pytest.mark.parametrize("field", ["placement", "python_runtime"])
@pytest.mark.parametrize("where", ["plan", "source", "entry", "origin", "artifact"])
def test_plan_cannot_request_storage_or_runtime(tmp_path, where, field):
    document = _plan([_http_entry()])
    entry, = document["entries"]
    if where == "origin":
        document["origin"] = plan.plan_origin(document)
    target = {"plan": document, "source": document["source"], "entry": entry,
              "origin": document.get("origin"), "artifact": entry["sources"][0]}[where]
    target[field] = "assets/blobs/" + entry["sha256"] if field == "placement" else "3.12"
    with pytest.raises(AssetError):
        plan.finalize_plan(document)
    with pytest.raises(AssetError):
        fetch.fetch_assets(document, tmp_path / "pending", dry_run=True)
    assert not (tmp_path / "pending").exists()


def test_one_file_declaration_keeps_mirrors_and_other_plans_keep_all_files():
    entry = {"id": "counts", "kind": "resource", "platform": "any", "unpack": "none",
             "version": "a" * 64, "sha256": "a" * 64, "sources": [
                 {"kind": "https", "url": "https://example.invalid/first.csv"},
                 {"kind": "https", "url": "https://example.invalid/second.csv"},
                 {"kind": "local", "mode": "hardlink", "path": "other.csv"}]}
    downloads, links = supply_files(entry, single_file=True)
    assert not links and len(downloads) == 1 and downloads[0]["sha256"] == entry["sha256"]
    assert downloads[0]["mirrors"] == [entry["sources"][1]["url"]]
    downloads, links = supply_files(entry)
    assert len(downloads) == 2 and len(links) == 1
