"""The seed indexes must identify every source declaration without sidecar pages."""
from __future__ import annotations

import json
from pathlib import Path

from operonsi.assets.plan import operator_plan_path
from operonsi.packages import bundled_manifest
from operonsi.registry import package_manifest, scan_sources
from operonsi_sdk.declarations import verify_declaration

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "library/seed"


def test_reference_indexes_cover_catalog():
    descriptors = [d for package in bundled_manifest()["packages"] for d in package["descriptors"]]
    for kind in ("operator", "reader"):
        index = json.loads((SEED / f"{kind}_index.json").read_bytes())
        catalog = {d["id"]: d for d in descriptors if d["kind"] == kind}
        assert [entry["id"] for entry in index] == sorted(catalog)
        for entry in index:
            descriptor = catalog[entry["id"]]
            verify_declaration(descriptor)
            assert "documentation" not in descriptor and "status" not in entry
            for key in ("kind", "version", "title", "entry_point", "category"):
                assert entry[key] == descriptor.get(key), (entry["id"], key)
            assert entry["description"] == descriptor.get("description", "")
            module, _ = descriptor["entry_point"].split(":")
            assert entry["doc"] == module.replace(".", "/") + ".py"
            assert (SEED / entry["doc"]).is_file()
            if kind == "operator":
                path = operator_plan_path(SEED, entry["doc"])
                assert json.loads(path.read_bytes())["source"]["operator"] == entry["id"]


def test_seed_catalog_matches_all_static_source_declarations():
    # Compare declarations only. Historical asset plans are not installable selections.
    records, errors = scan_sources(SEED, require_plans=False)
    assert not errors
    shipped = bundled_manifest()
    assert package_manifest(records, shipped, SEED) == shipped
