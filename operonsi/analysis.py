"""Account-local storage and operations for docs/protocol/{graph,capsule,capsule-run}.md."""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree

from .assets import AssetError, blob_store, local_files
from .assets.plan import _exclusive as _asset_writer
from .authorization import is_admin
from . import _form_info, operator_help
from .operator_help import (_CSV_WRITERS, _DESCRIPTIONS, _MATRIX_RELEASES, _READER_DESCRIPTIONS,
                            _FORM_TABLE_RELEASES, _REGION, _TABLE_READERS, _TABLE_RELEASES, _TABLE_VERSION)
from .capsules import documentation, exchange, frozen, interpreter, timing, validation
from .graphs import exchange as graph_exchange
from . import reader_files
from .graphs.bindings import (BindingError, _identifier, _identity, form_counts, inspect_form_graph,
                              normalize, operator_ref, writer_outputs)
from .nodes import placement_fields


TABLES = Path(__file__).resolve().parents[1] / 'library' / 'tables'
_REVISION = re.compile('[0-9a-f]{64}')
_CAPSULE = re.compile('cap_[0-9a-f]{64}')
_RUN = re.compile('run_[0-9a-f]{32}')
_REQUEST = re.compile('[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
_MTX_FILES = {
    'matrix': ('matrix.mtx', 'text/plain'),
    'features': ('features.tsv', 'text/tab-separated-values'),
    'barcodes': ('barcodes.tsv', 'text/tab-separated-values'),
}
_MAX_INPUT = 1024 * 1024
_MAX_GRAPH = graph_exchange.MAX_GRAPH
MAX_ANALYSIS_NODES = 64
_MAX_EXCHANGE_RECORD = 32 * 1024 * 1024


class AnalysisError(Exception):
    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.details = details


def _encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, ensure_ascii=False,
                      separators=(',', ':')).encode('utf-8')


def _check_input_text(text):
    # Match Studio without trimming any bytes from the frozen input.
    if '\x00' in text or not re.search(r'[^\s\ufeff]', text):
        raise AnalysisError('invalid_inputs', 'Expected non-blank UTF-8 input without NUL characters')


def read_csv_stream(stream):
    """Preserve UTF-8 BOM and line endings for docs/protocol/capsule.md."""
    try:
        raw = getattr(stream, 'buffer', stream).read(_MAX_INPUT + 1)
        if len(raw) > _MAX_INPUT or (isinstance(raw, str) and len(raw.encode('utf-8')) > _MAX_INPUT):
            raise AnalysisError('invalid_inputs', f'Inputs JSON exceeds {_MAX_INPUT} bytes')
        text = raw.decode('utf-8') if isinstance(raw, bytes) else raw
        _check_input_text(text)
        return text
    except (OSError, ValueError) as exc:
        raise AnalysisError('invalid_inputs', 'Cannot read UTF-8 CSV from stdin') from exc


def _digest(obj):
    return hashlib.sha256(_encode(obj)).hexdigest()


def _revision_changes(base, selected):
    """Compare two saved revisions by logical IDs under docs/protocol/graph.md."""
    changes = []

    def fields(kind, left, right, node=None):
        for key in sorted(left.keys() | right.keys()):
            if key in left and key in right and _encode(left[key]) == _encode(right[key]):
                continue
            change = {'kind': kind, 'key': key}
            if node is not None:
                change['node'] = node
            if key in left:
                change['before'] = left[key]
            if key in right:
                change['after'] = right[key]
            changes.append(change)

    def properties(g):
        return {k: g[k] for k in ('graph_id', 'name') if k in g}

    def operators(g):
        return {n['id']: n['operator'] for n in g['nodes']}

    fields('graph', properties(base), properties(selected))
    fields('input', base['inputs'], selected['inputs'])
    fields('operator', operators(base), operators(selected))
    old, new = ({n['id']: n for n in g['nodes']} for g in (base, selected))
    for node in sorted(old.keys() | new.keys()):
        for kind, key in (('parameter', 'params'), ('connection', 'inputs')):
            fields(kind, old.get(node, {}).get(key, {}), new.get(node, {}).get(key, {}), node)
    fields('output', base['outputs'], selected['outputs'])
    return changes


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON field')
    return obj


def _parse(text, limit, code, *, parse_float=float):
    try:
        if limit is not None and len(text.encode('utf-8')) > limit:
            raise ValueError(f'JSON exceeds {limit} bytes')
        obj = json.loads(text, object_pairs_hook=_unique, parse_float=parse_float)
        if not isinstance(obj, dict):
            raise ValueError('expected a JSON object')
        _encode(obj)
        return obj
    except (ValueError, RecursionError) as exc:
        raise AnalysisError(code, str(exc)) from exc


def _parse_graph(text):
    return _parse(text, _MAX_GRAPH, 'invalid_graph', parse_float=graph_exchange.graph_number)


def _check_graph_limits(graph):
    if isinstance(graph.get('nodes'), list) and len(graph['nodes']) > MAX_ANALYSIS_NODES:
        raise ValueError(f'At most {MAX_ANALYSIS_NODES} nodes per local analysis')
    # The stored representation can grow when decimal tokens are normalized.
    if len(_encode(graph)) > _MAX_GRAPH:
        raise ValueError('Graph exceeds the size limit')


def _publish(path, obj):
    """Publish a complete snapshot atomically, never overwriting a prior file."""
    if not _create(path, obj) and (path.is_symlink() or path.read_bytes() != _encode(obj)):
        raise AnalysisError('integrity_error', 'Existing record does not match its identity')


