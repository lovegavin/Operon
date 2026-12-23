"""Read account-local CSV inputs for freezing under docs/protocol/capsule.md."""

import hashlib
import os
import re
import stat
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


def _open(path, parent, *, folder):
    if os.name == 'nt':
        import _winapi
        import msvcrt

        # FILE_FLAG_BACKUP_SEMANTICS permits directories. Open the reparse point
        # itself, sharing only reads, so no path component can be replaced.
        flags = 0x02000000 | 0x00200000
        handle = _winapi.CreateFile(str(io_path(path)), _winapi.GENERIC_READ, 1, 0, _winapi.OPEN_EXISTING, flags, 0)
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


@contextmanager
def _folder(workspace, parts):
    # Pin directories including the account boundary, not only the final filename.
    with ExitStack() as stack:
        folder, parent = workspace.data, None
        pinned = []
        for name in (None, *directory(workspace).relative_to(workspace.data).parts, *parts):
            if name is not None:
                folder /= name
            info = _lstat(folder, parent)
            if not _plain(info) or not stat.S_ISDIR(info.st_mode):
                raise AnalysisError('input_unavailable', 'Expected a workspace directory')
            parent = _open(folder, parent, folder=True)
            stack.callback(os.close, parent)
            opened = os.fstat(parent)
            if not _plain(opened) or not os.path.samestat(info, opened):
                raise AnalysisError('input_changed', 'Workspace directory changed')
            pinned.append((folder, opened))
        yield folder, parent
        for path, opened in pinned:
            if not os.path.samestat(io_path(path).lstat(), opened):
                raise AnalysisError('input_changed', 'Workspace directory changed')


@contextmanager
def _errors():
    try:
        yield
    except FileNotFoundError:
        raise AnalysisError('not_found', 'Workspace input not found') from None
    except (OSError, ValueError, OverflowError):
        raise AnalysisError('input_unavailable', 'Cannot read workspace inputs') from None


def list_files(workspace: Workspace, path: str = '') -> dict:
    """One directory of relative names and sizes, without reading file contents."""
    directories, files = [], []
    with _errors():
        try:
            with _folder(workspace, _parts(path)) as (folder, fd):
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
    with _folder(workspace, parts[:-1]) as (folder, fd):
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
