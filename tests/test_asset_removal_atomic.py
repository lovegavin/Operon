"""Single-file removal and interrupted publication, docs/protocol/asset-library.md."""

import errno
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from operonsi import root_modules
from operonsi.assets import blob_store


CONTENT = b"region,amount\nA,5\nB,4\n"
DIGEST = hashlib.sha256(CONTENT).hexdigest()


@pytest.fixture(params=["copy", "link"])
def library(tmp_path, request):
    data = tmp_path / "data"
    source = tmp_path / "原始表.csv"
    source.write_bytes(CONTENT)
    if request.param == "link":
        blob_store.link_asset(data, source, "text/csv", DIGEST, len(CONTENT))
    else:
        assert blob_store.add_asset(data, str(source))["sha256"] == DIGEST
        source.unlink()  # The installed copy can be the only one left.
    other = tmp_path / "other.csv"
    other.write_bytes(b"other\n")
    second = blob_store.add_asset(data, str(other))["sha256"]
    return data, source, data / "assets/blobs" / DIGEST, second, request.param


def _remove(data, **options):
    context = {"root": data.parent, "data": data, "account": "owner", "role": "owner"}
    return root_modules.handle({"module": "asset", "kind": "remove", "sha256": DIGEST, **options}, context)


def _check(library, retained):
    data, source, blob, second, mode = library

    def snapshot():
        # Windows rejects reads of the locked byte, including while another writer is waiting.
        return {p: (p.stat().st_mtime_ns, p.stat().st_size, None if p.name == ".assets.lock" else p.read_bytes())
                for p in (data / "assets").rglob("*") if p.is_file()}

    before = snapshot()
    for _ in range(2):
        rows = {row["sha256"]: row for row in blob_store.list_assets(data)}
        assert set(rows) == ({second, DIGEST} if retained else {second})
        assert all(row["blob_present"] for row in rows.values())
        assert blob_store.summary(data)["assets"] == blob_store.summary(data)["blobs"] == len(rows)
        assert blob_store.supply(data, {"sha256": second}, None) == 6
        if retained:
            target = io.BytesIO()
            assert blob_store.supply(data, {"sha256": DIGEST}, target) == len(CONTENT)
            assert target.getvalue() == CONTENT
        else:
            with pytest.raises(blob_store.BlobStoreError) as error:
                blob_store.supply(data, {"sha256": DIGEST}, None)
            assert error.value.code == "asset_not_found" and not blob.exists()
        if mode == "link":
            assert source.read_bytes() == CONTENT
            assert source.stat().st_nlink == 1 + int(retained)
            if retained:
                assert source.samefile(blob)
        else:
            assert not source.exists()
    assert before == snapshot()


@pytest.mark.parametrize("failure", ["space", "replace", "unlink"])
def test_failed_removal_keeps_the_installed_file_and_all_registrations(library, monkeypatch, failure):
    data, source, blob, second, mode = library
    path = data / "assets/store.json"
    before = path.read_bytes()
    replace, unlink = os.replace, os.unlink
    attempted = []

    def denied_replace(start, end, *args, **kwargs):
        if Path(end) == path:
            attempted.append("replace")
            raise PermissionError(errno.EACCES, "unavailable")
        return replace(start, end, *args, **kwargs)

    def no_space(*args, **kwargs):
        attempted.append("space")
        raise OSError(errno.ENOSPC, "full")

    def denied_unlink(name, *args, **kwargs):
        if Path(name) == blob:
            attempted.append("unlink")
            raise PermissionError(errno.EACCES, "file busy")
        return unlink(name, *args, **kwargs)

    with monkeypatch.context() as patch:
        if failure == "space":
            patch.setattr(os, "fsync", no_space)
        elif failure == "replace":
            patch.setattr(os, "replace", denied_replace)
        else:
            patch.setattr(os, "unlink", denied_unlink)
        result = _remove(data)
    assert failure in attempted and result["status"] == "failed"
    assert result["code"] == ("asset_disk_full" if failure == "space" else "asset_unavailable")
    assert str(data) not in str(result)
    assert path.read_bytes() == before and not list(path.parent.glob(".store.*.tmp"))
    _check(library, True)
    assert _remove(data)["removed_blob"]
    _check(library, False)


