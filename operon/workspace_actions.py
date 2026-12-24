"""Account-local access to docs/protocol/{graph,capsule,capsule-run}.md over a peer connection."""

from __future__ import annotations

from datetime import datetime
from graphlib import TopologicalSorter
import hashlib
import json
import stat
from xml.etree import ElementTree

from . import analysis_files
from .accounts import Accounts, AccountsError, _peer_generation
from .analysis import (AnalysisError, Workspace, _CAPSULE, _MAX_GRAPH, _MAX_INPUT, _REQUEST,
                       _REVISION, _RUN, _digest, _encode, _id, _parse, _static_chart, _unique, _valid_groups)
from .analysis_queue import LocalQueue
from .graphs.bindings import _fields, _filename, _identifier, _identity, _mapping, _source


_ARGUMENTS = {
    'files': (set(), {'path'}),
    'inspect': ({'path'}, set()),
    'save': ({'graph'}, {'base_revision', 'create_only'}),
    'build': ({'revision', 'files'}, set()),
    'list': (set(), set()),
    'submit': ({'capsule', 'request_id'}, set()),
    'status': ({'run'}, set()),
    'cancel': ({'run'}, set()),
    'export': ({'capsule', 'run'}, set()),
}

_MESSAGES = {
    'invalid_argument': 'Invalid workspace action or arguments',
    'permission_denied': 'The signed-in account is unavailable or has changed',
    'not_found': 'Workspace file or record not found',
    'input_unavailable': 'Cannot read the selected workspace input',
    'input_changed': 'Workspace input changed. Inspect it again',
    'invalid_inputs': 'Expected inspected workspace CSV files',
    'invalid_graph': 'Invalid workspace graph',
    'library_invalid': 'Cannot verify the installed operator library',
    'revision_conflict': 'The graph changed. Review the current revision',
    'build_failed': 'Cannot build this graph with the selected files',
    'invalid_plan': 'Cannot verify the frozen plan',
    'request_conflict': 'Request ID is already bound to another operation',
    'request_in_progress': 'Request in progress. Retry with the same request ID',
    'unsupported_export': 'Only a grouped table, chart and report can be exported',
    'integrity_error': 'Cannot verify workspace records',
    'storage_error': 'Cannot access workspace storage',
    'cancelled': 'The run was cancelled',
    'step_failed': 'A calculation step failed',
    'step_timeout': 'A calculation step timed out',
    'environment_failed': 'Cannot prepare the operator environments',
    'worker_interrupted': 'The worker was interrupted',
    'cleanup_failed': 'Cannot clean up the run environment',
    'cancellation_check_failed': 'Cannot verify the cancellation request',
    'cancellation_cleanup_failed': 'Cannot clean up the cancelled run',
    'analysis_failed': 'Workspace operation failed',
}


def _failure(code):
    if not isinstance(code, str) or code not in _MESSAGES:
        code = 'analysis_failed'
    return AnalysisError(code, _MESSAGES[code])


_PORTS = {
    'table.group': ({'group', 'value'}, 'csv'),
    'table.m49_region': ({'column'}, 'csv'),
    'chart.bar': (set(), 'groups'),
    'report.summary': (set(), 'groups'),
}


def _check_graph(text):
    # Transport fields only. Binding, type checking and catalog lookup belong to
    # Workspace.save on the destination, even if the sender has no table library.
    try:
        graph = _parse(text, _MAX_GRAPH, 'invalid_graph')
        _fields(graph, 'graph', {'graph_id', 'inputs', 'nodes', 'outputs'}, {'name'})
        _identifier(graph['graph_id'], 'graph_id')
        if 'name' in graph and not _label(graph['name']):
            raise ValueError
        for key, field in _mapping(graph['inputs'], 'inputs').items():
            _identifier(key, 'input')
            _fields(field, 'input', {'file', 'type'})
            _filename(field['file'], 'input')
            if field['type'] != 'text':
                raise ValueError
        if not isinstance(graph['nodes'], list) or not 1 <= len(graph['nodes']) <= 16:
            raise ValueError
        for node in graph['nodes']:
            _fields(node, 'node', {'id', 'operator', 'params', 'inputs'})
            _identifier(node['id'], 'node')
            _fields(node['operator'], 'operator', {'name', 'version'})
            name, _ = _identity(node['operator'])
            params, port = _PORTS[name]
            _fields(node['params'], 'params', params)
            if not all(_label(value) for value in node['params'].values()):
                raise ValueError
            _fields(node['inputs'], 'inputs', {port})
            _source(node['inputs'][port], 'input')
        for key, ref in _mapping(graph['outputs'], 'outputs').items():
            _identifier(key, 'output')
            _source(ref, 'output')
    except (AnalysisError, ValueError, TypeError, KeyError):
        raise _failure('invalid_graph') from None


