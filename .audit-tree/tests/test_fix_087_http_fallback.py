"""FIX-087: a TLS failure while downloading a resource retries over plain HTTP.

EBI's HTTPS front end intermittently closes the handshake with
``[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol``
while the same path over plain HTTP serves fine.  The bytes stay verified
against the declared size/SHA-256, so the fallback does not weaken integrity.
"""
import ssl
import urllib.error
from pathlib import Path

import pytest

from src.resources import provision


class _Response:
    def __init__(self, payload: bytes):
        self._payload = payload
        self._sent = False
        self.headers = {"Content-Length": str(len(payload))}

    def getcode(self):
        return 200

    def read(self, size=-1):
        if self._sent:
            return b""
        self._sent = True
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _tls_eof():
    return urllib.error.URLError(ssl.SSLEOFError(8, "EOF occurred in violation of protocol"))


def test_tls_failure_falls_back_to_plain_http(tmp_path, monkeypatch):
    payload = b"rfam-checksum-body" * 64
    urls = []

    def fake_urlopen(request, timeout=60):
        urls.append(request.full_url)
        if len(urls) == 1:
            raise _tls_eof()
        return _Response(payload)

    monkeypatch.setattr(provision.urllib.request, "urlopen", fake_urlopen)
    target = provision.download(
        "https://ftp.ebi.ac.uk/pub/databases/Rfam/15.1/Rfam.cm.gz",
        tmp_path / "Rfam.cm.gz",
        size=len(payload),
        retries=2,
    )
    assert target.read_bytes() == payload
    assert urls[0].startswith("https://")
    assert urls[1].startswith("http://")
    assert "ftp.ebi.ac.uk" in urls[1]


def test_plain_http_failure_is_not_retried_insecurely(tmp_path, monkeypatch):
    urls = []

    def fake_urlopen(request, timeout=60):
        urls.append(request.full_url)
        raise _tls_eof()

    monkeypatch.setattr(provision.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(provision.ProvisionError) as error:
        provision.download("http://example.invalid/x.gz", tmp_path / "x.gz", retries=2)
    assert "download failed for http://example.invalid/x.gz" in str(error.value)
    assert len(urls) == 2


def test_non_tls_failure_keeps_https(tmp_path, monkeypatch):
    urls = []

    def fake_urlopen(request, timeout=60):
        urls.append(request.full_url)
        raise urllib.error.URLError(ConnectionResetError(10054, "reset"))

    monkeypatch.setattr(provision.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(provision.ProvisionError):
        provision.download("https://example.invalid/x.gz", tmp_path / "x.gz", retries=2)
    assert all(url.startswith("https://") for url in urls)
