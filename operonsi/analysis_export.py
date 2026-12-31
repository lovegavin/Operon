"""Local CLI file exchange under docs/protocol/{graph,capsule,capsule-run}.md."""

import hashlib
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from .analysis import (AnalysisError, Workspace, _MAX_EXCHANGE_RECORD, _MTX_FILES, _RUN, _digest, _exchange_document, _id,
                       _static_chart)
from .analysis_files import _lstat, _move_staged, _open, _pinned_directory, _regular, _stage, _write_staged
from .bytecode import io_path
from .capsules import exchange
from .graphs import exchange as graph_exchange
from .graphs.bindings import _filename


def _read_file(filename, suffix, limit, error):
    """Read a regular file without following links or changing its parent."""
    try:
        path = Path(os.path.abspath(Path(filename).expanduser()))
        if path.suffix.lower() != suffix:
            raise ValueError
        with _pinned_directory(Path(path.anchor), path.parts[1:-1]) as (_, parent, verify):
            before = _lstat(path, parent)
            if (not _regular(before) or before.st_size <= 0
                    or (limit is not None and before.st_size > limit)):
                raise ValueError
            with os.fdopen(_open(path, parent, folder=False), 'rb') as stream:
                opened = os.fstat(stream.fileno())
                if (not _regular(opened) or not os.path.samestat(before, opened)
                        or opened.st_size != before.st_size):
                    raise ValueError
                data = exchange.read_bytes(stream, expected=opened.st_size)
                after = os.fstat(stream.fileno())
                if (not _regular(after) or not os.path.samestat(after, _lstat(path, parent))
                        or after.st_size != len(data) or after.st_size != opened.st_size
                        or opened.st_mtime_ns != after.st_mtime_ns or opened.st_ctime_ns != after.st_ctime_ns):
                    raise ValueError
                verify()
                return data
    except (AnalysisError, OSError, RuntimeError, ValueError):
        raise error from None


def read_capsule_file(filename):
    """Read the selected local archive without extracting any paths."""
    error = AnalysisError('invalid_plan', 'Cannot read a local .opcapsule file')
    return _read_file(filename, '.opcapsule', None, error)


def read_graph_file(filename):
    limit = graph_exchange.MAX_GRAPH
    error = AnalysisError('invalid_graph', f'Cannot read a local UTF-8 .opgraph file of up to {limit} bytes')
    try:
        return _read_file(filename, '.opgraph', limit, error).decode('utf-8')
    except UnicodeDecodeError:
        raise error from None


def _file(item, media):
    if media == exchange.MEDIA_TYPE:
        if item['encoding'] != 'base64':
            raise ValueError
        data = exchange.decode(item['content'])
    else:
        data = item['content'].encode('utf-8')
    digest = hashlib.sha256(data).hexdigest()
    if (item['media_type'] != media or type(item['bytes']) is not int or item['bytes'] != len(data)
            or item['sha256'] != digest):
        raise ValueError
    return data, {'media_type': media, 'bytes': len(data), 'sha256': digest}


def _artifacts(bundle, named, output=None):
    # Output keys in a graph and filenames supplied by a peer are never paths.
    types = ({'outputs.json': 'application/json'} if named else
             {'groups.json': 'application/json', 'chart.svg': 'image/svg+xml', 'report.txt': 'text/plain'})
    files, summary = {}, {}
    try:
        if output is not None:
            allowed = {'result.csv': 'text/csv', 'result.svg': 'image/svg+xml', 'result.txt': 'text/plain',
                       **dict(_MTX_FILES.values())}
            name, = bundle['files'].keys()
            types = {name: allowed[name]}
        elif not named and 'groups_source' in bundle:
            del types['groups.json']
        if bundle.get('output') != output or (named and output is not None):
            raise ValueError
        if bundle['status'] != 'succeeded' or bundle['files'].keys() != types.keys():
            raise ValueError
        for name, media in types.items():
            files[name], summary[name] = _file(bundle['files'][name], media)
            if media == 'image/svg+xml' and not _static_chart(bundle['files'][name]['content']):
                raise ValueError
            if named and summary[name]['sha256'] != bundle['result_sha256']:
                raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        raise AnalysisError('integrity_error', 'Export files do not match the verified result') from None
    return files, summary


