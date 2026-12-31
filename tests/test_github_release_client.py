"""Tests for :mod:`operonsi.github_release` — no network, no real GitHub."""
import hashlib
import io
import json
import time
import urllib.error

import pytest

from operonsi import github_release as gh


API = 'https://api.github.com'


class FakeResponse:
    def __init__(self, status=200, body=b'', headers=None):
        self.status = status
        self._body = io.BytesIO(body if isinstance(body, bytes) else body.encode('utf-8'))
        self.headers = dict(headers or {})

    def read(self, size=-1):
        return self._body.read(size)

    def getcode(self):
        return self.status

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeOpener:
    def __init__(self, handler):
        self.handler = handler
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        result = self.handler(request)
        if isinstance(result, Exception):
            raise result
        return result


def release_payload(tag='v5.12.26', *, prerelease=False, assets=()):
    return {
        'tag_name': tag,
        'name': f'OperonSI Studio {tag}',
        'body': 'notes',
        'draft': False,
        'prerelease': prerelease,
        'published_at': '2026-12-04T00:00:00Z',
        'assets': list(assets),
    }


def asset_payload(name, url, *, size=10, digest=None, content_type=''):
    item = {
        'name': name,
        'browser_download_url': url,
        'size': size,
        'content_type': content_type,
    }
    if digest is not None:
        item['digest'] = f'sha256:{digest}'
    return item


def make_client(handler, tmp_path, **kwargs):
    opener = FakeOpener(handler)
    client = gh.Client('acme/operonsi', cache_dir=tmp_path / 'cache', opener=opener, **kwargs)
    return client, opener


def sha(data):
    return hashlib.sha256(data).hexdigest()


def test_latest_release_parses_assets_and_selects_setup(tmp_path):
    setup = asset_payload('OperonSI_Setup_v5.12.26_Windows_x64.exe', 'https://github.com/acme/operonsi/releases/download/v5.12.26/OperonSI_Setup_v5.12.26_Windows_x64.exe', size=4)
    library = asset_payload('OperonSI-Library-v2.6.15-Windows.operon-library.zip', 'https://github.com/acme/operonsi/releases/download/v5.12.26/OperonSI-Library-v2.6.15-Windows.operon-library.zip')
    payload = release_payload(assets=[setup, library])

    def handler(request):
        return FakeResponse(200, json.dumps(payload), {'ETag': '"abc"'})

    client, _ = make_client(handler, tmp_path)
    release = client.latest_release()
    assert release.version == '5.12.26'
    assert release.kind == 'application'
    assert release.asset('setup', platform='windows', arch='x64').name.startswith('OperonSI_Setup')
    assert release.asset('library', platform='windows').kind == 'library'
    with pytest.raises(gh.UnsupportedAsset):
        release.asset('index')


def test_version_key_orders_suffix_before_release():
    ordered = sorted(['5.12.25-rc1', '5.12.25', '5.12.9', '5.12.10'], key=gh.version_key)
    assert ordered == ['5.12.9', '5.12.10', '5.12.25-rc1', '5.12.25']
    assert gh.version_key('v5.12.25') > gh.version_key('v5.12.24')


def test_download_verifies_digest_and_reports_progress(tmp_path):
    data = b'operonsi-payload' * 4000
    digest = sha(data)
    url = 'https://github.com/acme/operonsi/releases/download/v5.12.26/OperonSI_Setup_v5.12.26_Windows_x64.exe'
    asset = gh.Asset('OperonSI_Setup_v5.12.26_Windows_x64.exe', url, len(data), digest)
    seen = []

    def handler(request):
        return FakeResponse(200, data, {'Content-Length': str(len(data))})

    client, opener = make_client(handler, tmp_path)
    destination = tmp_path / 'setup.exe'
    client.download(asset, destination, progress=lambda done, total: seen.append((done, total)))
    assert destination.read_bytes() == data
    assert seen and seen[-1][0] == len(data)
    assert not (tmp_path / 'setup.exe.part').exists()


