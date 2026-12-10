"""Platform-limited resources report a terminal state instead of missing files.

The Vina executable only ships for Linux.  On Windows the download can never
finish, so the resource must say so and the environment that declares it must
stop blocking on it; otherwise ``core`` would stay incomplete forever.
"""

from __future__ import annotations

import io

import pytest

from src.web import resource_api


def test_current_platform_normalizes(monkeypatch):
    monkeypatch.setattr(resource_api.sys, 'platform', 'win32')
    assert resource_api._current_platform() == 'windows'
    monkeypatch.setattr(resource_api.sys, 'platform', 'darwin')
    assert resource_api._current_platform() == 'darwin'
    monkeypatch.setattr(resource_api.sys, 'platform', 'linux')
    assert resource_api._current_platform() == 'linux'


def test_resource_platforms_reads_the_manifest(tmp_path, monkeypatch):
    manifest = tmp_path / 'resources.json'
    manifest.write_text(
        '{"resources": [{"id": "vina", "platforms": ["linux"]}, {"id": "ccd"}]}',
        encoding='utf-8',
    )
    monkeypatch.setattr(resource_api, '_manifest', lambda root: manifest)
    monkeypatch.setattr(resource_api, '_code_root', lambda service: tmp_path)
    assert resource_api._resource_platforms(None) == {'vina': ['linux']}


def test_resource_platforms_tolerates_a_missing_manifest(monkeypatch):
    monkeypatch.setattr(resource_api, '_manifest',
                        lambda root: (_ for _ in ()).throw(ValueError('no manifest')))
    monkeypatch.setattr(resource_api, '_code_root', lambda service: '/nowhere')
    assert resource_api._resource_platforms(None) == {}


def test_card_ready_treats_unsupported_as_satisfied():
    assert resource_api.card_ready({'state': 'unsupported', 'files_missing': []})
    assert not resource_api.card_ready({'state': 'missing', 'files_missing': []})
