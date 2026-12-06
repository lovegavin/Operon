"""The public data mirrors must be fetched without the user proxy."""

from __future__ import annotations

import urllib.request

from src.web import resource_api


def test_public_data_hosts_bypass_the_proxy():
    for host in ('ftp.ebi.ac.uk', 'storage.googleapis.com', 'wwwuser.gwdg.de',
                 'ftp.ncbi.nlm.nih.gov', 'rsync.wwpdb.org', 'opendata.mmseqs.org'):
        assert resource_api._bypasses_proxy(host), host


def test_rfdiffusion_weights_bypass_the_proxy():
    for host in ('files.ipd.uw.edu', 'ipd.uw.edu'):
        assert resource_api._bypasses_proxy(host), host


def test_ordinary_hosts_keep_the_configured_proxy():
    for host in ('api.github.com', 'uploads.github.com', '127.0.0.1', ''):
        assert not resource_api._bypasses_proxy(host), host


def test_the_direct_opener_installs_an_empty_proxy_handler(monkeypatch):
    seen = {}

    class FakeOpener:
        def open(self, request, timeout=None):
            seen['request'] = request
            return object()

    def fake_build_opener(*handlers):
        seen['handlers'] = handlers
        return FakeOpener()

    monkeypatch.setattr(urllib.request, 'build_opener', fake_build_opener)
    stream = resource_api._direct_stream_open('https://ftp.ebi.ac.uk/pub/x.gz', start=10)
    assert stream is not None
    assert seen['handlers'] and isinstance(seen['handlers'][0], urllib.request.ProxyHandler)
    assert seen['handlers'][0].proxies == {}
    assert seen['request'].get_header('Range') == 'bytes=10-'