def test_download_resumes_partial_file_with_range(tmp_path):
    data = b'0123456789' * 100
    digest = sha(data)
    url = 'https://github.com/acme/operonsi/releases/download/v5.12.26/OperonSI_Setup_v5.12.26_Windows_x64.exe'
    asset = gh.Asset('OperonSI_Setup_v5.12.26_Windows_x64.exe', url, len(data), digest)
    destination = tmp_path / 'setup.exe'
    destination.with_name('setup.exe.part').write_bytes(data[:37])
    ranges = []

    def handler(request):
        ranges.append(request.headers.get('Range'))
        return FakeResponse(206, data[37:], {'Content-Range': f'bytes 37-{len(data) - 1}/{len(data)}'})

    client, _ = make_client(handler, tmp_path)
    client.download(asset, destination)
    assert ranges == ['bytes=37-']
    assert destination.read_bytes() == data


def test_download_resumes_after_a_short_body(tmp_path):
    data = b'0123456789' * 5000
    digest = sha(data)
    url = 'https://github.com/acme/operonsi/releases/download/v5.12.26/OperonSI_Setup_v5.12.26_Windows_x64.exe'
    asset = gh.Asset('OperonSI_Setup_v5.12.26_Windows_x64.exe', url, len(data), digest)
    ranges = []
    calls = []

    def handler(request):
        range_header = request.headers.get('Range')
        ranges.append(range_header)
        if range_header is None:
            calls.append('short')
            return FakeResponse(200, data[:12345], {'Content-Length': str(len(data))})
        calls.append('resume')
        start = int(range_header.split('=')[1].rstrip('-'))
        return FakeResponse(206, data[start:], {'Content-Range': f'bytes {start}-{len(data) - 1}/{len(data)}'})

    client, _ = make_client(handler, tmp_path)
    destination = tmp_path / 'setup.exe'
    client.download(asset, destination)
    assert destination.read_bytes() == data
    assert ranges == [None, 'bytes=12345-']
    assert calls == ['short', 'resume']


def test_download_digest_mismatch_removes_partial(tmp_path):
    url = 'https://github.com/acme/operonsi/releases/download/v5.12.26/OperonSI_Setup_v5.12.26_Windows_x64.exe'
    asset = gh.Asset('OperonSI_Setup_v5.12.26_Windows_x64.exe', url, 4, '0' * 64)

    def handler(request):
        return FakeResponse(200, b'nope')

    client, _ = make_client(handler, tmp_path)
    destination = tmp_path / 'setup.exe'
    with pytest.raises(gh.DigestMismatch) as caught:
        client.download(asset, destination)
    assert caught.value.expected == '0' * 64
    assert not destination.exists()
    assert not destination.with_name('setup.exe.part').exists()


def test_download_refuses_executable_without_digest(tmp_path):
    url = 'https://github.com/acme/operonsi/releases/download/v5.12.26/OperonSI_Setup_v5.12.26_Windows_x64.exe'
    asset = gh.Asset('OperonSI_Setup_v5.12.26_Windows_x64.exe', url, 4, '')
    client, _ = make_client(lambda request: FakeResponse(200, b'nope'), tmp_path)
    with pytest.raises(gh.DigestMismatch) as caught:
        client.download(asset, tmp_path / 'setup.exe')
    assert 'no expected sha256' in str(caught.value)


def test_sha256_for_falls_back_to_release_sums(tmp_path):
    data = b'1234'
    url = 'https://github.com/acme/operonsi/releases/download/v5.12.26/OperonSI_Setup_v5.12.26_Windows_x64.exe'
    sums_url = 'https://github.com/acme/operonsi/releases/download/v5.12.26/SHA256SUMS.txt'
    release = gh.Release(tag='v5.12.26', assets=(
        gh.Asset('OperonSI_Setup_v5.12.26_Windows_x64.exe', url, 4, ''),
        gh.Asset('SHA256SUMS.txt', sums_url, 80, ''),
    ))

    def handler(request):
        if request.full_url == sums_url:
            return FakeResponse(200, f'{sha(data)}  OperonSI_Setup_v5.12.26_Windows_x64.exe\n'.encode())
        raise AssertionError(request.full_url)

    client, _ = make_client(handler, tmp_path)
    assert client.sha256_for(release, release.assets[0]) == sha(data)


