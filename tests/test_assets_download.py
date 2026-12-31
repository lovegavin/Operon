"""Asset download: allowlist, redirects, resumable part files, digests."""

from __future__ import annotations

import hashlib
import io
import json

import pytest

from operonsi.assets.download import Downloader
from operonsi.assets.errors import AssetError

PAYLOAD = b"asset-bytes" * 100
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
URL = "https://mirror.example.invalid/tool-1.0.0.zip"
MANIFEST = {"mirror_origin": "https://mirror.example.invalid", "allowed_hosts": []}


class FakeResponse:
    def __init__(self, payload=PAYLOAD, status=200, headers=None):
        self._stream = io.BytesIO(payload)
        self.status_code = status
        self.headers = headers or {}
        self.closed = False

    def read(self, size=-1):
        return self._stream.read(size)

    def close(self):
        self.closed = True


def _entry(**overrides):
    entry = {
        "kind": "resource",
        "id": "tool",
        "version": "1.0.0",
        "platform": "any",
        "size": len(PAYLOAD),
        "sha256": DIGEST,
        "urls": [{"url": URL, "sha256": DIGEST, "size": len(PAYLOAD)}],
        "unpack": "zip",
    }
    entry.update(overrides)
    return entry


def test_download_verifies_and_installs(tmp_path):
    downloader = Downloader(opener=lambda url, headers=None: FakeResponse())
    target = downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert target.read_bytes() == PAYLOAD
    assert not target.with_name("tool.zip.part").exists()


def test_digest_mismatch_leaves_no_file(tmp_path):
    downloader = Downloader(opener=lambda url, headers=None: FakeResponse(payload=b"tampered"))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_signature_invalid"
    assert not (tmp_path / "tool.zip").exists()
    assert not (tmp_path / "tool.zip.part").exists()


def test_host_not_allowlisted(tmp_path):
    downloader = Downloader(opener=lambda url, headers=None: FakeResponse())
    with pytest.raises(AssetError) as error:
        downloader.download(
            _entry(urls=[{"url": "https://evil.example.invalid/tool.zip", "sha256": DIGEST, "size": len(PAYLOAD)}]),
            tmp_path / "tool.zip",
            manifest=MANIFEST,
        )
    assert error.value.code == "asset_url_rejected"


def test_redirects_followed_and_http_errors_are_rejected(tmp_path):
    seen = []

    def opener(url, headers=None):
        seen.append(url)
        if url == URL:
            return FakeResponse(status=302, headers={"location": "https://cdn.example.invalid/tool.zip"})
        return FakeResponse()

    downloader = Downloader(opener=opener)
    target = downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert target.read_bytes() == PAYLOAD
    assert seen == [URL, "https://cdn.example.invalid/tool.zip"]

    downloader = Downloader(opener=lambda url, headers=None: FakeResponse(status=302, headers={"location": "http://elsewhere"}))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_url_rejected"

    downloader = Downloader(opener=lambda url, headers=None: FakeResponse(status=302, headers={"location": URL}))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_unreachable"

    downloader = Downloader(opener=lambda url, headers=None: FakeResponse(status=503))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_unreachable"


def test_size_mismatch_and_cap(tmp_path):
    downloader = Downloader(opener=lambda url, headers=None: FakeResponse(payload=PAYLOAD[:10]))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_signature_invalid"

    downloader = Downloader(opener=lambda url, headers=None: FakeResponse(), max_bytes=5)
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_quota_exceeded"


def test_https_required(tmp_path):
    downloader = Downloader(opener=lambda url, headers=None: FakeResponse())
    with pytest.raises(AssetError) as error:
        downloader.download(
            _entry(urls=[{"url": "http://mirror.example.invalid/x", "sha256": DIGEST, "size": len(PAYLOAD)}]),
            tmp_path / "x.zip",
            manifest=MANIFEST,
        )
    assert error.value.code in {"asset_url_rejected", "asset_unreachable"}


def test_download_supports_httpx_style_iter_bytes(tmp_path):
    payload = b"streamed-bytes"

    class Response:
        status_code = 200
        headers = {}

        def iter_bytes(self, chunk):
            yield payload

        def close(self):
            pass

    entry = {
        "id": "streamed",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "size": len(payload),
        "urls": [{"url": "https://example.invalid/streamed.bin"}],
    }
    downloader = Downloader(opener=lambda url, headers=None: Response())
    target = downloader.download(entry, tmp_path / "streamed.bin")
    assert target.read_bytes() == payload


def test_download_resumes_partial_file(tmp_path):
    target = tmp_path / "tool.zip"
    part = tmp_path / "tool.zip.part"
    part.write_bytes(PAYLOAD[:10])
    seen = {}

    def opener(url, headers=None):
        seen["headers"] = dict(headers or {})
        return FakeResponse(
            payload=PAYLOAD[10:],
            status=206,
            headers={"content-range": f"bytes 10-{len(PAYLOAD) - 1}/{len(PAYLOAD)}"},
        )

    downloader = Downloader(opener=opener)
    result = downloader.download(_entry(), target, manifest=MANIFEST)
    assert seen["headers"] == {"Range": "bytes=10-"}
    assert result.read_bytes() == PAYLOAD
    assert not part.exists()


def test_download_keeps_part_on_transport_failure(tmp_path):
    part = tmp_path / "tool.zip.part"
    part.write_bytes(PAYLOAD[:10])
    downloader = Downloader(opener=lambda url, headers=None: FakeResponse(status=503), retries=0)
    with pytest.raises(AssetError):
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert part.read_bytes() == PAYLOAD[:10]


def test_probe_reports_reachability_without_download(tmp_path):
    downloader = Downloader(
        opener=lambda url, headers=None: FakeResponse(
            payload=b"",
            status=200,
            headers={"content-length": str(len(PAYLOAD)), "accept-ranges": "bytes"},
        )
    )
    result = downloader.probe(URL, MANIFEST)
    assert result["reachable"] is True
    assert result["status"] == 200
    assert result["content_length"] == len(PAYLOAD)
    assert result["accept_ranges"] == "bytes"
    assert result["method"] == "HEAD"
    assert not (tmp_path / "tool.zip").exists()


def test_sources_only_streams_without_declared_size_or_digest(tmp_path):
    entry = _entry()
    entry.pop("size")
    entry.pop("sha256")
    entry["urls"] = [{"url": URL}]
    downloader = Downloader(opener=lambda url, headers=None: FakeResponse())
    target = downloader.download(entry, tmp_path / "tool.zip", manifest=MANIFEST,
                                 unverified=True)
    assert target.read_bytes() == PAYLOAD
    assert downloader.last_digest == DIGEST
    assert not target.with_name("tool.zip.part").exists()


def test_sources_only_still_respects_the_download_budget(tmp_path):
    entry = _entry()
    entry.pop("size")
    entry.pop("sha256")
    entry["urls"] = [{"url": URL}]
    downloader = Downloader(opener=lambda url, headers=None: FakeResponse(),
                            max_bytes=10)
    with pytest.raises(AssetError) as error:
        downloader.download(entry, tmp_path / "tool.zip", manifest=MANIFEST,
                            unverified=True)
    assert error.value.code == "asset_quota_exceeded"
