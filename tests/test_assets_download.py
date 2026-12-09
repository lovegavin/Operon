"""Asset download: allowlist, staged part files, digest/size verification."""

from __future__ import annotations

import hashlib
import io
import json

import pytest

from operon.assets.download import Downloader
from operon.assets.errors import AssetError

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
    downloader = Downloader(opener=lambda url: FakeResponse())
    target = downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert target.read_bytes() == PAYLOAD
    assert not target.with_name("tool.zip.part").exists()


def test_digest_mismatch_leaves_no_file(tmp_path):
    downloader = Downloader(opener=lambda url: FakeResponse(payload=b"tampered"))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_signature_invalid"
    assert not (tmp_path / "tool.zip").exists()
    assert not (tmp_path / "tool.zip.part").exists()


def test_host_not_allowlisted(tmp_path):
    downloader = Downloader(opener=lambda url: FakeResponse())
    with pytest.raises(AssetError) as error:
        downloader.download(
            _entry(urls=[{"url": "https://evil.example.invalid/tool.zip", "sha256": DIGEST, "size": len(PAYLOAD)}]),
            tmp_path / "tool.zip",
            manifest=MANIFEST,
        )
    assert error.value.code == "asset_url_rejected"


def test_redirects_and_http_errors_are_rejected(tmp_path):
    downloader = Downloader(opener=lambda url: FakeResponse(status=302, headers={"location": "https://elsewhere"}))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_url_rejected"

    downloader = Downloader(opener=lambda url: FakeResponse(status=503))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_unreachable"


def test_size_mismatch_and_cap(tmp_path):
    downloader = Downloader(opener=lambda url: FakeResponse(payload=PAYLOAD[:10]))
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_signature_invalid"

    downloader = Downloader(opener=lambda url: FakeResponse(), max_bytes=5)
    with pytest.raises(AssetError) as error:
        downloader.download(_entry(), tmp_path / "tool.zip", manifest=MANIFEST)
    assert error.value.code == "asset_quota_exceeded"


def test_https_required(tmp_path):
    downloader = Downloader(opener=lambda url: FakeResponse())
    with pytest.raises(AssetError) as error:
        downloader.download(
            _entry(urls=[{"url": "http://mirror.example.invalid/x", "sha256": DIGEST, "size": len(PAYLOAD)}]),
            tmp_path / "x.zip",
            manifest=MANIFEST,
        )
    assert error.value.code in {"asset_url_rejected", "asset_unreachable"}
