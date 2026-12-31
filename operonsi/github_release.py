"""Minimal, auditable GitHub Releases client used by updates and the catalogue.

The module is deliberately small and dependency free: the desktop application
already ships a Python runtime, but no HTTP library that we would want to add
to the signed payload.  Everything here therefore goes through
``urllib.request`` and adds the pieces a release client needs:

* HTTPS only, against a short host allow list (a redirected asset URL must not
  be able to point the downloader at an arbitrary server),
* a bounded response size, so a hostile or broken endpoint cannot exhaust
  memory,
* an on-disk cache with ``ETag`` revalidation, so the UI does not hit the
  anonymous API quota on every start-up and can still show the last known
  release while offline,
* checksum enforcement: a release asset is only downloaded when its digest is
  known, either from the ``digest`` field GitHub reports for new uploads or
  from the ``SHA256SUMS.txt`` asset of the same release,
* resumable downloads (``Range``) that are verified before the temporary file
  becomes visible under its final name.

Nothing in this module installs anything.  It resolves releases, verifies
bytes and reports what it found; applying an update is the job of
:mod:`operonsi.updates`.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform as _platform
import re
import socket
import sys
import threading
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_REPOSITORY = 'lovegavin/OperonSI'
DEFAULT_API = 'https://api.github.com'

#: Hosts a download may touch.  ``objects.githubusercontent.com`` is where
#: GitHub redirects release assets; the ``github.com`` entry covers the
#: redirect target itself and ``codeload`` is used by archive downloads.
ALLOWED_HOSTS = frozenset({
    'api.github.com',
    'github.com',
    'objects.githubusercontent.com',
    'codeload.github.com',
})

#: Anonymous API responses are small; this is a hard stop, not a hint.
MAX_RESPONSE_BYTES = 8 * 1024 * 1024

#: Assets whose integrity matters.  Their digest must be known before we
#: download them; auxiliary files (quickstart, verification JSON, ...) are
#: fetched without one.
CHECKSUM_REQUIRED_KINDS = frozenset({'setup', 'wheel', 'library', 'index'})

DOWNLOAD_STALL_SECONDS = 120.0
DOWNLOAD_ATTEMPTS = 4
def _is_connection_refused(error) -> bool:
    reason = getattr(error, 'reason', error)
    if isinstance(reason, ConnectionRefusedError):
        return True
    if getattr(reason, 'errno', None) in (10061, 111):
        return True
    return '10061' in str(reason) or 'actively refused' in str(reason)


_SHA256 = re.compile(r'^[0-9a-f]{64}$')
_SETUP = re.compile(r'^OperonSI[_-]?Setup[-_ ]?v?(?P<version>\d+\.\d+\.\d+[^/]*)\.exe$', re.I)
_WHEEL = re.compile(r'^operonsi_studio-(?P<version>\d+\.\d+\.\d+[^-]*)-py3-none-any\.whl$', re.I)
_BUILD_ID = re.compile(r'^(?P<version>\d+\.\d+\.\d+)(?:[-+](?P<rest>.+))?$')


class GitHubError(RuntimeError):
    """Base class for a release lookup/download failure."""

    code = 'github_error'

    def __init__(self, message, *, detail=''):
        super().__init__(message)
        self.detail = detail


class NotFound(GitHubError):
    code = 'not_found'


class _ResumeRejected(Exception):
    """The server refused the Range resume; start over from zero."""


class _Stalled(Exception):
    """The transfer stopped without an error of its own.

    Raised when the server closes the socket or stops sending bytes long
    enough that the read times out; ``download`` retries these from the
    partial file instead of failing the whole update.
    """


class Offline(GitHubError):
    code = 'offline'


class RateLimited(GitHubError):
    code = 'rate_limited'

    def __init__(self, message, *, reset_at=None, detail=''):
        super().__init__(message, detail=detail)
        self.reset_at = reset_at


class UnsupportedAsset(GitHubError):
    code = 'unsupported_asset'


class DigestMismatch(GitHubError):
    code = 'digest_mismatch'

    def __init__(self, message, *, expected='', actual='', detail=''):
        super().__init__(message, detail=detail)
        self.expected = expected
        self.actual = actual


class UnsupportedPlatform(GitHubError):
    code = 'unsupported_platform'


def current_platform():
    """Return ``(platform, architecture)`` in the vocabulary of our assets."""
    if sys.platform.startswith('win'):
        name = 'windows'
    elif sys.platform == 'darwin':
        name = 'darwin'
    else:
        name = 'linux'
    machine = (_platform.machine() or '').lower()
    if machine in {'x86_64', 'x86-64', 'amd64', 'x64'}:
        arch = 'x64'
    elif machine in {'arm64', 'aarch64'}:
        arch = 'arm64'
    elif machine in {'i386', 'i686', 'x86'}:
        arch = 'x86'
    else:
        arch = machine or 'unknown'
    return name, arch


def version_from_tag(tag):
    """``v5.12.25`` / ``library-v2.6.15`` -> ``5.12.25`` / ``2.6.15``."""
    text = str(tag or '').strip()
    if '/' in text:
        text = text.rsplit('/', 1)[-1]
    text = re.sub(r'^(?:library|studio)-v', '', text, flags=re.I)
    text = re.sub(r'^v', '', text, flags=re.I)
    return text


def version_key(text):
    """Sortable key for a version string; suffixes sort *before* their base.

    ``5.12.25`` > ``5.12.25-rc1`` and ``2.6.15`` > ``2.6.15-beta``.  Unknown
    text yields an empty tuple so it sorts last instead of raising.
    """
    match = _BUILD_ID.match(version_from_tag(text))
    if not match:
        return ()
    numbers = tuple(int(part) for part in match.group('version').split('.'))
    suffix = match.group('rest') or ''
    # A release wins over a pre-release of the *same* numbers, while a newer
    # pre-release still wins over an older plain release.
    return (numbers, 0 if suffix else 1, suffix)


def _validate_url(url, *, what='url'):
    parsed = urllib.parse.urlsplit(str(url))
    if parsed.scheme != 'https':
        raise UnsupportedAsset(f'{what} must use https: {url}')
    if parsed.hostname not in ALLOWED_HOSTS:
        raise UnsupportedAsset(f'{what} host is not on the allow list: {parsed.hostname}')
    return url


def asset_kind(name):
    """Classify a release asset file name."""
    lowered = name.lower()
    if lowered.startswith('sha256sums'):
        return 'sums'
    if lowered.endswith('.operon-library.zip'):
        return 'library'
    if lowered == 'library-index.json':
        return 'index'
    if lowered.endswith('.exe') and 'setup' in lowered:
        return 'setup'
    if '-portable-' in lowered and lowered.endswith(('.zip', '.tar.gz')):
        return 'portable'
    if lowered.endswith('.whl'):
        return 'wheel'
    if 'operonsi-routes-' in lowered:
        return 'routes'
    if 'quickstart' in lowered:
        return 'quickstart'
    if 'operator-audit' in lowered:
        return 'audit'
    if lowered.startswith('verification-'):
        return 'verification'
    return 'other'


def asset_platform(name):
    """Return ``(platform, arch)`` declared by an asset name, or ``('', '')``."""
    lowered = name.lower()
    if 'windows' in lowered or 'win64' in lowered:
        found = 'windows'
    elif 'linux' in lowered:
        found = 'linux'
    elif 'darwin' in lowered or 'macos' in lowered:
        found = 'darwin'
    else:
        found = ''
    if 'arm64' in lowered or 'aarch64' in lowered:
        arch = 'arm64'
    elif any(value in lowered for value in ('x64', 'amd64', 'x86_64', 'x86-64')):
        arch = 'x64'
    elif 'x86' in lowered:
        arch = 'x86'
    else:
        arch = ''
    return found, arch


def parse_sums(text):
    """Parse ``sha256sum`` output into ``{file name: digest}``."""
    table = {}
    for line in str(text).splitlines():
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        first, last = parts[0].lower(), parts[-1].lower()
        if _SHA256.match(first):
            digest, name = first, ' '.join(parts[1:])
        elif _SHA256.match(last):
            digest, name = last, ' '.join(parts[:-1])
        else:
            continue
        table[name.lstrip('*')] = digest
    return table


def file_digest(path, chunk=1024 * 1024):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while True:
            block = stream.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size_bytes: int = 0
    sha256: str = ''
    content_type: str = ''

    @property
    def kind(self):
        return asset_kind(self.name)

    @property
    def platform(self):
        return asset_platform(self.name)

    def as_dict(self):
        return {
            'name': self.name,
            'url': self.url,
            'size_bytes': self.size_bytes,
            'sha256': self.sha256,
            'content_type': self.content_type,
        }


@dataclass
class Release:
    tag: str
    name: str = ''
    version: str = ''
    body: str = ''
    draft: bool = False
    prerelease: bool = False
    published_at: str = ''
    assets: tuple = field(default_factory=tuple)

    @property
    def kind(self):
        return 'library' if str(self.tag).lower().startswith('library-v') else 'application'

    def asset(self, kind, *, platform=None, arch=None):
        """Return the single asset of ``kind`` for ``platform``/``arch``.

        An asset whose name declares no platform matches every platform; when
        both a generic and a platform-specific asset exist the specific one
        wins.  Zero matches raise :class:`UnsupportedAsset`, more than one
        equally specific match is a release defect and also raises.
        """
        candidates = [item for item in self.assets if item.kind == kind]
        if not candidates:
            raise UnsupportedAsset(
                f'release {self.tag} carries no {kind} asset',
                detail=', '.join(item.name for item in self.assets),
            )
        if platform:
            specific = []
            for item in candidates:
                found, found_arch = item.platform
                if found and found != platform:
                    continue
                if found_arch and arch and found_arch != arch:
                    continue
                specific.append(item)
            if specific:
                candidates = specific
            else:
                raise UnsupportedAsset(
                    f'release {self.tag} has no {kind} asset for {platform}'
                    + (f'/{arch}' if arch else ''),
                    detail=', '.join(item.name for item in candidates),
                )
        if len(candidates) > 1:
            known = [item for item in candidates if item.platform[0]]
            if len(known) == 1:
                return known[0]
            raise UnsupportedAsset(
                f'release {self.tag} has several {kind} assets that match this host',
                detail=', '.join(item.name for item in candidates),
            )
        return candidates[0]

    def as_dict(self):
        return {
            'tag': self.tag,
            'name': self.name,
            'version': self.version,
            'draft': self.draft,
            'prerelease': self.prerelease,
            'published_at': self.published_at,
            'kind': self.kind,
            'assets': [item.as_dict() for item in self.assets],
        }


def _release_from_json(payload):
    assets = []
    for item in payload.get('assets') or ():
        name = str(item.get('name') or '')
        url = str(item.get('browser_download_url') or '')
        if not name or not url:
            continue
        digest = str(item.get('digest') or '').lower()
        if digest.startswith('sha256:'):
            digest = digest[len('sha256:'):]
        assets.append(Asset(
            name=name,
            url=url,
            size_bytes=int(item.get('size') or 0),
            sha256=digest if _SHA256.match(digest) else '',
            content_type=str(item.get('content_type') or ''),
        ))
    tag = str(payload.get('tag_name') or '')
    return Release(
        tag=tag,
        name=str(payload.get('name') or ''),
        version=version_from_tag(tag),
        body=str(payload.get('body') or ''),
        draft=bool(payload.get('draft')),
        prerelease=bool(payload.get('prerelease')),
        published_at=str(payload.get('published_at') or ''),
        assets=tuple(assets),
    )


def _release_from_cache(payload):
    """Rebuild a :class:`Release` from the cache format written by ``as_dict``."""
    assets = []
    for item in payload.get('assets') or ():
        name = str(item.get('name') or '')
        url = str(item.get('url') or '')
        if not name or not url:
            continue
        digest = str(item.get('sha256') or '').lower()
        assets.append(Asset(
            name=name,
            url=url,
            size_bytes=int(item.get('size_bytes') or 0),
            sha256=digest if _SHA256.match(digest) else '',
            content_type=str(item.get('content_type') or ''),
        ))
    tag = str(payload.get('tag') or '')
    return Release(
        tag=tag,
        name=str(payload.get('name') or ''),
        version=str(payload.get('version') or version_from_tag(tag)),
        draft=bool(payload.get('draft')),
        prerelease=bool(payload.get('prerelease')),
        published_at=str(payload.get('published_at') or ''),
        assets=tuple(assets),
    )


class Client:
    """Read-only GitHub Releases client with cache and digest enforcement."""

    def __init__(
        self,
        repository=DEFAULT_REPOSITORY,
        api=DEFAULT_API,
        *,
        token=None,
        cache_dir=None,
        timeout=20.0,
        ttl=300.0,
        offline=False,
        opener=None,
    ):
        self.repository = str(repository or DEFAULT_REPOSITORY).strip('/')
        self.api = str(api or DEFAULT_API).rstrip('/')
        self.token = token or os.environ.get('OPERONSI_GITHUB_TOKEN') or ''
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = float(20.0 if timeout is None else timeout)
        self.ttl = float(ttl)
        self.offline = bool(offline)
        self._opener = opener or urllib.request.build_opener()
        self._direct_opener = None

    # -- transport ---------------------------------------------------------
    def _cache_path(self):
        if self.cache_dir is None:
            return None
        slug = re.sub(r'[^0-9A-Za-z._-]+', '-', self.repository)
        return self.cache_dir / f'releases-{slug}.json'

    def _read_cache(self):
        path = self._cache_path()
        if path is None or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get('releases'), list):
            return None
        return data

    def _write_cache(self, releases, etag=''):
        path = self._cache_path()
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            'repository': self.repository,
            'fetched_at': time.time(),
            'etag': etag,
            'releases': [item.as_dict() for item in releases],
        }
        temporary = path.with_name(path.name + '.tmp')
        temporary.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
        os.replace(temporary, path)

    def _open(self, url, *, headers=None):
        _validate_url(url, what='request')
        request_headers = {
            'Accept': 'application/vnd.github+json',
            'User-Agent': f'OperonSI-Studio/{_application_version()}',
            'X-GitHub-Api-Version': '2022-11-28',
        }
        if self.token:
            request_headers['Authorization'] = f'Bearer {self.token}'
        request_headers.update(headers or {})
        request = urllib.request.Request(url, headers=request_headers)
        try:
            response = self._open_request(request)
        except urllib.error.HTTPError as error:
            raise self._http_error(error) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as error:
            raise Offline(f'cannot reach {urllib.parse.urlsplit(url).hostname}: {error}', detail=str(error)) from None
        try:
            status = int(getattr(response, 'status', 0) or response.getcode() or 0)
            body = response.read(MAX_RESPONSE_BYTES + 1)
            response_headers = dict(getattr(response, 'headers', {}) or {})
        finally:
            response.close()
        if len(body) > MAX_RESPONSE_BYTES:
            raise GitHubError(f'response exceeds {MAX_RESPONSE_BYTES} bytes: {url}')
        return status, response_headers, body

    @staticmethod
    def _http_error(error):
        status = int(getattr(error, 'code', 0) or 0)
        try:
            body = error.read(65536).decode('utf-8', 'replace')
        except Exception:  # pragma: no cover - defensive
            body = ''
        detail = body.strip()[:2000]
        headers = getattr(error, 'headers', {}) or {}
        if status == 404:
            return NotFound('release not found', detail=detail)
        fields = {name.lower(): str(value).strip() for name, value in headers.items()}
        if status == 429 or (status == 403 and (
                fields.get('x-ratelimit-remaining') == '0' or 'retry-after' in fields
                or 'rate limit' in detail.lower())):
            reset_at = None
            reset = fields.get('x-ratelimit-reset', '')
            retry = fields.get('retry-after', '')
            if retry.isascii() and retry.isdecimal() and len(retry) <= 9:
                reset_at = int(time.time()) + int(retry)
            elif fields.get('x-ratelimit-remaining', '0') == '0' and reset.isascii() and reset.isdecimal() and len(reset) <= 11:
                reset_at = int(reset)
            return RateLimited(
                'GitHub API rate limit reached; set OPERONSI_GITHUB_TOKEN to raise it',
                reset_at=reset_at,
                detail=detail,
            )
        return GitHubError(f'GitHub API returned HTTP {status}', detail=detail)

    def _get_json(self, path, *, headers=None, allow=(200,)):
        url = f'{self.api}{path}'
        status, response_headers, body = self._open(url, headers=headers)
        if status not in allow:
            raise GitHubError(f'unexpected HTTP {status} for {path}')
        if status == 304:
            return 304, response_headers, None
        try:
            return status, response_headers, json.loads(body.decode('utf-8'))
        except (UnicodeDecodeError, ValueError) as error:
            raise GitHubError(f'GitHub returned invalid JSON for {path}: {error}') from None

    # -- reads -------------------------------------------------------------
    def releases(self, *, limit=30, channel='stable', refresh=False):
        """Return application releases, newest first.

        ``channel='stable'`` hides drafts and pre-releases.  Cached data is
        served while it is younger than ``ttl`` seconds; an expired cache is
        revalidated with ``If-None-Match`` so an unchanged API answer costs
        nothing against the quota.  When the network fails the cached copy is
        returned with no exception, which is what the update panel needs;
        :meth:`last_fetch_was_stale` reports that this happened.
        """
        cached = self._read_cache()
        now = time.time()
        valid_cache = None
        if cached and isinstance(cached.get('releases'), list):
            try:
                valid_cache = [_release_from_cache(item) for item in cached['releases'] if isinstance(item, dict)]
            except (TypeError, KeyError, ValueError):
                valid_cache = None
        self.last_fetch_stale = False
        self.cache_age = None
        if self.offline:
            if valid_cache is None:
                raise Offline('offline mode is enabled and no cached release list exists')
            self.last_fetch_stale = True
            self.cache_age = now - float(cached.get('fetched_at') or 0)
            return self._filter(valid_cache, channel)[:limit]
        if valid_cache is not None and not refresh:
            age = now - float(cached.get('fetched_at') or 0)
            if age < self.ttl:
                self.cache_age = age
                return self._filter(valid_cache, channel)[:limit]
        headers = {}
        etag = (cached or {}).get('etag') or ''
        if etag and valid_cache is not None and not refresh:
            headers['If-None-Match'] = etag
        try:
            status, response_headers, payload = self._get_json(
                f'/repos/{self.repository}/releases?per_page={max(1, min(int(limit), 100))}',
                headers=headers,
                allow=(200, 304),
            )
        except Offline:
            if valid_cache is None:
                raise
            self.last_fetch_stale = True
            self.cache_age = now - float(cached.get('fetched_at') or 0)
            return self._filter(valid_cache, channel)[:limit]
        if status == 304 and valid_cache is not None:
            self.cache_age = now - float(cached.get('fetched_at') or 0)
            # Touch the cache so the TTL restarts after a successful revalidation.
            try:
                self._write_cache(valid_cache, etag)
            except OSError:
                pass
            return self._filter(valid_cache, channel)[:limit]
        if not isinstance(payload, list):
            raise GitHubError('GitHub returned an unexpected release list payload')
        releases = [_release_from_json(item) for item in payload if isinstance(item, dict)]
        try:
            self._write_cache(releases, response_headers.get('ETag') or response_headers.get('etag') or '')
        except OSError:
            pass
        self.cache_age = 0.0
        return self._filter(releases, channel)[:limit]

    @staticmethod
    def _filter(releases, channel):
        hidden = {'stable': ('prerelease',), 'beta': (), 'nightly': ()}.get(channel, ())
        kept = [
            item for item in releases
            if not item.draft and not (hidden and any(getattr(item, flag) for flag in hidden))
        ]
        return sorted(kept, key=lambda item: version_key(item.version), reverse=True)

    def latest_release(self, *, channel='stable', refresh=False):
        """Return the newest release of ``channel``; raises :class:`NotFound`.

        The ``stable`` channel asks GitHub for ``/releases/latest``, which by
        definition skips drafts and pre-releases; other channels reuse the
        cached release list so a beta build can be offered without polling.
        """
        if channel != 'stable':
            releases = self.releases(channel=channel, refresh=refresh)
            if not releases:
                raise NotFound(f'repository {self.repository} has no published release')
            return releases[0]
        # The publisher may promote a build below a historical major version.
        # A sorted release list cannot identify the explicit GitHub selection.
        path = self._cache_path()
        if path is not None:
            path = path.with_suffix('.latest.json')
        if not self.offline:
            try:
                _, _, payload = self._get_json(f'/repos/{self.repository}/releases/latest')
            except Offline:
                pass
            else:
                if (not isinstance(payload, dict) or not payload.get('tag_name')
                        or payload.get('draft') or payload.get('prerelease')):
                    raise GitHubError('GitHub returned an unexpected latest release payload')
                release = _release_from_json(payload)
                self.last_fetch_stale = False
                self.cache_age = 0.0
                if path is not None:
                    try:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with tempfile.TemporaryDirectory(dir=path.parent) as stage:
                            pending = Path(stage) / 'latest.json'
                            pending.write_text(json.dumps(dict(repository=self.repository, fetched_at=time.time(),
                                                               release=payload)), encoding='utf-8')
                            os.replace(pending, path)
                    except OSError:
                        pass
                return release
        if path is not None:
            try:
                saved = json.loads(path.read_text(encoding='utf-8'))
                payload = saved['release']
                if (saved['repository'] == self.repository and payload.get('tag_name')
                        and not payload.get('draft') and not payload.get('prerelease')):
                    release = _release_from_json(payload)
                    self.cache_age = time.time() - float(saved['fetched_at'])
                    self.last_fetch_stale = True
                    return release
            except (OSError, KeyError, TypeError, ValueError, AttributeError):
                pass
        raise Offline('no cached GitHub latest release for this repository')

    def release(self, tag):
        """Return one release by tag, falling back to the cache when offline.

        A caller that asked for ``offline=True`` gets :class:`Offline` when the
        tag was never cached, so a catalogue panel can tell "GitHub is not
        reachable" apart from "nothing has been published yet".
        """
        cached = self._cached_release(tag)
        if self.offline:
            if cached is None:
                raise Offline(f'offline mode is enabled and release {tag} is not cached')
            return cached
        try:
            _, _, payload = self._get_json(
                f'/repos/{self.repository}/releases/tags/{urllib.parse.quote(str(tag), safe="")}',
            )
        except Offline:
            if cached is None:
                raise
            return cached
        if not isinstance(payload, dict):
            raise GitHubError(f'GitHub returned an unexpected release payload for {tag}')
        return _release_from_json(payload)

    def _cached_release(self, tag):
        cached = self._read_cache() or {}
        for item in cached.get('releases') or ():
            if isinstance(item, dict) and str(item.get('tag') or '') == str(tag):
                try:
                    return _release_from_cache(item)
                except (TypeError, KeyError, ValueError):
                    continue
        return None

    def sha256_for(self, release, asset):
        """Return the digest of ``asset``, falling back to ``SHA256SUMS.txt``."""
        if asset.sha256:
            return asset.sha256
        sums = [item for item in release.assets if item.kind == 'sums']
        if not sums:
            raise DigestMismatch(
                f'{asset.name} has no digest and release {release.tag} has no SHA256SUMS.txt',
            )
        _, _, body = self._open(_validate_url(sums[0].url))
        table = parse_sums(body.decode('utf-8', 'replace'))
        digest = table.get(asset.name, '')
        if not digest:
            raise DigestMismatch(f'{asset.name} is missing from SHA256SUMS.txt of release {release.tag}')
        return digest

    # -- downloads ---------------------------------------------------------
    def download(self, asset, destination, *, expected_sha256=None, progress=None):
        """Download ``asset`` to ``destination`` and verify it before publishing.

        The bytes are streamed to ``<destination>.part``; an interrupted
        download keeps that file and the next attempt resumes it with a
        ``Range`` request.  A stalled transfer (no bytes inside
        ``DOWNLOAD_STALL_SECONDS``) is retried a few times before the caller
        sees an error, so a flaky link does not turn into a failed update.
        """
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        expected = (expected_sha256 or asset.sha256 or '').lower()
        if asset.kind in CHECKSUM_REQUIRED_KINDS and not expected:
            raise DigestMismatch(f'refusing to download {asset.name}: no expected sha256')
        if expected and not _SHA256.match(expected):
            raise DigestMismatch(f'refusing to download {asset.name}: malformed sha256 {expected!r}')
        part = destination.with_name(destination.name + '.part')
        if destination.is_file():
            if not expected:
                return destination
            if file_digest(destination) == expected:
                return destination
            destination.unlink()
        attempts = max(1, int(DOWNLOAD_ATTEMPTS))
        offset = 0
        for attempt in range(1, attempts + 1):
            offset = part.stat().st_size if part.is_file() else 0
            if asset.size_bytes and offset > asset.size_bytes:
                part.unlink(missing_ok=True)
                offset = 0
            if asset.size_bytes and offset == asset.size_bytes:
                if file_digest(part) == expected:
                    os.replace(part, destination)
                    return destination
                part.unlink(missing_ok=True)
                offset = 0
            try:
                self._stream_to_part(asset, part, offset, progress)
            except (GitHubError, DigestMismatch):
                raise
            except _ResumeRejected as error:
                if attempt >= attempts:
                    raise Offline(
                        f'cannot download {asset.name}: {error}',
                        detail='the server rejected every resume range',
                    ) from None
                time.sleep(min(2 * attempt, 10))
                continue
            except _Stalled as error:
                if attempt >= attempts:
                    raise Offline(
                        f'{asset.name} stopped sending data: {error}',
                        detail='the partial file is kept for a later resume',
                    ) from None
                time.sleep(min(2 * attempt, 10))
                continue
            except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as error:
                if attempt >= attempts:
                    raise Offline(f'cannot download {asset.name}: {error}', detail=str(error)) from None
                time.sleep(min(2 * attempt, 10))
                continue
            total = part.stat().st_size if part.is_file() else 0
            if asset.size_bytes and total != asset.size_bytes:
                # A connection that closes before Content-Length is a short body,
                # not a corrupt payload: resume it with a Range request on the
                # next attempt instead of failing the whole update.
                if attempt < attempts:
                    time.sleep(min(2 * attempt, 10))
                    continue
                raise DigestMismatch(
                    f'downloaded {total} bytes for {asset.name}, expected {asset.size_bytes}',
                    detail='the partial file is kept for a later resume',
                )
            actual = file_digest(part)
            if expected and actual != expected:
                part.unlink(missing_ok=True)
                raise DigestMismatch(
                    f'sha256 mismatch for {asset.name}: expected {expected}, got {actual}',
                    expected=expected,
                    actual=actual,
                )
            os.replace(part, destination)
            return destination
        raise Offline(f'{asset.name}: download did not complete')

    def _open_request(self, request):
        """Open ``request``, retrying once without a dead environment proxy.

        A stopped local proxy (for example the release helper) makes urllib
        raise ``ConnectionRefusedError`` for a URL that is reachable directly,
        which used to surface as an opaque update failure.
        """
        try:
            return self._opener.open(request, timeout=self.timeout)
        except urllib.error.URLError as error:
            if not _is_connection_refused(error):
                raise
            if self._direct_opener is None:
                self._direct_opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler({}))
            return self._direct_opener.open(request, timeout=self.timeout)

    def _stream_to_part(self, asset, part, offset, progress):
        """Write one response to ``part`` and return the bytes appended."""
        headers = {'Range': f'bytes={offset}-'} if offset else {}
        _validate_url(asset.url, what='download url')
        request = urllib.request.Request(asset.url, headers={
            'User-Agent': f'OperonSI-Studio/{_application_version()}',
            **headers,
        })
        try:
            response = self._open_request(request)
        except urllib.error.HTTPError as error:
            if int(getattr(error, 'code', 0) or 0) == 416 and offset:
                part.unlink(missing_ok=True)
                raise _ResumeRejected(f'resume range rejected for {asset.name}') from None
            raise self._http_error(error) from None
        written = 0
        last = [time.monotonic()]
        stall = max(1.0, float(DOWNLOAD_STALL_SECONDS))

        stop = threading.Event()

        def watch():
            """Close the response only when it stops making progress."""
            while not stop.wait(min(1.0, stall)):
                if time.monotonic() - last[0] > stall:
                    try:
                        response.close()
                    except OSError:
                        pass
                    return

        watchdog = threading.Thread(
            target=watch, name='operonsi-download-watchdog', daemon=True)
        try:
            watchdog.start()
            status = int(getattr(response, 'status', 0) or response.getcode() or 0)
            if offset and status != 206:
                part.unlink(missing_ok=True)
                offset = 0
            with part.open('ab' if offset else 'wb') as output:
                while True:
                    try:
                        block = response.read(1024 * 1024)
                    except (OSError, socket.timeout, TimeoutError, ValueError) as error:
                        raise _Stalled(str(error) or 'the connection closed') from None
                    if not block:
                        break
                    output.write(block)
                    written += len(block)
                    last[0] = time.monotonic()
                    if progress is not None:
                        progress(written + offset, asset.size_bytes)
        finally:
            stop.set()
            response.close()
        return written


def _application_version():
    try:
        from . import __version__
    except Exception:  # pragma: no cover - the client also works standalone
        from .version import PRODUCT

        return PRODUCT
    return str(__version__)


def fetch_library_index(repository=DEFAULT_REPOSITORY, *, cache_dir=None, offline=False, opener=None, timeout=20.0):
    """Fetch the rolling ``library-index`` asset and return ``(bytes, release)``.

    The index lives on the ``library-index`` release so that its URL is stable
    across library versions; it is revalidated with the same cache rules as the
    application releases.
    """
    client = Client(repository, cache_dir=cache_dir, offline=offline, opener=opener, timeout=timeout)
    release = client.release('library-index')
    asset = release.asset('index')
    destination = Path(cache_dir or '.') / 'library-index.json'
    digest = client.sha256_for(release, asset)
    client.download(asset, destination, expected_sha256=digest)
    return destination.read_bytes(), release
