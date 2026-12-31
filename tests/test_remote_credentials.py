"""All sessions below are synthetic and live only in the test directory."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from operonsi import remote_credentials as credentials

BINDING = {"local_actor": "alice", "peer": {"root": "root:lab", "account": "林"}, "verified": True}
TOKEN = "rses1_" + "a" * 64
OTHER = "rses1_" + "b" * 64


def _refused(operation, *args):
    with pytest.raises(credentials.CredentialError) as error:
        operation(*args)
    assert str(error.value) == "Remote credential unavailable"
    assert error.value.__context__ is None
    assert TOKEN not in "".join(traceback.format_exception(error.value))


def _saved(tmp_path):
    secrets = tmp_path / "secrets"
    ref = credentials.store(secrets, BINDING, TOKEN)
    return secrets, ref, secrets / "remote-sessions" / (ref + ".json")


def test_reference_is_opaque_and_bound_to_exact_identity(tmp_path):
    secrets, ref, path = _saved(tmp_path)
    assert re.fullmatch("[a-f0-9]{64}", ref)
    assert path.is_file() and list(path.parent.iterdir()) == [path]
    assert credentials.read(secrets, dict(reversed(BINDING.items())), ref) == TOKEN
    for different in (
        {}, {**BINDING, "local_actor": "bob"}, {**BINDING, "verified": 1},
        {**BINDING, "extra": 1}, {**BINDING, "peer": {"root": "elsewhere", "account": "林"}},
    ):
        for operation in (credentials.read, credentials.discard):
            _refused(operation, secrets, different, ref)
    assert credentials.read(secrets, BINDING, ref) == TOKEN
    assert credentials.discard(secrets, BINDING, ref) is None
    assert not path.exists()
    for operation in (credentials.read, credentials.discard):
        _refused(operation, secrets, BINDING, ref)


@pytest.mark.parametrize("bad", [None, 42, "", ".", "../other", "a" * 63, "Z" * 64, "a" * 64 + "\n"])
def test_invalid_arguments_do_not_create_directories(tmp_path, bad):
    secrets = tmp_path / "secrets"
    _refused(credentials.store, secrets, BINDING, bad)
    for operation in (credentials.read, credentials.discard):
        _refused(operation, secrets, BINDING, bad)
    assert not secrets.exists()


@pytest.mark.parametrize("binding", [None, [], {}, {"items": ("tuple",)}, {3: "key"},
                                     {"n": float("nan")}, {"text": "x" * 65536}])
def test_binding_must_round_trip_exactly(tmp_path, binding):
    _refused(credentials.store, tmp_path / "secrets", binding, TOKEN)
    assert not list(tmp_path.iterdir())


def test_rejects_duplicate_fields_corruption_and_records_moved_between_refs(tmp_path):
    secrets, ref, path = _saved(tmp_path)
    other = credentials.store(secrets, BINDING, OTHER)
    raw = path.read_bytes()
    for invalid in (b"{", b"{}", b" " * 65537, b"\xff", raw.replace(TOKEN.encode(), b"bad"),
                    b'{"token":"bad",' + raw[1:], (path.parent / (other + ".json")).read_bytes()):
        path.write_bytes(invalid)
        for operation in (credentials.read, credentials.discard):
            _refused(operation, secrets, BINDING, ref)
        assert path.read_bytes() == invalid
    assert credentials.read(secrets, BINDING, other) == OTHER


def test_hard_link_is_never_read_or_removed(tmp_path):
    secrets, ref, path = _saved(tmp_path)
    alias = tmp_path / "alias"
    alias.hardlink_to(path)
    for operation in (credentials.read, credentials.discard):
        _refused(operation, secrets, BINDING, ref)
    assert alias.samefile(path)
    alias.unlink()
    assert credentials.read(secrets, BINDING, ref) == TOKEN


def _link(path: Path, source: Path):
    if os.name != "nt":
        path.symlink_to(source, target_is_directory=source.is_dir())
    else:
        from _winapi import CreateJunction
        CreateJunction(str(source), str(path))


@pytest.mark.parametrize("level", ["parent", "secrets", "remote-sessions"])
def test_rejects_linked_directories_before_writing_or_reading(tmp_path, level):
    secrets, ref, path = _saved(tmp_path / "parent")
    victim = {"parent": secrets.parent, "secrets": secrets, "remote-sessions": path.parent}[level]
    moved = tmp_path / "moved"
    victim.rename(moved)
    _link(victim, moved)
    before = {p: p.read_bytes() for p in moved.rglob("*") if p.is_file()}
    _refused(credentials.store, secrets, BINDING, OTHER)
    for operation in (credentials.read, credentials.discard):
        _refused(operation, secrets, BINDING, ref)
    assert {p: p.read_bytes() for p in moved.rglob("*") if p.is_file()} == before


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes and special files")
def test_private_modes_and_unsafe_entries(tmp_path):
    secrets, ref, path = _saved(tmp_path)
    assert stat.S_IMODE(secrets.stat().st_mode) == stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for target, unsafe, original in ((path, 0o644, 0o600), (path.parent, 0o755, 0o700), (secrets, 0o777, 0o700)):
        target.chmod(unsafe)
        for operation in (credentials.read, credentials.discard):
            _refused(operation, secrets, BINDING, ref)
        if target != path:
            _refused(credentials.store, secrets, BINDING, OTHER)
        target.chmod(original)
    original = tmp_path / "original"
    path.rename(original)
    path.symlink_to(original)
    for operation in (credentials.read, credentials.discard):
        _refused(operation, secrets, BINDING, ref)
    assert path.is_symlink() and original.exists()
    path.unlink()
    os.mkfifo(path)
    _refused(credentials.read, secrets, BINDING, ref)


@pytest.mark.skipif(os.name != "nt", reason="Windows NTFS permissions")
def test_windows_restricts_the_acl_at_creation_and_detects_changed_acl(tmp_path, monkeypatch):
    command = """
    $ErrorActionPreference = 'Stop'
    $ownerSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $type = if ([System.IO.Directory]::Exists($env:TEST_ONLY_PATH)) { [System.IO.Directory] } else { [System.IO.File] }
    $acl = $type::GetAccessControl($env:TEST_ONLY_PATH)
    $sidType = [System.Security.Principal.SecurityIdentifier]
    $entries = @($acl.GetAccessRules($true, $true, $sidType))
    if (-not $acl.AreAccessRulesProtected -or $acl.GetOwner($sidType).Value -ne $ownerSid -or
        $entries.Count -ne 1 -or $entries[0].IdentityReference.Value -ne $ownerSid -or
        $entries[0].AccessControlType -ne 'Allow' -or $entries[0].IsInherited) { exit 2 }
    if ($env:TEST_ONLY_CHANGE -eq '1') {
        $group = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
        $extra = [System.Security.AccessControl.FileSystemAccessRule]::new($group, 'Read', 'Allow')
        $acl.AddAccessRule($extra)
        $type::SetAccessControl($env:TEST_ONLY_PATH, $acl)
    }
    """

    def check(path, change=False):
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                       env={**os.environ, "TEST_ONLY_PATH": str(path), "TEST_ONLY_CHANGE": str(int(change))},
                       check=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)

    publish = credentials._publish

    def inspect_temp(temp, target, parent):
        check(temp)
        publish(temp, target, parent)

    monkeypatch.setattr(credentials, "_publish", inspect_temp)
    secrets, ref, path = _saved(tmp_path)
    check(path.parent)
    check(path, change=True)
    _refused(credentials.read, secrets, BINDING, ref)
    _refused(credentials.discard, secrets, BINDING, ref)
    check(path.parent, change=True)
    _refused(credentials.store, secrets, BINDING, OTHER)


def test_duplicate_random_reference_never_overwrites_or_removes_original(tmp_path, monkeypatch):
    secrets, ref, path = _saved(tmp_path)
    original = path.read_bytes()
    monkeypatch.setattr(credentials, "token_hex", lambda n: ref if n == 32 else "e" * (2 * n))
    _refused(credentials.store, secrets, BINDING, OTHER)
    assert path.read_bytes() == original and list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("failure", ["short_write", "flush", "before", "after", "readback"])
def test_failure_cleans_only_its_own_record(tmp_path, monkeypatch, failure):
    secrets, ref, path = _saved(tmp_path)
    original = credentials._publish

    def interrupt(*args):
        if failure == "after":
            original(*args)
        raise OSError(TOKEN)

    with monkeypatch.context() as patch:
        if failure == "flush":
            patch.setattr(credentials.os, "fsync", interrupt)
        elif failure == "short_write":
            write = os.write
            patch.setattr(credentials.os, "write", lambda fd, raw: write(fd, raw[:10]))
        elif failure == "readback":
            patch.setattr(credentials, "_access", lambda *args, **kwargs: TOKEN)
        else:
            patch.setattr(credentials, "_publish", interrupt)
        _refused(credentials.store, secrets, BINDING, OTHER)
    assert list(path.parent.iterdir()) == [path]
    assert credentials.read(secrets, BINDING, ref) == TOKEN


def test_directory_change_during_publication_never_writes_to_replacement(tmp_path, monkeypatch):
    secrets, ref, path = _saved(tmp_path)
    initial = path.read_bytes()
    other = tmp_path / "replacement"
    other.mkdir()
    moved = tmp_path / "moved"
    publish = credentials._publish
    attempted = []

    def change_parent(*args):
        attempted.append(True)
        path.parent.rename(moved)  # Windows holds the directory open without delete sharing.
        _link(path.parent, other)
        publish(*args)

    monkeypatch.setattr(credentials, "_publish", change_parent)
    _refused(credentials.store, secrets, BINDING, OTHER)
    assert attempted and not list(other.iterdir())
    original = moved if moved.exists() else path.parent
    assert list(original.iterdir()) == [original / path.name]
    assert (original / path.name).read_bytes() == initial


@pytest.mark.parametrize("operation", [credentials.read, credentials.discard])
def test_record_swap_during_validation_is_neither_returned_nor_deleted(tmp_path, monkeypatch, operation):
    secrets, ref, path = _saved(tmp_path)
    other = credentials.store(secrets, BINDING, OTHER)
    different = path.parent / (other + ".json")
    original = credentials._encode
    expected = different.read_bytes()
    attempted = []

    def swap(*args):
        attempted.append(True)
        different.replace(path)
        return original(*args)

    monkeypatch.setattr(credentials, "_encode", swap)
    _refused(operation, secrets, BINDING, ref)
    assert attempted and path.exists()
    assert (different if different.exists() else path).read_bytes() == expected


def test_concurrent_first_logins_and_discard_are_isolated(tmp_path):
    secrets = tmp_path / "secrets"
    count = 10
    ready = Barrier(count)

    def login(index):
        binding = {**BINDING, "n": index}
        token = f"rses1_{index:064x}"
        ready.wait(timeout=20)
        ref = credentials.store(secrets, binding, token)
        assert credentials.read(secrets, binding, ref) == token
        return ref

    with ThreadPoolExecutor(max_workers=count) as pool:
        refs = list(pool.map(login, range(count)))
    assert len(set(refs)) == count
    assert len(list((secrets / "remote-sessions").iterdir())) == count

    def discard():
        ready.wait(timeout=20)
        try:
            credentials.discard(secrets, {**BINDING, "n": 0}, refs[0])
            return True
        except credentials.CredentialError:
            return False

    with ThreadPoolExecutor(max_workers=count) as pool:
        outcomes = list(pool.map(lambda i: discard(), range(count)))
    assert outcomes.count(True) == 1
    for index in range(1, count):
        assert credentials.read(secrets, {**BINDING, "n": index}, refs[index]) == f"rses1_{index:064x}"