def _conflict():
    return AnalysisError('output_conflict', 'Existing files differ or are incomplete. Choose another directory.')


def _matches(path, parent, data, *, pending=None):
    try:
        before = _lstat(path, parent)
    except FileNotFoundError:
        return None

    def valid(info):
        if _regular(info):
            return True
        # POSIX publication may have stopped between link and unlink. Only the exact
        # two names for this export can share an inode. Other hard links are conflicts.
        if os.name == 'posix' and pending and stat.S_ISREG(info.st_mode) and info.st_nlink == 2:
            try:
                return os.path.samestat(info, _lstat(path.parent / pending, parent))
            except FileNotFoundError:
                pass
        return False

    if not valid(before) or before.st_size != len(data):
        raise _conflict()
    with os.fdopen(_open(path, parent, folder=False), 'rb') as stream:
        opened = os.fstat(stream.fileno())
        if not valid(opened) or not os.path.samestat(before, opened):
            raise _conflict()
        offset = 0
        while block := stream.read(256 * 1024):
            if not data.startswith(block, offset):
                raise _conflict()
            offset += len(block)
        if offset != len(data):
            raise _conflict()
        # Compare timestamps through the same handle. Windows path and handle
        # queries can give different ctime values after a rename.
        after = os.fstat(stream.fileno())
        if (not valid(after) or not os.path.samestat(after, _lstat(path, parent)) or after.st_size != len(data)
                or opened.st_mtime_ns != after.st_mtime_ns or opened.st_ctime_ns != after.st_ctime_ns):
            raise _conflict()
    return opened


@contextmanager
def _delivery_lock(parent, location):
    busy = AnalysisError('output_conflict', 'Another export is saving here. Retry after it finishes.')
    if os.name == 'nt':
        from .windows_mutex import try_mutex

        with try_mutex('Global\\OperonSIExport-' + _digest(location)) as acquired:
            if not acquired:
                raise busy
            yield
    else:
        import fcntl

        try:
            fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise busy from None
        try:
            yield
        finally:
            fcntl.flock(parent, fcntl.LOCK_UN)


def _inspect(folder, parent, files, pending):
    # Never mix in another interrupted delivery, even before the first visible result.
    with os.scandir(io_path(folder) if os.name == 'nt' else parent) as entries:
        pattern = re.compile(r'\.operonsi-[0-9a-f]{64}-(.+)\.tmp')
        staged = {e.name for e in entries if (match := pattern.fullmatch(e.name)) and match[1] in files}
    if staged.difference(pending.values()):
        raise _conflict()
    existing, prior = {}, {}
    for name, data in files.items():
        info = _matches(folder / name, parent, data, pending=pending[name])
        if info:
            if info.st_nlink == 1 and pending[name] in staged:
                raise _conflict()
            existing[name] = info
        elif pending[name] in staged:
            prior[name] = _matches(folder / pending[name], parent, data)
            if prior[name] is None:
                raise _conflict()
    # Once any result is visible, the complete remainder must already have been staged.
    if existing and len(existing) + len(prior) != len(files):
        raise _conflict()
    return existing, prior


def _rollback(folder, parent, files, pending, created):
    # Only remove the same bytes and inode created here. Leave edits and replacements alone.
    for name, original in created.items():
        # If link succeeded but unlink failed, remove the visible name first.
        for path in (folder / name, folder / pending[name]):
            try:
                other = pending[name] if path.name == name else None
                current = _matches(path, parent, files[name], pending=other)
                if not current or not os.path.samestat(original, current):
                    continue
                if os.name == 'nt':
                    os.unlink(io_path(path))
                else:
                    os.unlink(path.name, dir_fd=parent)
            except (AnalysisError, OSError):
                continue


def _finish_link(folder, parent, verify, name, data, temp, existing):
    verify()
    pair = _matches(folder / name, parent, data, pending=temp)
    if not pair or pair.st_nlink != 2 or not os.path.samestat(existing, pair):
        raise _conflict()
    os.unlink(temp, dir_fd=parent)
    os.fsync(parent)


