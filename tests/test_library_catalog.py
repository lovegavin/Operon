"""Contract tests for ``operonsi.library_catalog``."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import operonsi.library_catalog as catalog
from operonsi.github_release import Asset, DigestMismatch, NotFound, Offline, Release


def _annotation(name, tags=(), categories=(), summary=''):
    return {
        'name': name,
        'display_name': name.title(),
        'summary': summary,
        'tags': list(tags),
        'categories': list(categories),
        'license': 'Apache-2.0',
        'author': 'OperonSI',
    }


def _entry(name='main', version='2.6.15', minimum='5.11.4', ops=1079, envs=20,
           tags=('protein', 'structure'), categories=('structural-biology',), summary='Built in'):
    return {
        'name': name,
        'channel': 'stable',
        'release_tag': f'library-v{version}',
        'library_version': version,
        'minimum_application': minimum,
        'operator_count': ops,
        'reader_count': 111,
        'environment_count': envs,
        'packages': [{'name': name, 'version': version}],
        'annotations': _annotation(name, tags, categories, summary),
        'description_path': 'library/README.md',
        'description_markdown': f'# {name}',
        'assets': [
            {'platform': 'windows', 'name': f'OperonSI-Library-v{version}-Windows.operon-library.zip',
             'url': f'https://github.com/acme/operonsi/releases/download/library-v{version}/'
                    f'OperonSI-Library-v{version}-Windows.operon-library.zip',
             'sha256': 'a' * 64, 'size_bytes': 7344333},
            {'platform': 'linux', 'name': f'OperonSI-Library-v{version}-Linux.operon-library.zip',
             'url': f'https://github.com/acme/operonsi/releases/download/library-v{version}/'
                    f'OperonSI-Library-v{version}-Linux.operon-library.zip',
             'sha256': 'b' * 64, 'size_bytes': 7344333},
        ],
    }


def _index(*entries):
    return {'format': catalog.INDEX_FORMAT, 'generated_at': '2026-12-03T00:00:00Z',
            'repository': 'acme/operonsi', 'libraries': list(entries)}


def test_search_exact_name_ranks_first():
    index = _index(_entry('amr', version='1.2.0', summary='antimicrobial resistance'),
                   _entry('main'))
    result = catalog.search(index, query='main')
    assert [row['name'] for row in result['libraries']] == ['main']
    assert result['count'] == 1
    assert '1 of 1' in result['message']


def test_search_matches_tags_and_categories():
    index = _index(_entry('main', tags=('protein', 'structure'),
                          categories=('structural-biology',)),
                   _entry('genomics', tags=('variant',), categories=('genomics',)))
    assert [row['name'] for row in catalog.search(index, tag='structure')['libraries']] == ['main']
    assert [row['name'] for row in catalog.search(index, category='genomics')['libraries']] == ['genomics']
    assert [row['name'] for row in catalog.search(index, query='variant')['libraries']] == ['genomics']


def test_search_without_query_lists_everything():
    result = catalog.search(_index(_entry('main'), _entry('amr', version='1.0.0')))
    assert result['total'] == 2
    assert result['count'] == 2


def test_search_marks_incompatible_minimum_application():
    index = _index(_entry('future', minimum='99.0.0'))
    result = catalog.search(index, query='future')
    row = result['libraries'][0]
    assert row['compatible'] is False
    assert '99.0.0' in row['reason']
    assert catalog.search(index, query='future', compatible_only=True)['count'] == 0


def test_search_selects_the_host_asset():
    index = _index(_entry('main'))
    row = catalog.search(index, query='main', platform='linux', arch='x64')['libraries'][0]
    assert row['asset']['platform'] == 'linux'


def test_search_reports_installed_libraries():
    index = _index(_entry('main'))
    row = catalog.search(index, query='main', installed={'main': {'version': '2.6.14'}})
    assert row['libraries'][0]['installed']['version'] == '2.6.14'


def test_describe_returns_markdown_and_rejects_unknown_names():
    index = _index(_entry('main'))
    described = catalog.describe(index, 'main')
    assert described['description_markdown'] == '# main'
    assert 'operators' in described['message']
    with pytest.raises(catalog.CatalogNotFound):
        catalog.describe(index, 'nope')


class FakeClient:
    repository = 'acme/operonsi'

    def __init__(self, index_payload=None, fail=None):
        self.index_payload = index_payload
        self.fail = fail

    def release(self, tag):
        if self.fail is not None:
            raise self.fail
        assert tag == 'library-index'
        return Release(tag='library-index', name='catalogue', version='',
                       draft=False, prerelease=False, published_at='',
                       assets=(Asset('library-index.json',
                                     'https://github.com/acme/operonsi/releases/download/'
                                     'library-index/library-index.json', 0, ''),))

    def sha256_for(self, release, asset):
        return ''

    def download(self, asset, destination, *, expected_sha256=None, progress=None):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(self.index_payload), encoding='utf-8')
        return destination


def test_fetch_index_caches_and_serves_offline(tmp_path):
    payload = _index(_entry('main'))
    client = FakeClient(payload)
    result = catalog.fetch_index(workspace=tmp_path, client=client)
    assert result['source'] == 'network'
    assert len(result['libraries']) == 1
    cached = catalog.fetch_index(workspace=tmp_path, offline=True)
    assert cached['source'] == 'cache'
    assert cached['stale'] is True
    assert 'cached catalogue' in cached['message']


def test_fetch_index_offline_without_cache_explains_itself(tmp_path):
    with pytest.raises(catalog.CatalogOffline) as error:
        catalog.fetch_index(workspace=tmp_path, offline=True)
    assert 'no catalogue is cached' in str(error.value)


def test_fetch_index_rejects_unknown_format(tmp_path):
    client = FakeClient({'format': 'nope', 'libraries': []})
    with pytest.raises(catalog.CatalogError):
        catalog.fetch_index(workspace=tmp_path, client=client)


def test_fetch_index_missing_release_is_explicit(tmp_path):
    client = FakeClient(fail=NotFound('404'))
    with pytest.raises(catalog.CatalogError) as error:
        catalog.fetch_index(workspace=tmp_path, client=client)
    assert 'No library-index release' in str(error.value)


def test_fetch_index_falls_back_to_cache_on_network_error(tmp_path):
    payload = _index(_entry('main'))
    catalog.fetch_index(workspace=tmp_path, client=FakeClient(payload))
    stale = catalog.fetch_index(workspace=tmp_path, client=FakeClient(fail=Offline('down')))
    assert stale['source'] == 'cache'
    assert stale['stale'] is True


@pytest.mark.parametrize(('platform', 'asset_index'), [('windows', 0), ('linux', 1)])
def test_install_hands_the_verified_bundle_to_the_installer(tmp_path, platform, asset_index):
    payload = b'bundle-bytes'
    index = _index(_entry('main', minimum='1.0.0'))
    target = index['libraries'][0]['assets'][asset_index]
    target['sha256'] = hashlib.sha256(payload).hexdigest()

    class Downloader(FakeClient):
        def download(self, asset, destination, *, expected_sha256=None, progress=None):
            destination = Path(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
            return destination

    seen = {}

    def installer(path):
        seen['path'] = Path(path)
        return {'state': 'installed', 'name': 'main'}

    receipt = catalog.install(index, 'main', installer=installer, workspace=tmp_path,
                              client=Downloader(payload), platform=platform, arch='x64')
    assert receipt['state'] == 'installed'
    assert seen['path'].name.endswith('.operon-library.zip')
    assert receipt['sha256'] == target['sha256']
    assert seen['path'].name == target['name']
    assert 'Installed' in receipt['message']


def test_install_rejects_an_incompatible_library(tmp_path):
    index = _index(_entry('future', minimum='99.0.0'))
    with pytest.raises(catalog.CatalogError):
        catalog.install(index, 'future', installer=lambda path: {}, workspace=tmp_path,
                        client=FakeClient())


def test_install_reports_unknown_names(tmp_path):
    with pytest.raises(catalog.CatalogNotFound):
        catalog.install(_index(), 'nope', installer=lambda path: {}, workspace=tmp_path,
                        client=FakeClient())


def test_install_detects_a_corrupted_download(tmp_path):
    payload = b'bundle-bytes'
    index = _index(_entry('main', minimum='1.0.0'))
    index['libraries'][0]['assets'][0]['sha256'] = 'c' * 64

    class Downloader(FakeClient):
        def download(self, asset, destination, *, expected_sha256=None, progress=None):
            destination = Path(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
            return destination

    with pytest.raises(DigestMismatch):
        catalog.install(index, 'main', installer=lambda path: {}, workspace=tmp_path,
                        client=Downloader(payload), platform='windows', arch='x64')


def test_catalog_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv('OPERONSI_CATALOG', 'off')
    with pytest.raises(catalog.CatalogDisabled):
        catalog.fetch_index(workspace=tmp_path, client=FakeClient(_index()))

def _multi_version_index():
    entries = [{'name': 'main', 'library_version': v, 'release_tag': f'library-v{v}',
                'minimum_application': '1.0.0', 'operator_count': 10, 'reader_count': 2,
                'environment_count': 3, 'annotations': {'display_name': f'main {v}'},
                'assets': [{'name': f'operonsi-library-main-v{v}.zip',
                            'url': f'https://example.invalid/{v}', 'size_bytes': 3,
                            'sha256': hashlib.sha256(b'zip').hexdigest(),
                            'platform': 'windows', 'arch': 'x64'}]}
               for v in ('2.6.16', '2.6.17', '2.6.18')]
    return {'format': catalog.INDEX_FORMAT, 'generated_at': '2026-12-03T00:00:00Z',
            'repository': 'acme/operonsi', 'libraries': entries}


def test_describe_defaults_to_the_newest_published_version():
    index = _multi_version_index()
    assert catalog.describe(index, 'main')['library_version'] == '2.6.18'
    assert catalog.describe(index, 'main', version='2.6.16')['library_version'] == '2.6.16'


def test_describe_reports_a_missing_requested_version():
    with pytest.raises(catalog.CatalogNotFound):
        catalog.describe(_multi_version_index(), 'main', version='9.9.9')


def test_install_honours_the_requested_version(tmp_path):
    index = _multi_version_index()
    seen = {}

    def installer(path):
        seen['path'] = path
        return {'state': 'installed', 'name': 'main'}

    class Client:
        def __init__(self, **kwargs):
            pass

        def download(self, asset, target, expected_sha256=None, progress=None):
            target = Path(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'zip')
            return target

    receipt = catalog.install(index, 'main', installer=installer, workspace=tmp_path,
                              client=Client(), version='2.6.17', platform='windows', arch='x64')
    assert receipt['library_version'] == '2.6.17'
    assert '2.6.17' in str(seen['path'])

