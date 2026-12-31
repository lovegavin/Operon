"""Prepare server-side text inputs for freezing under docs/protocol/capsule.md."""

import codecs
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
from . import reader_files
from .bytecode import io_path
from .graphs.bindings import _filename


def directory(workspace: Workspace) -> Path:
    """The server supplies a verified Workspace. Never fall back to a reusable username."""
    # Detached engine workspaces have no interactive accounts or host file browser.
    if not (workspace.data / 'accounts' / 'accounts.json').exists():
        return workspace.base / 'inputs'
    from .file_browse import workspace_root

    personal = workspace_root(workspace)
    inputs = personal / 'data'
    legacy = workspace.base / 'inputs'
    if os.path.lexists(io_path(legacy)):
        with workspace.storage.lock, _errors():
            if os.path.lexists(io_path(legacy)):
                _restore_inputs(workspace, legacy, inputs)
    return inputs


def _legacy_entries(data, legacy):
    """Validate before moving any entry. See docs/protocol/security.md."""
    entries = {}
    pending = [legacy]
    while pending:
        folder = pending.pop()
        with _pinned_directory(data, folder.relative_to(data).parts) as (_, fd, _):
            for name in os.listdir(io_path(folder) if os.name == 'nt' else fd):
                _filename(name, 'input')
                item = folder / name
                info = _lstat(item, fd)
                if _plain(info) and stat.S_ISDIR(info.st_mode):
                    pending.append(item)
                elif _regular(info):
                    with os.fdopen(_open(item, fd, folder=False), 'rb') as stream:
                        opened = os.fstat(stream.fileno())
                        if not _regular(opened) or not os.path.samestat(info, opened):
                            raise AnalysisError('input_changed', 'Input changed during migration')
                else:
                    raise AnalysisError('permission_denied', 'Unexpected input entry')
                if folder == legacy:
                    entries[name] = info
    return entries


def _restore_inputs(workspace, legacy, inputs):
    """Move already counted files within one identity without replacing its data directory."""
    from .file_browse import workspace_root

    data = workspace.data.resolve()
    legacy = legacy.absolute()
    if workspace_root(workspace) / 'data' != inputs:
        raise AnalysisError('permission_denied', 'Workspace account changed')
    entries = _legacy_entries(data, legacy)
    with _pinned_directory(data, inputs.relative_to(data).parts, create=True) as (_, dest, check):
        # Keep colliding trees together, preserving names and relative paths.
        target = inputs
        if any(os.path.lexists(io_path(inputs / name)) for name in entries):
            target = inputs / 'inputs'
            number = 1
            while os.path.lexists(io_path(target)):
                number += 1
                target = inputs / f'inputs-{number}'
            if os.name == 'nt':
                os.mkdir(io_path(target), 0o700)
            else:
                os.mkdir(target.name, 0o700, dir_fd=dest)
        with _pinned_directory(data, legacy.relative_to(data).parts) as (_, src, verify), \
                _pinned_directory(data, target.relative_to(data).parts) as (_, out, confirm):
            for name, original in entries.items():
                verify()
                confirm()
                if (workspace_root(workspace) / 'data' != inputs
                        or not os.path.samestat(original, _lstat(legacy / name, src))
                        or os.path.lexists(io_path(target / name))):
                    raise AnalysisError('input_changed', 'Input changed during migration')
                if os.name == 'nt':
                    os.rename(io_path(legacy / name), io_path(target / name))
                else:
                    os.rename(name, name, src_dir_fd=src, dst_dir_fd=out)
                if not os.path.samestat(original, _lstat(target / name, out)):
                    raise AnalysisError('input_changed', 'Input changed during migration')
        check()
        with _pinned_directory(data, legacy.parent.relative_to(data).parts) as (_, parent, _):
            if os.name == 'nt':
                os.rmdir(io_path(legacy))
            else:
                os.rmdir(legacy.name, dir_fd=parent)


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
        raise AnalysisError('invalid_argument', 'Expected a relative workspace input path') from None