def _save(folder, parent, verify, files, identity):
    info = os.fstat(parent)
    location = (info.st_dev, info.st_ino)
    key = _digest([identity, *location])
    pending = {name: f'.operonsi-{key}-{name}.tmp' for name in files}
    with _delivery_lock(parent, location):
        existing, prior = _inspect(folder, parent, files, pending)
        created = {}
        try:
            for name, data in files.items():
                if name in existing or name in prior:
                    continue
                descriptor, temp = _stage(folder, parent, pending[name])
                with os.fdopen(descriptor, 'wb') as stream:
                    created[name] = os.fstat(descriptor)
                    _write_staged(stream, temp, data)
            if os.name == 'posix' and created:
                os.fsync(parent)
            for name, data in files.items():
                temp = pending[name]
                if name in existing:
                    if existing[name].st_nlink == 2:
                        _finish_link(folder, parent, verify, name, data, temp, existing[name])
                    continue
                staged = _matches(folder / temp, parent, data)
                if not staged or not os.path.samestat(prior.get(name) or created[name], staged):
                    raise _conflict()
                _move_staged(folder, parent, verify, temp, staged, name)
            verify()
            if not all(_matches(folder / name, parent, data) for name, data in files.items()):
                raise _conflict()
        except BaseException:
            # Keep a resumed set retryable, including any newly staged remainder.
            if not prior:
                _rollback(folder, parent, files, pending, created)
            raise


def save_export(bundle, directory, *, named, protected, output=None, workspace=None):
    """Save the exact file bytes on the invoking computer. Never write into root storage."""
    files, summary = _artifacts(bundle, named, output)
    identity = [bundle['capsule_id'], bundle['run_id'], bundle['result_sha256'], summary]
    return _deliver(bundle, directory, protected, files, summary, identity, workspace)


def save_graph_export(bundle, directory, *, protected, workspace=None):
    """Publish the portable document only. No local bindings or input data travel."""
    try:
        name = bundle['filename']
        _filename(name, 'graph filename')
        data = bundle['document'].encode('utf-8')
        graph = graph_exchange.import_document(data)
        if name != graph_exchange.filename(graph['graph_id']):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        raise AnalysisError('integrity_error', 'Export file does not match the graph') from None
    summary = {name: {'media_type': 'application/json', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}}
    return _deliver({'filename': name}, directory, protected, {name: data}, summary, [graph['graph_id'], summary], workspace)