def test_rejects_plain_http_and_foreign_hosts(tmp_path):
    client = gh.Client('acme/operonsi', 'http://api.github.com', opener=FakeOpener(lambda r: FakeResponse(200, '{}')))
    with pytest.raises(gh.UnsupportedAsset):
        client.release('v5.12.26')
    asset = gh.Asset('x.exe', 'https://evil.example.com/x.exe', 1, sha(b'x'))
    client, _ = make_client(lambda request: FakeResponse(200, b'x'), tmp_path)
    with pytest.raises(gh.UnsupportedAsset):
        client.download(asset, tmp_path / 'x.exe')


def test_rate_limit_maps_to_rate_limited(tmp_path):
    def handler(request):
        return urllib.error.HTTPError(
            request.full_url, 403, 'Forbidden',
            {'x-ratelimit-reset': '1700000000'}, io.BytesIO(b'{"message": "API rate limit exceeded"}'),
        )

    client, _ = make_client(handler, tmp_path)
    with pytest.raises(gh.RateLimited) as caught:
        client.releases(refresh=True)
    assert caught.value.reset_at == 1700000000.0


@pytest.mark.parametrize("status, headers, exception, reset", [
    (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1798566334"}, gh.RateLimited, 1798566334),
    (403, {"X-RateLimit-Remaining": "25"}, gh.GitHubError, None),
    (429, {"Retry-After": "60", "X-RateLimit-Remaining": "25"}, gh.RateLimited, 1060),
    (429, {"X-RateLimit-Reset": "nan"}, gh.RateLimited, None),
])
def test_repository_response_distinguishes_limits(monkeypatch, status, headers, exception, reset):
    monkeypatch.setattr(gh.time, "time", lambda: 1000)
    error = urllib.error.HTTPError("https://api.github.com/", status, "Refused", headers, io.BytesIO(b"{}"))
    result = gh.Client._http_error(error)
    assert type(result) is exception and getattr(result, "reset_at", None) == reset


def test_unknown_release_maps_to_not_found(tmp_path):
    def handler(request):
        return urllib.error.HTTPError(request.full_url, 404, 'Not Found', {}, io.BytesIO(b'{"message": "Not Found"}'))

    client, _ = make_client(handler, tmp_path)
    with pytest.raises(gh.NotFound):
        client.release('v9.9.9')


def test_offline_serves_cached_releases_without_network(tmp_path):
    payload = [release_payload('v5.12.26')]

    def handler(request):
        return FakeResponse(200, json.dumps(payload), {'ETag': '"one"'})

    client, _ = make_client(handler, tmp_path)
    first = client.releases()
    offline = gh.Client('acme/operonsi', cache_dir=tmp_path / 'cache', offline=True, opener=FakeOpener(lambda r: pytest.fail('no network in offline mode')))
    cached = offline.releases()
    assert [release.tag for release in cached] == [release.tag for release in first] == ['v5.12.26']
    assert offline.last_fetch_stale is True


def test_offline_without_cache_raises(tmp_path):
    client = gh.Client('acme/operonsi', cache_dir=tmp_path / 'cache', offline=True, opener=FakeOpener(lambda r: pytest.fail('no network')))
    with pytest.raises(gh.Offline):
        client.releases()


def test_etag_revalidation_uses_cached_payload(tmp_path):
    payload = [release_payload('v5.12.26')]

    def first_handler(request):
        return FakeResponse(200, json.dumps(payload), {'ETag': '"v1"'})

    make_client(first_handler, tmp_path)[0].releases()
    seen = []

    def second_handler(request):
        seen.append(request.headers.get('If-none-match'))
        return FakeResponse(304, b'', {'ETag': '"v1"'})

    client, _ = make_client(second_handler, tmp_path, ttl=0)
    releases = client.releases()
    assert seen == ['"v1"']
    assert [release.tag for release in releases] == ['v5.12.26']


def test_stable_channel_hides_prereleases_and_sorts_descending(tmp_path):
    payload = [
        release_payload('v5.12.25', prerelease=True),
        release_payload('v5.12.9'),
        release_payload('v5.12.24'),
    ]

    def handler(request):
        return FakeResponse(200, json.dumps(payload))

    client, _ = make_client(handler, tmp_path)
    assert [release.version for release in client.releases()] == ['5.12.24', '5.12.9']
    assert [release.version for release in client.releases(channel='beta')] == ['5.12.25', '5.12.24', '5.12.9']


def test_asset_selection_prefers_platform_specific(tmp_path):
    generic = asset_payload('OperonSI-Library-v2.6.15.operon-library.zip', 'https://github.com/acme/operonsi/releases/download/library-v2.6.15/OperonSI-Library-v2.6.15.operon-library.zip')
    windows = asset_payload('OperonSI-Library-v2.6.15-Windows.operon-library.zip', 'https://github.com/acme/operonsi/releases/download/library-v2.6.15/OperonSI-Library-v2.6.15-Windows.operon-library.zip')
    payload = release_payload('library-v2.6.15', assets=[generic, windows])

    client, _ = make_client(lambda request: FakeResponse(200, json.dumps(payload)), tmp_path)
    release = client.latest_release(channel='stable')
    assert release.kind == 'library'
    assert release.asset('library', platform='windows').name.endswith('-Windows.operon-library.zip')
    assert release.asset('library', platform='linux').name == 'OperonSI-Library-v2.6.15.operon-library.zip'


def test_oversized_response_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, 'MAX_RESPONSE_BYTES', 16)
    client, _ = make_client(lambda request: FakeResponse(200, b'x' * 64), tmp_path)
    with pytest.raises(gh.GitHubError):
        client.releases(refresh=True)