def _label(value):
    return isinstance(value, str) and value.strip() and value.isprintable()


def _check_files(files):
    if not isinstance(files, dict) or not files:
        raise _failure('invalid_inputs')
    for key, item in files.items():
        try:
            _identifier(key, 'input')
            _fields(item, 'file', {'path', 'bytes', 'sha256'})
            if (type(item['bytes']) is not int or not 0 < item['bytes'] <= _MAX_INPUT
                    or not isinstance(item['sha256'], str) or not _REVISION.fullmatch(item['sha256'])):
                raise ValueError
        except ValueError:
            raise _failure('invalid_inputs') from None
        analysis_files._parts(item['path'], file=True)


def validate(action, arguments) -> None:
    """Check outbound arguments without opening files, accounts or the local catalog."""
    if not isinstance(action, str) or action not in _ARGUMENTS or not isinstance(arguments, dict):
        raise _failure('invalid_argument')
    required, optional = _ARGUMENTS[action]
    if required - arguments.keys() or arguments.keys() - required - optional:
        raise _failure('invalid_argument')
    try:
        for key, pattern in (('run', _RUN), ('revision', _REVISION), ('base_revision', _REVISION),
                             ('capsule', _CAPSULE), ('request_id', _REQUEST)):
            if key in arguments:
                _id(pattern, arguments[key])
        if 'path' in arguments:
            analysis_files._parts(arguments['path'], file=action == 'inspect')
        if action == 'save':
            create = arguments.get('create_only', False)
            if (not isinstance(arguments['graph'], str) or type(create) is not bool
                    or (create and 'base_revision' in arguments)):
                raise _failure('invalid_argument')
            _check_graph(arguments['graph'])
        if action == 'build':
            _check_files(arguments['files'])
    except AnalysisError as exc:
        raise _failure(exc.code) from None


def _require(valid):
    if not valid:
        raise ValueError


def _rows(value):
    _require(isinstance(value, list))
    return value


def _check_directory(args, result):
    _fields(result, 'listing', {'directories', 'files'})
    parent = analysis_files._parts(args.get('path', ''))
    seen = set()
    for kind in ('directories', 'files'):
        for item in _rows(result[kind]):
            file = kind == 'files'
            if file:
                _fields(item, 'file', {'path', 'bytes'})
                _require(type(item['bytes']) is int and item['bytes'] >= 0)
            path = item['path'] if file else item
            parts = analysis_files._parts(path, file=file)
            _require(parts and parts[:-1] == parent and path not in seen)
            seen.add(path)


def _saved_revision(text):
    # Reproduce the dependency-level ordering of graphs.bindings.normalize,
    # using only the requested graph. Never bind against the sender's catalog.
    graph = _parse(text, _MAX_GRAPH, 'invalid_graph')
    nodes = {node['id']: node for node in graph['nodes']}
    _require(len(nodes) == len(graph['nodes']))
    order = TopologicalSorter()
    for key, node in nodes.items():
        owners = {ref.partition('.')[0] for ref in node['inputs'].values()} - {'input'}
        order.add(key, *owners)
    order.prepare()
    graph['nodes'] = []
    while order.is_active():
        level = sorted(order.get_ready())
        graph['nodes'].extend(nodes[key] for key in level)
        order.done(*level)
    return {'graph_id': graph['graph_id'], 'revision': _digest(graph)}


def _check_job(job):
    _fields(job, 'job', {'capsule_id', 'run_id', 'state'})
    _id(_CAPSULE, job['capsule_id'])
    _id(_RUN, job['run_id'])
    _require(job['state'] in ('queued', 'started', 'cancel_requested', 'succeeded', 'failed', 'cancelled'))


