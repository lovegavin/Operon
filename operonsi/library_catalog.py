"""Search and install operator libraries published in the GitHub catalogue.

The catalogue is the ``library-index`` release asset built by
``scripts/build_library_index.py``.  It only carries metadata and release
asset digests; installing always goes through the regular library installer,
so a catalogue install is validated exactly like an uploaded bundle.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import __version__ as _application_version
from .github_release import (
    Asset,
    Client,
    DigestMismatch,
    GitHubError,
    NotFound,
    Offline,
    UnsupportedAsset,
    current_platform,
    file_digest,
    version_key,
)

INDEX_FORMAT = 'operonsi-library-index/1'
STATE_FORMAT = 'operonsi-library-catalog/1'
DEFAULT_LIMIT = 25
MAX_LIMIT = 100


class CatalogError(Exception):
    code = 'catalog_error'

    def __init__(self, message, *, detail=None):
        super().__init__(message)
        self.detail = detail


class CatalogDisabled(CatalogError):
    code = 'catalog_disabled'


class CatalogOffline(CatalogError):
    code = 'catalog_offline'


class CatalogNotFound(CatalogError):
    code = 'catalog_not_found'


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def catalog_enabled():
    value = os.environ.get('OPERONSI_CATALOG')
    if value is None:
        return True
    return str(value).strip().lower() not in {'0', 'false', 'no', 'off', 'disable', 'disabled'}


def catalog_directory(workspace):
    return Path(workspace) / 'tmp' / 'catalog'


def _index_path(workspace):
    return catalog_directory(workspace) / 'library-index.json'


def _meta_path(workspace):
    return catalog_directory(workspace) / 'library-index.meta.json'


def _read_cache(workspace):
    try:
        payload = json.loads(_index_path(workspace).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get('format') != INDEX_FORMAT:
        return None
    try:
        meta = json.loads(_meta_path(workspace).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        meta = {}
    payload['fetched_at'] = str(meta.get('fetched_at') or '')
    return payload


def _write_cache(workspace, payload, release_tag):
    directory = catalog_directory(workspace)
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / 'library-index.json.tmp'
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    os.replace(temporary, _index_path(workspace))
    _meta_path(workspace).write_text(json.dumps({
        'format': STATE_FORMAT,
        'fetched_at': _now(),
        'release_tag': release_tag,
    }, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def _validate_index(payload):
    if not isinstance(payload, dict):
        raise CatalogError('The catalogue index is not a JSON object.')
    if payload.get('format') != INDEX_FORMAT:
        raise CatalogError(f'Unsupported catalogue format {payload.get("format")!r}.')
    libraries = payload.get('libraries')
    if not isinstance(libraries, list):
        raise CatalogError('The catalogue index has no libraries list.')
    for item in libraries:
        if not isinstance(item, dict) or not str(item.get('name') or '').strip():
            raise CatalogError('The catalogue index contains an entry without a name.')
    return payload


def fetch_index(*, workspace, repository=None, client=None, offline=False, refresh=False,
                timeout=None):
    """Return the catalogue index, from the network or the last cached copy."""
    if not catalog_enabled():
        raise CatalogDisabled('The operator catalogue is disabled by OPERONSI_CATALOG.')
    cached = _read_cache(workspace)
    if offline and cached is not None:
        return dict(cached, source='cache', stale=True,
                    message='GitHub is unreachable; showing the cached catalogue.')
    client = client or Client(repository=repository, cache_dir=catalog_directory(workspace),
                              offline=offline, timeout=timeout)
    try:
        release = client.release('library-index')
        asset = release.asset('index')
        target = _index_path(workspace)
        digest = client.sha256_for(release, asset)
        client.download(asset, target, expected_sha256=digest)
        payload = _validate_index(json.loads(target.read_text(encoding='utf-8')))
    except Offline as error:
        if cached is not None:
            return dict(cached, source='cache', stale=True,
                        message=f'GitHub is unreachable ({error}); showing the cached catalogue.')
        raise CatalogOffline(f'GitHub is unreachable and no catalogue is cached: {error}') from None
    except UnsupportedAsset as error:
        raise CatalogError(f'The library-index release has no catalogue asset: {error}') from None
    except NotFound:
        raise CatalogError('No library-index release has been published yet.') from None
    except (GitHubError, ValueError, OSError) as error:
        if cached is not None:
            return dict(cached, source='cache', stale=True,
                        message=f'The catalogue could not be refreshed ({error}); '
                                'showing the cached copy.')
        raise CatalogError(f'The catalogue could not be fetched: {error}') from None
    _write_cache(workspace, payload, release.tag)
    stored = _read_cache(workspace) or payload
    return dict(stored, source='network', stale=False, release_tag=release.tag,
                message=f'Catalogue refreshed ({len(payload["libraries"])} libraries).')


def _version_at_least(version, minimum):
    try:
        return version_key(version) >= version_key(minimum)
    except ValueError:
        return False


def _entry_asset(entry, platform, arch):
    for candidate in entry.get('assets') or ():
        found = str(candidate.get('platform') or 'any')
        if found not in ('any', platform):
            continue
        return dict(candidate)
    return None


def _row(entry, *, platform, arch, installed, compatible_only):
    asset = _entry_asset(entry, platform, arch)
    annotations = entry.get('annotations') or {}
    compatible = _version_at_least(_application_version, entry.get('minimum_application') or '0')
    row = {
        'name': entry.get('name'),
        'display_name': annotations.get('display_name') or entry.get('name'),
        'summary': annotations.get('summary') or '',
        'tags': list(annotations.get('tags') or []),
        'categories': list(annotations.get('categories') or []),
        'license': annotations.get('license') or '',
        'author': annotations.get('author') or '',
        'library_version': entry.get('library_version'),
        'minimum_application': entry.get('minimum_application'),
        'channel': entry.get('channel') or 'stable',
        'release_tag': entry.get('release_tag'),
        'operator_count': entry.get('operator_count'),
        'reader_count': entry.get('reader_count'),
        'environment_count': entry.get('environment_count'),
        'source': 'catalog',
        'compatible': bool(compatible and asset is not None),
        'asset': asset,
        'installed': installed or None,
    }
    if not compatible:
        row['reason'] = (f'Requires OperonSI Studio {entry.get("minimum_application")} or newer '
                         f'(installed {_application_version}).')
    elif asset is None:
        row['reason'] = f'No package for {platform}/{arch} in release {entry.get("release_tag")}.'
    return row


def _tokens(query):
    return [token for token in str(query or '').lower().replace(',', ' ').split() if token]


def _score(entry, tokens):
    annotations = entry.get('annotations') or {}
    name = str(entry.get('name') or '').lower()
    display = str(annotations.get('display_name') or '').lower()
    summary = str(annotations.get('summary') or '').lower()
    tags = ' '.join(str(tag).lower() for tag in annotations.get('tags') or [])
    categories = ' '.join(str(item).lower() for item in annotations.get('categories') or [])
    score = 0
    for token in tokens:
        if token == name:
            score += 1000
        elif name.startswith(token):
            score += 500
        elif token in name:
            score += 300
        if token in tags:
            score += 150
        if token in categories:
            score += 150
        if token in display:
            score += 80
        if token in summary:
            score += 40
    return score


def search(index, *, query='', tag=None, category=None, channel=None,
           compatible_only=False, installed=None, platform=None, arch=None, limit=DEFAULT_LIMIT):
    """Rank catalogue entries against ``query`` and return rows with receipts."""
    if not isinstance(index, dict):
        raise CatalogError('No catalogue index is loaded.')
    platform = platform or current_platform()[0]
    arch = arch or current_platform()[1]
    installed = installed or {}
    tokens = _tokens(query)
    rows = []
    for entry in index.get('libraries') or ():
        if channel and str(entry.get('channel') or 'stable') != channel:
            continue
        annotations = entry.get('annotations') or {}
        if tag and str(tag).lower() not in [str(item).lower() for item in annotations.get('tags') or []]:
            continue
        if category and str(category).lower() not in [
                str(item).lower() for item in annotations.get('categories') or []]:
            continue
        score = _score(entry, tokens) if tokens else 1
        if tokens and score <= 0:
            continue
        row = _row(entry, platform=platform, arch=arch,
                   installed=installed.get(entry.get('name')), compatible_only=compatible_only)
        if compatible_only and not row['compatible']:
            continue
        row['score'] = score
        rows.append(row)
    rows.sort(key=lambda item: (-item['score'],
                                _version_key_or_zero(item.get('library_version')),
                                str(item.get('name') or '')))
    capped = rows[:max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))]
    message = (f'{len(capped)} of {len(rows)} catalogue libraries match'
               + (f' {query!r}' if query else '') + '.')
    return {'format': STATE_FORMAT, 'query': query, 'platform': platform, 'arch': arch,
            'count': len(capped), 'total': len(rows), 'libraries': capped,
            'source': index.get('source') or 'cache', 'stale': bool(index.get('stale')),
            'fetched_at': index.get('fetched_at') or '', 'message': message}


def _version_key_or_zero(version):
    try:
        return version_key(str(version or '0'))
    except ValueError:
        return (0,)


def describe(index, name, *, version=None, platform=None, arch=None, installed=None):
    """Return one catalogue entry with its description and asset.

    A catalogue keeps every published version of a library.  Without an
    explicit ``version`` the newest entry wins, so "install from the catalogue"
    means the newest release rather than whichever row happens to come first.
    """
    if not isinstance(index, dict):
        raise CatalogError('No catalogue index is loaded.')
    wanted = str(version or '').strip()
    matches = [entry for entry in index.get('libraries') or ()
               if str(entry.get('name') or '').lower() == str(name or '').lower()
               and (not wanted or str(entry.get('library_version') or '') == wanted)]
    if wanted and not matches:
        raise CatalogNotFound(f'No catalogue library named {name!r} at version {wanted!r}.')
    matches.sort(key=lambda item: _version_key_or_zero(item.get('library_version')), reverse=True)
    for entry in matches:
            row = _row(entry, platform=platform or current_platform()[0],
                       arch=arch or current_platform()[1],
                       installed=(installed or {}).get(entry.get('name')),
                       compatible_only=False)
            row['description_path'] = entry.get('description_path') or ''
            row['description_markdown'] = entry.get('description_markdown') or ''
            row['homepage'] = (entry.get('annotations') or {}).get('homepage') or ''
            row['message'] = (f'{row["display_name"]} {row["library_version"]} — '
                              f'{row["operator_count"]} operators, {row["environment_count"]} '
                              'environments.')
            return row
    raise CatalogNotFound(f'No catalogue library named {name!r}.')


def install(index, name, *, installer, workspace, client=None, repository=None,
            offline=False, progress=None, platform=None, arch=None, version=None):
    """Download the catalogue asset for ``name`` and hand it to ``installer``.

    ``installer`` receives the verified bundle path and must return a dict with
    at least ``{"state": "installed", "name": ...}``; the HTTP layer passes
    ``operonsi.library_install.install_library`` bound to the live plugin manager.
    """
    if not catalog_enabled():
        raise CatalogDisabled('The operator catalogue is disabled by OPERONSI_CATALOG.')
    if not callable(installer):
        raise CatalogError('No library installer is available in this process.')
    entry = describe(index, name, version=version, platform=platform, arch=arch)
    if not entry['compatible']:
        raise CatalogError(f'{name} cannot be installed: {entry.get("reason") or "incompatible"}')
    asset_doc = entry['asset'] or {}
    if not asset_doc.get('url'):
        raise CatalogError(f'{name} has no download asset in the catalogue.')
    asset = Asset(name=asset_doc['name'], url=asset_doc['url'],
                  size_bytes=int(asset_doc.get('size_bytes') or 0),
                  sha256=str(asset_doc.get('sha256') or ''))
    target = catalog_directory(workspace) / str(entry['library_version']) / asset.name
    client = client or Client(repository=repository, cache_dir=catalog_directory(workspace),
                              offline=offline)
    destination = client.download(asset, target, expected_sha256=asset.sha256, progress=progress)
    destination = Path(destination)
    digest = file_digest(destination)
    if asset.sha256 and digest != asset.sha256.lower():
        raise DigestMismatch(f'{asset.name} changed after download.', expected=asset.sha256,
                             actual=digest)
    result = installer(destination) or {}
    record = {
        'format': STATE_FORMAT,
        'state': str(result.get('state') or 'installed'),
        'name': entry['name'],
        'library_version': entry['library_version'],
        'release_tag': entry.get('release_tag'),
        'asset': asset.name,
        'path': str(destination),
        'sha256': digest,
        'size_bytes': destination.stat().st_size,
        'installed_at': _now(),
        'result': result,
    }
    return dict(record, message=f'Installed {entry["display_name"]} {entry["library_version"]} '
                                f'from {entry.get("release_tag") or "the catalogue"}.')
