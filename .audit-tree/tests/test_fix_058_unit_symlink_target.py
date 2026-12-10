"""FIX-058: a database tree linked inside a resource root stays downloadable."""
from __future__ import annotations

import io
import os
import threading

import pytest

from src.web.resource_api import _download


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _entry(path):
    return {'path': path, 'url': 'https://example.invalid/data.bin', 'bytes': 4}


def _job():
    return {'bytes': 0, 'completed_bytes': 0, 'current': ''}


def test_download_follows_an_in_root_symlink(tmp_path):
    store = tmp_path / 'db'
    store.mkdir()
    root = tmp_path / 'resource'
    root.mkdir()
    os.symlink(store, root / 'uniref30', target_is_directory=True)

    def opener(url, start):
        return _Response(b'test')

    result = _download(_entry('uniref30/db.fa'), root, overwrite=True,
                       event=threading.Event(), job=_job(), opener=opener)
    assert result['path'] == 'uniref30/db.fa'
    assert (store / 'db.fa').read_bytes() == b'test'


def test_download_still_rejects_parent_traversal(tmp_path):
    root = tmp_path / 'resource'
    root.mkdir()
    with pytest.raises(ValueError, match='unsafe download path'):
        _download(_entry('../escape'), root, overwrite=True,
                  event=threading.Event(), job=_job(),
                  opener=lambda url, start: _Response(b''))
