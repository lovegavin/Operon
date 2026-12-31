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
from .analysis import (AnalysisError, Workspace, MAX_ANALYSIS_NODES, _CAPSULE, _MAX_INPUT, _REQUEST,
                       _REVISION, _RUN, _TABLE_RELEASES, _digest, _encode, _group_sources, _FORM_TABLE_RELEASES, _id, _parse_graph,
                       _retention, _static_chart, _unique, _valid_groups)
from .analysis_queue import LocalQueue
from .graphs.bindings import _fields, _filename, _identifier, _mapping, _source, reference_key


_ARGUMENTS = {
    'files': (set(), {'path'}),
    'inspect': ({'path'}, set()),
    'save': ({'graph'}, {'base_revision', 'create_only'}),
    'build': ({'revision', 'files'}, set()),
    'list': (set(), set()),
    'submit': ({'capsule', 'request_id'}, {'retain_forms'}),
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
    'unsupported_export': 'Only a grouped chart and report with their verified group log can be exported',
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
    ('tables', release, name): ports
    for release in _TABLE_RELEASES
    for name, ports in {
        'table.group': ({'group', 'value'}, 'csv'),
        'table.m49_region': ({'column', 'value'} if release in _FORM_TABLE_RELEASES else {'column'}, 'csv'),
        'chart.bar': (set(), 'groups'),
        'report.summary': (set(), 'groups'),
    }.items()
}


def _check_graph(text):
    # Transport fields only. Binding, type checking and catalog lookup belong to
    # Workspace.save on the destination, even if the sender has no table library.
    try:
        graph = _parse_graph(text)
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
        if not isinstance(graph['nodes'], list) or not 1 <= len(graph['nodes']) <= MAX_ANALYSIS_NODES:
            raise ValueError
        for node in graph['nodes']:
            _fields(node, 'node', {'id', 'operator', 'params', 'inputs'})
            _identifier(node['id'], 'node')
            params, port = _PORTS[reference_key(node['operator'])]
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
        if action == 'submit':
            _retention(arguments.get('retain_forms', False))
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
    graph = _parse_graph(text)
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


def _job_receipt(job, *, status=False):
    fields = ('capsule_id', 'run_id', 'state', 'retain_forms')
    if status:
        fields += ('progress',)
    return {key: job[key] for key in fields if key in job}


def _check_job(job, *, status=False):
    optional = {'retain_forms', 'progress'} if status else {'retain_forms'}
    _fields(job, 'job', {'capsule_id', 'run_id', 'state'}, optional)
    _id(_CAPSULE, job['capsule_id'])
    _id(_RUN, job['run_id'])
    _require(job['state'] in ('queued', 'started', 'cancel_requested', 'succeeded', 'failed', 'cancelled'))
    _require('retain_forms' not in job or job['retain_forms'] is True)
    if 'progress' in job:
        _require(job['state'] in ('started', 'cancel_requested'))
        progress = job['progress']
        _fields(progress, 'progress', {'completed', 'total', 'reused', 'current', 'operator'})
        _require(all(type(progress[key]) is int for key in ('completed', 'total', 'reused')))
        done, total, current = progress['completed'], progress['total'], progress['current']
        _require(0 <= progress['reused'] <= done <= total <= MAX_ANALYSIS_NODES and total > 0)
        if current is None:
            _require(done > 0 and progress['operator'] is None)
        else:
            _require(type(current) is int and current == done + 1 and current <= total)
            reference_key(progress['operator'])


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
        _require(1 <= row['node_count'] <= MAX_ANALYSIS_NODES)
        revisions.add(row['revision'])
    for row in _rows(result['capsules']):
        _fields(row, 'capsule', {'capsule_id', 'revision', 'runs'}, {'run_supported'})
        _require('run_supported' not in row or row['run_supported'] is False)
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


def _number(value, legacy):
    if legacy:
        return format(value, '.12g')
    if type(value) is int or value.is_integer():
        return str(int(value))
    return str(value) if abs(value) >= 10**11 else format(value, '.12g')


