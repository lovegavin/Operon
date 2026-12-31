"""Interrupted same-digest sources retain their own offsets per docs/protocol/asset-plan.md."""

import pytest

from operonsi.libraries import fetch_library_assets, fetch_status, verify_library_assets
from test_asset_install_cli import local_mirror
from test_library_supply_routes import _installed
from test_library_transfers import _serve
from test_selected_library_assets import FILES, NAME, VERSION


@pytest.mark.parametrize("retry", ["full", "selected"])
def test_interrupted_secondary_source_keeps_progress_across_selection(
        tmp_path, local_mirror, monkeypatch, retry, record_property):
    base, files, calls = local_mirror
    block = 1024 * 1024
    raw = b"row,value\n" + b"a,1\n" * (block * 3 // 4)
    offsets = []

    def download(handler):
        header = handler.headers.get("Range")
        start = int(header[6:-1]) if header else None
        offsets.append(start)
        _serve(handler, raw[start or 0:], start=start, total=len(raw), disconnect=len(offsets) <= 2)

    files.update({"/prices.csv": b"bad", "/totals.csv": download})
    for key in ("prices", "totals"):
        monkeypatch.setitem(FILES, key, raw)
    data, _, directory = _installed(tmp_path, base)
    folder = directory.with_name("interrupted")
    args = {"library": NAME, "version": VERSION, "dest": folder}
    partial = fetch_library_assets(data, **args)
    assert not partial["done"] and partial["failed"] == 2
    assert offsets == [None, block] and calls == ["/prices.csv", "/totals.csv", "/totals.csv"]
    status = fetch_status(data, **args)
    assert not status["files_done"] and status["files_failed"] == 2
    record_property("partial_bytes", status["bytes_done"])
    assert not (folder / "prices/prices.csv").exists() and not (folder / "totals/totals.csv").exists()
    calls.clear()
    result = fetch_library_assets(data, **args, only=["totals"] if retry == "selected" else None)
    assert result["verified"]
    record_property("retry_offset", offsets[-1])
    assert offsets[-1] == block * 2
    assert status["files_partial"] == 1 and status["bytes_done"] == block * 2
    if retry == "selected":
        assert calls == ["/totals.csv"]
        assert not (folder / "prices/prices.csv").exists()
        calls.clear()
        assert fetch_library_assets(data, **args)["verified"] and not calls
    assert verify_library_assets(data, **args)["verified"]
    assert (folder / "prices/prices.csv").read_bytes() == (folder / "totals/totals.csv").read_bytes() == raw
    assert not list(folder.rglob("*.part"))