_PAUSE = """
from pathlib import Path
import sys, os, time
from operonsi.assets import blob_store
root, digest, phase = sys.argv[1:]
data = Path(root)
blob = data / "assets/blobs" / digest
replace, unlink = os.replace, os.unlink

def pause(point):
    if phase == point:
        (data.parent / "ready").touch()
        time.sleep(120)

def publishing(src, dst, *args, **kwargs):
    if Path(dst) == data / "assets/store.json":
        pause("before_publish")
    return replace(src, dst, *args, **kwargs)

def releasing(target, *args, **kwargs):
    if Path(target) != blob:
        return unlink(target, *args, **kwargs)
    pause("before_unlink")
    result = unlink(target, *args, **kwargs)
    pause("after_unlink")
    return result

os.replace, os.unlink = publishing, releasing
blob_store.remove_asset(data, digest)
pause("completed")
"""


@pytest.mark.parametrize("phase", ["before_publish", "before_unlink", "after_unlink", "completed"])
def test_termination_never_leaves_a_live_registration_pointing_at_removed_bytes(library, phase, record_property):
    data, source, blob, second, mode = library
    command = [sys.executable, "-B", "-c", _PAUSE, str(data), DIGEST, phase]
    env = {key: value for key, value in os.environ.items() if not key.startswith("OPERONSI_")}
    with subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1], env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) as child:
        try:
            end = time.monotonic() + 20
            while not (data.parent / "ready").exists():
                assert time.monotonic() < end and child.poll() is None
                time.sleep(.02)
        finally:
            if child.poll() is None:
                child.kill()
            assert child.wait(timeout=10) != 0
    retained = phase in ("before_publish", "before_unlink")
    _check(library, retained)
    if retained:
        assert _remove(data)["removed_blob"]
    else:
        assert _remove(data)["code"] == "asset_not_found"
    _check(library, False)
    if mode == "link":
        blob_store.link_asset(data, source, "text/csv", DIGEST, len(CONTENT))
    else:
        fresh = source.parent / "fresh.csv"
        fresh.write_bytes(CONTENT)
        blob_store.add_asset(data, str(fresh))
    _check(library, True)
    registry = json.loads((data / "assets/store.json").read_bytes())
    assert set(registry) == {"schema", "assets"} and len(registry["assets"]) == 2
    record_property("interrupted_" + mode + "_" + phase, json.dumps({
        "retained": retained, "sha256": DIGEST, "restored": True, "other": second}))


def test_unrelated_blob_missing_without_removal_is_still_detected(library):
    data, _, blob, second, _ = library
    blob.unlink()
    with pytest.raises(blob_store.BlobStoreError) as error:
        blob_store.supply(data, {"sha256": DIGEST}, None)
    assert error.value.code == "asset_store_corrupt"
    assert len(blob_store.list_assets(data)) == 2
    row = _remove(data)
    assert row["removed"] and not row["removed_blob"]
    _check(library, False)


@pytest.mark.parametrize("denied", [True, False])
def test_late_disk_failure_cannot_reverse_a_removal_or_lose_an_untouched_file(library, monkeypatch, denied):
    data, _, blob, _, _ = library
    publish = blob_store._write_atomic
    unlink = os.unlink
    attempts = []

    def stop_after_first(path, content):
        attempts.append(path)
        if len(attempts) > 1:
            raise OSError(errno.ENOSPC, "full")
        publish(path, content)

    def release(path, *args, **kwargs):
        if denied and Path(path) == blob:
            raise PermissionError(errno.EACCES, "busy")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", release)
        patch.setattr(blob_store, "_write_atomic", stop_after_first)
        result = _remove(data)
        assert result["status"] == ("failed" if denied else "succeeded")
        if denied:
            assert result["code"] == "asset_unavailable"
        else:
            assert result["removed_blob"]
        _check(library, denied)
        assert len(attempts) == 2
    fresh = data.parent / "another.txt"
    fresh.write_bytes(b"more")
    item = blob_store.add_asset(data, str(fresh))
    assert blob_store.remove_asset(data, item["sha256"])["removed"]
    _check(library, denied)
    assert set(json.loads((data / "assets/store.json").read_bytes())) == {"schema", "assets"}


def test_changed_file_is_retained_during_removal(library, monkeypatch):
    data, source, blob, _, mode = library
    publish = blob_store._write_atomic
    modified = False

    def exchange(path, content):
        nonlocal modified
        publish(path, content)
        if not modified:
            modified = True
            blob.rename(data.parent / "keep-original")
            blob.write_bytes(b"?" + CONTENT[1:])

    monkeypatch.setattr(blob_store, "_write_atomic", exchange)
    result = _remove(data, force=True)
    assert result["status"] == "failed" and result["code"] == "asset_store_corrupt"
    assert (data.parent / "keep-original").read_bytes() == CONTENT and blob.read_bytes() == b"?" + CONTENT[1:]
    if mode == "link":
        assert (data.parent / "keep-original").samefile(source)
    with pytest.raises(blob_store.BlobStoreError) as err:
        blob_store.supply(data, {"sha256": DIGEST}, None)
    assert err.value.code == "asset_store_corrupt"


