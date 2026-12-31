"""Conflict cases must be refused, not resolved (CAPSULE-MANIFEST-v1 5). Red until M2 (D17)."""

import io
import tarfile
import zipfile

import pytest

from operonsi.contracts.base import ContractError
from operonsi.environment_store import builders


def write_zip(path, entries):
    with zipfile.ZipFile(path, 'w') as archive:
        for name, payload in entries:
            archive.writestr(name, payload)


def write_tar(path, entries):
    with tarfile.open(path, 'w') as archive:
        for name, payload in entries:
            info = tarfile.TarInfo(name)
            data = payload.encode()
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def write_zip_symlink(path):
    info = zipfile.ZipInfo('pkg/link')
    info.external_attr = 0o120777 << 16
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('pkg/real.txt', 'real')
        archive.writestr(info, 'pkg/real.txt')


def write_tar_symlink(path):
    with tarfile.open(path, 'w') as archive:
        info = tarfile.TarInfo('pkg/real.txt')
        data = b'real'
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo('pkg/link')
        link.type = tarfile.SYMTYPE
        link.linkname = 'pkg/real.txt'
        archive.addfile(link)


def assert_rejected(archive, destination, fmt):
    with pytest.raises(ContractError) as excinfo:
        builders.extract_locked(archive, destination, format=fmt, maximum=1024)
    assert excinfo.value.code == 'capsule_path_rejected', excinfo.value.code


def test_an_identical_zip_member_cannot_repeat(tmp_path):
    archive = tmp_path / 'vendor.zip'
    write_zip(archive, [('pkg/data.txt', 'one'), ('pkg/data.txt', 'one')])
    assert_rejected(archive, tmp_path / 'out', 'zip')


def test_a_conflicting_zip_member_cannot_overwrite(tmp_path):
    archive = tmp_path / 'conflict.zip'
    write_zip(archive, [('pkg/data.txt', 'first'), ('pkg/data.txt', 'second')])
    assert_rejected(archive, tmp_path / 'out', 'zip')


def test_a_repeated_tar_member_is_rejected(tmp_path):
    archive = tmp_path / 'vendor.tar'
    write_tar(archive, [('pkg/data.txt', 'one'), ('pkg/data.txt', 'one')])
    assert_rejected(archive, tmp_path / 'out', 'tar')


def test_a_zip_symlink_is_not_materialized(tmp_path):
    archive = tmp_path / 'links.zip'
    write_zip_symlink(archive)
    assert_rejected(archive, tmp_path / 'out', 'zip')


def test_a_tar_link_is_not_materialized(tmp_path):
    archive = tmp_path / 'links.tar'
    write_tar_symlink(archive)
    assert_rejected(archive, tmp_path / 'out', 'tar')