def _exchange_file(document, limit):
    data = _encode(document)
    if len(data) > limit:
        raise AnalysisError('exchange_too_large', 'Document exceeds the size allowed for offline transfer')
    return {'media_type': 'application/json', 'content': data.decode('utf-8'),
            'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def _exchange_document(text, limit, code):
    if not isinstance(text, str):
        raise AnalysisError(code, 'Expected a UTF-8 JSON document')
    if text.startswith('\ufeff'):
        text, limit = text[1:], None if limit is None else limit - 3
    return _parse(text, limit, code)


def _stage_import(staged, files):
    """Under the asset writer lock, resume only an exact prefix left by an interrupted import."""
    _local_paths(staged)
    if staged.is_file():
        raise AnalysisError('integrity_error', 'Unexpected import staging path')
    staged.mkdir(parents=True, exist_ok=True, mode=0o700)
    offsets = {}
    for path in staged.iterdir():
        _regular_file(path)
        if path.name not in files or path.lstat().st_nlink != 1:
            raise AnalysisError('integrity_error', 'Unexpected import staging entry')
        data = files[path.name]
        offset = 0
        with path.open('rb') as stream:
            while part := stream.read(256 * 1024):
                if not data.startswith(part, offset):
                    raise AnalysisError('integrity_error', 'Damaged import staging data')
                offset += len(part)
        offsets[path.name] = offset
    for name, data in files.items():
        mode = 'ab' if name in offsets else 'xb'
        with open(staged / name, mode, opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
            stream.write(memoryview(data)[offsets.get(name, 0):])
            stream.flush()
            os.fsync(stream.fileno())


def _publish_import(path, plan, original, storage):
    """Keep the first verified serialization without changing local plan storage."""
    canonical = _encode(plan)
    if path.parent.exists():
        if not path.is_file() or path.read_bytes() != canonical:
            raise AnalysisError('integrity_error', 'Existing capsule does not match its identity')
        _exchange_bytes(path.parent, canonical)
        return
    digest = hashlib.sha256(original if original is not None else canonical).hexdigest()
    files = {path.name: canonical}
    if original is not None and original != canonical:
        files.update({'exchange': original, 'exchange.sha256': digest.encode('ascii')})
    # The staging directory itself becomes the published capsule in one rename.
    staged = path.parent.with_name('.import-' + digest)
    with storage.admit(extra=sum(map(len, files.values()))):
        _stage_import(staged, files)
        staged.rename(path.parent)


def _exchange_bytes(directory, canonical):
    """Only the outer JSON representation can differ from the verified local plan."""
    source = directory / 'exchange'
    checksum = directory / 'exchange.sha256'
    _local_paths(source, checksum)
    if not source.exists() and not checksum.exists():
        return canonical
    try:
        _regular_file(source)
        _regular_file(checksum)
        with source.open('rb') as stream:
            raw = exchange.read_bytes(stream)
        with checksum.open('rb') as stream:
            expected = stream.read(65)
        if hashlib.sha256(raw).hexdigest().encode('ascii') != expected:
            raise ValueError
        plan = _exchange_document(raw.decode('utf-8'), None, 'integrity_error')
        if _encode(plan) != canonical:
            raise ValueError
        return raw
    except (AnalysisError, OSError, ValueError):
        raise AnalysisError('integrity_error', 'Damaged capsule exchange data') from None


def _create(path, obj, *, replace=False, draft=None):
    """Link an immutable snapshot once, or update a mutable index under its writer lock."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = _encode(obj)
    if draft is None:
        stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    else:
        stream = open(draft, 'xb', opener=lambda name, flags: os.open(name, flags, 0o600))
    tmp = Path(stream.name)
    try:
        with stream as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if replace:
            for attempt in range(6):
                try:
                    os.replace(tmp, path)
                    tmp = None
                    return True
                except PermissionError as exc:
                    # A concurrent poll can briefly block MoveFileEx on Windows.
                    if (os.name != 'nt' or path.parent.name not in ('running', 'outgoing') or path.suffix != '.progress'
                            or getattr(exc, 'winerror', None) not in (5, 32) or attempt == 5):
                        raise
                    time.sleep(0.01 * (attempt + 1))
        try:
            os.link(tmp, path)
        except FileExistsError:
            return False
        return True
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


@contextmanager
def _edit_graphs(directory):
    """Serialize graph saves across CLI, MCP and HTTP processes for one account."""
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / 'edit.lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _local_paths(*paths):
    """Reject links and Windows reparse points in account-local analysis paths."""
    for path in paths:
        try:
            info = path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        if (not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise AnalysisError('integrity_error', 'Unexpected entry in local analysis storage')


@contextmanager
def _worker_lease(job, *, name='worker.lock', create=True):
    """A separate non-reentrant handle per probe. Close releases the OS lock."""
    path = job / name
    _local_paths(job, path)
    from .engine.fs import try_file_lease

    with try_file_lease(path, create=create) as acquired:
        yield acquired


def _run_cache(cache, binding, *, fresh=False):
    """Limit each lease to the environment tree bound to its own durable request."""
    environment = cache / _id(_REVISION, binding)
    _local_paths(cache.parent.parent.parent, cache.parent.parent, cache.parent, cache, environment)
    if fresh and environment.exists():
        raise AnalysisError('integrity_error', 'Run environment already exists')
    return environment


def _runtime_cache(environment):
    # Older Windows Python loaders need a short path even when the host supports
    # long paths. Derive it only from the validated account, run and lease.
    run = environment.parent
    owner = run.parent.parent
    return owner.parent / ('.rt-' + _digest([owner.name, run.name, environment.name]))


def _remove_readonly_mount(operation, filename, error):
    # A stopped worker can leave a read-only copy made by interpreter._prepare.
    # Never change permissions on the installed asset or a link to another file.
    if os.name != 'nt' or operation is not os.unlink or not isinstance(error, PermissionError):
        raise error
    path = Path(filename)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY):
        raise error
    path.chmod(stat.S_IWRITE)
    operation(path)


def _retire_cache(cache, binding):
    environment = _run_cache(cache, binding)
    if not cache.parent.is_dir() or not cache.is_dir():
        return
    try:
        if environment.exists():
            marker = environment / '.runtime'
            _local_paths(marker)
            targets = [environment]
            if marker.is_file():
                compact = _runtime_cache(environment)
                _local_paths(compact)
                if compact.exists():
                    targets.insert(0, compact)
            for target in targets:
                if sys.version_info >= (3, 12):
                    shutil.rmtree(target, onexc=_remove_readonly_mount)
                else:
                    shutil.rmtree(target, onerror=lambda op, path, exc: _remove_readonly_mount(op, path, exc[1]))
        try:
            cache.rmdir()
        except OSError as exc:
            # The run directory may also contain unrelated files, which must survive.
            if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                raise
    except OSError as exc:
        raise AnalysisError('cleanup_failed', 'Cannot remove the run environment cache') from exc


def _valid_resume(source, run):
    return (isinstance(source, dict) and source.keys() == {'run_id', 'sha256', 'count'}
            and isinstance(source['run_id'], str) and _RUN.fullmatch(source['run_id'])
            and source['run_id'] != run and type(source['count']) is int and 1 <= source['count'] <= MAX_ANALYSIS_NODES
            and isinstance(source['sha256'], str) and _REVISION.fullmatch(source['sha256']))


def _missing_execution_evidence(record):
    return (any(step['status'] == 'succeeded' and 'port_sha256' not in step for step in record['steps'])
            or (record.get('error', {}).get('code') == 'compute_node_unavailable'
                and 'compute_node' in record and 'interrupted_step' not in record))


def _retention(retain_forms):
    if type(retain_forms) is not bool:
        raise AnalysisError('invalid_argument', 'retain_forms must be a boolean')
    return {'retain_forms': True} if retain_forms else {}


def _request_claim(key, signature, capsule, run, resume=None, *, retain_forms=False):
    binding = {'key': key, 'signature': signature, 'capsule_id': capsule, 'run_id': run, **_retention(retain_forms)}
    if resume is not None:
        binding['resume'] = resume
    return {**binding, 'sha256': _digest(binding)}


def _read_snapshot(path):
    # A worker or collection can retire a receipt or progress snapshot during a poll.
    if os.name != 'nt' or (path.parent.name, path.suffix) not in (
            ('running', '.progress'), ('running', '.pending'), ('outgoing', '.progress')):
        return path.read_bytes()
    import _winapi
    import msvcrt

    # FILE_SHARE_READ | FILE_SHARE_DELETE, FILE_FLAG_OPEN_REPARSE_POINT.
    handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 5, 0, _winapi.OPEN_EXISTING, 0x00200000, 0)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        _winapi.CloseHandle(handle)
        raise
    with os.fdopen(fd, 'rb') as stream:
        return stream.read()


def _read(path):
    try:
        _regular_file(path)
        data = _read_snapshot(path)
        obj = json.loads(data)
        if not isinstance(obj, dict) or _encode(obj) != data:
            raise ValueError('invalid document')
        return obj
    except FileNotFoundError as exc:
        raise AnalysisError('not_found', 'No such analysis record in this account') from exc
    except (ValueError, RecursionError) as exc:
        raise AnalysisError('integrity_error', 'Damaged analysis record') from exc


def _reader_example(reader):
    return {
        'graph': {
            'graph_id': 'read_measurements',
            'inputs': {'source': {'file': 'measurements.csv', 'type': 'text'}},
            'nodes': [{'id': 'reader', 'operator': operator_ref(reader),
                       'inputs': {'text': 'input.source'},
                       'params': {'format': 'csv_no_header', 'column_names': 'batch,value',
                                  'info_columns': 'batch', 'columns': 'value'}}],
            'outputs': {},
        },
        'inputs': {'source': '001,2\n1,4\n001,6\n'},
    }


def _library_entry(path, *, directory=False, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return False
        raise
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (not expected(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('unexpected table library entry')
    return True


def _library_file(path) -> bytes:
    _library_entry(path)
    with path.open('rb') as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError('oversized table library member')
    return data


def parse_table_metadata(data: bytes) -> dict:
    # Match the installed catalog before publishing or replacing a table library.
    metadata = json.loads(data.decode('utf-8'), object_pairs_hook=_unique)
    if not isinstance(metadata, dict) or _identity(metadata)[:2] != ('tables', _TABLE_VERSION):
        raise ValueError('invalid operator metadata')
    return metadata


def _portable():
    prefix = Path(sys.prefix)
    system = {'win32': 'windows', 'linux': 'linux', 'darwin': 'macos'}.get(sys.platform)
    if prefix.name == 'python' and system:
        try:
            _library_entry(prefix.parent / 'tables.py')
            _library_entry(prefix.parent / ('tables.cmd' if os.name == 'nt' else 'tables'))
        except (OSError, ValueError):
            return None
        return system
    return None


class _Catalog(frozen.Operators):
    """A single observation of the installed tables for docs/protocol/operator-library.md."""

    def __init__(self, tables: Path | None = None):
        super().__init__()
        tables = TABLES if tables is None else tables
        self.local = tables == TABLES
        source_tree = (self.local and (tables / 'pyproject.toml').is_file() and (tables / 'setup.py').is_file())
        self.missing = []
        self.invalid = []
        try:
            _library_entry(tables.parent, directory=True)
            _library_entry(tables, directory=True)
        except FileNotFoundError:
            self.state = 'absent'
            self.missing = [name for name in _DESCRIPTIONS if name != _REGION]
            return
        except (OSError, ValueError):
            self.state = 'invalid'
            self.invalid = list(_DESCRIPTIONS)
            return
        for name in _DESCRIPTIONS:
            directory = tables / name
            try:
                # The standalone three-operator library has no M49 directory.
                if not _library_entry(directory, directory=True, optional=name == _REGION):
                    continue
                declaration = _library_file(directory / 'operator.json')
                metadata = parse_table_metadata(declaration)
                source = _library_file(directory / 'operator.py').decode('utf-8')
                key = _table_key(name)
                if _identity(metadata) != key:
                    raise ValueError('Mismatched table operator')
                pair = metadata, source
                interpreter.check_trusted({key: pair})
                companions = {'operator.json': declaration}
                for filename in ('asset-plan.json', 'validation.json', 'operator.md'):
                    if source_tree and filename == 'operator.md':
                        companions[filename] = documentation.build({'nodes': []}, {key: pair})[key].encode()
                    else:
                        companions[filename] = _library_file(directory / filename)
                validation.check_files(key, pair, companions)
            except FileNotFoundError:
                self.missing.append(name)
            except (OSError, TypeError, KeyError, ValueError, RecursionError):
                self.invalid.append(name)
            else:
                self[key] = pair
                self.companions[key] = companions
        self.state = 'invalid' if self.invalid else 'incomplete' if self.missing else 'ready'

    def check(self, key, available):
        if key == _table_key(key[2]) and key[2] in self.invalid:
            if key not in available or not _supported(key, available[key]):
                raise AnalysisError('library_invalid', f'Cannot verify installed operator {key[2]}')

    def public(self):
        return {'state': self.state, 'operators': [key[2] for key in self],
                'library_id': 'tables', 'library_version': _TABLE_VERSION,
                'missing': self.missing, 'invalid': self.invalid, 'portable': _portable() if self.local else None}


def _catalog():
    return _Catalog()


def table_library(tables: Path | None = None):
    """Inspect an installation without changing where graphs find operators."""
    return (_catalog() if tables is None else _Catalog(tables)).public()


def _table_key(operator_id):
    return 'tables', _TABLE_VERSION, operator_id


def _group_graph(group, value):
    def node(key, name, inputs, **params):
        return {'id': key, 'operator': operator_ref(_table_key(name)),
                'params': params, 'inputs': inputs}

    return {'graph_id': 'grouped_csv', 'name': 'Grouped CSV',
             'inputs': {'csv': {'file': 'data.csv', 'type': 'text'}},
             'nodes': [node('grouped', 'table.group', {'csv': 'input.csv'}, group=group, value=value),
                       node('chart', 'chart.bar', {'groups': 'grouped.form'}),
                       node('summary', 'report.summary', {'groups': 'grouped.form'})],
             'outputs': {'chart': 'chart.svg', 'report': 'summary.report'}}


def _region_graph(group, value):
    graph = _group_graph(group, value)
    graph.update(graph_id='grouped_m49_csv', name='Grouped CSV by UN M49 region')
    graph['nodes'][0] = {
        'id': 'regions', 'operator': operator_ref(_table_key(_REGION)),
        'params': {'column': group, 'value': value}, 'inputs': {'csv': 'input.csv'},
    }
    for writer in graph['nodes'][1:]:
        writer['inputs']['groups'] = 'regions.form'
    return graph


def _available(data, standalone, **selection):
    from .analysis_catalog import select
    return select(Path(data) if data is not None else None, standalone, **selection)


def _supported(key, pair):
    try:
        interpreter.check_trusted({key: pair})
    except ValueError:
        return False
    return True


def _ambiguous(key):
    return AnalysisError('operator_ambiguous',
                         f'Conflicting installations for {key[0]}@{key[1]}:{key[2]}', operator_ref(key))


def _graph_catalog(graph, *, data, building=False, sources=None, require_approved=False):
    tables = _catalog()
    requested = set()
    if isinstance(graph.get('nodes'), list):
        for node in graph['nodes']:
            ref = node.get('operator') if isinstance(node, dict) else None
            if isinstance(ref, dict):
                try:
                    requested.add(_identity(ref))
                except (KeyError, ValueError, TypeError):
                    pass  # normalize() reports invalid bindings, never substitutes a release.
    catalog, _, conflicts = _available(data, tables, requested=requested, building=building, sources=sources)
    for key in sorted(requested):
        if key in conflicts:
            raise _ambiguous(key)
        tables.check(key, catalog)
        if require_approved and key in catalog and not _supported(key, catalog[key]):
            raise AnalysisError('invalid_plan', f'Unapproved operator {key[0]}@{key[1]}:{key[2]}')
    return catalog


def _table_assets(data, names=None, version=None):
    tables = _catalog()
    available, _, conflicts = _available(data, tables)
    if names is not None:
        if version != _TABLE_VERSION:
            raise AnalysisError('operator_not_found', 'Select the exact installed table library version')
        available = tables
    requested = {_table_key(name) for name in (names or _DESCRIPTIONS)}
    for key in sorted(requested):
        if key in conflicts:
            raise _ambiguous(key)
        tables.check(key, available)
    selected = frozen.Operators({key: pair for key, pair in available.items()
                                 if key in requested and _supported(key, pair)})
    selected.companions = {key: available.companions[key] for key in selected}
    return selected


def _binding(metadata, description):
    """Project an approved declaration for graph editing under docs/protocol/operator.md."""
    runtime = metadata['python_runtime']
    wheels = interpreter._wheels(metadata)
    assets = [item for item in metadata['assets'] if item['id'] != runtime['asset']]
    params = deepcopy(metadata['parameters'])
    for name, help_text in description.get('parameter_help', {}).items():
        if name in params and help_text.get('choices'):
            params[name]['choices'] = [choice['value'] for choice in help_text['choices']]

    def ports(kind):
        return [key for key, value in metadata['outputs'].items() if value == kind]

    return {
        'operator': operator_ref(_identity(metadata)),
        'inputs': dict(metadata['inputs']), 'params': params,
        'form_outputs': ports('form'), 'file_outputs': ports('text'), 'log_outputs': ports('json'),
        'python_runtime': dict(runtime),
        'dependencies': [item['id'] for item in assets if item['mount'] in wheels],
        'resources': [item['id'] for item in assets if item['mount'] not in wheels],
    }


def _connection_template(binding):
    """Project a node and its usable addresses under docs/protocol/graph.md."""
    inputs = {}
    for port, kind in binding['inputs'].items():
        if kind == 'text':
            inputs[port] = f'input.<raw_for_{port}>'
        else:
            inputs[port] = f'<source_for_{port}>.<output_for_{port}>'
    required = {key: f"<{spec['type']}>" for key, spec in binding['params'].items() if spec['required']}
    return {
        'node': {'id': '<node_id>', 'operator': dict(binding['operator']), 'params': required, 'inputs': inputs},
        'form_sources': [f'<node_id>.{port}' for port in binding['form_outputs']],
        'graph_outputs': {f'<{port}_name>': f'<node_id>.{port}' for port in binding['file_outputs']},
    }


def _binding_examples(visible):
    """Show only graphs whose complete bindings are in this filtered catalog."""
    graphs = []
    for graph in (_group_graph('group', 'value'), _region_graph('region', 'value')):
        if all(_identity(node['operator']) in visible for node in graph['nodes']):
            graphs.append(graph)
            break
    for reader in reversed(_TABLE_READERS):
        if reader in visible:
            graph = _reader_example(reader)['graph']
            graph['nodes'][0]['params'] = dict(format='csv_header', info_columns='batch', columns='value')
            writer = (*reader[:2], 'operonsi-seed.to_csv')
            if writer in visible:
                graph['nodes'].append(dict(id='writer', operator=operator_ref(writer), params={},
                                           inputs={'form': 'reader.form'}))
                graph['outputs'] = {'measurements': 'writer.csv'}
            graphs.append(graph)
            break
    return graphs


def discover(query=None, operator_id=None, library_version=None, *, library_id=None, data=None, bindings=False):
    """Find declarations by library release and local ID (docs/protocol/operator-library.md)."""
    if type(bindings) is not bool:
        raise AnalysisError('invalid_argument', 'Expected a boolean bindings flag')
    filters = (library_id, library_version, operator_id)
    for field, value in zip(('query', 'library_id', 'library_version', 'operator_id'), (query, *filters)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise AnalysisError('invalid_argument', f'Expected a nonempty {field}')

    def matches(key):
        return all(selection is None or selection == item for selection, item in zip(filters, key))

    words = (query or '').casefold().split()
    tables = _catalog()
    original = {} if not bindings and not words and not any(filters) else None
    installation_sources = None if bindings else {}
    # A full example can use siblings in the same release. Compact examples only use visible bindings.
    requested = {filters} if bindings and all(filters) else None
    catalog, titles, conflicts = _available(data, tables, original_catalog=original, requested=requested,
                                           installation_sources=installation_sources,
                                           library_id=library_id, library_version=library_version)
    if filters in conflicts:
        raise _ambiguous(filters)
    if operator_id and matches(_table_key(operator_id)):
        tables.check(_table_key(operator_id), catalog)
    operators, descriptions, unsupported, missing_validation = [], [], [], []
    supported = set()
    for key, pair in catalog.items():
        approved = _supported(key, pair)
        evidence = catalog.companions.get(key, {}).get("validation.json")
        if approved and evidence:
            supported.add(key)
        elif key == _table_key(key[2]) and key[2] in tables.invalid:
            continue
        if not matches(key):
            continue
        meta, _ = pair
        title = titles.get(key, key[2])
        description, info_help, hints = operator_help.reviewed(key) if approved else (None, None, {})
        if not description:
            description = {'en': title, 'zh': title}
        terms = [*key, f'{key[0]}@{key[1]}', *description.values(), *meta['inputs'], *meta['outputs'],
                 *meta['parameters'], *meta['environment']]
        if 'python_runtime' in meta:
            terms.extend(('Python', meta['python_runtime']['version']))
        if info_help:
            terms.extend(info_help.values())
        for asset in meta['assets']:
            terms.extend((asset['id'], asset['mount'], asset['selector']['sha256']))
        for help_text in hints.values():
            terms.extend((help_text['zh'], help_text['en']))
            for choice in help_text.get('choices', ()):
                terms.extend(choice.values())
        text = ' '.join(terms).casefold()
        if all(word in text for word in words):
            operators.append(meta)
            entry = {**operator_ref(key), **description, 'form_counts': form_counts(meta)}
            if approved and (ports := reader_files.ports(key)):
                entry['reader_files'] = deepcopy(ports)
            if info_help:
                entry['form_info'] = info_help
            if hints:
                entry['parameter_help'] = deepcopy(hints)
            descriptions.append(entry)
            if not evidence:
                missing_validation.append(operator_ref(key))
            if not approved:
                unsupported.append(operator_ref(key))

    ambiguous = [operator_ref(key) for key in sorted(conflicts)
                 if matches(key) and all(word in ' '.join((*key, f'{key[0]}@{key[1]}')).casefold() for word in words)]
    if bindings:
        visible = supported.intersection(_identity(op) for op in operators)
        result = {
            'bindings': [_binding(op, desc) for op, desc in zip(operators, descriptions, strict=True)
                         if _identity(op) in visible],
            'example_graphs': _binding_examples(visible),
            'target': 'local', 'table_library': tables.public(),
            'unsupported_operators': unsupported, 'missing_validation': missing_validation,
            'ambiguous_operators': ambiguous,
        }
        if len(operators) == 1 and not ambiguous and len(visible) == 1:
            result['connection_template'] = _connection_template(result['bindings'][0])
            result['operator_description'] = descriptions[0]
        return result

    example = None
    if operator_id == _REGION or (len(operators) == 1 and _identity(operators[0]) == _table_key(_REGION)):
        graph = _region_graph('region', 'value')
        sample = 'region,value\n002,1\n142,4\n002,3\n'
    else:
        graph = _group_graph('group', 'value')
        sample = 'group,value\nA,1\nB,4\nA,3\n'
    required = {_identity(node['operator']) for node in graph['nodes']}
    if required <= supported and any(_identity(op) in required for op in operators):
        example = {'graph': graph, 'inputs': {'csv': sample}}
    else:
        visible = supported.intersection(_identity(op) for op in operators)
        for key in reversed(_TABLE_READERS):
            if key in visible:
                example = _reader_example(key)
                break
    result = {'operators': operators, 'operator_descriptions': descriptions, 'target': 'local',
              'form_info': _form_info.catalog(),
              'max_inputs_json_bytes': _MAX_INPUT, 'example': example, 'table_library': tables.public()}
    if unsupported:
        result['unsupported_operators'] = unsupported
    if missing_validation:
        result['missing_validation'] = missing_validation
    elif len(operators) == 1:
        key = _identity(operators[0])
        proof = catalog.companions[key]["validation.json"]
        result['operator_validation'] = {
            'json': proof.decode('utf-8'), 'bytes': len(proof), 'sha256': hashlib.sha256(proof).hexdigest(),
        }
    # Keep installation provenance separate from graph bindings and original declarations.
    if installation_sources:
        sources = [{**operator_ref(key), 'collections': installation_sources[key]}
                   for key in map(_identity, operators) if key in installation_sources]
        if sources:
            result['operator_collections'] = sources
    if original:
        result['official_catalog'] = original
    if ambiguous:
        result['ambiguous_operators'] = ambiguous
    return result


def _id(pattern, value):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise AnalysisError('invalid_argument', 'Invalid analysis identifier')
    return value


def _static_chart(svg):
    # A downloaded file may be opened outside Studio's image sandbox.
    ns = '{http://www.w3.org/2000/svg}'
    tags = {ns + tag for tag in ('svg', 'title', 'g', 'rect', 'text', 'line')}
    attrs = {'width', 'height', 'viewBox', 'role', 'fill', 'font-family', 'font-size',
             'x', 'y', 'rx', 'x1', 'x2', 'y1', 'y2', 'stroke', 'text-anchor'}
    if not isinstance(svg, str) or '<!' in svg or '<?' in svg:
        return False
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError:
        return False
    if root.tag != ns + 'svg':
        return False
    for node in root.iter():
        if node.tag not in tags or node.attrib.keys() - attrs:
            return False
        for key in ('fill', 'stroke'):
            if key in node.attrib and not re.fullmatch('white|#[0-9a-fA-F]{6}', node.get(key)):
                return False
    return True


def _rounded_groups_agree(total, count, mean):
    if any(type(x) not in (int, float) or not -sys.float_info.max <= x <= sys.float_info.max
           or type(x) is int and abs(x) < 2**53 for x in (total, mean)):
        return False
    if type(mean) is int:
        return type(total) is int and mean * count == total
    if type(total) is int and total % count == 0 and abs(total // count) >= 2**53:
        return False
    if not total or not mean:
        return total == mean
    if total / count == mean:
        return True
    if type(total) is int:
        return False
    # A decimal sum and its mean round independently. Check whether a single
    # unrounded sum could give both floats, including subnormal tie boundaries.
    left, right = Fraction(total), Fraction(mean) * count
    direction = math.inf if left < right else -math.inf
    adjacent = math.nextafter(total, direction)
    other = math.nextafter(mean, -direction)
    if not math.isfinite(adjacent) or not math.isfinite(other):
        return False
    a = (left + Fraction(adjacent)) / 2
    b = (right + Fraction(other) * count) / 2
    if a == b:
        return float(a) == total and float(a / count) == mean
    return a > b if left < right else a < b


def _valid_groups(rows, *, legacy=False):
    if not isinstance(rows, list) or not rows:
        return False
    previous = ''
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {'group', 'count', 'sum', 'mean'}:
            return False
        label, count = row['group'], row['count']
        if (not isinstance(label, str) or label <= previous or not label.strip()
                or not label.isprintable() or legacy and label != label.strip()):
            return False
        previous = label
        if type(count) is not int or not 0 < count <= _MAX_INPUT:
            return False
        total, mean = row['sum'], row['mean']
        if legacy:
            if type(total) is not float or type(mean) is not float or total / count != mean:
                return False
        elif not _rounded_groups_agree(total, count, mean):
            return False
    return True


def _group_sources(graph):
    """Return verified grouping provenance and file names, including unnamed writer ports."""
    nodes = {node['id']: node for node in graph['nodes']}
    labels = dict(graph['outputs'])
    for node in nodes.values():
        lib, version, op = _identity(node['operator'])
        if lib == 'tables' and version in _FORM_TABLE_RELEASES and op in ('chart.bar', 'report.summary'):
            ref = node['id'] + ('.svg' if op == 'chart.bar' else '.report')
            if ref not in labels.values():
                labels[ref] = ref
    names, aliases, writers, sources = {}, {}, {}, set()
    for label, ref in sorted(labels.items()):
        owner, port = ref.split('.')
        node = nodes[owner]
        library, version, name = _identity(node['operator'])
        if library != 'tables' or version not in _TABLE_RELEASES:
            return None
        if (name, port) == ('chart.bar', 'svg'):
            role = 'chart'
        elif (name, port) == ('report.summary', 'report'):
            role = 'report'
        elif (name, port) == ('table.group', 'groups') and version not in _FORM_TABLE_RELEASES:
            role = 'groups'
        else:
            return None
        # Names identify a writer port, never its contents (docs/protocol/graph.md).
        if role in writers:
            if writers[role] != ref:
                return None
            aliases.setdefault(role, []).append(label)
            continue
        writers[role] = ref
        names[role] = label
        sources.add(ref if role == 'groups' else node['inputs']['groups'])
    if len(sources) != 1 or not {'chart', 'report'} <= names.keys():
        return None
    owner, port = sources.pop().split('.')
    if owner not in nodes or not _table_group_node(nodes[owner]):
        return None
    if port == 'groups' and not aliases and names == {'groups': 'groups', 'chart': 'chart', 'report': 'report'}:
        return owner, names, aliases
    if port == 'form' and len(names) == 2:
        if any(_identity(node['operator']) in _CSV_WRITERS for node in nodes.values()):
            return None
        return owner, names, aliases
    return None


def _group_outputs(graph):
    return _group_sources(graph) is not None


def _regular_file(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise AnalysisError('integrity_error', 'Unexpected analysis record type')


def _children(directory):
    _local_paths(directory)
    try:
        return sorted(directory.iterdir())
    except FileNotFoundError:
        return []


def _graph_marker(path):
    marker = _read(path)
    graph_id, revision = marker.get('graph_id'), marker.get('revision')
    if (marker.keys() != {'graph_id', 'revision'} or not isinstance(graph_id, str)
            or _digest(graph_id) != path.name or not isinstance(revision, str)
            or not _REVISION.fullmatch(revision)):
        raise AnalysisError('integrity_error', 'Invalid current graph revision')
    return graph_id, revision


def _table_group_node(node):
    library, release, name = _identity(node['operator'])
    return library == 'tables' and release in _TABLE_RELEASES and (
        name == 'table.group' or (name == _REGION and release in _FORM_TABLE_RELEASES))


def _matching_groups(graph, group, value, files):
    # The verified frozen graph is in dependency order (docs/protocol/graph.md).
    needed = {ref.split('.')[0] for ref in files.values()}
    matches = []
    for node in reversed(graph['nodes']):
        if node['id'] not in needed:
            continue
        needed.update(ref.split('.')[0] for ref in node['inputs'].values())
        if _table_group_node(node):
            params = node['params']
            if params.get('group', params.get('column')).strip() == group and params['value'].strip() == value:
                matches.append(node['id'])
    return matches[::-1]


def _check_table_columns(graph, catalog):
    """Validate input-independent selectors for approved implementations (docs/protocol/graph.md)."""
    for node in graph['nodes']:
        ref = node['operator']
        key = _identity(ref)
        if (key[0] != 'tables' or key[1] not in _TABLE_RELEASES or key[2] not in ('table.group', _REGION)
                or not _supported(key, catalog[key])):
            continue
        params = node['params']
        if key[2] == _REGION and key[1] not in _FORM_TABLE_RELEASES:
            if not params['column'].strip():
                raise ValueError(f"{node['id']}.params.column: expected an M49 region column")
        else:
            group, value = params.get('group', params.get('column')).strip(), params['value'].strip()
            if not group or not value or group == value:
                raise ValueError(f"{node['id']}.params: select distinct nonempty group and value columns")


def _same_reused_step(step, prior):
    # Both records already match the same frozen plan. A child may have consumed and
    # released a live value. It cannot supply a value missing from its chosen parent.
    return (step['outputs_sha256'] == prior['outputs_sha256']
            and interpreter.port_digests(step) == interpreter.port_digests(prior)
            and step['outputs'].keys() <= prior['outputs'].keys())


class _RunStorage:
    """Run records and temporary outcomes are private to one account binding."""

    def __init__(self, base):
        self.base = base
        self.capsules = base / 'capsules'
        self._checkpoint_scope = _digest(base.name)

    def _staging(self, run):
        path = self.base / 'running' / (_id(_RUN, run) + '.pending')
        _local_paths(self.base.parent, self.base, path.parent, path)
        return path

    def _progress(self, run):
        path = self._staging(run).with_suffix('.progress')
        _local_paths(path)
        return path

    def _draft(self, run, binding):
        name = '.' + _digest([_id(_RUN, run), _id(_REVISION, binding)]) + '.tmp'
        path = self.base / 'running' / name
        _local_paths(self.base.parent, self.base, path.parent, path)
        return path

    def _discard_draft(self, run, binding):
        # Only the recovering lease holder can discard an unpublished checkpoint.
        path = self._draft(run, binding)
        try:
            _regular_file(path)
            if path.lstat().st_nlink != 1:
                raise AnalysisError('integrity_error', 'Unexpected checkpoint link')
            path.unlink()
        except FileNotFoundError:
            pass

    def _retire_progress(self, run):
        self._progress(run).unlink(missing_ok=True)

    def _published(self, path):
        obj = _read(path)
        pending = self._staging(path.stem)
        if not pending.exists():
            return obj
        try:
            saved = _read(pending)
        except AnalysisError as exc:
            # Publication can retire the matching temporary copy during a read.
            if exc.code == 'not_found':
                return obj
            raise
        if _encode(saved.get('outcome')) != _encode(obj):
            raise AnalysisError('integrity_error', 'Published and pending run records disagree')
        return obj

    def _resume(self, capsule, resume_from, verified, *, scope=None, obj=None, retain_forms=False, request=None):
        """Resolve an explicit parent under its original account, before claiming work."""
        if resume_from is None:
            return None
        graph, _, operators = verified
        source = _id(_RUN, resume_from)
        if obj is None:
            path = self.capsules / _id(_CAPSULE, capsule) / 'runs' / (source + '.json')
            _local_paths(self.base.parent, self.base, self.capsules, path.parent.parent, path.parent, path)
            try:
                obj = self._published(path)
            except AnalysisError as exc:
                if exc.code != 'not_found':
                    raise
                raise AnalysisError('resume_unavailable', 'No completed run record for this capsule') from exc
        record = Workspace._verify_record(capsule, source, graph, operators, obj)
        if (record['status'] != 'failed' or not record.get('checkpoint_sha256')
                or record.get('checkpoint_scope') != (self._checkpoint_scope if scope is None else _digest(scope))):
            raise AnalysisError('resume_unavailable', 'No verified checkpoint for this execution account')
        self._verify_reuse(record, graph, operators, request, admission=True)
        if retain_forms and any(step['outputs'].keys() != interpreter.port_digests(step).keys()
                                for step in record['steps'][:record['checkpoint_count']]):
            raise AnalysisError('resume_unavailable', 'Some earlier outputs were discarded. '
                                'Start a new audit run from the raw inputs to retain every step.')
        return {'run_id': source, 'sha256': obj['sha256'], 'count': record['checkpoint_count']}

    def _verify_reuse(self, record, graph, operators, request=None, *, scope=None, admission=False):
        """Check the immediate source only. A known fresh request must have no source."""
        if request is not None:
            if ('checkpoint_scope' in request and 'checkpoint_scope' in record
                    and request['checkpoint_scope'] != record['checkpoint_scope']):
                raise AnalysisError('integrity_error', 'Run checkpoint belongs to a different execution root')
            if request.get('retain_forms', False) is not record.get('retain_forms', False):
                raise AnalysisError('integrity_error', 'Run retention does not match its request')
            if _missing_execution_evidence(record):
                if 'retain_forms' in request:
                    raise AnalysisError('integrity_error', 'Missing execution evidence for this run request')
                if 'target' in request:
                    from .analysis_delegation import _check_historical_request
                    _check_historical_request(self, record, request)
        expected = request.get('resume') if request is not None else None
        if request is not None and (expected is None) != ('resume_from' not in record):
            raise AnalysisError('integrity_error', 'Run source does not match its request')
        if 'resume_from' not in record:
            return
        source, count = record['resume_from'], record['reused_steps']
        if expected is not None and (source != expected['run_id'] or record['resume_sha256'] != expected['sha256']
                                     or count != min(len(record['steps']), expected['count'])):
            raise AnalysisError('integrity_error', 'Unexpected number or source of reused steps')
        if not record['steps']:
            # A failure during preparation can be the loss of the parent itself.
            return
        capsule = record['capsule_id']
        path = self.capsules / capsule / 'runs' / (source + '.json')
        _local_paths(path.parent, path)
        try:
            obj = self._published(path)
        except AnalysisError as exc:
            raise AnalysisError('integrity_error', 'Cannot verify the source of reused steps') from exc
        parent = Workspace._verify_record(capsule, source, graph, operators, obj)
        available = parent.get('checkpoint_count')
        if (parent['status'] != 'failed' or not available
                or parent['checkpoint_scope'] != (scope if scope is not None else self._checkpoint_scope)
                or obj['sha256'] != record['resume_sha256']
                or (expected is not None and available != expected['count'])
                or count != min(len(record['steps']), available)
                or any(not _same_reused_step(step, prior) for step, prior in
                       zip(record['steps'][:count], parent['steps'][:count], strict=True))):
            raise AnalysisError('integrity_error', 'Reused steps differ from the selected run')

    def _envelope(self, capsule, run, revision, outcome, resume=None, *, retain_forms=False, checkpoint_count=None):
        record = dict(outcome, capsule_id=capsule, revision=revision, run_id=run, **_retention(retain_forms))
        completed = len(record['steps'])
        if completed and record['steps'][-1]['status'] != 'succeeded':
            completed -= 1
        if resume:
            record.update(resume_from=resume['run_id'], resume_sha256=resume['sha256'],
                          reused_steps=min(completed, resume['count']))
        if (completed and record['status'] == 'failed'
                and record['error']['code'] in interpreter._CHECKPOINT_FAILURES
                and (record['error']['code'] != 'checkpoint_failed' or checkpoint_count)):
            record.update(checkpoint_scope=self._checkpoint_scope, checkpoint_count=checkpoint_count or completed)
            record['checkpoint_sha256'] = interpreter.checkpoint_digest(record)
        return {'record': record, 'sha256': _digest(record)}

    def _interruption(self, capsule, run, revision, steps, resume=None, *, placement=None, retain_forms=False):
        error = {'code': 'worker_interrupted', 'message': 'Worker exited without a published result'}
        outcome = {'status': 'failed', 'steps': steps, 'error': error, **(placement or {})}
        return self._envelope(capsule, run, revision, outcome, resume, retain_forms=retain_forms)

    def _snapshot(self, capsule, run, graph, operators, binding, request):
        try:
            saved = _read(self._progress(run))
        except AnalysisError as exc:
            if exc.code != 'not_found':
                raise
            return None
        obj, running = saved.get('outcome'), saved.get('running')
        if (type(running) is not bool or saved.keys() != {'outcome', 'running', 'sha256'}
                or saved['sha256'] != _digest([binding, running, obj])):
            raise AnalysisError('integrity_error', 'Damaged step checkpoint')
        record = Workspace._verify_record(capsule, run, graph, operators, obj)
        self._verify_reuse(record, graph, operators, request)
        if (record.get('error', {}).get('code') != 'worker_interrupted' or 'interrupted_step' in record
                or (running and len(record['steps']) < request.get('resume', {}).get('count', 0))
                or (record['steps'] and record.get('checkpoint_scope') != self._checkpoint_scope)
                or (running and len(record['steps']) == len(graph['nodes']))):
            raise AnalysisError('integrity_error', 'Unexpected step checkpoint')
        return obj, running

    def _live(self, capsule, run, graph, operators, request):
        saved = self._snapshot(capsule, run, graph, operators, _digest(request), request)
        if saved is None:
            return None
        obj, running = saved
        record = obj['record']
        completed, total = len(record['steps']), len(graph['nodes'])
        if not running and (not completed or completed < request.get('resume', {}).get('count', 0)):
            return None
        progress = {'completed': completed, 'total': total, 'reused': record.get('reused_steps', 0),
                    'current': completed + 1 if running else None,
                    'operator': graph['nodes'][completed]['operator'] if running else None}
        return {'progress': progress, **placement_fields(record)}

    def _lost(self, capsule, run, graph, operators, binding, request):
        saved = self._snapshot(capsule, run, graph, operators, binding, request)
        if saved is None:
            return self._interruption(capsule, run, _digest(graph), [], request.get('resume'),
                                      retain_forms=request.get('retain_forms', False))
        obj, running = saved
        if not running:
            return obj
        record = obj['record']
        node = graph['nodes'][len(record['steps'])]
        record['interrupted_step'] = interpreter.interrupted_step(node)
        return {'record': record, 'sha256': _digest(record)}

    def _execute(self, capsule, run, graph, raw, operators, cache, *, binding=None, resume=None,
                 retain_forms=False, **options):
        revision = _digest(graph)
        reuse = ()
        if resume is not None:
            try:
                source = _id(_RUN, resume['run_id'])
                path = self.capsules / capsule / 'runs' / (source + '.json')
                _local_paths(path.parent, path)
                parent = self._published(path)
                expected = self._resume(capsule, source, (graph, raw, operators), obj=parent,
                                        retain_forms=retain_forms)
                if source == run or _encode(expected) != _encode(resume):
                    raise AnalysisError('resume_unavailable', 'Checkpoint changed after admission')
                reuse = parent['record']['steps'][:resume['count']]
            except (OSError, AnalysisError):
                error = {'code': 'resume_unavailable', 'message': 'Cannot verify prior checkpoint before execution'}
                return self._envelope(capsule, run, revision, {'status': 'failed', 'steps': [], 'error': error},
                                      resume, retain_forms=retain_forms)

        placement = {}

        def checkpoint(steps, *, running):
            obj = self._interruption(capsule, run, revision, steps, resume, placement=placement,
                                     retain_forms=retain_forms)
            saved = {'outcome': obj, 'running': running, 'sha256': _digest([binding, running, obj])}
            try:
                _create(self._progress(run), saved, replace=True, draft=self._draft(run, binding))
                from .capsules.receipts import update
                node = graph['nodes'][len(steps)] if running and len(steps) < len(graph['nodes']) else None
                update(self, obj['record'], state='started', operator=node['operator'] if node else None)
            except AnalysisError as exc:
                raise ValueError('Cannot publish this step checkpoint') from exc

        if os.name == 'nt' and binding:
            options['runtime_cache'] = _runtime_cache(cache)
        with timing.execution(capsule, run) as sample:
            if sample is not None:
                options['sample'] = sample
            result = interpreter.execute(graph, raw, operators, cache, reuse=reuse, on_placement=placement.update,
                                         checkpoint=checkpoint if binding else None, **_retention(retain_forms), **options)
        checkpoint_count = None
        if binding and result.get('error', {}).get('code') == 'checkpoint_failed':
            # Trust only the durable prefix. The last attempted replacement
            # may already have dropped Forms still live at that boundary.
            request = {**_retention(retain_forms), **({'resume': resume} if resume else {})}
            saved = self._snapshot(capsule, run, graph, operators, binding, request)
            if saved and saved[0]['record']['steps']:
                prefix = saved[0]['record']['steps']
                checkpoint_count = len(prefix)
                if (len(result['steps']) - checkpoint_count not in (0, 1)
                        or any(not _same_reused_step(current, prior)
                               for current, prior in zip(result['steps'], prefix))):
                    raise AnalysisError('integrity_error', 'Checkpoint differs from the attempted prefix')
                result['steps'][:checkpoint_count] = prefix
                if not retain_forms and len(result['steps']) > checkpoint_count:
                    last = result['steps'][-1]
                    declared = operators[_identity(last['operator'])][0]['outputs']
                    last['outputs'] = {k: v for k, v in last['outputs'].items() if declared[k] != 'form'}
        return self._envelope(capsule, run, revision, result, resume, retain_forms=retain_forms,
                              checkpoint_count=checkpoint_count)

    def _publish_result(self, result, obj, *, publish=None):
        from .capsules.receipts import finish
        from .accounts import AccountsError

        publish = publish or _publish
        # An admitted job must always reach a terminal state. Keep only a small
        # failure receipt if the outcome cannot fit, never the oversized outputs.
        try:
            with self.storage.snapshots({result: obj}):
                publish(result, obj)
            finish(self, obj['record'])
            return obj
        except (AnalysisError, AccountsError) as exc:
            disabled_cancel = (exc.code == 'permission_denied'
                               and obj['record'].get('error', {}).get('code') == 'cancelled'
                               and self.storage.account()['status'] == 'disabled')
            if result.exists() or (exc.code != 'storage_quota_exceeded' and not disabled_cancel):
                raise
        source = obj['record']
        cancelled = source.get('error', {}).get('code') == 'cancelled'
        if ((cancelled and len(_encode(obj)) > 65536) or source.get('error', {}).get('code') not in (
                'cancelled', 'invalid_plan', 'resume_unavailable')):
            keys = ('capsule_id', 'revision', 'run_id', 'resume_from', 'resume_sha256', 'retain_forms')
            failure = {key: source[key] for key in keys if key in source}
            if 'resume_from' in failure:
                failure['reused_steps'] = 0
            failure.update(status='failed', steps=[], error={'code': 'storage_quota_exceeded',
                           'message': 'Not enough free space in this account'})
            if cancelled:
                failure['error'] = {'code': 'cancelled', 'message': 'Cancelled before next step'}
            obj = {'record': failure, 'sha256': _digest(failure)}
        with self.storage.lock:
            self.storage.account()
            publish(result, obj)
        finish(self, obj['record'])
        return obj

    def _check_destination(self, result, binding):
        directory = result.parent
        _local_paths(self.base.parent, self.base, self.capsules, directory.parent, directory, result)
        staged = self._staging(result.stem)
        if (result.exists() or staged.exists() or self._progress(result.stem).exists()
                or self._draft(result.stem, binding).exists()):
            raise AnalysisError('integrity_error', 'Run identity already exists')
        # Probe with the same user as _create before claiming or starting this run.
        for target in (directory, staged.parent):
            with tempfile.NamedTemporaryFile(dir=target if target.exists() else target.parent):
                pass

    def _stage(self, cache, binding, obj):
        # Keep the completed outcome separate from the disposable environment until publication.
        try:
            path = self._staging(cache.name)
            _publish(path, {'outcome': obj, 'sha256': _digest([binding, obj])})
        except OSError:
            # A failed temporary write must not discard a completed result if runs is writable.
            if self._staging(cache.name).exists():
                raise
            return None
        finally:
            _retire_cache(cache, binding)
        self._retire_progress(cache.name)
        return path

    @staticmethod
    def _pending_outcome(path, binding):
        saved = _read(path)
        obj = saved.get('outcome')
        if (not isinstance(obj, dict)
                or saved != {'outcome': obj, 'sha256': _digest([binding, obj])}):
            raise AnalysisError('integrity_error', 'Damaged pending run record')
        return obj


class Workspace(_RunStorage):
    def __init__(self, data: Path, account: dict, *, root=None):
        # Bind the verified account incarnation, not a user-controlled path or a reusable name.
        if not account.get('username') or not account.get('created_at'):
            raise AnalysisError('not_logged_in', 'Verified account required')
        self.data = data
        self.username = account['username']
        self.created_at = account['created_at']
        self.admin = is_admin(account)
        super().__init__(data / 'analysis' / _digest([account['username'], account['created_at']]))
        self.graphs = self.base / 'graphs'
        from .workspace_storage import Storage
        self.storage = Storage(self)
        # Account names and even creation timestamps can coincide across different roots.
        self.root = Path(root).resolve() if root is not None else data.resolve().parent
        self._checkpoint_scope = self._stored_scope()

    def _stored_scope(self):
        from .root_state import read_data_root_id
        return self._local_scope(read_data_root_id(self.data, root=self.root))

    def _local_scope(self, identity):
        directory = self.data.resolve()
        binding = [os.path.normcase(str(directory)), identity, self.base.name]
        # The default data path already identifies its installation. Detached storage
        # can be shared by several installations on the same machine.
        if directory != self.root / 'data':
            binding.append(os.path.normcase(str(self.root)))
        return _digest(binding)

    def _ensure_checkpoint_scope(self, resume):
        # Initialize before the first local execution, never as a side effect of inspection.
        from .tree_registry import data_root_id
        if resume is not None:
            if self._stored_scope() != self._checkpoint_scope:
                raise AnalysisError('resume_unavailable', 'Execution root changed since checkpoint verification')
            return
        self._checkpoint_scope = self._local_scope(data_root_id(self.data, root=self.root))

    def _current_revision(self, graph_id):
        path = self.graphs / 'current' / _digest(graph_id)
        _local_paths(self.base.parent, self.base, self.graphs, path.parent)
        try:
            owner, revision = _graph_marker(path)
        except AnalysisError as exc:
            if exc.code == 'not_found':
                return None
            raise
        if owner != graph_id:
            raise AnalysisError('integrity_error', 'Invalid current graph revision')
        try:
            graph = self.show(revision)['graph']
        except AnalysisError as exc:
            raise AnalysisError('integrity_error', 'Invalid current graph revision') from exc
        if graph.get('graph_id') != graph_id:
            raise AnalysisError('integrity_error', 'Current revision belongs to another graph')
        return revision

    def _validate_graph(self, obj, *, require_approved=False):
        """Apply the same graph protocol to local revisions and exchanged drafts."""
        catalog = _graph_catalog(obj, data=self.data, require_approved=require_approved)
        try:
            declarations = {k: meta for k, (meta, _) in catalog.items()}
            obj = normalize(obj, declarations, collect_errors=True)
            _check_graph_limits(obj)
            _check_table_columns(obj, catalog)
        except BindingError as exc:
            raise AnalysisError('invalid_graph', str(exc), exc.details) from exc
        except ValueError as exc:
            raise AnalysisError('invalid_graph', str(exc)) from exc
        return obj, declarations

    def export_graph(self, graph):
        """Create a portable graph document without local input bindings."""
        obj, _ = self._validate_graph(_parse_graph(graph))
        try:
            raw = graph_exchange.export_document(obj)
            name = graph_exchange.filename(obj['graph_id'])
        except ValueError as error:
            raise AnalysisError('invalid_graph', str(error)) from error
        return {'filename': name, 'document': raw.decode('utf-8')}

    def import_graph(self, document):
        """Validate and open a draft without saving it or resolving local files."""
        try:
            graph = graph_exchange.import_document(document)
        except BindingError as error:
            raise AnalysisError('invalid_graph', str(error), error.details) from error
        except (ValueError, RecursionError) as error:
            raise AnalysisError('invalid_graph', str(error)) from error
        catalog = _graph_catalog(graph, data=self.data)
        missing = sorted({_identity(node["operator"]) for node in graph["nodes"]} - catalog.keys())
        if missing:
            raise AnalysisError("invalid_graph", "Missing installed operators: " +
                                ", ".join(f"{lib}@{ver}:{name}" for lib, ver, name in missing),
                                {"missing_operators": [operator_ref(k) for k in missing]})
        graph, _ = self._validate_graph(graph)
        return {'graph': graph, 'inputs': {}}

    def draft(self, graph):
        """Publish a first revision for human review, never edit an existing graph."""
        return self.save(graph, create_only=True)

    def save(self, graph, base_revision=None, create_only=False, *, files=None, base_binding=None,
             _require_approved=False, _keep_current=False):
        if not isinstance(create_only, bool):
            raise AnalysisError('invalid_argument', 'create_only must be a boolean')
        if create_only and base_revision is not None:
            raise AnalysisError('invalid_argument', 'Choose either create_only or base_revision')
        obj = _parse_graph(graph)
        obj, declarations = self._validate_graph(obj, require_approved=_require_approved)
        # A reader's local file selection never becomes a graph parameter or a capsule path.
        obj['inputs'] = {k: {'type': item['type']} for k, item in obj['inputs'].items()}
        if files is not None:
            from . import analysis_files
            analysis_files.verify_selection(self, obj, files)
        unnamed = sorted(writer_outputs(obj, declarations).keys() - obj["outputs"].keys())
        revision = _digest(obj)
        graph_id = obj['graph_id']
        _local_paths(self.base.parent, self.base, self.graphs, self.graphs / 'edit.lock',
                     self.graphs / (revision + '.json'))
        with _edit_graphs(self.graphs):
            if base_revision is not None and self.show(base_revision)['graph']['graph_id'] != graph_id:
                raise AnalysisError('invalid_argument', 'The base revision belongs to another graph')
            current = self._current_revision(graph_id)
            if ((create_only and current is not None)
                    or (current is not None and base_revision is None and (current != revision or files is not None))
                    or (base_revision is not None and current != base_revision)):
                message = (f'Graph ID already exists. Review the current revision {current} before editing'
                           if create_only else 'Open the current revision and review changes before saving')
                raise AnalysisError('revision_conflict', message,
                                    {'graph_id': graph_id, 'base_revision': base_revision, 'current_revision': current})
            if files is not None and current is not None and base_revision:
                prior = self.show(base_revision)["graph"]
                original = self._graph_files(base_revision, prior["inputs"])
                if (original.get("binding_sha256") != base_binding and original.get("files") != files):
                    raise AnalysisError("revision_conflict", "Input selections changed. Reopen the revision.",
                                        {"graph_id": graph_id, "base_revision": base_revision,
                                         "current_revision": current, "bindings_changed": True})
            # Preserve the exact unnamed file ports for history after library removal.
            # This index never enters a graph, plan or execution decision.
            changes = {self.graphs / (revision + '.json'): obj}
            mutable = set()
            if unnamed:
                index = self.graphs / 'unnamed' / revision
                _local_paths(index.parent, index)
                changes[index] = {'ports': unnamed, 'sha256': _digest([revision, unnamed])}
            if files is not None:
                self._ensure_checkpoint_scope(None)
                address = self.graphs / 'input-files' / revision
                _local_paths(address.parent, address)
                binding = _digest([self._checkpoint_scope, revision, files])
                changes[address] = {'files': files, 'binding_sha256': binding}
                mutable.add(address)
            # A shortcut may freeze its own revision, but is not an edit of the user's current graph.
            if current != revision and not (_keep_current and current is not None):
                pointer = self.graphs / 'current' / _digest(graph_id)
                changes[pointer] = {'graph_id': graph_id, 'revision': revision}
                mutable.add(pointer)
            with self.storage.snapshots(changes):
                for destination, value in changes.items():
                    if destination in mutable:
                        _create(destination, value, replace=True)
                    else:
                        _publish(destination, value)
        result = {'revision': revision, 'graph': obj}
        if files is not None:
            result['binding_sha256'] = binding
        return result

    def _graph_files(self, revision, inputs):
        address = self.graphs / 'input-files' / revision
        _local_paths(self.graphs, address.parent, address)
        try:
            item = _read(address)
        except AnalysisError as exc:
            if exc.code == 'not_found':
                return {}
            raise
        files = item.get('files')
        if (set(item) != {'files', 'binding_sha256'} or not isinstance(files, dict)
                or not files.keys() <= inputs.keys()
                or item['binding_sha256'] != _digest([self._stored_scope(), revision, files])):
            raise AnalysisError('integrity_error', 'Graph input binding does not match this account and revision')
        return item

    def show(self, revision, base_revision=None, *, graph_inputs=False):
        _local_paths(self.base.parent, self.base, self.graphs)
        graph = _read(self.graphs / (_id(_REVISION, revision) + '.json'))
        if _digest(graph) != revision:
            raise AnalysisError('integrity_error', 'Graph revision digest mismatch')
        result = {'revision': revision, 'graph': graph}
        if graph_inputs:
            from . import analysis_files
            # Return only the current account's accessible selections. Never return file contents.
            result['files'] = {}
            selection = self._graph_files(revision, graph['inputs'])
            if selection:
                result['binding_sha256'] = selection['binding_sha256']
                for key, item in selection['files'].items():
                    try:
                        analysis_files.verify_selection(self, graph, {key: item})
                    except AnalysisError:
                        continue
                    result['files'][key] = analysis_files.public_metadata(self, item)
        if base_revision is not None:
            base = self.show(base_revision)['graph']
            result.update(base_revision=base_revision, changes=_revision_changes(base, graph))
        return result

    def check(self, revision):
        """Recheck a selected revision against the current library per docs/protocol/capsule.md."""
        graph = self.show(revision)['graph']
        try:
            _check_graph_limits(graph)
            catalog = _graph_catalog(graph, data=self.data, building=True)
            requirements = frozen.check_requirements(graph, catalog)
            _check_table_columns(graph, catalog)
        except ValueError as exc:
            raise AnalysisError('build_failed', str(exc)) from exc
        return {'revision': revision, 'valid': True, 'node_count': len(graph['nodes']),
                'inputs_checked': False, **requirements}

    def build(self, revision, inputs, *, _require_approved=False, _local_paths_by_id=None):
        graph = self.show(revision)['graph']
        raw = _parse(inputs, _MAX_INPUT, 'invalid_inputs') if _local_paths_by_id is None else None
        try:
            _check_graph_limits(graph)
            catalog = _graph_catalog(graph, data=self.data, building=True,
                                     require_approved=_require_approved)
            binding = None
            if _local_paths_by_id is not None:
                self._ensure_checkpoint_scope(None)
                binding = {'binding': _digest([self._checkpoint_scope, revision, _local_paths_by_id]),
                           'inputs': inputs}
            plan = frozen.freeze(graph, raw, catalog, local_references=binding)
            # freeze has validated keys and value types. Only apply the local
            # input policy to new builds, not to imported or existing plans.
            for text in (raw or {}).values():
                _check_input_text(text)
            _check_table_columns(graph, catalog)
        except ValueError as exc:
            raise AnalysisError('build_failed', str(exc)) from exc
        capsule = plan['capsule_id']
        path = self.capsules / capsule / 'plan.json'
        _local_paths(self.base.parent, self.base, self.capsules, path.parent, path)
        with _asset_writer(self.data):
            if binding is not None:
                address = self.graphs / 'bindings' / capsule
                _local_paths(self.graphs, address.parent, address)
            changes = {address: _local_paths_by_id} if binding is not None else {}
            changes[path] = plan
            with self.storage.snapshots(changes):
                for destination, value in changes.items():
                    _publish(destination, value)
        return {'revision': revision, 'capsule_id': capsule}

    def _plan(self, capsule, *, review=False, history=False):
        path = self.capsules / _id(_CAPSULE, capsule) / 'plan.json'
        _local_paths(self.base.parent, self.base, self.capsules, path.parent)
        plan = _read(path)
        return plan, self._verify_plan(capsule, plan, review=review, history=history, allow_local=True)

    def _local_binding(self, plan, graph):
        refs = json.loads(plan['files'][frozen.LOCAL_INPUTS])
        address = self.graphs / 'bindings' / plan['capsule_id']
        _local_paths(self.graphs, address.parent, address)
        try:
            paths = _read(address)
        except AnalysisError as error:
            raise AnalysisError('local_only', 'Original local graph bindings required') from error
        revision = _digest(graph)
        if (paths.keys() != graph['inputs'].keys()
                or _digest([self._stored_scope(), revision, paths]) != refs['binding']):
            raise AnalysisError('local_only', 'The capsule requires its original local root and account')
        if self.show(revision)['graph'] != graph:
            raise AnalysisError('invalid_plan', 'Original graph revision changed')
        return paths, refs['inputs']

    def _local_status(self, result, plan, graph):
        # Only examine local graph metadata here. Never open inputs during inspection.
        result['local_only'] = True
        try:
            self._local_binding(plan, graph)
        except (AnalysisError, OSError):
            result['run_supported'] = False

    def _runnable(self, capsule, *, admission_only=False):
        """Resolve only a locally built binding, after static verification and source approval."""
        plan, (graph, raw, operators) = self._plan(capsule)
        if frozen.LOCAL_INPUTS in plan['files']:
            from . import analysis_files
            binding = self._local_binding(plan, graph)
            try:
                raw = analysis_files.resolve(self, *binding, local=True, metadata_only=admission_only)
            except AnalysisError as error:
                # A frozen address may no longer identify a readable personal file.
                if error.code == 'permission_denied':
                    raise AnalysisError('input_unavailable', 'Cannot read the original input file') from None
                raise
            if admission_only:
                raw = {}
        return graph, raw, operators

    def portable_plan(self, capsule):
        plan, verified = self._plan(capsule)
        if frozen.LOCAL_INPUTS in plan['files']:
            raise AnalysisError('local_only', 'This capsule can only run locally')
        return plan, verified

    def _verified(self, capsule):
        return self._plan(capsule)[1]

    def capsule_asset_plan(self, *args, **kwargs):
        raise AnalysisError('permission_denied', 'Asset plans require an installed library')

    def asset_plan(self, creator, *, capsule=None, names=None, version=None):
        if not self.admin or capsule is not None:
            raise AnalysisError('permission_denied', 'Only administrators can select an installed library')
        if not names or len(names) != len(set(names)):
            raise AnalysisError('invalid_argument', 'Select distinct installed operators')
        operators = _table_assets(self.data, names, version)
        if len(operators) != len(names) or {key[2] for key in operators} != set(names):
            raise AnalysisError('operator_not_found', 'Selected operator or implementation is unavailable')
        from .assets import library_files
        return library_files.standalone_selection(operators, creator)

    def _requirements(self, capsule):
        if capsule is None:
            operators = _table_assets(self.data)
        else:
            operators = self._verified(capsule)[2]
        try:
            return local_files.requirements(operators)
        except AssetError as exc:
            raise AnalysisError(exc.code, 'Cannot combine the declared file requirements') from exc

    def assets(self, capsule=None):
        """Inspect declared files without running a step or preparing an environment."""
        files = []
        for item in self._requirements(capsule)['requirements']:
            issue = None
            try:
                blob_store.supply(self.data, item['selector'], None)
            except blob_store.BlobStoreError as exc:
                issue = exc.code
            files.append({'id': item['id'], 'mount': item['mount'], 'selector': item['selector'],
                          'verified': issue is None, 'error': issue})
        return {'capsule_id': capsule, 'files': files}

    def link(self, sources, capsule=None):
        raise AnalysisError('permission_denied', 'Asset links are unavailable')

    @staticmethod
    def _verify_plan(capsule, plan, *, review=False, history=False, allow_local=False):
        try:
            if not isinstance(plan, dict) or plan.get('capsule_id') != capsule:
                raise ValueError('Unexpected capsule identity')
            # Static inspection of local plans cannot confer run admission (docs/protocol/capsule-run.md).
            inspect = frozen.inspect_history if history else frozen.verify
            check = (lambda ops: interpreter.check_trusted(ops, history=True)) if history else interpreter.check_trusted
            graph, raw, operators = inspect(plan, check_operators=None if review else check)
            _check_graph_limits(graph)
            if frozen.LOCAL_INPUTS in plan['files'] and not allow_local:
                raise AnalysisError('local_only', 'This capsule can only run locally')
            # Local offline exchange checks the actual archive and frozen file
            # digests. Remote admission keeps its separate input budget.
            if not allow_local and len(_encode(raw)) > _MAX_INPUT:
                raise ValueError('Analysis exceeds input limits')
            return graph, raw, operators
        except (ValueError, RecursionError) as exc:
            raise AnalysisError('invalid_plan', str(exc)) from exc

    @staticmethod
    def _reject_archived(directory):
        """Keep verified historical queues and interrupted markers read-only."""
        try:
            _local_paths(directory.parent.parent, directory.parent, directory)
            plan = _read(directory / 'plan.json')
            graph, _, operators = Workspace._verify_plan(directory.name, plan, history=True, allow_local=True)
            if not frozen.historical(plan, graph, operators):
                return
        except AnalysisError:
            # Keep the normal failure/recovery rules for damaged current plans.
            return
        raise AnalysisError('invalid_plan', 'Archived capsules are read-only')

    def preview(self, capsule, *, expanded=False, require_approved=False):
        """Describe the verified plan, not transport overhead or an authorization."""
        if not isinstance(expanded, bool):
            raise AnalysisError('invalid_argument', 'expanded must be a boolean')
        try:
            plan, (graph, raw, operators) = self._plan(
                capsule, review=not require_approved, history=not require_approved)
        except AnalysisError as exc:
            if exc.code != 'invalid_plan':
                raise
            # Validation errors can quote untrusted graph fields.
            raise AnalysisError('invalid_plan', 'Cannot verify the frozen plan') from exc
        return self._describe_plan(plan, graph, raw, operators, expanded=expanded)

    def _describe_plan(self, plan, graph, raw, operators, *, expanded):
        capsule = plan['capsule_id']
        local = frozen.LOCAL_INPUTS in plan['files']
        if local:
            refs = json.loads(plan['files'][frozen.LOCAL_INPUTS])['inputs']
            inputs = [{'id': key, 'bytes': item['bytes']} for key, item in sorted(refs.items())]
        else:
            inputs = [{'id': key, 'bytes': len(text.encode('utf-8'))} for key, text in sorted(raw.items())]
        result = {
            'capsule_id': capsule, 'revision': _digest(graph), 'plan_bytes': len(_encode(plan)),
            'inputs': inputs, 'input_bytes': sum(item['bytes'] for item in inputs),
            'operators': [operator_ref(key) for key in sorted(operators)],
            'includes': ['graph', 'raw_inputs', 'operator_source', 'operator_metadata', 'asset_requirements', 'operator_build', 'manifest'],
            'excludes': ['run_results', 'asset_contents', 'environments', 'interpreter', 'asset_plan'],
            'sent': False, 'target': None,
        }
        if local:
            self._local_status(result, plan, graph)
            result['includes'].remove('raw_inputs')
            result['includes'].append('local_input_references')
            result['excludes'].append('raw_inputs')
        if frozen.historical(plan, graph, operators):
            result['run_supported'] = False
            if missing := interpreter.missing_runtimes(operators):
                result['missing_python_runtime'] = [operator_ref(key) for key in missing]
            result['includes'].remove('asset_requirements')
            result['includes'].remove('operator_build')
        elif expanded:
            result['writer_outputs'] = writer_outputs(graph, {key: pair[0] for key, pair in operators.items()})
            if interpreter.historical_bindings(graph, operators) and all(
                    _supported(key, pair) for key, pair in operators.items()):
                result['accepts_legacy_records'] = True
        if any(path.endswith('/operator.md') for path in plan['manifest']):
            result['includes'].append('operator_documentation')
        if any(path.endswith('/validation.json') for path in plan['manifest']):
            result['includes'].append('operator_validation')
        unsupported = [operator_ref(key) for key, pair in operators.items()
                       if not _supported(key, pair)]
        if unsupported:
            result['unsupported_operators'] = unsupported
        if expanded:
            result.update(frozen.describe_verified(plan, graph, operators))
        return result

    @staticmethod
    def _incoming_plan(text, *, inspect_only=False):
        try:
            if isinstance(text, str) and text.startswith(exchange.PREFIX):
                text = exchange.decode(text[len(exchange.PREFIX):])
            if not isinstance(text, bytes):
                raise ValueError('Expected a .opcapsule file or its data URI')
            original = exchange.unpack(text)
            plan = _exchange_document(original.decode('utf-8'), None, 'invalid_plan')
            capsule = _id(_CAPSULE, plan.get('capsule_id'))
            # Inspection and import validate static content. Run admission still verifies trusted code.
            verified = Workspace._verify_plan(capsule, plan, review=True, allow_local=True)
            graph, _, operators = verified
            if inspect_only and frozen.historical(plan, graph, operators):
                if not interpreter.historical_bindings(graph, operators):
                    if not interpreter.missing_runtimes(operators):
                        raise ValueError('Invalid current plan')
                    inspect_form_graph(graph, {key: pair[0] for key, pair in operators.items()})
            _check_table_columns(graph, operators)
            return plan, verified, original
        except (AnalysisError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            raise AnalysisError('invalid_plan', 'Cannot verify the frozen plan or its operator implementations') from exc

    def inspect_capsule(self, plan):
        document, verified, _ = self._incoming_plan(plan, inspect_only=True)
        return self._describe_plan(document, *verified, expanded=True)

    def import_capsule(self, plan, capsule):
        """Publish only a verified docs/protocol/capsule.md plan. Neither edit a graph nor start a job."""
        _id(_CAPSULE, capsule)
        document, (graph, _, _), original = self._incoming_plan(plan)
        if document['capsule_id'] != capsule:
            raise AnalysisError('capsule_changed', 'Review the selected capsule again before importing')
        path = self.capsules / capsule / 'plan.json'
        with _asset_writer(self.data):
            _local_paths(self.base.parent, self.base, self.capsules, path.parent, path)
            _publish_import(path, document, original, self.storage)
        return {'capsule_id': capsule, 'revision': _digest(graph)}

    def export_record(self, capsule, run):
        _, record = self._record(capsule, run)
        return _exchange_file({'record': record, 'sha256': _digest(record)}, _MAX_EXCHANGE_RECORD)

    def export_capsule(self, capsule, run=None, format=None, compression_level=None):
        """Keep the optional reference record outside the immutable plan."""
        if compression_level is not None:
            try:
                exchange.check_level(compression_level)
            except ValueError as error:
                raise AnalysisError('invalid_argument', str(error)) from error
        else:
            compression_level = 6
        if format not in (None, 'operonsi'):
            raise AnalysisError('invalid_argument', 'Use operonsi for single-file capsule exchange')
        plan, (graph, _, _) = self._plan(capsule, review=True)
        raw = _exchange_bytes(self.capsules / capsule, _encode(plan))
        files = {exchange.NAME: exchange.attachment(raw, compression_level)}
        result = {'capsule_id': capsule, 'revision': _digest(graph), 'files': files}
        if run is not None:
            result['run_id'] = run
            result['files']['record.json'] = self.export_record(capsule, run)
        return result

    def trace(self, capsule, run, base_capsule, base_run, sample_key=None):
        """Read two verified local histories without admitting or resuming either run."""
        from .analysis_trace import snapshot, trace

        def read(cap, run_id):
            plan, (graph, raw, operators) = self._plan(cap, history=True)
            record, _, _ = self._checked_result(
                cap, run_id, graph, operators, archived=frozen.historical(plan, graph, operators))
            if frozen.LOCAL_INPUTS in plan['files']:
                inputs = json.loads(plan['files'][frozen.LOCAL_INPUTS])['inputs']
                digests = {key: item['sha256'] for key, item in inputs.items()}
            else:
                digests = {key: hashlib.sha256(text.encode('utf-8')).hexdigest() for key, text in raw.items()}
            return snapshot(graph, digests, operators, self._outcome(record))

        if (capsule, run) == (base_capsule, base_run):
            raise AnalysisError('invalid_argument', 'Select two distinct successful runs')
        if sample_key is not None and (not isinstance(sample_key, str) or not sample_key.strip()):
            raise AnalysisError('invalid_argument', 'Select a non-blank sample annotation')
        return trace(read(base_capsule, base_run), read(capsule, run), sample_key=sample_key)

    def compare(self, capsule, run, reference):
        """Compare verified output bytes. An external record is neither proof of origin nor a local checkpoint."""
        _, current = self._record(capsule, run)
        plan, (graph, _, operators) = self._plan(capsule, history=True)
        try:
            obj = _exchange_document(reference, _MAX_EXCHANGE_RECORD, 'invalid_reference')
            previous = _id(_RUN, obj['record']['run_id'])
            if previous == run or obj['record'].get('status') != 'succeeded':
                raise ValueError('expected a distinct, successful reference')
            original = self._verify_record(capsule, previous, graph, operators, obj)
        except (AnalysisError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            raise AnalysisError('invalid_reference', 'Expected a different successful run of this exact capsule') from exc
        steps, differences = [], []
        for actual, expected in zip(current['steps'], original['steps'], strict=True):
            ports, prior = interpreter.port_digests(actual), interpreter.port_digests(expected)
            match = ports == prior
            if match != (actual['outputs_sha256'] == expected['outputs_sha256']):
                raise AnalysisError('invalid_reference', 'Inconsistent step and port digests')
            if not match:
                declared = operators[_identity(actual['operator'])][0]['outputs']
                for port in sorted(declared):
                    if ports[port] != prior[port]:
                        differences.append({'source': actual['id'] + '.' + port, 'type': declared[port],
                                            'sha256': ports[port], 'reference_sha256': prior[port]})
            steps.append({'id': actual['id'], 'operator': actual['operator'], 'match': match,
                          'outputs_sha256': actual['outputs_sha256'],
                          'reference_sha256': expected['outputs_sha256']})
        files = (graph['outputs'] if frozen.historical(plan, graph, operators)
                 else writer_outputs(graph, {key: pair[0] for key, pair in operators.items()}))

        def compared_files(record):
            # Earlier records kept unnamed files in their complete step outputs.
            # Compare those bytes without changing the stored result or its digest.
            if record['result'].keys() == files.keys():
                return record['result']
            if 'file_sha256' in record or record['result'].keys() != graph['outputs'].keys():
                raise AnalysisError('invalid_reference', 'Result ports differ from the verified run')
            values = {step['id'] + '.' + port: value for step in record['steps']
                      for port, value in step['outputs'].items()}
            return {name: values[ref] for name, ref in files.items()}

        left, right = compared_files(current), compared_files(original)
        final = _encode(left) == _encode(right)
        stored = {}
        if left is not current['result']:
            stored['stored_result_sha256'] = current['result_sha256']
        if right is not original['result']:
            stored['reference_stored_result_sha256'] = original['result_sha256']
        outputs = []
        for name, port in files.items():
            value = left[name]
            prior = right[name]
            outputs.append({'name': name, 'source': port, 'match': _encode(value) == _encode(prior),
                            'sha256': _digest(value), 'reference_sha256': _digest(prior)})
        return {'capsule_id': capsule, 'revision': current['revision'], 'run_id': run,
                'reference_run_id': previous, 'reference_authenticated': False,
                'remote': bool((self._indexed_request(current) or {}).get('target')),
                'reused_steps': current.get('reused_steps', 0),
                'reference_reused_steps': original.get('reused_steps', 0),
                'match': final and all(item['match'] for item in steps), 'steps': steps, 'outputs': outputs,
                'port_differences': differences,
                'result_match': final, 'result_sha256': _digest(left),
                'reference_result_sha256': _digest(right), **stored}

    def _request_directory(self, key):
        path = self.base / 'requests' / _id(_REVISION, key)
        _local_paths(self.base.parent, self.base, path.parent, path)
        return path

    def _claim(self, job):
        path = job / 'claim.json'
        _local_paths(path)
        claim = _read(path)
        capsule, run, signature = claim.get('capsule_id'), claim.get('run_id'), claim.get('signature')
        if (not isinstance(capsule, str) or not _CAPSULE.fullmatch(capsule)
                or not isinstance(run, str) or not _RUN.fullmatch(run)
                or not isinstance(signature, str) or not _REVISION.fullmatch(signature)
                or ('resume' in claim and not _valid_resume(claim['resume'], run))
                or ('retain_forms' in claim and claim['retain_forms'] is not True)
                or claim != _request_claim(job.name, signature, capsule, run, claim.get('resume'),
                                           retain_forms=claim.get('retain_forms', False))):
            raise AnalysisError('integrity_error', 'Invalid analysis request binding')
        return claim

    def _request_marker(self, key):
        marker = self.base / 'running' / (_id(_REVISION, key) + '.json')
        _local_paths(self.base.parent, self.base, marker.parent, marker)
        return marker

    def _staged(self, path, binding, capsule, run, revision, request, *, expected=()):
        obj = self._pending_outcome(path, binding)
        if obj not in expected:
            graph, _, operators = self._verified(capsule)
            record = self._verify_record(capsule, run, graph, operators, obj)
            self._verify_reuse(record, graph, operators, request)
            if record['revision'] != revision:
                raise AnalysisError('integrity_error', 'Pending run revision mismatch')
        return obj

    def _sync_paths(self, capsule, run, claim):
        result = self.capsules / _id(_CAPSULE, capsule) / 'runs' / (_id(_RUN, run) + '.json')
        marker = self._request_marker(claim['key']) if claim else self.base / 'running' / (run + '.json')
        cache = self.base / 'cache' / run
        _local_paths(self.base.parent, self.base, self.capsules, result.parent.parent, result.parent, result,
                     marker.parent, marker, cache.parent, cache)
        return result, marker, cache

    @contextmanager
    def _anonymous_lease(self, run, *, create):
        directory = self.base / 'running'
        _local_paths(self.base.parent, self.base, directory)
        if create:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = run + '.lock'
        acquired = False
        try:
            with _worker_lease(directory, name=lock, create=create) as acquired:
                yield acquired
        finally:
            if acquired and not (directory / (run + '.json')).exists():
                (directory / lock).unlink(missing_ok=True)

    def _marker(self, capsule, run, revision, claim, resume=None, *, retain_forms=False, scope=None):
        binding = {'owner': self.base.name, 'capsule_id': capsule, 'run_id': run,
                   'revision': revision, 'request': claim, **_retention(retain_forms)}
        if scope is not None:
            binding['checkpoint_scope'] = _id(_REVISION, scope)
        if resume is not None:
            binding['resume'] = resume
        return {**binding, 'sha256': _digest(binding)}

    def _recover_sync(self, marker, claim):
        """Called with the original lease. Never guess which steps returned before a crash."""
        binding = _read(marker)
        capsule, run, revision = (binding.get(k) for k in ('capsule_id', 'run_id', 'revision'))
        result, expected, cache = self._sync_paths(capsule, run, claim)
        if (marker != expected or not isinstance(revision, str) or not _REVISION.fullmatch(revision)
                or ('resume' in binding and not _valid_resume(binding['resume'], run))
                or (claim and claim.get('resume') != binding.get('resume'))
                or ('retain_forms' in binding and binding['retain_forms'] is not True)
                or (claim and claim.get('retain_forms') is not binding.get('retain_forms'))
                or ('checkpoint_scope' in binding and binding['checkpoint_scope'] != self._stored_scope())
                or binding != self._marker(capsule, run, revision, claim, binding.get('resume'),
                                           retain_forms=binding.get('retain_forms', False),
                                           scope=binding.get('checkpoint_scope'))
                or (claim and (claim['capsule_id'] != capsule or claim['run_id'] != run))):
            raise AnalysisError('integrity_error', 'Invalid running analysis binding')
        self._reject_archived(self.capsules / capsule)
        pending = self._staging(run)
        if pending.exists():
            obj = self._staged(pending, binding['sha256'], capsule, run, revision, binding)
            _retire_cache(cache, binding['sha256'])
            self._publish_result(result, obj)
            pending.unlink()
        elif not result.exists():
            _retire_cache(cache, binding['sha256'])
            self._discard_draft(run, binding['sha256'])
            if self._progress(run).exists():
                graph, _, operators = self._verified(capsule)
                obj = self._lost(capsule, run, graph, operators, binding['sha256'], binding)
            else:
                obj = self._interruption(capsule, run, revision, [], binding.get('resume'),
                                         retain_forms=binding.get('retain_forms', False))
            self._publish_result(result, obj)
        self._retire_progress(run)
        marker.unlink()

    def _recover_one(self):
        """Probe only outstanding synchronous runs, never the entire run history."""
        directory = self.base / 'running'
        _local_paths(self.base.parent, self.base, directory)
        if not directory.is_dir():
            return False
        for marker in directory.glob('*.json'):
            try:
                _local_paths(marker)
                if _RUN.fullmatch(marker.stem):
                    with self._anonymous_lease(marker.stem, create=False) as acquired:
                        if not acquired:
                            continue
                        self._recover_sync(marker, None)
                elif _REVISION.fullmatch(marker.stem):
                    job = self._request_directory(marker.stem)
                    with _worker_lease(job, create=False) as acquired:
                        if not acquired or any((job / name).exists() for name in ('queue.json', 'action.json')):
                            continue
                        self._recover_sync(marker, self._claim(job))
                else:
                    continue
                return True
            except (AnalysisError, OSError):
                # A racing completion or a damaged marker must not block unrelated work.
                continue
        return False

    def _start_sync(self, capsule, run, verified, claim=None, resume=None, *, retain_forms=False):
        self._ensure_checkpoint_scope(resume)
        result, marker, cache = self._sync_paths(capsule, run, claim)
        binding = self._marker(capsule, run, _digest(verified[0]), claim, resume, retain_forms=retain_forms,
                               scope=self._checkpoint_scope)
        with self.storage.admit(extra=1024):
            self._check_destination(result, binding['sha256'])
        if marker.exists() or cache.exists():
            raise AnalysisError('integrity_error', 'Run identity already exists')
        # Keep the original request addressable by run ID after the live marker is retired.
        # This receipt carries no inputs, step data, results or resumption authority.
        receipt = self.base / 'sync' / run
        _local_paths(receipt.parent, receipt)
        from .capsules.receipts import accepting

        with accepting(self, capsule, run, _digest(verified[0]), 'started', len(verified[0]['nodes'])):
            _publish(receipt, binding)
            if claim:
                _publish(self._request_directory(claim['key']) / 'claim.json', claim)
            _publish(marker, binding)
        environment = _run_cache(cache, binding['sha256'], fresh=True)
        obj = self._execute(capsule, run, *verified, environment, data=self.data,
                            binding=binding['sha256'], resume=resume, **_retention(retain_forms))
        pending = self._stage(cache, binding['sha256'], obj)
        _local_paths(self.base.parent, self.base, self.capsules, result.parent.parent, result.parent, result)
        obj = self._publish_result(result, obj)
        if pending is None:
            self._retire_progress(run)
        if pending is not None:
            pending.unlink()
        marker.unlink()
        return obj['record']

    @contextmanager
    def _locked_request(self, request_id, arguments):
        """Keep the request binding outside the immutable docs/protocol/capsule.md plan."""
        if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id):
            raise AnalysisError('invalid_argument', 'Use 1-64 ASCII letters, digits, _ or - for request_id, '
                                'starting with a letter or digit')
        key = _digest([self.base.name, request_id])
        signature = _digest([key, arguments])
        job = self._request_directory(key)
        job.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = job / 'claim.json'
        with _worker_lease(job) as acquired:
            if not acquired:
                raise AnalysisError('request_in_progress', 'Request is active. Retry with the same request_id')
            if any((job / name).exists() or (job / name).is_symlink() for name in ('queue.json', 'action.json')):
                raise AnalysisError('request_conflict', 'Request ID already used for queued analysis')
            if path.exists() or path.is_symlink():
                claim = self._claim(job)
                if claim['signature'] != signature:
                    raise AnalysisError('request_conflict', 'Request ID already used with different arguments')
            else:
                if self._request_marker(key).exists():
                    raise AnalysisError('integrity_error', 'Missing analysis request binding')
                claim = None
            yield key, signature, claim

    def _run_once(self, request_id, arguments, prepare, resume_from=None, *, retain_forms=False):
        if retain_forms:
            arguments = [*arguments, _retention(retain_forms)]
        with self._locked_request(request_id, arguments) as (key, signature, claim):
            if claim:
                if claim.get('retain_forms', False) is not retain_forms:
                    raise AnalysisError('integrity_error', 'Request retention changed')
                capsule, run = claim['capsule_id'], claim['run_id']
                result, marker, _ = self._sync_paths(capsule, run, claim)
                if marker.exists():
                    self._recover_sync(marker, claim)
                elif self._staging(run).exists():
                    raise AnalysisError('integrity_error', 'Missing running analysis binding')
                elif not result.exists():
                    # A claim alone cannot distinguish a missing record from an interruption.
                    raise AnalysisError('integrity_error', 'Missing run record and running analysis binding')
                return self._record(capsule, run, request=claim)[1]

            capsule = prepare()
            verified = self._runnable(capsule)
            run = 'run_' + uuid.uuid4().hex
            resume = self._resume(capsule, resume_from, verified, retain_forms=retain_forms)
            claim = _request_claim(key, signature, capsule, run, resume, retain_forms=retain_forms)
            return self._outcome(self._start_sync(capsule, run, verified, claim, resume, **_retention(retain_forms)))

    def run(self, capsule, request_id=None, resume_from=None, *, retain_forms=False):
        _retention(retain_forms)
        if request_id is not None:
            arguments = ['run', capsule]
            if resume_from is not None:
                arguments.append(_id(_RUN, resume_from))
            return self._run_once(request_id, arguments, lambda: capsule, resume_from, retain_forms=retain_forms)
        verified = self._runnable(capsule)
        resume = self._resume(capsule, resume_from, verified, retain_forms=retain_forms)
        run = 'run_' + uuid.uuid4().hex
        with self._anonymous_lease(run, create=True) as acquired:
            if not acquired:
                raise AnalysisError('request_in_progress', 'Run is active')
            record = self._start_sync(capsule, run, verified, resume=resume, **_retention(retain_forms))
        return self._outcome(record)

    @staticmethod
    def _outcome(record):
        if record['status'] == 'failed':
            details = {k: record[k] for k in ('status', 'run_id', 'capsule_id', 'revision')}
            details.update(placement_fields(record), **_retention(record.get('retain_forms', False)))
            details['failed_step'] = next((s['id'] for s in record['steps'] if s['status'] == 'failed'), None)
            if record['error'].get('reason') == 'asset_not_found':
                details['reason'] = 'asset_not_found'
            raise AnalysisError(record['error']['code'], record['error']['message'], details)
        return record

    def result(self, capsule, run, *, include_failed=False):
        if type(include_failed) is not bool:
            raise AnalysisError('invalid_argument', 'include_failed must be a boolean')
        record = self._record(capsule, run, include_failed=include_failed)[1]
        # Query success and execution failure are distinct on HTTP and MCP.
        return {'record': record} if include_failed else record

    def _checked_result(self, capsule, run, graph, operators, *, request=None, archived=False, history=False):
        """Check one published result against the already verified capsule."""
        path = self.capsules / capsule / 'runs' / (_id(_RUN, run) + '.json')
        _local_paths(path.parent)
        obj = self._published(path)
        record = self._verify_record(capsule, run, graph, operators, obj)
        missing = record.get('error', {}).get('reason') == 'asset_not_found'
        if request is not None:
            binding = self._sync_request(record)
            if binding is not None:
                if binding['request'] != request:
                    raise AnalysisError('integrity_error', 'Conflicting synchronous request')
                request = binding
        elif missing:
            request = self._indexed_request(record)
        self._verify_reuse(record, graph, operators, request)
        checkpoint = None
        if not archived and request is None and 'checkpoint_sha256' in record:
            scope = record['checkpoint_scope']
            local = scope == self._checkpoint_scope == self._stored_scope()
            if local or self._remote_checkpoint(capsule, run, scope):
                try:
                    if 'resume_from' not in record:
                        self._verify_reuse(record, graph, operators, admission=True)
                except (AnalysisError, OSError):
                    # A broken ticket disables reuse, but the original failure remains inspectable.
                    if history:
                        raise
                else:
                    checkpoint = {'completed': record['checkpoint_count'], 'total': len(graph['nodes']),
                                  'remote': not local}
        return record, request, checkpoint

    def _record(self, capsule, run, *, request=None, include_failed=False):
        plan, (graph, _, operators) = self._plan(capsule, history=True)
        record, request, checkpoint = self._checked_result(
            capsule, run, graph, operators, request=request, archived=frozen.historical(plan, graph, operators))
        if include_failed and record['status'] == 'failed':
            # An explicit inspection is not a successful export or a resumption grant.
            fields = ('capsule_id', 'run_id', 'revision', 'status', 'steps', 'error')
            visible = {key: record[key] for key in fields}
            visible.update(_retention(record.get('retain_forms', False)))
            if 'interrupted_step' in record:
                visible['interrupted_step'] = record['interrupted_step']
            if 'resume_from' in record:
                visible.update(resume_from=record['resume_from'], reused_steps=record['reused_steps'])
            if checkpoint:
                visible['checkpoint'] = checkpoint
            return graph, {**visible, **placement_fields(record)}
        try:
            return graph, self._outcome(record)
        except AnalysisError as exc:
            if (record['error'].get('reason') == 'asset_not_found' and request and 'target' in request
                    and frozen.ASSET_PLAN in plan['manifest']):
                target = request['target']
                exc.details.update(remote=True, root_id=target['root_id'], account=target['account'],
                                   asset_plan_sha256=plan['manifest'][frozen.ASSET_PLAN])
            if checkpoint:
                exc.details['checkpoint'] = checkpoint
            raise

    def _sync_request(self, record):
        run = record['run_id']
        path = self.base / 'sync' / run
        _local_paths(path.parent, path)
        if not path.exists():
            return None
        binding = _read(path)
        claim = binding.get('request')
        if claim is not None:
            if not isinstance(claim, dict):
                raise AnalysisError('integrity_error', 'Invalid synchronous request')
            try:
                original = self._claim(self._request_directory(claim.get('key')))
            except AnalysisError as exc:
                raise AnalysisError('integrity_error', 'Cannot verify synchronous request') from exc
            if (claim != original or claim['run_id'] != run or claim['capsule_id'] != record['capsule_id']
                    or claim.get('resume') != binding.get('resume')
                    or claim.get('retain_forms') is not binding.get('retain_forms')):
                raise AnalysisError('integrity_error', 'Synchronous request changed')
        scope = binding.get('checkpoint_scope')
        if (('resume' in binding and not _valid_resume(binding['resume'], run))
                or ('checkpoint_scope' in binding and (not isinstance(scope, str) or not _REVISION.fullmatch(scope)))
                or (scope is not None and record.get('checkpoint_scope', scope) != scope)
                or binding != self._marker(record['capsule_id'], run, record['revision'], claim,
                                           binding.get('resume'), retain_forms=record.get('retain_forms', False),
                                           scope=scope)
                or _missing_execution_evidence(record)):
            raise AnalysisError('integrity_error', 'Run does not match its synchronous request')
        return binding

    def _indexed_request(self, record, *, inspect_failure=False):
        from .analysis_delegation import Outbox
        from .analysis_queue import _queue_entry

        run = record['run_id']
        queue = self.base / 'queue' / (run + '.json')
        outgoing = self.base / 'outgoing' / (run + '.json')
        binding = self._sync_request(record)
        if binding is not None:
            if queue.exists() or outgoing.exists():
                raise AnalysisError('integrity_error', 'Conflicting synchronous and background requests')
            return binding
        try:
            _local_paths(queue.parent, queue, outgoing.parent, outgoing)
            if queue.exists():
                entry = _queue_entry(self, run)
                if (outgoing.exists() or entry['capsule_id'] != record['capsule_id']
                        or entry['revision'] != record['revision']):
                    raise AnalysisError('integrity_error', 'Conflicting analysis job')
                return entry
            if outgoing.exists():
                request = Outbox(self)._outgoing(run)
                if request['capsule_id'] != record['capsule_id']:
                    raise AnalysisError('integrity_error', 'Conflicting outgoing capsule')
                return request
            stamp = Outbox(self)._submission_path(run)
            if stamp.exists() and 'retain_forms' in _read(stamp):
                raise AnalysisError('integrity_error', 'Missing outgoing request')
        except (AnalysisError, OSError) as exc:
            # A damaged background index may disable reuse without hiding the actual
            # failure. A valid request must still match the record, even on cancellation.
            if inspect_failure:
                return None
            raise AnalysisError('integrity_error', 'Cannot verify the original run request') from exc
        return None

    def _verify_reuse(self, record, graph, operators, request=None, *, admission=False):
        if request is None:
            inspect = not admission and record['status'] == 'failed' and 'resume_from' not in record
            request = self._indexed_request(record, inspect_failure=inspect)
        # Inspect an existing child using its original receipt. Admission independently
        # checks the requesting root against the selected checkpoint in _resume.
        scope = request.get('checkpoint_scope') if request is not None else None
        if request is not None and 'target' in request:
            from .analysis_delegation import Outbox

            target = request['target']
            if (request['capsule_id'] != record['capsule_id'] or request['run_id'] != record['run_id']
                    or target.keys() != {'root_id', 'account', 'binding'}
                    or not all(isinstance(v, str) and v.strip() for v in target.values())):
                raise AnalysisError('integrity_error', 'Wrong outgoing capsule or target')
            if record.get('reused_steps'):
                try:
                    parent = Outbox(self).request(record['resume_from'], target)
                except AnalysisError as exc:
                    raise AnalysisError('integrity_error', 'Cannot verify the outgoing source') from exc
                if parent['capsule_id'] != record['capsule_id']:
                    raise AnalysisError('integrity_error', 'Wrong outgoing source capsule')
            scope = _digest(target['binding'])
        super()._verify_reuse(record, graph, operators, request, scope=scope)

    def _remote_checkpoint(self, capsule, run, scope):
        from .analysis_delegation import Outbox

        try:
            request = Outbox(self)._outgoing(run)
        except (AnalysisError, OSError):
            # A missing or damaged outgoing request must not mask the original failure.
            return False
        target = request['target']
        return (request['capsule_id'] == capsule and target.keys() == {'root_id', 'account', 'binding'}
                and all(isinstance(v, str) and v.strip() for v in target.values())
                and _digest(target['binding']) == scope)

    @staticmethod
    def _verify_record(capsule, run, graph, operators, obj):
        if not isinstance(obj, dict):
            raise AnalysisError('integrity_error', 'Missing run record')
        record = obj.get('record')
        if (obj.keys() != {'record', 'sha256'} or not isinstance(record, dict)
                or obj.get('sha256') != _digest(record)
                or record.get('capsule_id') != capsule or record.get('run_id') != run
                or record.get('revision') != _digest(graph)):
            raise AnalysisError('integrity_error', 'Run record digest or identity mismatch')
        try:
            interpreter.verify_record(record, graph, operators)
        except ValueError as exc:
            raise AnalysisError('integrity_error', 'Run record does not match the verified plan') from exc
        return record

    def export(self, capsule, run, format=None, output=None):
        """Return exact UTF-8 artifacts, never client-selected server paths."""
        if output is not None and (not isinstance(output, str) or not output or format is not None):
            raise AnalysisError('invalid_argument', 'Select one final writer output without a format override')
        if format is not None and format != 'json':
            raise AnalysisError('invalid_argument', 'Use json for named outputs or omit format for grouped files')
        graph, record = self._record(capsule, run)
        result = record['result']
        context = {}
        if output is not None:
            # Only immutable writer bindings select filenames and media types.
            plan, (_, _, operators) = self._plan(capsule, history=True)
            names = (graph['outputs'] if frozen.historical(plan, graph, operators)
                     else writer_outputs(graph, {key: pair[0] for key, pair in operators.items()}))
            if output not in names or output not in result:
                raise AnalysisError('invalid_argument', 'Select a final graph output by its exact name')
            owner, port = names[output].split('.')
            node = next(node for node in graph['nodes'] if node['id'] == owner)
            key = _identity(node['operator'])
            value = result[output]
            if key in _CSV_WRITERS and port == 'csv':
                artifacts = [('result.csv', 'text/csv', value)]
            elif (key[0] == 'operonsi-matrix' and key[1] in ('1.2.0', '1.3.0', '1.3.1', '1.3.2')
                  and key[2] == 'matrix.to_mtx' and port in _MTX_FILES):
                artifacts = [(*_MTX_FILES[port], value)]
            elif (key[0] == 'tables' and key[1] in _FORM_TABLE_RELEASES
                  and key[2] == 'chart.bar' and port == 'svg'):
                if not _static_chart(value):
                    raise AnalysisError('integrity_error', 'Invalid static chart')
                artifacts = [('result.svg', 'image/svg+xml', value)]
            elif (key[0] == 'tables' and key[1] in _FORM_TABLE_RELEASES
                  and key[2] == 'report.summary' and port == 'report'):
                if not value.strip():
                    raise AnalysisError('integrity_error', 'Invalid text report')
                artifacts = [('result.txt', 'text/plain', value)]
            else:
                raise AnalysisError('unsupported_export', 'Select a supported writer file')
        elif format == 'json':
            artifacts = [('outputs.json', 'application/json', _encode(result).decode('utf-8'))]
        else:
            group = _group_sources(graph)
            if not group:
                raise AnalysisError('unsupported_export', 'Expected chart and report from the same grouping')
            owner, names, aliases = group
            labels = set(names.values()) | {label for extra in aliases.values() for label in extra}
            if labels != result.keys():
                raise AnalysisError('unsupported_export', 'Expected only the grouped chart and report')
            step = next(item for item in record['steps'] if item['id'] == owner)
            release = step['operator']['library_version']
            groups = step['outputs']['groups']
            chart, report = result[names['chart']], result[names['report']]
            if (not _valid_groups(groups, legacy=release == '1.0.2')
                    or not _static_chart(chart) or not report.strip()):
                raise AnalysisError('integrity_error', 'Invalid grouped table, static chart or report')
            artifacts = [('chart.svg', 'image/svg+xml', chart), ('report.txt', 'text/plain', report)]
            if 'groups' in names:
                artifacts.insert(0, ('groups.json', 'application/json', _encode(groups).decode('utf-8')))
            else:
                context['groups_source'] = owner + '.groups'
                if names != {'chart': 'chart', 'report': 'report'}:
                    context['writer_names'] = names
                if aliases:
                    context['writer_aliases'] = aliases
        files = {}
        for name, media, content in artifacts:
            data = content.encode('utf-8')
            files[name] = {'media_type': media, 'content': content, 'bytes': len(data),
                           'sha256': hashlib.sha256(data).hexdigest()}
        bundle = {key: record[key] for key in ('revision', 'capsule_id', 'run_id', 'status', 'result_sha256')}
        if output is not None:
            bundle['output'] = output
        return {**bundle, **context, 'files': files}

    def history_state(self):
        """A navigation hint only. Identifiers, plan checks and results belong to list and result."""
        try:
            _local_paths(self.base.parent, self.base)
            # A surviving current marker also takes the user to the incomplete inventory.
            for directory, pattern, suffix in ((self.graphs, _REVISION, '.json'),
                                               (self.capsules, _CAPSULE, ''),
                                               (self.graphs / 'current', _REVISION, '')):
                _local_paths(directory)
                try:
                    with os.scandir(directory) as entries:
                        for entry in entries:
                            if entry.name.endswith(suffix) and pattern.fullmatch(entry.name.removesuffix(suffix)):
                                return 'present'
                except FileNotFoundError:
                    continue
            return 'empty'
        except (OSError, AnalysisError):
            return 'unavailable'

    def _graph_file_count(self, revision, graph):
        count = len(set(graph['outputs'].values()))
        index = self.graphs / 'unnamed' / revision
        _local_paths(index.parent, index)
        if not index.exists():
            return count
        entry = _read(index)
        ports = entry['ports']
        if (not isinstance(ports, list) or not ports or ports != sorted(set(ports))
                or entry != {'ports': ports, 'sha256': _digest([revision, ports])}):
            raise ValueError('Invalid writer port index')
        owners = {n['id'] for n in graph['nodes']}
        named = set(graph['outputs'].values())
        for ref in ports:
            if not isinstance(ref, str):
                raise ValueError('Invalid writer port')
            owner, _, port = ref.partition('.')
            _identifier(port, 'writer port')
            if owner not in owners or ref in named:
                raise ValueError('Unexpected writer port')
        return count + len(ports)

    def _graph_history(self):
        """Check each saved revision once. A broken pointer never promotes an older save."""
        rows, damaged = {}, set()
        for path in _children(self.graphs):
            if path.suffix != '.json' or not _REVISION.fullmatch(path.stem):
                continue
            try:
                graph = self.show(path.stem)['graph']
                graph_id = graph['graph_id']
                _identifier(graph_id, 'graph_id')
                name = graph.get('name', graph_id)
                if (not isinstance(name, str) or not name.strip() or not isinstance(graph['nodes'], list)
                        or not 1 <= len(graph['nodes']) <= MAX_ANALYSIS_NODES or not isinstance(graph['inputs'], dict)
                        or not isinstance(graph['outputs'], dict)):
                    raise ValueError('Invalid graph summary')
                count = self._graph_file_count(path.stem, graph)
                rows[path.stem] = {'revision': path.stem, 'graph_id': graph_id, 'current': False,
                                   'name': name, 'node_count': len(graph['nodes']),
                                   'edge_count': sum(len(node['inputs']) for node in graph['nodes']),
                                   'input_count': len(graph['inputs']), 'output_count': count}
            except (AnalysisError, OSError, KeyError, ValueError, TypeError):
                damaged.add(path.stem)

        missing = {_digest(row['graph_id']) for row in rows.values()}
        unavailable = len(damaged)
        try:
            markers = _children(self.graphs / 'current')
        except (AnalysisError, OSError):
            return list(rows.values()), unavailable + max(len(missing), 1)
        for path in markers:
            if not _REVISION.fullmatch(path.name):
                continue
            missing.discard(path.name)
            try:
                graph_id, revision = _graph_marker(path)
                if revision in damaged:
                    continue
                row = rows.get(revision)
                if not row or row['graph_id'] != graph_id:
                    unavailable += 1
                else:
                    row['current'] = True
            except (AnalysisError, OSError):
                unavailable += 1
        return list(rows.values()), unavailable + len(missing)

    def _run_history(self, capsule):
        """List verified summaries without replay or admission under docs/protocol/capsule-run.md."""
        plan, (graph, _, operators) = self._plan(capsule, history=True)
        result = {'capsule_id': capsule, 'revision': _digest(graph), 'runs': []}
        try:
            files = _children(self.capsules / capsule / 'runs')
        except (AnalysisError, OSError):
            return {**result, 'unavailable_count': 1}
        unavailable = 0
        for file in files:
            if file.suffix != '.json' or not _RUN.fullmatch(file.stem):
                continue
            try:
                record, _, checkpoint = self._checked_result(
                    capsule, file.stem, graph, operators, archived=frozen.historical(plan, graph, operators), history=True)
                row = {key: record[key] for key in ('run_id', 'status', 'resume_from', 'reused_steps', 'retain_forms')
                       if key in record}
                if record['status'] == 'failed':
                    row['error_code'] = record['error']['code']
                if checkpoint:
                    row['checkpoint'] = checkpoint
                result['runs'].append(row)
            except (AnalysisError, OSError):
                unavailable += 1
        if unavailable:
            result['unavailable_count'] = unavailable
        return result

    def list(self, group=None, value=None, *, capsule=None, include_unsupported=True):
        filtered = group is not None or value is not None
        if capsule is not None:
            if filtered:
                raise AnalysisError('invalid_argument', 'Use capsule separately from group and value')
            return self._run_history(capsule)
        if filtered:
            group, value = (group or '').strip(), (value or '').strip()
            if not group or not value or group == value:
                raise AnalysisError('invalid_argument', 'Provide both distinct group and value column names')
        _local_paths(self.base.parent, self.base)
        if filtered:
            result = {'group': group, 'value': value, 'matches': []}
            unavailable = 0
        else:
            graphs, unavailable = self._graph_history()
            revisions = {row['revision']: row for row in graphs}
            result = {'graphs': graphs, 'capsules': []}

        for directory in _children(self.capsules):
            capsule = directory.name
            if not _CAPSULE.fullmatch(capsule):
                continue
            try:
                plan, (graph, _, operators) = self._plan(capsule, review=include_unsupported and not filtered,
                                                         history=True)
                if filtered:
                    files = (graph['outputs'] if frozen.historical(plan, graph, operators)
                             else writer_outputs(graph, {key: pair[0] for key, pair in operators.items()}))
                    matches = _matching_groups(graph, group, value, files)
                    if not matches:
                        continue
                    # Even a standard table, chart and report can come from one of several groups.
                    show_steps = not _group_outputs(graph) or sum(
                        _table_group_node(node) for node in graph['nodes']) > 1
            except (AnalysisError, OSError):
                unavailable += 1
                continue
            runs = []
            if not filtered:
                row = {'capsule_id': capsule, 'revision': _digest(graph), 'runs': runs}
                if frozen.LOCAL_INPUTS in plan['files']:
                    self._local_status(row, plan, graph)
                if saved := revisions.get(row['revision']):
                    # Old saves can lack the unnamed-port index. The verified frozen
                    # declarations for the same revision identify all file ports.
                    saved['output_count'] = sum(
                        kind == 'text' for node in graph['nodes']
                        for kind in operators[_identity(node['operator'])][0]['outputs'].values())
                if frozen.historical(plan, graph, operators) or any(
                        not _supported(key, pair) for key, pair in operators.items()):
                    row['run_supported'] = False
                result['capsules'].append(row)
            try:
                files = _children(directory / 'runs')
            except (AnalysisError, OSError):
                unavailable += 1
                continue
            for file in files:
                run = file.stem
                if file.suffix != '.json' or not _RUN.fullmatch(run):
                    continue
                try:
                    # A list-only grant must never open a run or report its status.
                    if not filtered:
                        _regular_file(file)
                        runs.append(run)
                        continue
                    record = self._verify_record(capsule, run, graph, operators, self._published(file))
                    self._verify_reuse(record, graph, operators)
                    row = {key: record[key] for key in ('revision', 'capsule_id', 'run_id', 'status')}
                    if show_steps:
                        row['matched_steps'] = matches
                    result['matches'].append(row)
                except (AnalysisError, OSError):
                    unavailable += 1
        if unavailable:
            result['unavailable_count'] = unavailable
        return result