def test_linking_after_a_removal_does_not_lose_the_reinstalled_file(library, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    data, _, blob, _, _ = library
    source = data.parent / "再安装.csv"
    source.write_bytes(CONTENT)
    entered, requested, released = Event(), Event(), Event()
    unlink = os.unlink

    def pause(path, *args, **kwargs):
        result = unlink(path, *args, **kwargs)
        if Path(path) == blob:
            entered.set()
            assert released.wait(10)
        return result

    def register():
        requested.set()
        blob_store.link_asset(data, source, "text/csv", DIGEST, len(CONTENT))

    monkeypatch.setattr(os, "unlink", pause)
    with ThreadPoolExecutor(max_workers=2) as pool:
        removing = pool.submit(_remove, data)
        try:
            assert entered.wait(5)
            _check(library, False)
            add = pool.submit(register)
            assert requested.wait(5)
            with pytest.raises(TimeoutError):
                add.result(timeout=.2)
        finally:
            released.set()
        assert removing.result(timeout=8)["removed_blob"]
        add.result(timeout=8)
    assert source.samefile(blob)
    assert blob_store.supply(data, {"sha256": DIGEST}, None) == len(CONTENT)
    assert len(blob_store.list_assets(data)) == 2


@pytest.mark.parametrize("invalid", ["not-a-digest", "c" * 64, None, []])
def test_invalid_removal_record_is_not_interpreted_as_an_empty_store(tmp_path, invalid):
    data = tmp_path / "data"
    source = tmp_path / "source.csv"
    source.write_bytes(CONTENT)
    blob_store.add_asset(data, str(source))
    path = data / "assets/store.json"
    bad = {**json.loads(path.read_bytes()), "_removing": invalid}
    path.write_text(json.dumps(bad), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(blob_store.BlobStoreError) as exc:
        blob_store.list_assets(data)
    assert exc.value.code == "asset_store_invalid"
    assert _remove(data, force=True)["code"] == "asset_store_invalid"
    assert source.read_bytes() == (data / "assets/blobs" / DIGEST).read_bytes() == CONTENT
    assert path.read_bytes() == before


def test_replaced_registry_is_not_overwritten_during_removal(library, monkeypatch):
    data, _, _, _, _ = library
    before = json.loads((data / "assets/store.json").read_bytes())
    revised = {**before, "label": "updated while saving"}
    original = blob_store._write_atomic
    invoked = []

    def parallel_change(path, content):
        invoked.append(path)
        original(path, content)
        if len(invoked) == 1:
            original(path, revised)

    monkeypatch.setattr(blob_store, "_write_atomic", parallel_change)
    reply = _remove(data)
    assert reply["status"] == "failed" and reply["code"] == "asset_store_invalid"
    assert json.loads((data / "assets/store.json").read_bytes()) == revised
    _check(library, True)


def test_replaced_blobs_folder_is_not_used_after_publication(library, monkeypatch):
    data, source, blob, second, mode = library
    original = blob_store._write_atomic
    replay = data / "assets/first"
    invoked = []

    def parallel_change(path, content):
        invoked.append(path)
        original(path, content)
        if len(invoked) == 1:
            blob.parent.rename(replay)
            blob.parent.mkdir()
            os.link(replay / DIGEST, blob)

    monkeypatch.setattr(blob_store, "_write_atomic", parallel_change)
    reply = _remove(data)
    assert reply["status"] == "failed" and reply["code"] == "asset_store_invalid"
    assert (replay / DIGEST).samefile(blob) and (replay / second).is_file()
    if mode == "link":
        assert source.samefile(blob)

@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing")
def test_open_reader_prevents_windows_removal_until_closed(library):
    data, _, blob, _, _ = library
    registry = data / "assets/store.json"
    before = registry.read_bytes()
    with blob.open("rb") as reader:
        denied = _remove(data)
        assert denied["status"] == "failed" and denied["code"] == "asset_unavailable"
        assert reader.read() == CONTENT and registry.read_bytes() == before
    _check(library, True)
    assert _remove(data)["removed_blob"]
    _check(library, False)
