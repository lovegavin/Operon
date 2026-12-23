"""CLI delivery of verified artifacts from docs/protocol/capsule-run.md."""

import hashlib
import os
from contextlib import ExitStack
from pathlib import Path

from .analysis import AnalysisError
from .analysis_files import _lstat, _open, _pinned_directory, _prepare_file, _regular
from .bytecode import io_path


def _artifacts(bundle, named):
    # Output keys in a graph and filenames supplied by a peer are never paths.
    types = ({'outputs.json': 'application/json'} if named else
             {'groups.json': 'application/json', 'chart.svg': 'image/svg+xml', 'report.txt': 'text/plain'})
    files, summary = {}, {}
    try:
        if bundle['status'] != 'succeeded' or bundle['files'].keys() != types.keys():
            raise ValueError
        for name, media in types.items():
            item = bundle['files'][name]
            data = item['content'].encode('utf-8')
            digest = hashlib.sha256(data).hexdigest()
            if (item['media_type'] != media or type(item['bytes']) is not int or item['bytes'] != len(data)
                    or item['sha256'] != digest or (named and digest != bundle['result_sha256'])):
                raise ValueError
            files[name] = data
            summary[name] = {'media_type': media, 'bytes': len(data), 'sha256': digest}
    except (AttributeError, KeyError, TypeError, ValueError):
        raise AnalysisError('integrity_error', 'Export files do not match the verified result') from None
    return files, summary


def _conflict():
    return AnalysisError('output_conflict', 'Existing files differ or are incomplete. Choose another directory.')


def _matches(path, parent, data):
    try:
        before = _lstat(path, parent)
    except FileNotFoundError:
        return False
    if not _regular(before) or before.st_size != len(data):
        raise _conflict()
    with os.fdopen(_open(path, parent, folder=False), 'rb') as stream:
        opened = os.fstat(stream.fileno())
        if (not _regular(opened) or not os.path.samestat(before, opened)
                or stream.read(len(data) + 1) != data):
            raise _conflict()
        after = _lstat(path, parent)
        if not _regular(after) or not os.path.samestat(opened, after):
            raise _conflict()
    return True


def _save(folder, parent, verify, files):
    # Competing exports use the same first name and create each file exclusively.
    existing = [_matches(folder / name, parent, data) for name, data in files.items()]
    if all(existing):
        return
    if any(existing):
        raise _conflict()
    published = {}
    try:
        with ExitStack() as stack:
            ready = {name: stack.enter_context(_prepare_file(folder, parent, verify, name, data))
                     for name, data in files.items()}
            for name, (staged, publish) in ready.items():
                published[name] = staged
                publish()
            verify()
            if not all(_matches(folder / name, parent, data) for name, data in files.items()):
                raise _conflict()
    except BaseException:
        # A file can be replaced or edited in place after publication. Leave either alone.
        for name, info in published.items():
            path = folder / name
            try:
                if not _matches(path, parent, files[name]) or not os.path.samestat(info, _lstat(path, parent)):
                    continue
                if os.name == 'nt':
                    os.unlink(io_path(path))
                else:
                    os.unlink(name, dir_fd=parent)
            except (AnalysisError, OSError):
                continue
        raise


def save_export(bundle, directory, *, named, protected):
    """Save the exact file bytes on the invoking computer. Never write into root storage."""
    files, summary = _artifacts(bundle, named)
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
            _save(*handles, files)
    except FileExistsError:
        raise _conflict() from None
    except (OSError, RuntimeError, ValueError, AnalysisError) as error:
        if isinstance(error, AnalysisError) and error.code in ('invalid_output_dir', 'output_conflict'):
            raise
        raise AnalysisError('output_unavailable', 'Cannot save files. Check directory permissions and links.') from None
    return {**bundle, 'output_dir': str(dest), 'files': summary}