def _check_history(result):
    _fields(result, 'history', {'graphs', 'capsules', 'jobs'}, {'unavailable_count'})
    if 'unavailable_count' in result:
        count = result['unavailable_count']
        _require(type(count) is int and count > 0)
    revisions, capsules, runs, jobs = set(), set(), {}, set()
    counts = {'node_count', 'edge_count', 'input_count', 'output_count'}
    for row in _rows(result['graphs']):
        _fields(row, 'graph', {'revision', 'graph_id', 'current', 'name'} | counts)
        _identifier(row['graph_id'], 'graph_id')
        _id(_REVISION, row['revision'])
        _require(row['revision'] not in revisions and type(row['current']) is bool and _label(row['name']))
        _require(all(type(row[k]) is int and row[k] >= 0 for k in counts))
        _require(1 <= row['node_count'] <= 16 and row['output_count'] > 0)
        revisions.add(row['revision'])
    for row in _rows(result['capsules']):
        _fields(row, 'capsule', {'capsule_id', 'revision', 'runs'})
        capsule = _id(_CAPSULE, row['capsule_id'])
        _id(_REVISION, row['revision'])
        _require(capsule not in capsules)
        capsules.add(capsule)
        for run in _rows(row['runs']):
            _id(_RUN, run)
            _require(run not in runs)
            runs[run] = capsule
    for job in _rows(result['jobs']):
        _check_job(job)
        run = job['run_id']
        _require(run not in jobs and (run not in runs or runs[run] == job['capsule_id']))
        jobs.add(run)


def _check_summaries(groups, chart, report):
    # Only the approved table operators produce this grouped export. Check
    # their visible labels and values against the table without running code.
    _require(_static_chart(chart))
    values = iter(ElementTree.fromstring(chart).itertext())
    _require(next(values, None) == next(values, None) == '各组均值')
    count = sum(row['count'] for row in groups)
    lines = report.split('\n')
    _require(len(lines) == len(groups) + 3 and lines[1] == lines[-1] == '')
    _require(lines[0] == f'分组汇总：共 {len(groups)} 组，{count} 个有效值。')
    for index, row in enumerate(groups):
        label = row['group']
        mean = format(row['mean'], '.12g')
        _require(next(values, None) == f'{label}: {mean}')
        _require(next(values, None) == (label if len(label) <= 11 else label[:10] + '…'))
        _require(next(values, None) == mean)
        name = json.dumps(label, ensure_ascii=False)
        _require(lines[index + 2] == f"{name}：有效值 {row['count']} 个，合计 {row['sum']:.12g}，均值 {mean}。")
    _require(next(values, None) == '0' and next(values, None) is None)


def _check_export(args, result):
    _fields(result, 'export', {'revision', 'capsule_id', 'run_id', 'status', 'result_sha256', 'files'})
    _id(_REVISION, result['revision'])
    _require(result['status'] == 'succeeded' and result['capsule_id'] == args['capsule']
             and result['run_id'] == args['run'])
    files = result['files']
    types = {'groups.json': 'application/json', 'chart.svg': 'image/svg+xml', 'report.txt': 'text/plain'}
    _fields(files, 'files', types.keys())
    for name, media in types.items():
        item = files[name]
        _fields(item, 'artifact', {'media_type', 'bytes', 'sha256', 'content'})
        _require(item['media_type'] == media and isinstance(item['content'], str))
        data = item['content'].encode('utf-8')
        _require(type(item['bytes']) is int and item['bytes'] == len(data)
                 and item['sha256'] == hashlib.sha256(data).hexdigest())
    text = files['groups.json']['content']
    groups = json.loads(text, object_pairs_hook=_unique)
    chart, report = files['chart.svg']['content'], files['report.txt']['content']
    _require(_valid_groups(groups) and _encode(groups) == text.encode('utf-8'))
    _check_summaries(groups, chart, report)
    _require(result['result_sha256'] == _digest({'groups': groups, 'chart': chart, 'report': report}))


