"""Installation and index failures under docs/protocol/asset-library.md."""

from concurrent.futures import ThreadPoolExecutor
import errno
import hashlib
import os
from pathlib import Path
from threading import Barrier

import pytest

from operonsi.assets.errors import AssetError
from operonsi.assets.install import install_plan
from operonsi.assets.materialize import materialize
from operonsi.assets.plan import finalize_plan, prepare_store_plan
from operonsi.assets.store import AssetStore


def _entry(name, payload, platform="any"):
    return {"kind": "resource", "id": name, "version": "1", "platform": platform, "unpack": "none",
            "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}


def _plan(base, name, content, *, files=False):
    entry = _entry(name, content)
    payloads = [content, b"side"] if files else [content]
    sources = []
    for i, payload in enumerate(payloads):
        file = base / f"rows-{i}.csv"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(payload)
        sources.append({"kind": "local", "path": str(file), "size": len(payload),
                        "sha256": hashlib.sha256(payload).hexdigest()})
    if files:
        entry.pop("sha256")
        entry["size"] = sum(map(len, payloads))
    return finalize_plan({"schema": "asset-plan", "source": {"type": "library", "name": "demo"},
                          "entries": [{**entry, "sources": sources}]})


def _interrupt_index(monkeypatch, store):
    replace = os.replace

    def replace_except_index(source, target):
        if Path(target).name == store.index.path.name:
            raise OSError(errno.ENOSPC, "index write interrupted")
        return replace(source, target)

    monkeypatch.setattr(os, "replace", replace_except_index)


@pytest.mark.parametrize("layout", ["single", "multiple", "materialized"])
@pytest.mark.parametrize("replace", [True, False], ids=["replacement", "first"])
def test_index_failure_never_publishes_new_bytes(tmp_path, monkeypatch, layout, replace):
    store = AssetStore(tmp_path / "library")
    old = _plan(tmp_path / "before", "sheet", b"old", files=layout == "multiple")
    new = _plan(tmp_path / "after", "sheet", b"new", files=layout == "multiple")
    target = store.entry_path(new["entries"][0])

    def install(doc):
        if layout == "materialized":
            entry, = doc["entries"]
            materialize(entry, entry["sources"][0]["path"], store, index=store.index, force=True)
        else:
            install_plan(doc, store.root, mode="copy", file_set=layout == "multiple", force=True)

    if replace:
        install(old)
        before = store.index.path.read_bytes()
        initial = target.stat().st_mode
    with monkeypatch.context() as patch:
        _interrupt_index(patch, store)
        with pytest.raises(AssetError):
            install(new)
    if replace:
        assert store.index.path.read_bytes() == before and target.stat().st_mode == initial
        assert prepare_store_plan(old, store.root)["status"] == "plan_ready"
    else:
        assert not target.exists() and not store.index.path.exists()
    assert not list(store.root.rglob("*.tmp"))
    install(new)
    assert prepare_store_plan(new, store.root)["status"] == "plan_ready"


def test_touch_release_and_install_keep_all_references(tmp_path):
    store = AssetStore(tmp_path / "assets")
    document = _plan(tmp_path, "shared", b"rows")
    install_plan(document, store.root, mode="copy")
    sha = document["entries"][0]["sha256"]
    start = Barrier(10)

    def update(i):
        start.wait(timeout=15)
        if i == 9:
            install_plan(document, store.root, mode="copy", force=True)
        else:
            store.index.touch(sha, str(i))
            if i % 2:
                assert store.index.release(sha, str(i))

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(update, range(10)))
    assert set(store.lookup(sha)["references"]) == {"0", "2", "4", "6", "8"}
    assert prepare_store_plan(document, store.root)["status"] == "plan_ready"


def test_gc_rolls_back_all_platform_directories_on_index_failure(tmp_path, monkeypatch):
    store = AssetStore(tmp_path / "library")
    payload = b"rows"
    archive = tmp_path / "data.csv"
    archive.write_bytes(payload)
    entries = [_entry("rows", payload, p) for p in ("linux-x64", "win-x64", "any")]
    targets = [materialize(entry, archive, store, index=store.index) for entry in entries]
    sha = entries[0]["sha256"]
    store.index.touch(sha, "chart")
    assert len(store.gc(keep_recent=0)["kept"]) == 3
    assert store.index.release(sha, "chart")
    before = store.index.path.read_bytes()
    saved = [p.stat().st_mode for p in targets]
    with monkeypatch.context() as patch:
        _interrupt_index(patch, store)
        with pytest.raises(OSError):
            store.gc(keep_recent=0)
    assert store.index.path.read_bytes() == before
    assert [p.stat().st_mode for p in targets] == saved
    assert all((p / "rows-1.bin").read_bytes() == payload for p in targets)
    assert len(store.gc(keep_recent=0)["removed"]) == 3
    assert not store.load_index()["entries"] and not any(p.exists() for p in targets)


def test_equal_digests_share_references_and_reject_unrelated_replacement(tmp_path):
    store = AssetStore(tmp_path / "library")
    old = _plan(tmp_path / "A", "x", b"alpha")
    updated = _plan(tmp_path / "B", "x", b"bravo")
    same = _plan(tmp_path / "C", "y", b"alpha")
    sha = old["entries"][0]["sha256"]
    install_plan(old, store.root, mode="copy")
    store.index.touch(sha, "report")
    install_plan(same, store.root, mode="copy")
    with pytest.raises(AssetError, match="asset_in_use"):
        store.index.remove("resource:x:1:any")
    with pytest.raises(AssetError, match="asset_in_use"):
        install_plan(updated, store.root, mode="copy", force=True)
    assert prepare_store_plan(old, store.root)["status"] == "plan_ready"
    assert all(row["references"] == ["report"] for row in store.load_index()["entries"].values())
    assert store.index.release(sha, "report")
    install_plan(updated, store.root, mode="copy", force=True)
    assert prepare_store_plan(updated, store.root)["status"] == "plan_ready"


