"""Private storage for the remote sign-in referenced by a local profile."""

from __future__ import annotations

import json
import os
import re
import stat
from contextlib import ExitStack, contextmanager
from functools import wraps
from pathlib import Path
from secrets import token_hex

from .bytecode import io_path

_REF = re.compile(r"[0-9a-f]{64}")
_TOKEN = re.compile(r"rses1_[0-9a-f]{64}")
_LIMIT = 65536


class CredentialError(Exception):
    """No diagnostic from the filesystem or the record may escape this boundary."""


def _private(operation):
    @wraps(operation)
    def safe(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except Exception:
            pass
        # Drop the exception context as well as the original message.
        raise CredentialError("Remote credential unavailable")
    return safe


def _require(valid):
    if not valid:
        raise ValueError


def _encode(binding, ref, token):
    _require(isinstance(binding, dict) and binding and _REF.fullmatch(ref) and _TOKEN.fullmatch(token))
    document = {"binding": binding, "ref": ref, "token": token}
    raw = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode()
    _require(len(raw) <= _LIMIT and json.loads(raw) == document)
    return raw


if os.name == "nt":
    import ctypes as ct
    import msvcrt
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR, LPWSTR

    _kernel = ct.WinDLL("kernel32", use_last_error=True)
    _security = ct.WinDLL("advapi32", use_last_error=True)
    _ptr = ct.c_void_p
    _out = ct.byref

    class _Attributes(ct.Structure):
        _fields_ = [("size", DWORD), ("descriptor", _ptr), ("inherit_handle", BOOL)]

    def _signature(api, name, result, *args):
        fn = getattr(api, name)
        fn.argtypes, fn.restype = args, result
        return fn

    _drive_type = _signature(_kernel, "GetDriveTypeW", DWORD, LPCWSTR)
    _free = _signature(_kernel, "LocalFree", _ptr, _ptr)
    _close = _signature(_kernel, "CloseHandle", BOOL, HANDLE)
    _mkdir = _signature(_kernel, "CreateDirectoryW", BOOL, LPCWSTR, _ptr)
    _open = _signature(_kernel, "CreateFileW", HANDLE, LPCWSTR, DWORD, DWORD, _ptr, DWORD, DWORD, HANDLE)
    _set_info = _signature(_kernel, "SetFileInformationByHandle", BOOL, HANDLE, DWORD, _ptr, DWORD)
    _process_token = _signature(_security, "OpenProcessToken", BOOL, HANDLE, DWORD, _ptr)
    _token_info = _signature(_security, "GetTokenInformation", BOOL, HANDLE, DWORD, _ptr, DWORD, _ptr)
    _sid_text = _signature(_security, "ConvertSidToStringSidW", BOOL, _ptr, _ptr)
    _parse_sd = _signature(_security, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                           BOOL, LPCWSTR, DWORD, _ptr, _ptr)
    _format_sd = _signature(_security, "ConvertSecurityDescriptorToStringSecurityDescriptorW",
                            BOOL, _ptr, DWORD, DWORD, _ptr, _ptr)
    _get_sd = _signature(_security, "GetSecurityInfo", DWORD, HANDLE, DWORD, DWORD, _ptr, _ptr, _ptr, _ptr, _ptr)

    def _user_sid():
        token, sid = HANDLE(), LPWSTR()
        _require(_process_token(HANDLE(-1), 8, _out(token)))  # TOKEN_QUERY
        try:
            buffer = ct.create_string_buffer(256)  # TOKEN_USER and the SID
            _require(_token_info(token, 1, buffer, len(buffer), _out(DWORD())))
            _require(_sid_text(_ptr.from_buffer(buffer), _out(sid)))
            try:
                return sid.value
            finally:
                _free(sid)
        finally:
            _close(token)

    def _sddl(descriptor):
        text = LPWSTR()
        _require(_format_sd(descriptor, 1, 5, _out(text), None))  # owner and DACL
        try:
            return text.value
        finally:
            _free(text)

    def _acl(stack, sid, directory):
        # Apply the protected ACL at creation, before writing even a temporary record.
        flags = "OICI" if directory else ""
        descriptor = _ptr()
        _require(_parse_sd(f"O:{sid}D:P(A;{flags};FA;;;{sid})", 1, _out(descriptor), None))
        stack.callback(_free, descriptor)
        return _Attributes(ct.sizeof(_Attributes), descriptor, False)

    def _win_open(path, *, directory=False, create=None, discard=False, private=True):
        # Request FILE_TRAVERSE as well as FILE_READ_ATTRIBUTES. Windows
        # disregards the sharing mode on handles opened only for metadata.
        access = (0x000200A0 if private else 0xA0) if directory else 0x80000000
        if create:
            access |= 0x40000000  # GENERIC_WRITE
        if discard:
            access |= 0x10000  # DELETE
        # Do not follow reparse points or share delete access on any ancestor.
        handle = _open(str(path), access, 3 if directory else 1, _out(create) if create else None,
                       1 if create else 3, 0x00200000 | (0x02000000 if directory else 0), None)
        if handle == _ptr(-1).value:
            raise ct.WinError(ct.get_last_error())
        try:
            return msvcrt.open_osfhandle(handle, os.O_BINARY | (os.O_WRONLY if create else os.O_RDONLY))
        except BaseException:
            _close(handle)
            raise

    def _win_check(fd, acl):
        descriptor = _ptr()
        handle = msvcrt.get_osfhandle(fd)
        _require(_get_sd(handle, 1, 5, None, None, None, None, _out(descriptor)) == 0)
        try:
            # Compare canonical Windows SDDL, including the owner and protection bit.
            _require(_sddl(descriptor) == _sddl(acl.descriptor))
        finally:
            _free(descriptor)


def _check(fd, acl, *, directory=False):
    info = os.fstat(fd)
    if directory:
        _require(stat.S_ISDIR(info.st_mode))
    else:
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= _LIMIT)
    if os.name == "nt":
        _win_check(fd, acl)
    else:
        _require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == (0o700 if directory else 0o600))
    return info


