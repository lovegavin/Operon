from __future__ import annotations

from pathlib import Path

from operonsi import root_modules
from operonsi.assets.index import AssetIndex


def _ctx(tmp_path):
    return {"root": tmp_path, "data": tmp_path / "data", "account": "owner", "role": "owner"}


def test_asset_status_and_list_include_materialized_index_records(tmp_path):
    data = tmp_path / "data"
    index = AssetIndex(data / "assets")
    record = index.register(
        {"kind": "resource", "id": "vina", "version": "1", "platform": "any",
         "sha256": "a" * 64, "size": 123},
        data / "assets" / "resources" / "vina-1",
        "b" * 64,
        {"mode": "copy"},
    )
    status = root_modules.handle({"module": "asset", "kind": "status"}, _ctx(tmp_path))
    assert status["status"] == "succeeded", status
    assert status["store_assets"] == 0
    assert status["materialized"] == 1
    assert status["materialized_bytes"] == 123
    listed = root_modules.handle({"module": "asset", "kind": "list"}, _ctx(tmp_path))
    assert listed["status"] == "succeeded", listed
    assert listed["materialized"] == [dict(record, key="resource:vina:1:any")]