def test_ambiguous_directory_names_do_not_replace_another_selector(tmp_path):
    store = AssetStore(tmp_path / "store")
    first = _plan(tmp_path / "A", "table-data", b"first")
    second = _plan(tmp_path / "B", "table", b"other")
    second["entries"][0]["version"] = "data-1"
    second = finalize_plan(second)
    install_plan(first, store.root, mode="copy")
    with pytest.raises(AssetError, match="asset_install_target_exists"):
        install_plan(second, store.root, mode="copy", force=True)
    assert prepare_store_plan(first, store.root)["status"] == "plan_ready"
    assert prepare_store_plan(second, store.root)["status"] != "plan_ready"
    assert len(store.load_index()["entries"]) == 1


@pytest.mark.parametrize("component", ["resources", "resources/win-x64"])
def test_platform_directory_does_not_follow_links(tmp_path, component):
    store = AssetStore(tmp_path / "store")
    target = tmp_path / "other"
    target.mkdir()
    link = store.root / component
    link.parent.mkdir(parents=True)
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(AssetError, match="asset_link_escape"):
        store.entry_path(_entry("item", b"x", "win-x64"))
    assert not list(target.iterdir())


def test_parallel_first_installs_have_distinct_verified_platforms(tmp_path):
    for round_id in range(8):
        base = tmp_path / str(round_id)
        store = AssetStore(base / "assets")
        start = Barrier(4)

        def publish(platform):
            doc = _plan(base / platform, "table", platform.encode())
            doc["entries"][0]["platform"] = platform
            doc = finalize_plan(doc)
            start.wait(timeout=15)
            install_plan(doc, store.root, mode="copy")
            return doc

        with ThreadPoolExecutor(max_workers=4) as pool:
            plans = list(pool.map(publish, ["win-x64", "linux-x64", "darwin-arm64", "any"]))
        assert len(store.load_index()["entries"]) == 4
        assert all(prepare_store_plan(p, store.root)["status"] == "plan_ready" for p in plans)


@pytest.mark.parametrize("alias", ["unrelated-key", "shared-path", "same-identity"])
def test_collection_skips_inconsistent_ownership(tmp_path, alias):
    store = AssetStore(tmp_path / "library")
    archive = tmp_path / "data.csv"
    archive.write_bytes(b"rows")
    entry = _entry("data-file", b"rows")
    path = materialize(entry, archive, store, index=store.index)
    document = store.load_index()
    rows = document["entries"]
    key, = rows
    record = rows[key]
    if alias == "unrelated-key":
        rows["resource:other:1:any"] = rows.pop(key)
    elif alias == "shared-path":
        rows["resource:data:file-1:any"] = dict(record, id="data", version="file-1", references=["held"])
    else:
        rows["resource:alias:1:any"] = dict(record, references=[])
        record["references"] = ["held"]
    store.save_index(document)
    before = store.index.path.read_bytes()
    result = store.gc(keep_recent=0)
    assert not result["removed"] and len(result["skipped"]) == 1
    assert (path / "data-file-1.bin").read_bytes() == b"rows"
    assert store.index.path.read_bytes() == before


@pytest.mark.parametrize("platform", ["win-x64", "darwin-arm64", "linux-x64"])
def test_platform_directory_is_never_a_replacement_target(tmp_path, platform):
    store = AssetStore(tmp_path / "store")
    doc = _plan(tmp_path / "original", "table", b"ok")
    doc["entries"][0]["platform"] = platform
    doc = finalize_plan(doc)
    install_plan(doc, store.root, mode="copy")
    name, version = platform.split("-")
    shadow = _plan(tmp_path / "conflict", name, b"other")
    shadow["entries"][0]["version"] = version
    shadow = finalize_plan(shadow)
    install_plan(shadow, store.root, mode="copy", force=True)
    assert prepare_store_plan(doc, store.root)["status"] == "plan_ready"
    assert prepare_store_plan(shadow, store.root)["status"] == "plan_ready"
    assert len(store.load_index()["entries"]) == 2
    assert len(store.gc(keep_recent=0, protected_keys=[f"resource:table:1:{platform}"])["removed"]) == 1
    assert prepare_store_plan(doc, store.root)["status"] == "plan_ready"


@pytest.mark.parametrize("mode", ["copy", "hardlink"])
def test_collect_installed_regular_file_keeps_original(tmp_path, monkeypatch, mode):
    store = AssetStore(tmp_path / "store")
    doc = _plan(tmp_path / "source", "table", b"rows")
    source = Path(doc["entries"][0]["sources"][0]["path"])
    initial = source.stat().st_mode
    if mode == "hardlink":
        def no_symlinks(*args, **kwargs):
            raise OSError("use hardlinks")

        monkeypatch.setattr(os, "symlink", no_symlinks)
    placed, = install_plan(doc, store.root, mode="copy" if mode == "copy" else "link")["installed"]
    assert placed["mode"] == mode
    target = Path(placed["path"])
    with monkeypatch.context() as patch:
        _interrupt_index(patch, store)
        with pytest.raises(OSError):
            store.gc(keep_recent=0)
    assert target.read_bytes() == b"rows"
    assert len(store.gc(keep_recent=0)["removed"]) == 1
    assert not target.exists() and not store.load_index()["entries"]
    assert source.read_bytes() == b"rows" and source.stat().st_mode == initial
