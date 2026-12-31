"""Final recheck of all selected files per docs/protocol/asset-library.md."""

import pytest

from operonsi.assets.fetch import fetch_assets
from operonsi.libraries import verify_library_assets
from test_asset_install_cli import local_mirror
from test_library_acquisition import _entry, _save
from test_library_transfers import _state


@pytest.mark.parametrize("change, failures", [("lost", 1), ("overwritten", 2), ("new-link", 1)])
def test_fetch_rechecks_reused_hardlinks_before_declaring_batch_complete(
        tmp_path, local_mirror, change, failures):
    mirror, files, calls = local_mirror
    first = b"row,count\nA,3\n"
    second = b"row,count\nB,4\n"
    files.update({"/a/first.csv": first, "/b/first.csv": first, "/second.csv": second})
    path, plan = _save(tmp_path, _entry("a", ("/a/first.csv", first), base=mirror),
                       _entry("b", ("/b/first.csv", first), base=mirror),
                       _entry("c", ("/second.csv", second), base=mirror))
    dest = tmp_path / "downloads"
    if change == "new-link":
        try:
            (tmp_path / "alias-check").symlink_to(path)
        except OSError:
            pytest.skip("File symlinks unavailable")
    assert fetch_assets(plan, dest, only=["a", "b"])["verified"]
    first_path = dest / "a/first.csv"
    second_path = dest / "b/first.csv"
    assert first_path.samefile(second_path)
    calls.clear()

    def edit(event):
        if event["event"] != "done":
            return
        if change == "overwritten":
            first_path.write_bytes(second)
        else:
            first_path.unlink()
            if change == "new-link":
                first_path.symlink_to(second_path)

    result = fetch_assets(plan, dest, on_progress=edit)
    assert calls == ["/second.csv"]
    assert not result["done"] and not result["verified"] and result["failed"] == failures
    state = _state(dest)
    assert sum(row["status"] == "failed" for row in state.values()) == failures
    assert state[first_path.as_posix()]["status"] == "failed"
    if change == "new-link":
        assert first_path.is_symlink()
        first_path.unlink()
    assert fetch_assets(plan, dest)["verified"]
    assert verify_library_assets(tmp_path, plan=str(path), dest=dest)["verified"]
    assert first_path.read_bytes() == second_path.read_bytes() == first