def _plain(info):
    return not (stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _regular(info):
    return _plain(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def _open(path, parent, *, folder, share_writes=False, traverse_only=False):
    if os.name == 'nt':
        import _winapi
        import msvcrt

        # FILE_FLAG_BACKUP_SEMANTICS permits directories. Open the reparse point
        # itself and deny deletion. Directories must allow child creation and renames.
        flags = 0x02000000 | 0x00200000
        share = 3 if folder and share_writes else 1  # FILE_SHARE_READ and optionally FILE_SHARE_WRITE
        access = 0x80 if traverse_only else _winapi.GENERIC_READ  # FILE_READ_ATTRIBUTES for ancestors
        handle = _winapi.CreateFile(str(io_path(path)), access, share, 0, _winapi.OPEN_EXISTING, flags, 0)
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
    base = workspace.data.resolve()
    relative = directory(workspace).absolute().relative_to(base)
    return _pinned_directory(base, (*relative.parts, *parts), create=create)


@contextmanager
def _pinned_directory(start, parts, *, create=False, protected=(), traverse_only=False):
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
        destination = start.joinpath(*parts)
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
                raise AnalysisError('input_unavailable', 'Expected a directory without links')
            ancestor = traverse_only or folder != destination
            if hasattr(os, "O_PATH") and ancestor:
                # Traversal needs search permission, not permission to list every ancestor.
                parent = os.open(folder if parent is None else folder.name,
                                 os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            else:
                parent = _open(folder, parent, folder=True, share_writes=True, traverse_only=ancestor)
            stack.callback(os.close, parent)
            opened = os.fstat(parent)
            if not _plain(opened) or not os.path.samestat(info, opened):
                raise AnalysisError('input_changed', 'Directory changed')
            if any(os.path.samestat(opened, item) for item in reserved):
                raise AnalysisError('invalid_output_dir', 'Choose a directory outside root data and secrets')
            pinned.append((folder, opened))

        def verify():
            for path, opened in pinned:
                current = io_path(path).lstat()
                if not _plain(current) or not os.path.samestat(current, opened):
                    raise AnalysisError('input_changed', 'Directory changed')

        yield folder, parent, verify
        verify()


@contextmanager
def _errors():
    try:
        yield
    except FileNotFoundError:
        raise AnalysisError('not_found', 'Input file or directory not found') from None
    except (OSError, ValueError, OverflowError):
        raise AnalysisError('input_unavailable', 'Cannot access the selected input') from None


def list_files(workspace: Workspace, path: str = '', *, graph_inputs=False) -> dict:
    """One directory of relative names and sizes, without reading file contents."""
    if type(graph_inputs) is not bool:
        raise AnalysisError('invalid_argument', 'Expected a boolean graph_inputs')
    from .file_browse import is_address
    if graph_inputs and isinstance(path, str) and (is_address(path) or Path(path).is_absolute() or path == "."):
        from .file_browse import list_directory

        with _errors():
            directories, files = [], []
            offset = 0
            while True:
                page = list_directory(workspace, "" if path == "." else path, offset=offset, personal=True)
                for item in page["entries"]:
                    if item["is_dir"]:
                        directories.append(item["path"])
                    else:
                        files.append({"path": item["path"], "bytes": item["bytes"]})
                if not page["truncated"]:
                    return {"directories": directories, "files": files}
                offset += len(page["entries"])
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
                    elif (graph_inputs or name.lower().endswith('.csv')) and _regular(info):
                        files.append({'path': relative, 'bytes': info.st_size})
        except FileNotFoundError:
            if path:
                raise
            return {'directories': [], 'files': []}
    return {'directories': directories, 'files': files}


def _scan_local(stream, *, metadata_only, path=None, rules=()):
    """Hash exact file bytes incrementally. Only the executing reader needs the text."""
    decoder = codecs.getincrementaldecoder('utf-8')()
    digest = hashlib.sha256()
    length = 0
    nonblank = False
    chunks = []
    try:
        while True:
            block = stream.read(256 * 1024)
            text = decoder.decode(block, final=not block)
            if not block:
                break
            if '\x00' in text:
                raise ValueError
            nonblank = nonblank or bool(re.search(r'[^\s\ufeff]', text))
            digest.update(block)
            length += len(block)
            if rules and length == len(block):
                reader_files.check_content(path, rules, text, complete=len(block) < 256 * 1024)
            if not metadata_only:
                chunks.append(text)
        if not nonblank:
            raise ValueError
    except ValueError:
        raise AnalysisError('invalid_inputs', 'Expected non-blank UTF-8 input without NUL') from None
    return length, digest.hexdigest(), None if metadata_only else ''.join(chunks)


def _binding_path(path):
    """Keep account input names relative and explicitly selected host paths absolute."""
    if not isinstance(path, str) or not Path(path).is_absolute():
        parts = _parts(path)
        if not parts:
            raise AnalysisError('invalid_inputs', 'Expected a graph input filename')
        return Path(*parts)
    source = Path(path)
    try:
        path.encode('utf-8')
        native = path.replace('/', '\\') if os.name == 'nt' else path
        if (not source.name or '..' in source.parts or str(source) != native or any(c in path for c in '\x00\t\n\r')
                or (os.name != 'nt' and ('\\' in path or source.anchor != '/'))):
            raise ValueError
        if os.name == 'nt':
            if not re.fullmatch('[A-Za-z]:', source.drive):
                raise ValueError
            for name in source.parts[1:]:
                _filename(name, 'input')
    except ValueError:
        raise AnalysisError('invalid_argument', 'Expected a workspace input path') from None
    return source


@contextmanager
def _read(workspace, path, *, graph_input=False, metadata_only=False, rules=()):
    from .file_browse import is_address, workspace_path
    selected = workspace_path(workspace, path) if is_address(path) else _binding_path(path)
    reader_files.check_name(path, rules)
    if selected.is_absolute():
        from .file_browse import Visibility, ordinary, pinned_file_parent
        ordinary(Visibility(workspace), selected, personal=True)
        parent = pinned_file_parent(workspace, path)
    else:
        parent = _folder(workspace, selected.parts[:-1])
    with parent as (folder, fd, _):
        source = folder / selected.name
        before = _lstat(source, fd)
        if not _regular(before):
            raise AnalysisError('input_unavailable', 'Expected a regular input file without links')
        with os.fdopen(_open(source, fd, folder=False), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if not _regular(opened) or not os.path.samestat(before, opened):
                raise AnalysisError('input_changed', 'File changed before reading')
            if graph_input:
                length, digest, text = _scan_local(stream, metadata_only=metadata_only, path=path, rules=rules)
            else:
                try:
                    text = read_csv_stream(stream)
                except AnalysisError:
                    raise AnalysisError('invalid_inputs', 'Expected non-empty UTF-8 input up to 1 MiB') from None
                reader_files.check_content(path, rules, text)
                data = text.encode('utf-8')
                length, digest = len(data), hashlib.sha256(data).hexdigest()

            def verify():
                after = os.fstat(stream.fileno())
                if (not _regular(after) or not os.path.samestat(after, _lstat(source, fd))
                        or opened.st_size != length or after.st_size != length
                        or opened.st_mtime_ns != after.st_mtime_ns or opened.st_ctime_ns != after.st_ctime_ns):
                    raise AnalysisError('input_changed', 'File changed while reading')

            verify()
            yield {'path': path, 'bytes': length, 'sha256': digest}, text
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
                with workspace.storage.admit(extra=len(data)):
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


def inspect_file(workspace: Workspace, path: str, *, graph_inputs=False, rules=()) -> dict:
    if type(graph_inputs) is not bool:
        raise AnalysisError('invalid_argument', 'Expected a boolean graph_inputs')
    if not graph_inputs:
        _parts(path, file=True)
    elif isinstance(path, str) and Path(path).is_absolute():
        raise AnalysisError("permission_denied", "Use a personal workspace address")
    with _errors(), _read(workspace, path, graph_input=graph_inputs, metadata_only=True, rules=rules) as (metadata, _):
        return public_metadata(workspace, metadata)


def public_metadata(workspace, item):
    from .file_browse import public_path, workspace_path
    path = item["path"]
    if Path(path).is_absolute():
        return {**item, "path": public_path(workspace, workspace_path(workspace, path))}
    return item


def resolve(workspace, paths, references=None, *, local=False, metadata_only=False, constraints=None):
    """Use the same pinned reads during construction, admission and dispatch."""
    with _errors(), ExitStack() as stack:
        raw = {}
        for name, path in paths.items():
            actual, text = stack.enter_context(_read(workspace, path, graph_input=local,
                                                      metadata_only=metadata_only, rules=(constraints or {}).get(name, ())))
            if references is not None and actual != {'path': path, **references[name]}:
                raise AnalysisError('input_changed', 'Selected file changed. Verify the graph inputs again.')
            raw[name] = {k: actual[k] for k in ('bytes', 'sha256')} if metadata_only else text
            if not local and len(_encode(raw)) > _MAX_INPUT:
                raise AnalysisError('invalid_inputs', 'Inputs JSON exceeds 1 MiB')
        return raw


def _check_metadata(item):
    if (not isinstance(item, dict) or item.keys() != {'path', 'bytes', 'sha256'}
            or type(item['bytes']) is not int or item['bytes'] < 1 or not isinstance(item['path'], str)
            or not isinstance(item['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', item['sha256'])):
        raise AnalysisError('invalid_inputs', 'Expected inspected file metadata')
    from .file_browse import client_path
    _binding_path(client_path(item['path']))


def verify_selection(workspace, graph, files):
    if not isinstance(files, dict) or not files.keys() <= graph["inputs"].keys():
        raise AnalysisError('invalid_inputs', 'Unknown graph input')
    constraints = reader_files.constraints(graph)
    for key, item in files.items():
        _check_metadata(item)
        if inspect_file(workspace, item['path'], graph_inputs=True, rules=constraints.get(key, ())) != public_metadata(workspace, item):
            raise AnalysisError('input_changed', 'The selected input has changed. Rebind it on the graph.')


def build(workspace: Workspace, revision: str, files: dict, *, local_inputs=False, binding_sha256=None) -> dict:
    """Reuse the exact saved selection for either mode. Explicit CLI input maps remain supported."""
    with _errors():
        graph = workspace.show(revision)['graph']
        inputs = graph['inputs']
        constraints = reader_files.constraints(graph)
        if type(local_inputs) is not bool or not isinstance(files, dict):
            raise AnalysisError('invalid_inputs', 'Expected file bindings and a boolean local_inputs')
        if binding_sha256 is not None and (files or not isinstance(binding_sha256, str)
                                           or not re.fullmatch('[0-9a-f]{64}', binding_sha256)):
            raise AnalysisError('invalid_inputs', 'Expected a saved graph binding digest')
        if not files:
            selected = workspace._graph_files(revision, inputs)
            if binding_sha256 is not None and selected.get('binding_sha256') != binding_sha256:
                raise AnalysisError('input_changed', 'Graph input selection changed. Reopen the saved revision.')
            files = selected.get('files', {})
        if not inputs and not files and not local_inputs:
            return workspace.build(revision, '{}')
        if not files or files.keys() != inputs.keys():
            raise AnalysisError('invalid_inputs', 'Bind every input on the graph before building')
        for item in files.values():
            _check_metadata(item)
        paths = {name: item['path'] for name, item in files.items()}
        refs = {name: {key: item[key] for key in ('bytes', 'sha256')} for name, item in files.items()}
        if local_inputs:
            references = resolve(workspace, paths, refs, local=True, metadata_only=True, constraints=constraints)
            return workspace.build(revision, references, _local_paths_by_id=paths)
        raw = resolve(workspace, paths, refs, constraints=constraints)
        return workspace.build(revision, _encode(raw).decode('utf-8'))
