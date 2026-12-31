"""Check exact file sizes before publishing or reusing assets, per docs/protocol/asset-library.md."""

import json

import pytest

from operonsi.assets import AssetError, plan
from operonsi.assets.download import Downloader
from operonsi.assets.install import install_plan
from operonsi.assets.materialize import materialize
from operonsi.assets.store import AssetStore
from test_assets_download import FakeResponse
from test_library_acquisition import _sha


def _entry(raw=b"abc"):
    return {"id": "data", "version": "1", "kind": "resource", "platform": "any", "unpack": "none",
            "sha256": _sha(raw), "sources": [{"kind": "local", "path": "items.csv"}]}


def _document(entry):
    return plan.finalize_plan({"schema": plan.SCHEMA_ID, "source": {"type": "operator", "operator": "a"},
                               "entries": [entry]})


def test_plan_distinguishes_zero_from_digest_only_and_preserves_old_placeholders(tmp_path):
    entry = _entry()
    unknown = plan.build_operator_plan("a", [entry])
    zero = plan.build_operator_plan("a", [{**entry, "size": 0}])
    assert unknown["plan_id"] != zero["plan_id"]
    assert "size" not in unknown["entries"][0] and zero["entries"][0]["size"] == 0
    assert zero["bytes_total"] == unknown["bytes_total"] == 0
    entry.pop("sha256")
    unpinned = plan.build_operator_plan("a", [entry])
    assert unpinned["entries"][0]["sha256"] is None and unpinned["entries"][0]["size"] == 0
    (tmp_path / "items.csv").write_bytes(b"abc")
    for name, doc in (("unknown", unknown), ("compat", unpinned)):
        assert install_plan(doc, tmp_path / name, base_dir=tmp_path)["installed"][0]["size"] == 3


@pytest.mark.parametrize("first", [False, True])
def test_merge_unknown_placeholder_with_precise_entry_in_either_order(tmp_path, first):
    known = {**_entry(), "size": 3}
    unknown = _entry()
    unknown.pop("sha256")
    for name, entry in zip(("a", "b"), (known, unknown) if first else (unknown, known)):
        (tmp_path / (name + ".asset-plan.json")).write_text(json.dumps(plan.build_operator_plan(name, [entry])))
    entry, = plan.build_library_plan(tmp_path)["entries"]
    assert entry["size"] == 3 and entry["sha256"] == _sha(b"abc")


@pytest.mark.parametrize("location", ["entry", "source", "url"])
def test_plan_rejects_boolean_size(location):
    entry = _entry()
    if location == "entry":
        entry["size"] = False
    elif location == "source":
        entry["sources"][0]["size"] = False
    else:
        entry["urls"] = [{"url": "https://example.invalid/items.csv", "size": False}]
    with pytest.raises(AssetError):
        plan.build_operator_plan("a", [entry])


@pytest.mark.parametrize("raw", [b"abc", b""])
@pytest.mark.parametrize("resume", [True, False])
def test_stream_checks_zero_before_publish(tmp_path, raw, resume):
    calls = []

    def open_payload(url, headers=None):
        calls.append(url)
        return FakeResponse(raw)

    target = tmp_path / "download"
    target.write_bytes(b"previous")
    downloader = Downloader(opener=open_payload)
    url = "https://example.invalid/items.csv"
    entry = {**_entry(raw), "size": 0}
    if raw:
        with pytest.raises(AssetError, match="asset_quota_exceeded"):
            downloader.download(entry, target, url=url, resume=resume)
        assert target.read_bytes() == b"previous"
    else:
        assert downloader.download(entry, target, url=url, resume=resume).read_bytes() == b""
    assert calls == [url]
    assert not (tmp_path / "download.part").exists()


def test_materialize_does_not_publish_a_nonempty_file_with_zero_length(tmp_path):
    entry = {**_entry(), "size": 0}
    archive = tmp_path / "items.csv"
    archive.write_bytes(b"abc")
    store = AssetStore(tmp_path / "store")
    with pytest.raises(AssetError, match="asset_signature_invalid"):
        materialize(entry, archive, store)
    assert not store.entry_path(entry).exists()


@pytest.mark.parametrize("pin", ["entry", "source", "source-only", "bare", "legacy-source"])
@pytest.mark.parametrize("existing", [False, True])
def test_link_and_reuse_check_every_exact_zero(tmp_path, pin, existing):
    entry = _entry()
    (tmp_path / "items.csv").write_bytes(b"abc")
    store = AssetStore(tmp_path / "store")
    if existing:
        assert install_plan(_document(entry), store.root, base_dir=tmp_path)["installed"]
    if pin in ("source-only", "bare"):
        entry.pop("sha256")
    if pin == "legacy-source":
        entry.update(sha256=None, size=0)
    if pin in ("source", "source-only", "legacy-source"):
        entry["sources"][0]["size"] = 0
    else:
        entry["size"] = 0
    doc = _document(entry)
    with pytest.raises(AssetError) as failure:
        install_plan(doc, store.root, base_dir=tmp_path)
    assert failure.value.code == ("asset_install_target_exists" if existing else "asset_signature_invalid")
    assert store.entry_path(entry).exists() is existing
    assert plan.prepare_store_plan(doc, store.root)["status"] != "plan_ready"


@pytest.mark.parametrize("pin", ["entry", "source"])
@pytest.mark.parametrize("fetched", [False, True])
def test_multi_file_length_checks_include_zero(tmp_path, pin, fetched):
    entry = _entry()
    entry.pop("sha256")
    entry["sources"].append({"kind": "local", "path": "other.csv"})
    for source in entry["sources"]:
        (tmp_path / source["path"]).write_bytes(b"abc")
        source["sha256"] = _sha(b"abc")
    (entry if pin == "entry" else entry["sources"][0])["size"] = 0
    with pytest.raises(AssetError) as exc:
        install_plan(_document(entry), tmp_path / "store", base_dir=tmp_path, file_set=True,
                     fetched_dir=tmp_path if fetched else None)
    assert exc.value.code in ("asset_size_mismatch", "asset_signature_invalid")
    assert not AssetStore(tmp_path / "store").entry_path(entry).exists()