def _bar_label(label, legacy):
    if not legacy:
        if label != label.strip() or '  ' in label:
            marked = label.replace(' ', '␠')
            return marked if len(marked) <= 22 else marked[:10] + '…' + marked[-10:]
        if label.isdecimal() and len(label) <= 22:
            return label
    return label if len(label) <= 11 else label[:10] + '…'


def _chart_matches(groups, root, legacy):
    # Compare one complete rendering. A label collision changes every caption.
    if legacy and root.get('width') != '850':
        return False
    labels = [_bar_label(row['group'], legacy) for row in groups]
    numbered = not legacy and len(set(labels)) != len(labels)
    values = iter(root.itertext())
    if not next(values, None) == next(values, None) == '各组均值':
        return False
    for i, (row, label) in enumerate(zip(groups, labels), 1):
        mean = _number(row['mean'], legacy)
        if (next(values, None) != f"{row['group']}: {mean}"
                or next(values, None) != (f'{i}. {label}' if numbered else label)
                or next(values, None) != mean):
            return False
    return next(values, None) == '0' and next(values, None) is None


def _report_matches(groups, lines, legacy):
    for index, row in enumerate(groups):
        name = json.dumps(row['group'], ensure_ascii=False)
        total = _number(row['sum'], legacy)
        mean = _number(row['mean'], legacy)
        if lines[index + 2] != f"{name}：有效值 {row['count']} 个，合计 {total}，均值 {mean}。":
            return False
    return True


def _check_summaries(groups, chart, report, releases):
    # The destination has the verified graph. The peer sees only the files
    # and group statistics, with no local catalog or graph (docs/protocol/graph.md).
    _require(_static_chart(chart))
    root = ElementTree.fromstring(chart)
    _require(any(_chart_matches(groups, root, version == '1.0.2') for version in releases['chart']))
    count = sum(row['count'] for row in groups)
    lines = report.split('\n')
    _require(len(lines) == len(groups) + 3 and lines[1] == lines[-1] == '')
    _require(lines[0] == f'分组汇总：共 {len(groups)} 组，{count} 个有效值。')
    _require(any(_report_matches(groups, lines, version == '1.0.2') for version in releases['report']))


def _writer_labels(result, source):
    defaults = {'chart': 'chart', 'report': 'report'}
    names = result.get('writer_names', defaults)
    aliases = result.get('writer_aliases', {})
    _fields(names, 'writer_names', set(defaults))
    _fields(aliases, 'writer_aliases', set(), set(defaults))
    _require('writer_names' not in result or names != defaults)
    _require('writer_aliases' not in result or aliases)
    seen, owners = set(), {'input', source}
    for role, port in (('chart', 'svg'), ('report', 'report')):
        name = names[role]
        if '.' in name:
            # node.port is only used for an unnamed file (docs/protocol/graph.md).
            owner, actual = _source(name, 'writer name')
            _require(actual == port and owner not in owners and role not in aliases)
            owners.add(owner)
        else:
            _identifier(name, 'writer name')
        _require(name not in seen)
        seen.add(name)
        if role in aliases:
            extra = _rows(aliases[role])
            _require(extra)
            for label in extra:
                _identifier(label, 'writer alias')
                _require(label > name and label not in seen)
                seen.add(label)
                name = label
    return names, aliases


