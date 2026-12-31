"""Exercise cold acquisition on exact wheel bytes per docs/protocol/asset-library.md."""

from hashlib import sha256
import os
from pathlib import Path

import pytest

from operonsi.capsules.validation import canonical
from scripts.build_operator_runtime import FILENAME, SHA256
from scripts.verify_operator_assets import _installation, exercise, inventory, probe_sources
from test_packaged_scientific_replay import _packages, _release_sums, _write


@pytest.mark.skipif(not os.getenv("OPERONSI_COLD_ASSETS_OUT"), reason="Requires a pinned delivery")
def test_each_operator_from_empty_asset_library(tmp_path, record_property):
    source = Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"])
    digest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    folder = tmp_path / "wheels"
    rows, _, mapping = _packages(source, digest, folder)
    plans = inventory(folder)
    assert rows.keys() == plans.keys()
    local = tmp_path / "assets"
    runtime = (source / FILENAME).read_bytes()
    assert sha256(runtime).hexdigest() == _release_sums(source)[FILENAME] == SHA256
    _write(local / SHA256, runtime)
    if mapping is not None:
        raw = mapping.read_bytes()
        _write(local / sha256(raw).hexdigest(), raw)
    receipts = []
    for key, plan in sorted(plans.items()):
        assert plan["files"] == rows[key]["files"]
        with _installation(folder, [plan["wheel"]]) as empty:
            receipt = exercise(empty, key, plan, replay=local)
            assert receipt["network_downloads"] == 0 and not receipt["reused"]
            assert receipt["simulated_downloads"] == len(receipt["installed"]) == len(plan["entries"])
            assert all(item["mode"] == "download" for item in receipt["installed"])
            receipts.append(receipt)
    assert inventory(folder) == plans
    summary = dict(operators=len(rows), receipts=len(receipts), sums_sha256=digest,
                   acquisition="managed-download", acceptance=False, network_downloads=0,
                   simulated_downloads=sum(r["simulated_downloads"] for r in receipts),
                   public_url_fetch_tested=False)
    report = canonical(dict(summary, results=receipts))
    _write(Path(os.environ["OPERONSI_COLD_ASSETS_OUT"]), report)
    record_property("cold_assets", canonical(dict(summary, sha256=sha256(report).hexdigest())).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_PUBLIC_ASSETS_OUT"), reason="Requires public asset downloads")
def test_each_public_source_independently(tmp_path, record_property):
    from operonsi.assets import AssetError

    source = Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"])
    digest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    folder = tmp_path / "wheels"
    rows, _, _ = _packages(source, digest, folder)
    plans = inventory(folder)
    assert rows.keys() == plans.keys()
    by_url, consumers = {}, {}
    for key, plan in sorted(plans.items()):
        assert plan["files"] == rows[key]["files"]
        for entry in plan["entries"]:
            for item in entry["sources"]:
                url = item["url"]
                single = dict(entry, sources=[item])
                assert by_url.setdefault(url, single) == single
                consumers.setdefault(url, []).append(key)
    results = []
    for url, entry in sorted(by_url.items()):
        try:
            receipt, = probe_sources({url: {"entries": [entry]}})
        except (AssetError, ValueError, OSError) as exc:
            row = dict(url=url, outcome="unverified", error=str(exc), error_type=type(exc).__name__)
        else:
            assert (receipt["url"], receipt["sha256"], receipt["bytes"]) == (url, entry["sha256"], entry["size"])
            row = dict(receipt, outcome="verified")
        results.append(dict(row, required_by=consumers[url], expected=entry["sha256"], size=entry["size"]))
    summary = dict(operators=len(rows), urls=len(results), verified=sum(r["outcome"] == "verified" for r in results),
                   sums_sha256=digest, acceptance=False)
    raw = canonical(dict(summary, results=results))
    _write(Path(os.environ["OPERONSI_PUBLIC_ASSETS_OUT"]), raw)
    record_property("public_sources", canonical(dict(summary, sha256=sha256(raw).hexdigest())).decode())
    assert 0 < summary["urls"] == summary["verified"], summary
