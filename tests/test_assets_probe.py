"""Probing plans and size-limited installation of asset plans."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from operon.assets.errors import AssetError
from operon.assets.install import install_plan, load_readiness, probe_plan
from operon.assets.plan import finalize_plan

REPO = Path(__file__).resolve().parents[1]
HEX = "a" * 64


def _run(*args):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO)
    return subprocess.run([sys.executable, "-m", "operon", *args], cwd=REPO,
                          env=env, capture_output=True, text=True, timeout=180)


def _plan(entries, operator="probe-op"):
    return finalize_plan({
        "schema": "asset-plan/1",
        "source": {"type": "operator", "operator": operator},
        "manifest": None,
        "platform": "any",
        "entries": entries,
    }, require_complete=False)


def _entry(asset_id, source, *, size=None, sha256=None):
    entry = {
        "id": asset_id,
        "version": "1.0.0",
        "kind": "resource",
        "platform": "any",
        "unpack": "none",
        "sources": [source],
    }
    if size is not None:
        entry["size"] = size
    if sha256 is not None:
        entry["sha256"] = sha256
    return entry


def _local(asset_id="payload", filename="payload.bin", *, size=None):
    return _entry(asset_id, {"kind": "local", "path": filename}, size=size)


def _http(asset_id="remote", *, size=4):
    return _entry(asset_id,
                  {"kind": "http", "url": f"https://example.invalid/{asset_id}.bin",
                   "sha256": HEX, "size": size},
                  size=size, sha256=HEX)


def _transport(asset_id="sync", kind="rsync"):
    return _entry(asset_id, {"kind": kind,
                                   "url": f"{kind}://example.invalid/{asset_id}.bin"})


class _Transport:
    def __init__(self, result=None, error=None):
        self.result = result or {}
        self.error = error
        self.calls = []

    def probe(self, url, manifest):
        self.calls.append((url, manifest))
        if self.error is not None:
            raise self.error
        return dict(self.result)


def _write_plan(tmp_path, plan):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# probe_plan
# ---------------------------------------------------------------------------
def test_probe_plan_reports_local_present_and_missing(tmp_path):
    (tmp_path / "payload.bin").write_bytes(b"payload-bytes")
    plan = _plan([_local("present", size=13), _local("absent", filename="missing.bin")])

    result = probe_plan(plan, base_dir=tmp_path)

    assert result["plan_id"] == plan["plan_id"]
    present, absent = result["entries"]
    assert present["sources"][0]["reachable"] is True
    assert present["sources"][0]["size"] == 13
    assert present["sources"][0]["path"] == str((tmp_path / "payload.bin").resolve())
    assert absent["sources"][0] == {
        "kind": "local",
        "path": str((tmp_path / "missing.bin").resolve()),
        "reachable": False,
        "code": "asset_source_missing",
    }
    assert result["summary"] == {"entries": 2, "reachable": 1, "missing": 1}


def test_probe_plan_reports_directory_size(tmp_path):
    bundle = tmp_path / "bundle"
    (bundle / "nested").mkdir(parents=True)
    (bundle / "a.bin").write_bytes(b"123")
    (bundle / "nested" / "b.bin").write_bytes(b"4567")
    plan = _plan([_entry("tree", {"kind": "local", "path": "bundle"})])

    result = probe_plan(plan, base_dir=tmp_path)

    source = result["entries"][0]["sources"][0]
    assert source["reachable"] is True
    assert source["size"] == 7


def test_probe_plan_http_uses_transport_and_manifest(tmp_path):
    transport = _Transport({"reachable": True, "status": 200, "content_length": 4,
                            "accept_ranges": "bytes", "method": "head",
                            "url": "https://example.invalid/remote.bin",
                            "final_url": "https://example.invalid/remote.bin"})
    manifest = {"key_id": "test", "seq": 1}
    plan = _plan([_http()])

    result = probe_plan(plan, base_dir=tmp_path, transport=transport, manifest=manifest)

    source = result["entries"][0]["sources"][0]
    assert source["reachable"] is True
    assert source["status"] == 200
    assert source["content_length"] == 4
    assert transport.calls == [("https://example.invalid/remote.bin", manifest)]


def test_probe_plan_http_error_and_unsupported_transports(tmp_path):
    network = _Transport(error=AssetError("asset_network_unreachable", "offline"))
    unsupported = _Transport()
    plan = _plan([_http("remote"), _transport(), _transport("copy", kind="scp")])

    result = probe_plan(plan, base_dir=tmp_path, transport=network)

    failed, rsync, scp = [entry["sources"][0] for entry in result["entries"]]
    assert failed["reachable"] is False
    assert failed["code"] == "asset_network_unreachable"
    assert rsync["code"] == "transport_unsupported"
    assert rsync["reachable"] is False
    assert scp["code"] == "transport_unsupported"
    assert len(network.calls) == 1
    assert result["summary"] == {"entries": 3, "reachable": 0, "missing": 3}

    other = probe_plan(_plan([_transport(), _transport("copy", kind="scp")]),
                       base_dir=tmp_path, transport=unsupported)
    assert [entry["sources"][0]["code"] for entry in other["entries"]] == [
        "transport_unsupported", "transport_unsupported"]
    assert unsupported.calls == []


# ---------------------------------------------------------------------------
# max_bytes
# ---------------------------------------------------------------------------
def test_install_plan_skips_entries_over_max_bytes_without_linking(tmp_path, monkeypatch):
    (tmp_path / "small.bin").write_bytes(b"small")
    (tmp_path / "large.bin").write_bytes(b"large-payload")
    plan = _plan([_local("small", filename="small.bin", size=5),
                  _local("large", filename="large.bin", size=13)])
    import operon.assets.install as install_module

    calls = []
    original = install_module._install_local

    def tracked(entry, *args, **kwargs):
        calls.append(entry["id"])
        return original(entry, *args, **kwargs)

    monkeypatch.setattr(install_module, "_install_local", tracked)
    receipt = install_plan(plan, tmp_path / "store", mode="link", base_dir=tmp_path,
                           max_bytes=10)

    assert calls == ["small"]
    assert [item["id"] for item in receipt["installed"]] == ["small"]
    assert receipt["skipped"] == [{"id": "large", "version": "1.0.0", "size": 13,
                                  "mode": "skipped",
                                  "code": "asset_over_max_bytes"}]
    assert not (tmp_path / "store" / "resources" / "large").exists()

    readiness = load_readiness(tmp_path / "store", plan["plan_id"])
    assert readiness["ready"] is False
    assert [item["id"] for item in readiness["entries"]] == ["small"]


def test_install_plan_never_downloads_an_entry_over_max_bytes(tmp_path):
    class NoDownload:
        def __init__(self):
            self.downloads = []

        def download(self, entry, target, **kwargs):
            self.downloads.append(entry["id"])
            raise AssertionError("oversized entry must not be downloaded")

    downloader = NoDownload()
    plan = _plan([_http()])
    receipt = install_plan(plan, tmp_path / "store", downloader=downloader,
                           base_dir=tmp_path, max_bytes=3)

    assert downloader.downloads == []
    assert receipt["installed"] == []
    assert receipt["skipped"][0]["code"] == "asset_over_max_bytes"


def test_install_plan_accepts_entry_without_declared_size(tmp_path):
    (tmp_path / "payload.bin").write_bytes(b"payload-bytes")
    plan = _plan([_local(size=None)])

    receipt = install_plan(plan, tmp_path / "store", mode="link", base_dir=tmp_path,
                           max_bytes=0)

    assert receipt["skipped"] == []
    assert receipt["installed"][0]["mode"] == "symlink"


# ---------------------------------------------------------------------------
# Link verification
# ---------------------------------------------------------------------------
def test_install_local_rejects_mismatched_link(tmp_path, monkeypatch):
    (tmp_path / "payload.bin").write_bytes(b"payload-bytes")
    plan = _plan([_local(size=13)])
    import operon.assets.install as install_module

    monkeypatch.setattr(install_module.os.path, "samefile",
                        lambda *args, **kwargs: False)
    with pytest.raises(AssetError) as raised:
        install_plan(plan, tmp_path / "store", mode="link", base_dir=tmp_path)

    assert raised.value.code == "asset_link_mismatch"
    target = tmp_path / "store" / "resources" / "payload"
    assert not target.exists() and not target.is_symlink()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def test_cli_install_max_bytes_skips_oversized_entry(tmp_path):
    (tmp_path / "small.bin").write_bytes(b"small")
    (tmp_path / "large.bin").write_bytes(b"large-payload")
    plan = _plan([_local("small", filename="small.bin", size=5),
                  _local("large", filename="large.bin", size=13)])
    plan_file = _write_plan(tmp_path, plan)
    store = tmp_path / "store"

    result = _run("assets", "install", "--plan-file", str(plan_file),
                  "--store", str(store), "--mode", "link", "--max-bytes", "10")

    assert result.returncode == 0, result.stderr
    receipt = json.loads(result.stdout)
    assert [item["id"] for item in receipt["installed"]] == ["small"]
    assert receipt["skipped"] == [{"id": "large", "version": "1.0.0", "size": 13,
                                  "mode": "skipped",
                                  "code": "asset_over_max_bytes"}]
    assert not (store / "resources" / "large").exists()


def test_cli_assets_probe_exit_codes(tmp_path):
    (tmp_path / "payload.bin").write_bytes(b"payload-bytes")
    store = tmp_path / "store"
    present = _write_plan(tmp_path, _plan([_local(size=13)]))
    ok = _run("assets", "probe", "--plan-file", str(present), "--store", str(store))
    assert ok.returncode == 0, ok.stderr
    body = json.loads(ok.stdout)
    assert body["summary"] == {"entries": 1, "reachable": 1, "missing": 0}
    assert body["entries"][0]["sources"][0]["reachable"] is True

    missing_plan = tmp_path / "missing-plan.json"
    missing_plan.write_text(json.dumps(_plan([_local(filename="absent.bin")])),
                            encoding="utf-8")
    missing = _run("assets", "probe", str(missing_plan), "--store", str(store))
    assert missing.returncode == 3, missing.stderr
    assert json.loads(missing.stdout)["summary"]["missing"] == 1


# ---------------------------------------------------------------------------
# recorded digests for plans that declare no sha256
# ---------------------------------------------------------------------------
class _RecordingDownloader:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.last_digest = ""
        self.calls = []

    def download(self, entry, destination, **kwargs):
        self.calls.append((entry["id"], kwargs.get("unverified")))
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(self.payload)
        self.last_digest = hashlib.sha256(self.payload).hexdigest()
        return Path(destination)


def test_install_requires_digest_unless_explicitly_recording(tmp_path):
    entry = _entry("raw", {"kind": "http",
                           "url": "https://example.invalid/raw.bin", "size": 4})
    plan = _plan([entry])
    downloader = _RecordingDownloader(b"data")

    with pytest.raises(AssetError) as failure:
        install_plan(plan, tmp_path / "store", downloader=downloader, base_dir=tmp_path)

    assert failure.value.code == "asset_plan_unverifiable"
    assert downloader.calls == []


def test_install_records_sha256_and_writes_out_plan(tmp_path):
    entry = _entry("raw", {"kind": "http",
                           "url": "https://example.invalid/raw.bin", "size": 4})
    plan = _plan([entry])
    downloader = _RecordingDownloader(b"data")
    out = tmp_path / "recorded.json"

    receipt = install_plan(plan, tmp_path / "store", downloader=downloader,
                           base_dir=tmp_path, record_sha256=True, out_plan=out)

    digest = hashlib.sha256(b"data").hexdigest()
    assert receipt["recorded_sha256"] == 1
    assert downloader.calls == [("raw", True)]
    assert receipt["installed"][0]["id"] == "raw"
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["entries"][0]["sources"][0]["sha256"] == digest
    assert document["plan_id"] != plan["plan_id"]
    assert document["plan_id"] == receipt["out_plan_id"]

    class _Strict(_RecordingDownloader):
        def download(self, entry, destination, **kwargs):
            assert kwargs.get("unverified") is False
            return super().download(entry, destination, **kwargs)

    strict = _Strict(b"data")
    again = install_plan(document, tmp_path / "store2", downloader=strict,
                         base_dir=tmp_path)
    assert again["installed"][0]["id"] == "raw"