def validate_result(action, arguments, result) -> None:
    """Validate both sides of a workspace reply without accessing local state."""
    validate(action, arguments)
    try:
        if action == 'files':
            _check_directory(arguments, result)
        elif action == 'inspect':
            _check_files({'csv': result})
            _require(result['path'] == arguments['path'])
        elif action == 'save':
            _require(result == _saved_revision(arguments['graph']))
        elif action == 'build':
            _fields(result, 'capsule', {'revision', 'capsule_id'})
            _require(result['revision'] == arguments['revision'])
            _id(_CAPSULE, result['capsule_id'])
        elif action == 'list':
            _check_history(result)
        elif action == 'export':
            _check_export(arguments, result)
        else:
            _check_job(result)
            if action == 'submit':
                _require(result['capsule_id'] == arguments['capsule'])
            else:
                _require(result['run_id'] == arguments['run'])
    except (AnalysisError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        raise _failure('integrity_error') from None


def _account(accounts, username, expected_generation):
    try:
        account = accounts._peer_account(username)
        created = account['created_at']
        generation = _peer_generation(account)
        if (account['username'] != username or datetime.fromisoformat(created).tzinfo is None
                or (expected_generation is not None and generation != expected_generation)):
            raise ValueError
        return account
    except (AccountsError, ValueError, KeyError, TypeError, AttributeError):
        raise _failure('permission_denied') from None


def _plain_path(path, *, file=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not (analysis_files._regular(info) if file else
            analysis_files._plain(info) and stat.S_ISDIR(info.st_mode)):
        raise _failure('integrity_error')
    return True


def _check_storage(workspace: Workspace, action, args):
    # Input reads already pin every directory in analysis_files._folder.
    if action in ('files', 'inspect'):
        return
    base = workspace.base
    _plain_path(base.parent)
    _plain_path(base)
    if action in ('list', 'save', 'build'):
        _plain_path(workspace.graphs)
        _plain_path(workspace.graphs / 'current')
        _plain_path(workspace.graphs / 'edit.lock', file=True)
    if action in ('list', 'submit', 'status', 'cancel'):
        for name in ('requests', 'queue', 'pending'):
            _plain_path(base / name)
    if action == 'save' or not _plain_path(workspace.capsules):
        return
    if action in ('list', 'build'):
        # The content-addressed build destination is not known until freeze.
        targets = (p for p in workspace.capsules.iterdir() if _CAPSULE.fullmatch(p.name))
    elif 'capsule' in args:
        targets = (workspace.capsules / args['capsule'],)
    else:
        return  # LocalQueue checks the run's own ticket and storage paths.
    for directory in targets:
        _plain_path(directory)
        _plain_path(directory / 'plan.json', file=True)
        if action != 'build':
            _plain_path(directory / 'runs')
            if action == 'export':
                _plain_path(directory / 'runs' / (args['run'] + '.json'), file=True)


def _dispatch(queue, action, args):
    workspace: Workspace = queue.workspace
    if action == 'files':
        return analysis_files.list_files(workspace, **args)
    if action == 'inspect':
        return analysis_files.inspect_file(workspace, **args)
    if action == 'save':
        saved = workspace.save(**args)
        return {'revision': saved['revision'], 'graph_id': saved['graph']['graph_id']}
    if action == 'build':
        return analysis_files.build(workspace, **args)
    if action == 'list':
        # The peer history only admits runnable capsule records.
        history, jobs = workspace.list(include_unsupported=False), queue.jobs()
        history['jobs'] = jobs['jobs']
        if 'unavailable_count' in jobs:
            history['unavailable_count'] = history.get('unavailable_count', 0) + jobs['unavailable_count']
        return history
    if action == 'submit':
        return queue.submit(**args)
    if action == 'status':
        return queue.status(**args)
    if action == 'cancel':
        return queue.cancel(**args)
    if action == 'export':
        # The default verifies common grouping provenance and the static SVG.
        # Never pass a caller-selected format or expose Workspace.result.
        return workspace.export(args['capsule'], args['run'])
    raise _failure('invalid_argument')


def perform(accounts: Accounts, username: str, action: str, arguments: dict, *, expected_generation=None) -> dict:
    """Use only the destination's authenticated account and its own local queue."""
    validate(action, arguments)
    try:
        account = _account(accounts, username, expected_generation)
        created, generation = account['created_at'], _peer_generation(account)
        queue = LocalQueue(accounts, account)
        _check_storage(queue.workspace, action, arguments)
        result = _dispatch(queue, action, arguments)
        validate_result(action, arguments, result)
        _check_storage(queue.workspace, action, arguments)
        current = _account(accounts, username, generation)
        if current['created_at'] != created:
            raise _failure('permission_denied')
        return result
    except AnalysisError as exc:
        raise _failure(exc.code) from None
    except OSError:
        raise _failure('storage_error') from None
    except (AttributeError, KeyError, ValueError, TypeError, RecursionError, OverflowError):
        raise _failure('integrity_error') from None
    except Exception:
        # Never forward a local diagnostic across the account/transport boundary.
        raise _failure('analysis_failed') from None