def test_token_is_sent_as_bearer(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.headers.get('Authorization'))
        return FakeResponse(200, json.dumps([]))

    client, _ = make_client(handler, tmp_path, token='t0k')
    client.releases(refresh=True)
    assert seen == ['Bearer t0k']

def test_download_retries_without_a_dead_environment_proxy(tmp_path, monkeypatch):
    data = b'payload-' * 200
    asset = gh.Asset(
        name='OperonSI-Setup-5.12.55.exe',
        url='https://github.com/acme/operonsi/releases/download/v5.12.55/OperonSI-Setup-5.12.55.exe',
        size_bytes=len(data),
        sha256=sha(data),
    )

    def refused(request):
        return urllib.error.URLError(ConnectionRefusedError(10061, 'refused'))

    client, opener = make_client(refused, tmp_path)
    direct = FakeOpener(lambda request: FakeResponse(
        body=data, headers={'Content-Length': str(len(data))}))
    monkeypatch.setattr(gh.urllib.request, 'build_opener', lambda *args, **kwargs: direct)

    path = client.download(asset, tmp_path / 'setup.exe')

    assert path.read_bytes() == data
    assert len(opener.requests) == 1
    assert direct.requests, 'the fallback opener was not used'

def test_slow_but_progressing_download_is_not_aborted(tmp_path, monkeypatch):
    """The stall watchdog must follow the last received block, not the clock.

    A transfer that keeps delivering bytes slowly is a normal slow link, not a
    stalled download; the watchdog used to fire once after ``stall`` seconds
    and cut it off regardless of progress.
    """
    data = b's' * 2048

    class SlowResponse(FakeResponse):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.closed = False

        def read(self, size=-1):
            if self.closed:
                raise OSError('the response was closed')
            time.sleep(0.2)
            return super().read(256)

        def close(self):
            self.closed = True

    asset = gh.Asset(
        name='OperonSI-Setup-slow.exe',
        url='https://github.com/acme/operonsi/releases/download/v1/slow.exe',
        size_bytes=len(data),
        sha256=sha(data),
    )
    slow = SlowResponse(body=data)

    def handler(request):
        return slow

    monkeypatch.setattr(gh, 'DOWNLOAD_STALL_SECONDS', 1.0)
    client, opener = make_client(handler, tmp_path)
    path = client.download(asset, tmp_path / 'slow.exe')

    assert path.read_bytes() == data
    assert len(opener.requests) == 1, 'the transfer was restarted instead of completed'