def save_capsule_export(bundle, directory, *, protected, workspace=None):
    """Publish the archive and any reference record as distinct local files."""
    files, summary = {}, {}
    try:
        types = {exchange.NAME: exchange.MEDIA_TYPE}
        if 'run_id' in bundle:
            types['record.json'] = 'application/json'
        if bundle['files'].keys() != types.keys():
            raise ValueError
        for name, media in types.items():
            files[name], summary[name] = _file(bundle['files'][name], media)
        plan, (graph, _, operators), _ = Workspace._incoming_plan(files[exchange.NAME], inspect_only=True)
        capsule = plan['capsule_id']
        if bundle['capsule_id'] != capsule or bundle['revision'] != _digest(graph):
            raise ValueError
        if 'run_id' in bundle:
            run = _id(_RUN, bundle['run_id'])
            obj = _exchange_document(files['record.json'].decode('utf-8'), _MAX_EXCHANGE_RECORD, 'invalid_reference')
            if Workspace._verify_record(capsule, run, graph, operators, obj)['status'] != 'succeeded':
                raise ValueError
    except (AnalysisError, AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise AnalysisError('integrity_error', 'Export files do not match the verified capsule') from None
    identity = [capsule, bundle.get('run_id'), bundle['revision'], summary]
    return _deliver(bundle, directory, protected, files, summary, identity, workspace)


def _deliver(bundle, directory, protected, files, summary, identity, workspace=None):
    if not directory.strip() or any(ord(c) < 32 for c in directory):
        raise AnalysisError('invalid_output_dir', 'Specify a local output directory')
    try:
        dest = Path(os.path.abspath(Path(directory).expanduser()))
        if (os.name == 'nt' and (dest.drive.startswith('\\\\') or
                                 any(':' in p or p.endswith((' ', '.')) for p in dest.parts[1:]))):
            raise AnalysisError('invalid_output_dir', 'Specify a local output directory')
        reserved = [Path(os.path.abspath(path)) for path in protected]
        if any(dest.is_relative_to(path) for path in reserved):
            raise AnalysisError('invalid_output_dir', 'Choose a directory outside root data and secrets')
        with _pinned_directory(Path(dest.anchor), dest.parts[1:], create=True, protected=reserved) as handles:
            from contextlib import nullcontext
            from .file_browse import workspace_root
            guard = nullcontext()
            if workspace is not None and dest.is_relative_to(workspace_root(workspace)):
                guard = workspace.storage.admit({dest / name: len(data) for name, data in files.items()})
            with guard:
                _save(*handles, files, identity)
    except FileExistsError:
        raise _conflict() from None
    except (OSError, RuntimeError, ValueError, AnalysisError) as error:
        if isinstance(error, AnalysisError) and error.code in ('invalid_output_dir', 'output_conflict', 'storage_quota_exceeded'):
            raise
        raise AnalysisError('output_unavailable', 'Cannot save files. Check directory permissions and links.') from None
    return {**bundle, 'output_dir': str(dest), 'files': summary}


def extract_results(ws, capsule, run, destination, outputs=None, *, authorize=None):
    """Publish a verified subset of final writer files within this account's workspace."""
    from .file_browse import (Visibility, _pinned_folder, checked_directory, client_path,
                              managed, ordinary, public_path)
    from .graphs.bindings import writer_outputs

    access = Visibility(ws)
    if not isinstance(destination, str) or not destination.startswith("~/"):
        raise AnalysisError("permission_denied", "Choose a personal workspace directory")
    directory = checked_directory(ws, client_path(destination.rstrip("/") or "~/")
                                  if destination != "~/" else destination, personal=True)
    if managed(access, directory):
        raise AnalysisError("permission_denied", "Choose a writable workspace directory")
    graph, record = ws._record(capsule, run)
    _, (_, _, operators) = ws._plan(capsule, history=True)
    writers = writer_outputs(graph, {key: pair[0] for key, pair in operators.items()})
    if outputs is None:
        outputs = sorted(writers)
    if (type(outputs) is not list or not outputs or any(type(k) is not str or k not in writers for k in outputs)
            or len(outputs) != len(set(outputs))):
        raise AnalysisError("invalid_argument", "Choose one or more distinct final writer files")
    files, summary = {}, {}
    for output in outputs:
        value = record["result"].get(output)
        if not isinstance(value, str):
            raise AnalysisError("integrity_error", "Missing final writer file")
        try:
            bundle = ws.export(capsule, run, output=output)
        except AnalysisError as exc:
            if exc.code != "unsupported_export":
                raise
            suffix, mime = ".txt", "text/plain"
        else:
            (label, item), = bundle["files"].items()
            suffix, mime = Path(label).suffix, item["media_type"]
        name = output if output.lower().endswith(suffix) else output + suffix
        _filename(name, "writer output")
        ordinary(access, directory / name, personal=True)
        if any(previous.casefold() == name.casefold() for previous in files):
            raise AnalysisError("output_conflict", "The selected output names collide")
        data = files[name] = value.encode("utf-8")
        summary[name] = {"output": output, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                         "media_type": mime, "path": public_path(ws, directory / name)}
    with _pinned_folder(access, directory, create=True, listing=True) as (folder, parent, verify):
        if authorize:
            authorize()
        with ws.storage.admit({folder / key: len(data) for key, data in files.items()}):
            for name in files:
                try:
                    _lstat(folder / name, parent)
                except FileNotFoundError:
                    continue
                raise _conflict()
            _save(folder, parent, verify, files, [capsule, run, record["result_sha256"], summary])
    return {"capsule_id": capsule, "run_id": run, "files": summary}