def _check_export(args, result, graph):
    legacy = 'groups_source' not in result
    required = {'revision', 'capsule_id', 'run_id', 'status', 'result_sha256', 'files'}
    if not legacy:
        required.update(('groups_source', 'group_log'))
    _fields(result, 'export', required, () if legacy else {'writer_names', 'writer_aliases'})
    _id(_REVISION, result['revision'])
    _require(result['status'] == 'succeeded' and result['capsule_id'] == args['capsule']
             and result['run_id'] == args['run'])
    files = result['files']
    types = {'groups.json': 'application/json', 'chart.svg': 'image/svg+xml', 'report.txt': 'text/plain'}
    if not legacy:
        del types['groups.json']
    _fields(files, 'files', types.keys())
    for name, media in types.items():
        item = files[name]
        _fields(item, 'artifact', {'media_type', 'bytes', 'sha256', 'content'})
        _require(item['media_type'] == media and isinstance(item['content'], str))
        data = item['content'].encode('utf-8')
        _require(type(item['bytes']) is int and item['bytes'] == len(data)
                 and item['sha256'] == hashlib.sha256(data).hexdigest())
    chart, report = files['chart.svg']['content'], files['report.txt']['content']
    if legacy:
        roles, aliases = {'chart': 'chart', 'report': 'report', 'groups': 'groups'}, {}
        text = files['groups.json']['content']
        groups = json.loads(text, object_pairs_hook=_unique)
        _require(_encode(groups) == text.encode('utf-8'))
    else:
        source, port = _source(result['groups_source'], 'groups_source')
        _require(port == 'groups' and source != 'input')
        entry = result['group_log']
        _fields(entry, 'group_log', {'groups', 'sha256'})
        groups = entry['groups']
        _require(entry['sha256'] == _digest(groups))
        roles, aliases = _writer_labels(result, source)
    _require(_valid_groups(groups))
    versions = tuple(v for v in _TABLE_RELEASES if v not in _FORM_TABLE_RELEASES) if legacy else _FORM_TABLE_RELEASES
    releases = {'chart': versions, 'report': versions}
    if graph is not None:
        provenance = _group_sources(graph)
        _require(provenance and _digest(graph) == result['revision'] and provenance[1:] == (roles, aliases))
        _require(legacy or provenance[0] == source)
        if legacy:
            nodes = {n['id']: reference_key(n['operator']) for n in graph['nodes']}
            releases = {name: (nodes[ref.partition('.')[0]][1],) for name, ref in graph['outputs'].items()}
            if releases['groups'] == ('1.0.2',):
                _require(_valid_groups(groups, legacy=True))
    _check_summaries(groups, chart, report, releases)
    outputs = {label: content for role, content in (('chart', chart), ('report', report))
               for label in (roles[role], *aliases.get(role, ()))}
    if legacy:
        outputs['groups'] = groups
    _require(result['result_sha256'] == _digest(outputs))


def validate_result(action, arguments, result, *, _frozen_graph=None) -> None:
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
            _check_export(arguments, result, _frozen_graph)
        else:
            _check_job(result, status=action == 'status')
            if action == 'submit':
                _require(result['capsule_id'] == arguments['capsule'])
                _require(result.get('retain_forms', False) is arguments.get('retain_forms', False))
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
        # Archived plans have a read-only history entry.
        history, jobs = workspace.list(include_unsupported=False), queue.jobs()
        local = {row['capsule_id'] for row in history['capsules'] if row.get('local_only')}
        history['capsules'] = [row for row in history['capsules'] if not row.get('local_only')]
        history['jobs'] = [_job_receipt(job) for job in jobs['jobs'] if job['capsule_id'] not in local]
        if 'unavailable_count' in jobs:
            history['unavailable_count'] = history.get('unavailable_count', 0) + jobs['unavailable_count']
        return history
    if action in ('submit', 'status', 'cancel'):
        if action == 'submit':
            workspace.portable_plan(args['capsule'])
        job = getattr(queue, action)(**args)
        return _job_receipt(job, status=action == 'status')
    if action == 'export':
        # The default verifies common grouping provenance and the static SVG.
        # Never pass a caller-selected format or expose Workspace.result.
        bundle = workspace.export(args['capsule'], args['run'])
        if 'groups_source' in bundle:
            source, _ = _source(bundle['groups_source'], 'groups_source')
            record = workspace.result(args['capsule'], args['run'])
            _require('group_log' not in bundle and bundle['result_sha256'] == record['result_sha256'])
            step = next(item for item in record['steps'] if item['id'] == source)
            bundle['group_log'] = {'groups': step['outputs']['groups'], 'sha256': step['port_sha256']['groups']}
        return bundle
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
        graph = queue.workspace._plan(arguments['capsule'], history=True)[1][0] if action == 'export' else None
        validate_result(action, arguments, result, _frozen_graph=graph)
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