def _plain(info):
    return not (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


@contextmanager
def _directory(secrets, *, create=False):
    # POSIX lookups stay relative to pinned descriptors. On Windows each open
    # ancestor denies deletion while the next component is being inspected.
    root = Path(secrets).absolute()
    _require(".." not in root.parts and root.name)
    folder = io_path(root / "remote-sessions")
    with ExitStack() as stack:
        private_dir = private_file = parent = None
        if os.name == "nt":
            _require(_drive_type(folder.anchor) in (2, 3, 6))
            sid = _user_sid()
            private_dir, private_file = _acl(stack, sid, True), _acl(stack, sid, False)
        pinned = []
        for path in (*reversed(folder.parents), folder):
            name = path if parent is None else path.name
            try:
                info = os.lstat(name, dir_fd=parent)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    if os.name == "nt":
                        if not _mkdir(str(path), _out(private_dir)):
                            raise ct.WinError(ct.get_last_error())
                    else:
                        os.mkdir(name, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass  # Another login created it. Validate it just like any existing directory.
                info = os.lstat(name, dir_fd=parent)
            _require(_plain(info) and stat.S_ISDIR(info.st_mode))
            if os.name == "nt":
                fd = _win_open(path, directory=True, private=path == folder)
            else:
                # Ancestor traversal only requires search permission.
                access = os.O_RDONLY if path == folder else getattr(os, "O_PATH", os.O_RDONLY)
                fd = os.open(name, access | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                parent = fd
            stack.callback(os.close, fd)
            opened = os.fstat(fd)
            _require(os.path.samestat(info, opened))
            if path == folder:
                _check(fd, private_dir, directory=True)
            elif path == folder.parent and os.name == "posix":
                _require(opened.st_uid == os.geteuid() and not opened.st_mode & 0o022)
            pinned.append((path, opened))

        def verify():
            for path, opened in pinned:
                current = path.lstat()
                _require(_plain(current) and os.path.samestat(current, opened))
            _check(fd, private_dir, directory=True)

        yield folder if os.name == "nt" else Path(), parent, private_file, verify


def _publish(temp, target, parent):
    # Neither publication primitive can replace a pre-existing reference.
    if os.name == "nt":
        os.rename(temp, target)
    else:
        os.link(temp, target, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)


@_private
def store(secrets: Path, binding: dict, token: str) -> str:
    ref = token_hex(32)
    content = _encode(binding, ref, token)
    with _directory(secrets, create=True) as (directory, parent, acl, verify):
        temp = directory / ("." + token_hex(16) + ".tmp")
        target = directory / (ref + ".json")
        if os.name == "nt":
            fd = _win_open(temp, create=acl)
        else:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        original = None
        try:
            try:
                original = os.fstat(fd)
                _check(fd, acl)
                _require(os.write(fd, content) == len(content))
                os.fsync(fd)
                _require(_check(fd, acl).st_size == len(content))
            finally:
                os.close(fd)
            verify()
            _require(os.path.samestat(original, os.lstat(temp, dir_fd=parent)))
            _publish(temp, target, parent)
            if os.name != "nt":
                os.unlink(temp, dir_fd=parent)
            if parent is not None:
                os.fsync(parent)
            verify()
            final = os.lstat(target, dir_fd=parent)
            _require(final.st_nlink == 1 and os.path.samestat(original, final))
            _require(_access(secrets, binding, ref, remove=False) == token)
            return ref
        except BaseException:
            # Do not remove an unrelated file on a reference collision, or
            # a replacement if a directory entry changed during publication.
            for entry in (target, temp):
                try:
                    if original is not None and os.path.samestat(os.lstat(entry, dir_fd=parent), original):
                        os.unlink(entry, dir_fd=parent)
                except OSError:
                    pass
            raise


def _access(secrets, binding, ref, *, remove):
    _require(_REF.fullmatch(ref))
    with _directory(secrets) as (directory, parent, acl, verify):
        path = directory / (ref + ".json")
        before = os.lstat(path, dir_fd=parent)
        _require(_plain(before) and stat.S_ISREG(before.st_mode) and before.st_nlink == 1)
        if os.name == "nt":
            fd = _win_open(path, discard=remove)
        else:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            opened = _check(fd, acl)
            _require(os.path.samestat(before, opened))
            raw = stream.read(opened.st_size + 1)
            token = json.loads(raw)["token"]
            _require(_encode(binding, ref, token) == raw)
            verify()
            after = _check(fd, acl)
            _require(os.path.samestat(after, os.lstat(path, dir_fd=parent))
                     and opened.st_size == len(raw) == after.st_size
                     and opened.st_mtime_ns == after.st_mtime_ns and opened.st_ctime_ns == after.st_ctime_ns)
            if not remove:
                return token
            if os.name == "nt":
                flag = ct.c_ubyte(1)
                _require(_set_info(msvcrt.get_osfhandle(fd), 4, _out(flag), ct.sizeof(flag)))  # FileDispositionInfo
            else:
                os.unlink(path, dir_fd=parent)
                os.fsync(parent)


@_private
def read(secrets: Path, binding: dict, ref: str) -> str:
    return _access(secrets, binding, ref, remove=False)


@_private
def discard(secrets: Path, binding: dict, ref: str) -> None:
    _access(secrets, binding, ref, remove=True)
