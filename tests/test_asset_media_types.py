"""Cross-platform file type checks for docs/protocol/asset-library.md."""

import mimetypes

import pytest

from operonsi.assets import blob_store, resolver
from sales_library import FILES, _requirement


@pytest.mark.parametrize("suffix", ["csv", "CSV"])
def test_csv_import_and_workspace_checks_do_not_use_desktop_associations(tmp_path, monkeypatch, suffix):
    monkeypatch.setattr(mimetypes, "guess_type", lambda name: ("application/vnd.ms-excel", None))
    source = tmp_path / ("收据." + suffix)
    source.write_bytes(FILES["prices"])
    data = tmp_path / "data"
    selector = _requirement("prices")["selector"]
    result = blob_store.add_asset(data, str(source))
    assert result["media_type"] == "text/csv"
    assert blob_store.supply(data, selector, None) == len(FILES["prices"])
    assert resolver._selector_error("prices", selector, source) is None
    wrong = {**selector, "media_type": "application/vnd.ms-excel"}
    assert resolver._selector_error("prices", wrong, source) == "media_type_mismatch"
    with pytest.raises(blob_store.BlobStoreError) as failure:
        blob_store.supply(data, wrong, None)
    assert failure.value.code == "asset_mismatch"


def test_import_preserves_explicit_type_and_unknown_file_default(tmp_path):
    source = tmp_path / "data.operonsi_unknown_type"
    source.write_bytes(FILES["prices"])
    assert blob_store.add_asset(tmp_path / "one", str(source))["media_type"] == "application/octet-stream"
    explicit = blob_store.add_asset(tmp_path / "two", str(source), "text/csv")
    assert explicit["media_type"] == "text/csv"
