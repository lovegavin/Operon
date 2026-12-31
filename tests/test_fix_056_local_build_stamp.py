"""FIX-056: the cached local build identity must follow an in-place upgrade."""
from __future__ import annotations

import sys
import types

from src.web.remote_service import RemoteManager


class _Settings:
    def __init__(self, root):
        self.code_root = str(root)


class _Service:
    def __init__(self, root):
        self.root = str(root)
        self.directory = root / '.studio'
        self.directory.mkdir(parents=True, exist_ok=True)
        self.settings = _Settings(root)


def _install_stub(monkeypatch, calls):
    module = types.ModuleType('operonsi.build_identity')

    def build_identity(root, **kwargs):
        calls.append(str(root))
        return {'build_id': f'build-{len(calls)}', 'application': {'version': 'x'}}

    def matches(a, b):
        return bool(a and b and a.get('build_id') == b.get('build_id'))

    module.build_identity = build_identity
    module.matches = matches
    monkeypatch.setitem(sys.modules, 'operonsi.build_identity', module)


def test_identity_is_recomputed_after_upgrade(tmp_path, monkeypatch):
    calls = []
    _install_stub(monkeypatch, calls)
    root = tmp_path / 'app'
    (root / 'operonsi').mkdir(parents=True)
    (root / 'library').mkdir()
    (root / 'operonsi' / '__init__.py').write_text('__version__ = "1"', encoding='utf-8')
    (root / 'library' / 'registry.json').write_text('{"descriptors": []}', encoding='utf-8')
    manager = RemoteManager(_Service(root))

    first = manager.local_build()
    again = manager.local_build()
    assert first['build_id'] == 'build-1'
    assert again['build_id'] == 'build-1'
    assert len(calls) == 1

    # An upgrade rewrites the version module and the library in place.
    (root / 'operonsi' / '__init__.py').write_text('__version__ = "2"', encoding='utf-8')
    (root / 'library' / 'registry.json').write_text('{"descriptors": [1]}', encoding='utf-8')
    upgraded = manager.local_build()
    assert upgraded['build_id'] == 'build-2'
    assert len(calls) == 2


def test_invalidate_forces_a_recompute(tmp_path, monkeypatch):
    calls = []
    _install_stub(monkeypatch, calls)
    root = tmp_path / 'app'
    (root / 'operonsi').mkdir(parents=True)
    (root / 'operonsi' / '__init__.py').write_text('x', encoding='utf-8')
    manager = RemoteManager(_Service(root))
    manager.local_build()
    manager.invalidate_build()
    manager.local_build()
    assert len(calls) == 2
