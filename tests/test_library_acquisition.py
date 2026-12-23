"""Full-library file sets, real transfers and links per docs/protocol/asset-plan.md."""

import hashlib
import json
from pathlib import Path

import pytest

from operon.assets.install import load_cached_plan
from operon.assets.plan import build_library_plan, finalize_plan, prepare_store_plan
from operon.libraries import LibraryError, deploy_assets, verify_library_assets


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _entry(name, *sources, base="https://example.invalid"):
    return {"id": name, "platform": "any", "kind": "resource", "version": "1", "unpack": "none",
            "sources": [{"kind": "https", "url": base + url, "size": len(raw), "sha256": _sha(raw)}
                        for url, raw in sources]}


def _save(folder, *entries):
    plan = finalize_plan({"schema": "asset-plan/1", "source": {"type": "library", "name": "summary"},
                          "entries": list(entries)})
    path = folder / "original.json"
    path.write_text(json.dumps(plan))
    return path, plan


def test_union_retains_all_mirror_urls_and_required_files(tmp_path):
    for name in ("alpha", "beta"):
        entry = _entry("shared", ("/" + name + "/rates.csv", b"usd"), ("/fixed.csv", b"cny"))
        doc = finalize_plan({"schema": "asset-plan/1", "source": {"type": "operator", "operator": name},
                             "entries": [entry]})
        (tmp_path / (name + ".asset-plan.json")).write_text(json.dumps(doc))
    plan = build_library_plan(tmp_path)
    assert plan["operators"] == {"alpha": ["shared@any@1"], "beta": ["shared@any@1"]}
    entry, = plan["entries"]
    assert len(entry["sources"]) == 3 and len({s["url"] for s in entry["sources"]}) == 3


def _prepare(tmp_path):
    path, plan = _save(tmp_path, _entry("one", ("/items.csv", b"book")),
                       _entry("two", ("/prices.csv", b"9.90"), ("/us/prices.csv", b"9.90"), ("/tax.csv", b"00")))
    folder = tmp_path / "fetched"
    for rel, payload in (("one/items.csv", b"book"), ("two/prices.csv", b"9.90"), ("two/tax.csv", b"00")):
        target = folder / rel
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(payload)
    return path, plan, folder


@pytest.mark.parametrize("rel", ["one/items.csv", "two/tax.csv"])
@pytest.mark.parametrize("defect", ["missing", "same-size", "short"])
def test_incomplete_fetched_dir_rejects_the_entire_selection_before_install(tmp_path, rel, defect):
    path, original, folder = _prepare(tmp_path)
    root = tmp_path / "root"
    target = folder / rel
    if defect == "missing":
        target.unlink()
    else:
        target.write_bytes(b"!" * (target.stat().st_size if defect == "same-size" else 1))
    for dry in (True, False):
        with pytest.raises(LibraryError) as exc:
            deploy_assets(root, plan=str(path), fetched_dir=folder, dry_run=dry)
        assert exc.value.code in {"asset_source_missing", "asset_signature_invalid", "asset_size_mismatch"}
        assert not (root / "assets").exists()
        assert json.loads(path.read_bytes()) == original


def test_fetched_dir_preserves_plan_identity_and_rechecks_bytes(tmp_path):
    path, original, folder = _prepare(tmp_path)
    root = tmp_path / "root"
    result = deploy_assets(root, plan=str(path), fetched_dir=folder, mode="link")
    assert result["plan_id"] == original["plan_id"] and result["network_downloads"] == 0
    assert len(result["installed"]) == 2 and not result["skipped"] and not result["unverified"]
    assert result["bytes_installed"] == 10
    store = root / "assets"
    assert load_cached_plan(store, original["plan_id"]) == original
    assert prepare_store_plan(original, store)["status"] == "plan_ready"
    for item in result["installed"]:
        target = Path(item["path"])
        for file in (folder / item["id"]).iterdir():
            assert (target / file.name if target.is_dir() else target).samefile(file)
    again = deploy_assets(root, plan=str(path), fetched_dir=folder, mode="link")
    assert len(again["skipped"]) == 2 and not again["installed"]
    (folder / "two/tax.csv").write_bytes(b"xx")
    assert prepare_store_plan(original, store)["status"] != "plan_ready"


def test_file_level_verify_uses_pin_on_entry_and_reports_unchecked(tmp_path):
    entry = _entry("rows", ("/items.csv", b"sale"))
    entry["sha256"] = entry["sources"][0].pop("sha256")
    path, _ = _save(tmp_path, entry)
    root = tmp_path / "root"
    target = root / "asset-files/rows/items.csv"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"sail")
    result = verify_library_assets(root, plan=str(path))
    assert result["counts"]["digest_mismatch"] == 1 and not result["verified"]
    target.write_bytes(b"sale")
    assert not verify_library_assets(root, plan=str(path), digest_limit=0)["verified"]
    assert verify_library_assets(root, plan=str(path))["verified"]