def test_rejected_resume_range_restarts_from_zero(tmp_path):
    """A 416 on the Range request means 'start over', not 'give up'."""
    data = b'r' * 100
    part = tmp_path / 'setup.exe.part'
    part.write_bytes(b'r' * 40)
    asset = gh.Asset(
        name='OperonSI-Setup-5.12.55.exe',
        url='https://github.com/acme/operonsi/releases/download/v5.12.55/OperonSI-Setup-5.12.55.exe',
        size_bytes=len(data),
        sha256=sha(data),
    )
    seen = []

    def handler(request):
        header = request.get_header('Range') or ''
        seen.append(header)
        if header:
            raise urllib.error.HTTPError(asset.url, 416, 'Range Not Satisfiable', {}, None)
        return FakeResponse(body=data, headers={'Content-Length': str(len(data))})

    client, _ = make_client(handler, tmp_path)
    path = client.download(asset, tmp_path / 'setup.exe')

    assert path.read_bytes() == data
    assert seen == ['bytes=40-', ''], seen


@pytest.mark.parametrize(('name', 'expected'), [
    ('operonsi-1.0.0-setup-windows-x86_64.exe', ('windows', 'x64')),
    ('operonsi-1.0.0-portable-windows-x86_64.zip', ('windows', 'x64')),
    ('operonsi-1.0.0-portable-linux-x86_64.tar.gz', ('linux', 'x64')),
    ('OperonSI_Setup_1.0.0_Windows_X86-64.exe', ('windows', 'x64')),
    ('OperonSI_Setup_1.0.0_Windows_x86.exe', ('windows', 'x86')),
    ('OperonSI_Setup_1.0.0_Windows_ARM64.exe', ('windows', 'arm64')),
    ('OperonSI_Setup_1.0.0_Windows.exe', ('windows', '')),
])
def test_asset_architecture_matches_release_filename(name, expected):
    assert gh.asset_platform(name) == expected


def test_published_latest_survives_higher_legacy_version_and_offline_use(tmp_path):
    tag = 'studio-v1.0.0-build.2026122804'
    name = 'operonsi-1.0.0-portable-linux-x86_64.tar.gz'
    asset = asset_payload(name, f'https://github.com/acme/operonsi/releases/download/{tag}/{name}')

    def handler(request):
        if request.full_url.endswith('/latest'):
            return FakeResponse(200, json.dumps(release_payload(tag, assets=[asset])))
        return FakeResponse(200, json.dumps([release_payload('v5.13.5'), release_payload(tag)]))

    client, _ = make_client(handler, tmp_path)
    assert client.releases()[0].tag == 'v5.13.5'
    selected = client.latest_release()
    assert selected.tag == tag and selected.version == '1.0.0-build.2026122804'
    assert selected.asset('portable', platform='linux', arch='x64').name == name
    offline, _ = make_client(lambda r: pytest.fail('network'), tmp_path, offline=True)
    assert offline.latest_release() == selected
    assert offline.last_fetch_stale
    assert len(offline.releases()) == 2


def test_release_list_alone_cannot_assert_latest(tmp_path):
    client, _ = make_client(lambda r: FakeResponse(200, json.dumps([release_payload('v5.13.5')])), tmp_path)
    client.releases()
    offline, _ = make_client(lambda r: pytest.fail('network'), tmp_path, offline=True)
    with pytest.raises(gh.Offline):
        offline.latest_release()
