"""Index maintenance must not be defeated by an unsupported lock primitive."""
from __future__ import annotations

import json
from pathlib import Path

from operonsi import registry


def test_build_still_writes_when_file_locking_is_unavailable(tmp_path, monkeypatch):
    root = tmp_path / 'seed'
    (root / 'src' / 'reader' / 'readers').mkdir(parents=True)
    (root / 'operonsi').mkdir(parents=True)
    (root / 'src' / 'web').mkdir(parents=True)

    monkeypatch.setattr(registry, 'source_root', lambda explicit=None: root)
    descriptor = {
        'id': 'TinyReader', 'kind': 'reader', 'protocol_version': 1,
        'protocol_revision': '1.0', 'extensions': ['.txt'],
        'entry_point': 'src.reader.readers.tiny_reader:TinyReader',
        'code_sha': 'a' * 64, 'declaration_sha': 'b' * 64,
    }
    monkeypatch.setattr(registry, 'scan_sources',
                        lambda root, warnings_out=None, **kwargs: ([(descriptor, None, None)], []))
    monkeypatch.setattr(registry, 'package_manifest', lambda descriptors, previous, root: {
        'protocol_version': 1, 'packages': [{'name': 'tiny', 'version': '0.0.1'}],
    })
    monkeypatch.setattr('operonsi_sdk.protocol.catalog_entry',
                        lambda descriptor: {'id': descriptor['id']})
    monkeypatch.setattr(registry, 'build_routes', lambda root, catalog, previous, routes: (
        {'schema_version': 1, 'routes': []}, []))

    class BrokenLock:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            raise OSError(1, 'function is incorrect')

        def __exit__(self, *exc_info):
            return False

    monkeypatch.setattr('src.web.storage.FileLock', BrokenLock)
    monkeypatch.setattr('src.web.storage.atomic_json',
                        lambda path, data: Path(path).write_text(
                            json.dumps(data), encoding='utf-8'))

    report = registry.maintain('build', root=root, scope='packages')
    assert report['written'], report
    assert any('file locking is unavailable' in entry['warning']
               for entry in report['warnings']), report['warnings']
    written = Path(report['written'][0])
    assert json.loads(written.read_text(encoding='utf-8'))['protocol_version'] == 1
