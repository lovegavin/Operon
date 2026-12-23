"""Prepare account-local CSV inputs for freezing under docs/protocol/capsule.md."""

import errno
import hashlib
import io
import os
import re
import stat
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .analysis import AnalysisError, Workspace, _MAX_INPUT, _encode, read_csv_stream
from .bytecode import io_path
from .graphs.bindings import _filename


def directory(workspace: Workspace) -> Path:
    """The server supplies a verified Workspace. Never fall back to a reusable username."""
    return workspace.base / 'inputs'


def _parts(path, *, file=False):
    if not file and path == '':
        return []
    try:
        parts = path.split('/') if isinstance(path, str) else []
        if not parts or (file and not parts[-1].lower().endswith('.csv')):
            raise ValueError
        for part in parts:
            _filename(part, 'input')
        return parts
    except ValueError:
        raise AnalysisError('invalid_argument', 'Expected a relative workspace CSV path') from None


def _plain(info):
    return not (stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _regular(info):
    return _plain(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def _open(path, parent, *, folder, share_writes=False):
    if os.name == 'nt':
        import _winapi
        import msvcrt

        # FILE_FLAG_BACKUP_SEMANTICS permits directories. Open the reparse point
        # itself and deny deletion. Directories must allow child creation and renames.
        flags = 0x02000000 | 0x00200000
        share = 3 if folder and share_writes else 1  # FILE_SHARE_READ and optionally FILE_SHARE_WRITE
        handle = _winapi.CreateFile(str(io_path(path)), _winapi.GENERIC_READ, share, 0, _winapi.OPEN_EXISTING, flags, 0)
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except OSError:
            _winapi.CloseHandle(handle)
            raise
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    if folder:
        flags |= os.O_DIRECTORY
    return os.open(path if parent is None else path.name, flags, dir_fd=parent)


def _lstat(path, parent):
    if os.name == 'nt' or parent is None:
        return io_path(path).lstat()
    return os.stat(path.name, dir_fd=parent, follow_symlinks=False)


def _folder(workspace, parts, *, create=False):
    relative = directory(workspace).relative_to(workspace.data)
    return _pinned_directory(workspace.data, (*relative.parts, *parts), create=create)


@contextmanager
def _pinned_directory(start, parts, *, create=False, protected=()):
    # Pin directories including the account boundary, not only the final filename.
    reserved = []
    for path in protected:
        try:
            reserved.append(io_path(path).stat())
        except FileNotFoundError:
            pass
    with ExitStack() as stack:
        folder, parent = start, None
        pinned = []
        for name in (None, *parts):
            if name is not None:
                folder /= name
            try:
                info = _lstat(folder, parent)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    if os.name == 'nt' or parent is None:
                        os.mkdir(io_path(folder), 0o700)
                    else:
                        os.mkdir(folder.name, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass  # Another writer won. Validate the new entry before traversing it.
                info = _lstat(folder, parent)
            if not _plain(info) or not stat.S_ISDIR(info.st_mode):
                raise AnalysisError('input_unavailable', 'Expected a workspace directory')
            parent = _open(folder, parent, folder=True, share_writes=True)
            stack.callback(os.close, parent)
            opened = os.fstat(parent)
            if not _plain(opened) or not os.path.samestat(info, opened):
                raise AnalysisError('input_changed', 'Workspace directory changed')
            if any(os.path.samestat(opened, item) for item in reserved):
                raise AnalysisError('invalid_output_dir', 'Choose a directory outside root data and secrets')
            pinned.append((folder, opened))

        def verify():
            for path, opened in pinned:
                current = io_path(path).lstat()
                if not _plain(current) or not os.path.samestat(current, opened):
                    raise AnalysisError('input_changed', 'Workspace directory changed')

        yield folder, parent, verify
        verify()


@contextmanager
def _errors():
    try:
        yield
    except FileNotFoundError:
        raise AnalysisError('not_found', 'Workspace input not found') from None
    except (OSError, ValueError, OverflowError):
        raise AnalysisError('input_unavailable', 'Cannot access workspace inputs') from None


def list_files(workspace: Workspace, path: str = '') -> dict:
    """One directory of relative names and sizes, without reading file contents."""
    directories, files = [], []
    with _errors():
        try:
            with _folder(workspace, _parts(path)) as (folder, fd, _):
                for name in sorted(os.listdir(io_path(folder) if os.name == 'nt' else fd)):
                    try:
                        _filename(name, 'input')
                        info = _lstat(folder / name, fd)
                    except (ValueError, FileNotFoundError):
                        continue
                    relative = path + '/' + name if path else name
                    if _plain(info) and stat.S_ISDIR(info.st_mode):
                        directories.append(relative)
                    elif name.lower().endswith('.csv') and _regular(info):
                        files.append({'path': relative, 'bytes': info.st_size})
        except FileNotFoundError:
            if path:
                raise
            return {'directories': [], 'files': []}
    return {'directories': directories, 'files': files}


@contextmanager
def _read(workspace, path):
    parts = _parts(path, file=True)
    with _folder(workspace, parts[:-1]) as (folder, fd, _):
        source = folder / parts[-1]
        before = _lstat(source, fd)
        if not _regular(before):
            raise AnalysisError('input_unavailable', 'Expected a regular CSV file without links')
        with os.fdopen(_open(source, fd, folder=False), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if not _regular(opened) or not os.path.samestat(before, opened):
                raise AnalysisError('input_changed', 'File changed before reading')
            try:
                text = read_csv_stream(stream)
            except AnalysisError:
                raise AnalysisError('invalid_inputs', 'Expected non-empty UTF-8 CSV up to 1 MiB') from None
            data = text.encode('utf-8')

            def verify():
                after = os.fstat(stream.fileno())
                if (not _regular(after) or not os.path.samestat(after, _lstat(source, fd))
                        or opened.st_size != len(data) or after.st_size != len(data)
                        or opened.st_mtime_ns != after.st_mtime_ns or opened.st_ctime_ns != after.st_ctime_ns):
                    raise AnalysisError('input_changed', 'File changed while reading')

            verify()
            yield {'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}, text
            verify()


def _stage(folder, parent, name=None):
    # Linux can publish an anonymous file by descriptor, without a second link.
    if name is None and hasattr(os, 'O_TMPFILE') and os.path.isdir('/proc/self/fd'):
        try:
            return os.open('.', os.O_TMPFILE | os.O_WRONLY, 0o600, dir_fd=parent), None
        except OSError as error:
            if error.errno not in (errno.EOPNOTSUPP, errno.EISDIR, errno.EINVAL):
                raise
    if name is None:
        name = '.' + uuid.uuid4().hex + '.tmp'
    if os.name == 'nt':
        import _winapi
        import msvcrt

        temp = io_path(folder / name)
        handle = _winapi.CreateFile(str(temp), _winapi.GENERIC_WRITE, 0, 0, 1, 0, 0)  # CREATE_NEW
        try:
            return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY), temp
        except OSError:
            _winapi.CloseHandle(handle)
            raise
    return os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent), name


def _write_staged(stream, temp, data):
    if stream.write(data) != len(data):
        raise OSError
    stream.flush()
    os.fsync(stream.fileno())
    staged = os.fstat(stream.fileno())
    if (not _plain(staged) or not stat.S_ISREG(staged.st_mode) or staged.st_size != len(data)
            or staged.st_nlink != int(temp is not None)):
        raise AnalysisError('input_changed', 'Staged file changed')
    return staged


def _move_staged(folder, parent, verify, temp, staged, name):
    verify()
    current = _lstat(folder / temp, parent)
    if not _regular(current) or not os.path.samestat(staged, current):
        raise AnalysisError('input_changed', 'Staged file changed')
    if os.name == 'nt':
        os.rename(io_path(folder / temp), io_path(folder / name))  # Refuses an existing destination.
    else:
        os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        os.unlink(temp, dir_fd=parent)
    _check_published(folder, parent, staged, name)


def _check_published(folder, parent, staged, name):
    if os.name != 'nt':
        os.fsync(parent)
    final = _lstat(folder / name, parent)
    if not _regular(final) or not os.path.samestat(staged, final):
        raise AnalysisError('input_changed', 'Published file changed')


def _publish_csv(folder, parent, verify, name, data):
    descriptor, temp = _stage(folder, parent)
    original = None
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            original = os.fstat(descriptor)
            staged = _write_staged(stream, temp, data)
            if temp is None:
                verify()
                os.link('/proc/self/fd/' + str(descriptor), name, dst_dir_fd=parent, follow_symlinks=True)
                _check_published(folder, parent, staged, name)
                return
        _move_staged(folder, parent, verify, temp, staged, name)
        temp = None
    finally:
        if temp is not None and original is not None:
            try:
                if os.path.samestat(original, _lstat(folder / temp, parent)):
                    os.unlink(temp, dir_fd=None if os.name == 'nt' else parent)
            except FileNotFoundError:
                pass


def import_csv(workspace: Workspace, path: str, csv: str) -> dict:
    """Publish one complete input without replacing a previous file (docs/protocol/capsule.md)."""
    parts = _parts(path, file=True)
    try:
        if not isinstance(csv, str) or len(csv) > _MAX_INPUT:
            raise ValueError
        data = csv.encode('utf-8')
        read_csv_stream(io.BytesIO(data))
    except (ValueError, AnalysisError):
        raise AnalysisError('invalid_inputs', 'Expected non-empty UTF-8 CSV up to 1 MiB') from None

    with _errors(), _folder(workspace, parts[:-1], create=True) as (folder, parent, verify):
        if os.name == 'posix':
            # On filesystems without anonymous files, link/unlink briefly has two names.
            # Serialize importers until the new entry has its permanent link count.
            import fcntl
            fcntl.flock(parent, fcntl.LOCK_EX)
        try:
            _lstat(folder / parts[-1], parent)
        except FileNotFoundError:
            try:
                _publish_csv(folder, parent, verify, parts[-1], data)
            except FileExistsError:
                pass  # Another importer published first. Compare against its complete file.
        try:
            with _read(workspace, path) as (metadata, text):
                if text == csv:
                    return metadata
        except AnalysisError as error:
            if error.code != 'invalid_inputs':
                raise
        raise AnalysisError('input_conflict', 'A different file already exists at this path')


def inspect_file(workspace: Workspace, path: str) -> dict:
    with _errors(), _read(workspace, path) as (metadata, _):
        return metadata


def build(workspace: Workspace, revision: str, files: dict) -> dict:
    """Bind each graph input to the metadata returned by inspect_file."""
    with _errors():
        inputs = workspace.show(revision)['graph']['inputs']
        if not isinstance(files, dict) or files.keys() != inputs.keys():
            raise AnalysisError('invalid_inputs', 'Select one file per graph input')
        for item in files.values():
            if (not isinstance(item, dict) or item.keys() != {'path', 'bytes', 'sha256'}
                    or type(item['bytes']) is not int or item['bytes'] < 0
                    or not isinstance(item['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', item['sha256'])):
                raise AnalysisError('invalid_inputs', 'Expected inspected file metadata')
            _parts(item['path'], file=True)
        # Check every open file again after the last read, before publishing any plan.
        with ExitStack() as stack:
            raw = {}
            for name, item in files.items():
                actual, text = stack.enter_context(_read(workspace, item['path']))
                if actual != item:
                    raise AnalysisError('input_changed', 'Selected file changed. Inspect it again.')
                raw[name] = text
                if len(_encode(raw)) > _MAX_INPUT:
                    raise AnalysisError('invalid_inputs', 'Inputs JSON exceeds 1 MiB')
        return workspace.build(revision, _encode(raw).decode('utf-8'))
