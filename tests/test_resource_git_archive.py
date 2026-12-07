"""Tests for the GitHub archive fallback used when git cannot check out.

The download is served from an in-memory tarball so the tests stay offline and
pin the layout rules: a repository tarball lays out exactly the same files as a
git checkout, honouring the declared ``subdir``.
"""
from __future__ import annotations

import io
import tarfile
import threading
from pathlib import Path

from src.web import resource_api


def _tarball(root: str, subdir: str, name: str, payload: bytes) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as bundle:
        directory = tarfile.TarInfo(root + '/' + subdir)
        directory.type = tarfile.DIRTYPE
        directory.mode = 0o755
        bundle.addfile(directory)
        data = tarfile.TarInfo(root + '/' + subdir + '/' + name)
        data.size = len(payload)
        data.mode = 0o644
        bundle.addfile(data, io.BytesIO(payload))
    return buffer.getvalue()


def test_github_url_maps_to_codeload_archive():
    assert resource_api._git_archive_url(
        'https://github.com/aqlaboratory/openfold.git', 'main') == (
        'https://codeload.github.com/aqlaboratory/openfold/tar.gz/main')
    assert resource_api._git_archive_url(
        'https://github.com/dauparas/ProteinMPNN', '') == (
        'https://codeload.github.com/dauparas/ProteinMPNN/tar.gz/HEAD')


def test_non_github_remotes_keep_the_git_client():
    assert resource_api._git_archive_url('https://gitlab.com/team/repo.git', 'main') == ''
    assert resource_api._git_archive_url('ssh://host/repo.git', 'main') == ''


def test_archive_fetch_lays_out_the_declared_subdirectory(tmp_path, monkeypatch):
    payload = b'model weights' * 64
    archive = _tarball('openfold-2.0.1', 'openfold', 'weights.pt', payload)

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(resource_api, '_open_remote',
                        lambda url, offset=0: Response(archive))
    target = tmp_path / 'openfold'
    result = resource_api._archive_fetch(
        'https://codeload.github.com/aqlaboratory/openfold/tar.gz/main',
        'openfold', target, event=threading.Event(), job={}, emit=lambda line: None)
    assert result['status'] == 'cloned'
    assert (target / 'weights.pt').read_bytes() == payload
    assert not (target / '.git').exists()
