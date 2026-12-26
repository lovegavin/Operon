"""Destination-local analysis and its restricted transport surface."""

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from zipfile import ZipFile

import pytest

from operon import analysis, analysis_files, analysis_queue
from operon.accounts import Accounts
from operon.analysis import AnalysisError, Workspace
from operon.libraries import build_library_wheel, install_library, uninstall_library
from operon.workspace_actions import perform, validate, validate_result


PRIVATE = 'ordinary-synthetic-note-0123456789'
CSV = f'\ufeff类别,金额,备注\r\n苹果,2,{PRIVATE}\r\n梨,1,\r\n苹果,4,\r\n'.encode()
PATH = '11 月/样本.CSV'
REVISION = '0' * 64
CAPSULE = 'cap_' + REVISION
RUN = 'run_' + 'f' * 32


def _graph():
    return analysis._group_graph('类别', '金额')


@pytest.fixture
def local(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    workspace = Workspace(accounts.data_root, accounts.create('alice')['account'])
    source = analysis_files.directory(workspace) / PATH
    source.parent.mkdir(parents=True)
    source.write_bytes(CSV)
    return accounts, workspace, source


def _call(accounts, action, **args):
    return perform(accounts, 'alice', action, args, expected_generation=accounts.peer_generation('alice'))


def _denied(code, function, *args, **kwargs):
    with pytest.raises(AnalysisError) as caught:
        function(*args, **kwargs)
    error = caught.value
    assert error.code == code and error.details is None
    assert PRIVATE not in str(error) and 'alice' not in str(error) and PATH not in str(error)
    assert error.__cause__ is None
    return str(error)


def _build(accounts, graph=None):
    saved = _call(accounts, 'save', graph=json.dumps(graph or _graph()))
    metadata = _call(accounts, 'inspect', path=PATH)
    return _call(accounts, 'build', revision=saved['revision'], files={'csv': metadata})['capsule_id']


def test_whole_journey_uses_only_destination_files_and_exports_the_three_grouped_artifacts(local, monkeypatch):
    accounts, ws, source = local
    assert _call(accounts, 'files') == {'directories': ['11 月'], 'files': []}
    listed = _call(accounts, 'files', path='11 月')
    assert listed == {'directories': [], 'files': [{'path': PATH, 'bytes': len(CSV)}]}
    selected = _call(accounts, 'inspect', path=PATH)
    assert selected == {**listed['files'][0], 'sha256': hashlib.sha256(CSV).hexdigest()}
    original = _graph()
    saved = _call(accounts, 'save', graph=json.dumps(original), create_only=True)
    assert saved == {'graph_id': original['graph_id'], 'revision': ws.list()['graphs'][0]['revision']}
    revision = saved['revision']
    _denied('revision_conflict', _call, accounts, 'save', graph=json.dumps(original), create_only=True)
    changed = {**original, 'name': '第二稿'}
    current = _call(accounts, 'save', graph=json.dumps(changed), base_revision=revision)
    assert current['revision'] != revision
    _denied('revision_conflict', _call, accounts, 'save', graph=json.dumps({**original, 'name': PRIVATE}),
            base_revision=revision)
    source.write_bytes(CSV.replace(b',2,', b',9,'))
    _denied('input_changed', _call, accounts, 'build', revision=revision, files={'csv': selected})
    assert ws.list()['capsules'] == []
    source.write_bytes(CSV)
    built = _call(accounts, 'build', revision=revision, files={'csv': selected})
    capsule = built['capsule_id']
    assert built == {'capsule_id': capsule, 'revision': revision}
    plan = ws.capsules / capsule / 'plan.json'
    before = plan.read_bytes()
    assert ws._verified(capsule)[1]['csv'].encode() == CSV
    source.unlink()
    monkeypatch.setattr(analysis, 'TABLES', ws.data / 'uninstalled')
    queued = _call(accounts, 'submit', capsule=capsule, request_id='one')
    run = queued['run_id']
    assert queued == {'run_id': run, 'capsule_id': capsule, 'state': 'queued'}
    assert _call(accounts, 'status', run=run) == queued
    assert _call(accounts, 'list')['jobs'] == [queued]
    _denied('not_found', _call, accounts, 'export', capsule=capsule, run=run)
    reopened = Accounts(accounts.data_root, accounts.secrets_root)
    assert _call(reopened, 'submit', capsule=capsule, request_id='one') == queued
    _denied('request_conflict', _call, reopened, 'submit', capsule=CAPSULE, request_id='one')
    assert analysis_queue.work_once(reopened)
    assert not analysis_queue.work_once(accounts)
    done = _call(accounts, 'status', run=run)
    assert done == {**queued, 'state': 'succeeded'}
    assert _call(reopened, 'submit', capsule=capsule, request_id='one') == done
    assert _call(reopened, 'cancel', run=run) == done
    history = _call(accounts, 'list')
    assert history == {**ws.list(), 'jobs': [done]}
    assert {g['revision'] for g in history['graphs'] if g['current']} == {current['revision']}
    assert history['capsules'] == [{'capsule_id': capsule, 'revision': revision, 'runs': [run]}]
    result = _call(reopened, 'export', capsule=capsule, run=run)
    assert result == ws.export(capsule, run)
    assert set(result['files']) == {'groups.json', 'chart.svg', 'report.txt'}
    groups = json.loads(result['files']['groups.json']['content'])
    assert {g['group']: (g['count'], g['sum'], g['mean']) for g in groups} == {'苹果': (2, 6, 3), '梨': (1, 1, 1)}
    for artifact in result['files'].values():
        content = artifact['content'].encode()
        assert len(content) == artifact['bytes'] and hashlib.sha256(content).hexdigest() == artifact['sha256']
    public = json.dumps([listed, selected, saved, built, queued, history, result], ensure_ascii=False)
    assert not any(value in public for value in (PRIVATE, str(accounts.data_root), 'steps', 'operator.py',
                                                 'peer_generation', 'raw_inputs', 'source_sha256'))
    assert plan.read_bytes() == before and not list((ws.base / 'cache').iterdir())


def test_cancel_failure_and_non_grouped_output_never_disclose_steps_or_row_text(local):
    accounts, ws, source = local
    graph = _graph()
    graph['outputs'] = {'other': 'grouped.groups'}
    capsule = _build(accounts, graph)
    job = _call(accounts, 'submit', capsule=capsule, request_id='one')
    assert analysis_queue.work_once(accounts)
    assert _call(accounts, 'status', run=job['run_id'])['state'] == 'succeeded'
    assert ws.export(capsule, job['run_id'], 'json')['files']
    _denied('unsupported_export', _call, accounts, 'export', capsule=capsule, run=job['run_id'])
    source.write_bytes(CSV.replace(b',2,', b',' + PRIVATE.encode() + b','))
    bad = _build(accounts)
    for request, state, code in [('two', 'cancelled', 'cancelled'), ('three', 'failed', 'step_failed')]:
        run = _call(accounts, 'submit', capsule=bad, request_id=request)['run_id']
        if state == 'cancelled':
            assert _call(accounts, 'cancel', run=run)['state'] == state
            assert not analysis_queue.work_once(accounts)
        else:
            assert analysis_queue.work_once(accounts)
        assert _call(accounts, 'status', run=run) == {'run_id': run, 'state': state, 'capsule_id': bad}
        _denied(code, _call, accounts, 'export', capsule=bad, run=run)
    assert PRIVATE not in json.dumps(_call(accounts, 'list'))


def test_other_accounts_and_recreated_identity_cannot_read_or_change_jobs(local):
    accounts, _, _ = local
    generation = accounts.peer_generation('alice')
    capsule = _build(accounts)
    run = _call(accounts, 'submit', capsule=capsule, request_id='one')['run_id']
    accounts.create('bob', 'owner')

    def isolated(user):
        assert perform(accounts, user, 'files', {}) == {'files': [], 'directories': []}
        assert perform(accounts, user, 'list', {}) == {'graphs': [], 'capsules': [], 'jobs': []}
        for action, args in [('inspect', {'path': PATH}), ('submit', {'capsule': capsule, 'request_id': 'one'}),
                             ('status', {'run': run}), ('cancel', {'run': run}),
                             ('export', {'capsule': capsule, 'run': run})]:
            _denied('not_found', perform, accounts, user, action, args)

    isolated('bob')
    assert _call(accounts, 'status', run=run)['state'] == 'queued'
    accounts.disable('alice')
    _denied('permission_denied', perform, accounts, 'alice', 'list', {})
    accounts.enable('alice')
    _denied('permission_denied', perform, accounts, 'alice', 'cancel', {'run': run}, expected_generation=generation)
    assert _call(accounts, 'status', run=run)['state'] == 'queued'
    accounts.delete('alice')
    _denied('permission_denied', perform, accounts, 'alice', 'files', {})
    accounts.create('alice')
    isolated('alice')
    _denied('permission_denied', perform, accounts, 'alice', 'list', {}, expected_generation=generation)


@pytest.mark.parametrize('event', ['recreate', 'reset', 'created_at'])
def test_recheck_account_before_releasing_files(local, event, monkeypatch):
    accounts, ws, _ = local
    initial = accounts.peer_generation('alice')
    read = analysis_files.inspect_file

    def change(*args, **kwargs):
        output = read(*args, **kwargs)
        if event == 'recreate':
            accounts._clock = accounts._peer_account('alice')['created_at']
            accounts.delete('alice')
            accounts.create('alice')
        elif event == 'reset':
            accounts.reset('alice')
        else:
            rows = accounts._load_accounts()
            rows['accounts']['alice']['created_at'] = datetime(2000, 1, 1, tzinfo=timezone.utc).isoformat()
            accounts._save_accounts(rows)
        return output

    monkeypatch.setattr(analysis_files, 'inspect_file', change)
    _denied('permission_denied', perform, accounts, 'alice', 'inspect', {'path': PATH}, expected_generation=initial)


@pytest.mark.parametrize('action,args', [
    ('files', {'path': '../other'}), ('inspect', {'path': 'C:/sample.csv'}),
    ('inspect', {'path': '//host/x.csv'}), ('inspect', {'path': 'private.txt'}),
    ('inspect', {}), ('inspect', {'path': None}), ('list', {'path': PATH}),
    ('submit', {'capsule': CAPSULE, 'request_id': 'a/b'}), ('submit', {'capsule': CAPSULE}),
    ('cancel', {'run': '../' + RUN}), ('status', {'run': RUN, 'account': 'bob'}),
    ('export', {'capsule': CAPSULE, 'run': RUN, 'format': 'json'}),
    ('export', {'capsule': CAPSULE, 'run': RUN, 'path': PATH}),
    ('build', {'revision': REVISION, 'inputs': {'csv': PRIVATE}}),
    ('save', {'graph': _graph()}), ('save', {'graph': '{}', 'create_only': 1}),
    ('save', {'graph': '{}', 'create_only': True, 'base_revision': REVISION}),
    ('save', {'graph': '{}', 'base_revision': None}),
    ('result', {}), ('link', {}), ('group', {'csv': PRIVATE}), ('run', {}),
    ('__dict__', {}), ('status', None), (None, {}), ([], {}),
])
def test_invalid_arguments_are_blocked_before_transport_and_at_destination(local, action, args):
    accounts, ws, _ = local
    _denied('invalid_argument', validate, action, args)
    _denied('invalid_argument', perform, accounts, 'alice', action, args)
    assert not ws.graphs.exists() and not ws.capsules.exists() and not (ws.base / 'requests').exists()


@pytest.mark.parametrize('mutation', [
    {'raw': PRIVATE}, {'bytes': False}, {'bytes': -1}, {'sha256': PRIVATE}, {'path': '../private.csv'},
])
def test_files_allow_only_checked_metadata(local, mutation):
    accounts, _, _ = local
    meta = {**_call(accounts, 'inspect', path=PATH), **mutation}
    args = {'revision': REVISION, 'files': {'csv': meta}}
    code = 'invalid_argument' if 'path' in mutation else 'invalid_inputs'
    _denied(code, validate, 'build', args)
    _denied(code, perform, accounts, 'alice', 'build', args)


def test_save_preflight_is_independent_of_the_senders_installed_library(local, monkeypatch):
    accounts, ws, _ = local
    data = json.dumps(_graph())
    with monkeypatch.context() as patch:
        patch.setattr(analysis, '_catalog', lambda: pytest.fail('do not consult the sender catalog'))
        assert validate('save', {'graph': data}) is None
    for change in [
        lambda g: g.update(raw=PRIVATE), lambda g: g['inputs']['csv'].update(content=PRIVATE),
        lambda g: g['inputs']['csv'].update(file='../other.csv'),
        lambda g: g['nodes'][0]['operator'].update(source=PRIVATE),
        lambda g: g['nodes'][0]['params'].update(csv=PRIVATE),
        lambda g: g['nodes'][0]['params'].update(value=CSV.decode()),
        lambda g: g['nodes'][0]['inputs'].update(csv=CSV.decode()),
        lambda g: g.update(name=CSV.decode()),
    ]:
        graph = _graph()
        change(graph)
        args = {'graph': json.dumps(graph)}
        _denied('invalid_graph', validate, 'save', args)
        _denied('invalid_graph', perform, accounts, 'alice', 'save', args)
    _denied('invalid_graph', validate, 'save', {'graph': '{"inputs": {}, "inputs": {}}'})
    assert not ws.graphs.exists()


def test_save_requires_exact_table_bindings_on_both_sides(local):
    accounts, ws, _ = local
    graph = _graph()
    node = next(row for row in graph['nodes'] if row['id'] == 'grouped')
    ref = node['operator']
    assert ref == {'library_id': 'tables', 'library_version': '1.1.0', 'operator_id': 'table.group'}
    for invalid in [
        {'name': ref['operator_id'], 'version': ref['library_version']},
        *({k: v for k, v in ref.items() if k != missing} for missing in ref),
        {**ref, 'name': ref['operator_id']},
        {**ref, 'version': ref['library_version']},
        {**ref, 'library_id': 'other'},
        {**ref, 'library_version': '1.0.1'},
        {**ref, 'operator_id': 'other.group'},
    ]:
        node['operator'] = invalid
        args = {'graph': json.dumps(graph)}
        _denied('invalid_graph', validate, 'save', args)
        _denied('invalid_graph', perform, accounts, 'alice', 'save', args)
    assert not ws.graphs.exists()
    node['operator'] = ref
    saved = _call(accounts, 'save', graph=json.dumps(graph))
    restored = ws.show(saved['revision'])['graph']
    assert next(row for row in restored['nodes'] if row['id'] == 'grouped')['operator'] == ref


def _with_releases(*releases):
    graph = _graph()
    for node, release in zip(graph['nodes'], releases, strict=True):
        node['operator']['library_version'] = release
    return graph


def test_preflight_preserves_exact_older_table_bindings_without_substitution(local):
    accounts, ws, _ = local
    for graph in [_graph(), analysis._region_graph('类别', '金额')]:
        for node in graph['nodes']:
            node['operator']['library_version'] = '1.0.2'
        args = {'graph': json.dumps(graph)}
        assert validate('save', args) is None
        _denied('invalid_graph', _call, accounts, 'save', **args)
        assert not ws.graphs.exists()


def _install_previous_tables(ws, root):
    # Load the published standalone sources under their original identities.
    # Only their installed-library packaging changes (docs/protocol/operator-library.md).
    (root / 'operators').mkdir(parents=True)
    entries = []
    with ZipFile(os.environ['OPERON_TEST_TABLES_102_WHEEL']) as wheel:
        for node in _with_releases('1.0.2', '1.0.2', '1.0.2')['nodes']:
            ref = node['operator']
            name = ref['operator_id']
            prefix = f'library/tables/{name}/operator'
            metadata = json.loads(wheel.read(prefix + '.json'))
            assert {key: metadata.pop(key) for key in ref} == ref
            module = node['id']
            (root / 'operators' / f'{module}.py').write_bytes(wheel.read(prefix + '.py'))
            entries.append(dict(metadata, id=name, title=name, entry=f'operators.{module}:run'))
    manifest = dict(library=dict(name='tables', version='1.0.2'), operators=entries)
    (root / 'library.json').write_bytes(json.dumps(manifest).encode())
    install_library(ws.data, build_library_wheel(root))


def _checked_export(local, graph, record_property):
    accounts, ws, source = local
    cap = _build(accounts, graph)
    frozen = ws._verified(cap)[0]
    assert {n['id']: n['operator'] for n in frozen['nodes']} == {n['id']: n['operator'] for n in graph['nodes']}
    if any(n['operator']['library_version'] == '1.0.2' for n in graph['nodes']):
        uninstall_library(ws.data, 'tables', '1.0.2')
    run = _call(accounts, 'submit', capsule=cap, request_id='frozen')['run_id']
    assert analysis_queue.work_once(accounts)
    args = {'capsule': cap, 'run': run}
    bundle = _call(accounts, 'export', **args)
    assert bundle == ws.export(cap, run)
    assert validate_result('export', args, bundle) is None
    record = ws.result(cap, run)
    assert [s['operator'] for s in record['steps']] == [n['operator'] for n in frozen['nodes']]
    record_property('grouped_export', json.dumps(dict(csv=source.read_bytes().decode(), graph=frozen,
                                                       record=record, bundle=bundle, acceptance=False)))
    return args, bundle


def _changed_artifact(result, name, content):
    changed = deepcopy(result)
    files = changed['files']
    data = content.encode()
    files[name].update(content=content, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    changed['result_sha256'] = analysis._digest({'groups': json.loads(files['groups.json']['content']),
                                                'chart': files['chart.svg']['content'],
                                                'report': files['report.txt']['content']})
    return changed


@pytest.mark.parametrize('rows,visible', [
    ('A,9007199254740993\nB,9007199254740991\nC,-123456789012345678901234567890\n',
     ('9007199254740993', '9007199254740991', '-123456789012345678901234567890')),
    ('A,100000000000.125\nB,1234567890123456.5\n', ('100000000000.125', '1234567890123456.5')),
    (' A,1\nA ,2\nA  B,3\n 0123456789abcdefghij1234567890 ,4\n', ('␠A', 'A␠', 'A␠␠B', '␠012345678…234567890␠')),
    ('9007199254740992,1\n9007199254740993,2\n', ('9007199254740992', '9007199254740993')),
    (' A,1\n␠A,2\nabcdefghijkx,3\nabcdefghijky,4\n', ('1. ␠A', '2. abcdefghij…', '3. abcdefghij…', '4. ␠A')),
    ('A,0.1\nA,0.1\nA,0.1\nB,5e-324\nB,0\n', ('0.1', '4.94065645841e-324')),
])
def test_current_table_export_verifies_every_visible_value(local, record_property, rows, visible):
    local[2].write_bytes(('类别,金额\n' + rows).encode())
    args, bundle = _checked_export(local, _graph(), record_property)
    files = bundle['files']
    chart = files['chart.svg']['content']
    for value in visible:
        token = f'>{value}<'
        assert token in chart
        changed = _changed_artifact(bundle, 'chart.svg', chart.replace(token, '>wrong<', 1))
        _denied('integrity_error', validate_result, 'export', args, changed)
    report = files['report.txt']['content']
    forged = _changed_artifact(bundle, 'report.txt', report.replace('均值 ', '均值 -999', 1))
    _denied('integrity_error', validate_result, 'export', args, forged)


@pytest.mark.parametrize('file', ['report.txt', 'chart.svg'])
def test_exporting_root_checks_whole_artifact_against_its_bound_writer(local, monkeypatch, record_property, file):
    accounts, _, source = local
    source.write_bytes('类别,金额\nA,9007199254740991\n'.encode())
    args, bundle = _checked_export(local, _graph(), record_property)
    exact = bundle['files'][file]['content']
    # Both versions support these group values. Even a wholly consistent old
    # representation is wrong for this frozen graph (docs/protocol/graph.md).
    rounded = exact.replace('9007199254740991', '9.00719925474e+15')
    if file == 'chart.svg':
        rounded = rounded.replace('860', '850')
    forged = _changed_artifact(bundle, file, rounded)
    assert validate_result('export', args, forged) is None
    monkeypatch.setattr(Workspace, 'export', lambda *a: forged)
    _denied('integrity_error', _call, accounts, 'export', **args)


@pytest.mark.skipif(not os.getenv('OPERON_TEST_TABLES_102_WHEEL'), reason='Published tables 1.0.2 wheel required')
@pytest.mark.parametrize('releases', [
    ('1.0.2', '1.0.2', '1.0.2'), ('1.0.2', '1.1.0', '1.0.2'),
    ('1.0.2', '1.0.2', '1.1.0'), ('1.0.2', '1.1.0', '1.1.0'),
    ('1.1.0', '1.0.2', '1.1.0'), ('1.1.0', '1.1.0', '1.0.2'),
    ('1.1.0', '1.0.2', '1.0.2'),
])
def test_frozen_table_export_uses_each_selected_binding(local, tmp_path, record_property, releases):
    _, ws, source = local
    _install_previous_tables(ws, tmp_path / 'previous')
    source.write_bytes(('类别,金额\n A,9007199254740993\nB,9007199254740991\n'
                        'abcdefghijkx,1\nabcdefghijky,2\n').encode())
    args, bundle = _checked_export(local, _with_releases(*releases), record_property)
    files = bundle['files']
    first = json.loads(files['groups.json']['content'])[0]
    legacy = releases[0] == '1.0.2'
    assert first['group'] == ('A' if legacy else ' A')
    assert first['mean'] == (9007199254740992.0 if legacy else 9007199254740993)
    assert type(first['mean']) is (float if legacy else int)
    for name, release in zip(('chart.svg', 'report.txt'), releases[1:], strict=True):
        content = files[name]['content']
        old, exact = '9.00719925474e+15', '9007199254740991'
        expected, other = (old, exact) if release == '1.0.2' else (exact, old)
        assert expected in content
        forged = _changed_artifact(bundle, name, content.replace(expected, other, 1))
        _denied('integrity_error', validate_result, 'export', args, forged)


def test_untrusted_error_codes_details_and_messages_do_not_cross_the_boundary(local, monkeypatch):
    accounts, _, _ = local

    def fail(*args):
        raise AnalysisError(PRIVATE, PRIVATE, {'path': str(accounts.data_root)})

    monkeypatch.setattr(Workspace, 'export', fail)
    message = _denied('analysis_failed', _call, accounts, 'export', capsule=CAPSULE, run=RUN)
    assert str(accounts.data_root) not in message


def test_unbound_or_stale_session_is_denied_before_saving_a_graph(local):
    accounts, ws, _ = local
    generation = accounts.peer_generation('alice')
    args = {'graph': json.dumps(_graph())}
    accounts.reset('alice')
    _denied('permission_denied', perform, accounts, 'alice', 'save', args, expected_generation=generation)
    for created in (None, '', 42, '2025-01-01'):
        users = accounts._load_accounts()
        users['accounts']['alice']['created_at'] = created
        accounts._save_accounts(users)
        _denied('permission_denied', perform, accounts, 'alice', 'save', args)
    assert not ws.graphs.exists()


def test_multiple_inputs_require_their_own_inspected_bindings(local):
    accounts, ws, _ = local
    other = analysis_files.directory(ws) / 'costs.csv'
    other.write_bytes(CSV.replace(b',2,', b',5,'))
    graph = _graph()
    graph['inputs']['costs'] = {'type': 'text', 'file': 'cost.csv'}
    graph['nodes'].append({**graph['nodes'][0], 'id': 'costs', 'inputs': {'csv': 'input.costs'}})
    rev = _call(accounts, 'save', graph=json.dumps(graph))['revision']
    inputs = {'csv': _call(accounts, 'inspect', path=PATH)}
    _denied('invalid_inputs', _call, accounts, 'build', revision=rev, files=inputs)
    inputs['costs'] = _call(accounts, 'inspect', path=other.name)
    capsule = _call(accounts, 'build', revision=rev, files=inputs)['capsule_id']
    assert ws._verified(capsule)[1] == {'csv': CSV.decode(), 'costs': other.read_bytes().decode()}
    run = _call(accounts, 'submit', capsule=capsule, request_id='combined')['run_id']
    assert analysis_queue.work_once(accounts)
    files = _call(accounts, 'export', capsule=capsule, run=run)['files']
    rows = json.loads(files['groups.json']['content'])
    assert {row['group']: row['sum'] for row in rows} == {'苹果': 6, '梨': 1}
    assert 'costs' not in json.dumps(files) and PRIVATE not in json.dumps(files)


def test_damaged_plan_and_result_are_not_submitted_or_exported(local):
    accounts, ws, _ = local
    capsule = _build(accounts)
    plan = ws.capsules / capsule / 'plan.json'
    before = plan.read_bytes()
    plan.write_bytes(before.replace(PRIVATE.encode(), b'changed'))
    _denied('invalid_plan', _call, accounts, 'submit', capsule=capsule, request_id='safe')
    assert not analysis_queue.work_once(accounts)
    plan.write_bytes(before)
    run = _call(accounts, 'submit', capsule=capsule, request_id='safe')['run_id']
    assert analysis_queue.work_once(accounts)
    record = plan.parent / 'runs' / (run + '.json')
    record.write_bytes(record.read_bytes().replace(b'"status":"succeeded"', b'"status":"damaged"'))
    _denied('integrity_error', _call, accounts, 'export', capsule=capsule, run=run)
    _denied('integrity_error', _call, accounts, 'status', run=run)
    summary = _call(accounts, 'list')
    assert summary['jobs'] == [] and summary['unavailable_count'] == 1
    assert PRIVATE not in json.dumps(summary)


@pytest.mark.parametrize('component', ['account', 'graphs', 'capsules', 'capsule', 'runs'])
def test_linked_storage_must_not_publish_or_read_another_accounts_results(local, component):
    accounts, ws, _ = local
    capsule = _build(accounts)
    run = _call(accounts, 'submit', capsule=capsule, request_id='grouped')['run_id']
    assert analysis_queue.work_once(accounts)
    other = Workspace(accounts.data_root, accounts.create('bob')['account'])
    bob_capsule = other.capsules / capsule
    origin = ws.capsules / capsule
    link, target = {'account': (other.base, ws.base), 'graphs': (other.graphs, ws.graphs),
                    'capsules': (other.capsules, ws.capsules), 'capsule': (bob_capsule, origin),
                    'runs': (bob_capsule / 'runs', origin / 'runs')}[component]
    link.parent.mkdir(parents=True, exist_ok=True)
    if component == 'runs':
        (bob_capsule / 'plan.json').write_bytes((origin / 'plan.json').read_bytes())
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        import os
        import subprocess
        if os.name != 'nt':
            raise
        subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(target)], check=True, timeout=10)
    _denied('integrity_error', perform, accounts, 'bob', 'list', {})
    if component in ('account', 'graphs'):
        _denied('integrity_error', perform, accounts, 'bob', 'save', {'graph': json.dumps(_graph())})
    else:
        _denied('integrity_error', perform, accounts, 'bob', 'export', {'capsule': capsule, 'run': run})


def test_validate_result_is_pure_strict_and_bound_to_the_request(local, monkeypatch):
    accounts, _, _ = local
    replies = {}

    def capture(action, **args):
        result = _call(accounts, action, **args)
        replies[action] = (args, result)
        return result

    capture('files', path='11 月')
    selection = capture('inspect', path=PATH)
    graph = _graph()
    graph['nodes'].reverse()
    saved = capture('save', graph=json.dumps(graph))
    built = capture('build', revision=saved['revision'], files={'csv': selection})
    capsule = built['capsule_id']
    cancelled = capture('submit', capsule=capsule, request_id='cancel')['run_id']
    capture('cancel', run=cancelled)
    run = capture('submit', capsule=capsule, request_id='ok')['run_id']
    assert analysis_queue.work_once(accounts)
    capture('status', run=run)
    capture('list')
    capture('export', capsule=capsule, run=run)

    def forbidden(*args, **kwargs):
        pytest.fail('reply checks must be independent of local files and identity')

    monkeypatch.setattr(analysis, '_catalog', forbidden)
    monkeypatch.setattr(analysis_files, '_read', forbidden)
    monkeypatch.setattr(Workspace, '__init__', forbidden)
    monkeypatch.setattr(Accounts, '_peer_account', forbidden)

    def reject(action, result):
        _denied('integrity_error', validate_result, action, replies[action][0], result)

    for action, (args, result) in replies.items():
        assert validate_result(action, args, result) is None
        reject(action, {**result, 'extra': PRIVATE})
        reject(action, {})
        reject(action, [])
        reject(action, None)
    reject('files', {'directories': ['11 月/sub/folder'], 'files': []})
    reject('files', {'directories': ['elsewhere'], 'files': []})
    reject('files', {'directories': [], 'files': [{'path': PATH, 'bytes': True}]})
    reject('files', {'directories': [], 'files': [{'path': PATH, 'bytes': 42, 'content': PRIVATE}]})
    reject('files', {'directories': [], 'files': [{'path': '11 月/data.txt', 'bytes': 4}]})
    reject('inspect', {**selection, 'path': 'different.csv'})
    reject('inspect', {**selection, 'sha256': PRIVATE})
    reject('save', {**saved, 'graph_id': 'other'})
    reject('save', {**saved, 'revision': REVISION})
    reject('build', {**built, 'revision': REVISION})
    reject('build', {**built, 'capsule_id': '../capsule'})
    reject('submit', {**replies['submit'][1], 'capsule_id': CAPSULE})
    reject('status', {**replies['status'][1], 'run_id': cancelled})
    reject('cancel', {**replies['cancel'][1], 'run_id': run})
    reject('cancel', {**replies['cancel'][1], 'state': PRIVATE})
    history = replies['list'][1]
    reject('list', {**history, 'unavailable_count': False})
    for section, change in [('graphs', {'graph': graph}), ('graphs', {'node_count': True}),
                            ('graphs', {'current': 1}), ('graphs', {'name': CSV.decode()}),
                            ('capsules', {'runs': [PRIVATE]}), ('capsules', {'raw_inputs': PRIVATE}),
                            ('jobs', {'steps': []}), ('jobs', {'capsule_id': CAPSULE})]:
        altered = deepcopy(history)
        altered[section][0].update(change)
        reject('list', altered)

    exported = replies['export'][1]
    for key, value in [('run_id', cancelled), ('capsule_id', CAPSULE), ('status', 'failed'),
                       ('result_sha256', REVISION)]:
        reject('export', {**exported, key: value})
    reject('export', {**exported, 'files': {**exported['files'], 'outputs.json': {}}})
    for name in exported['files']:
        for key, value in [('extra', PRIVATE), ('content', PRIVATE), ('bytes', False),
                           ('media_type', 'application/octet-stream'), ('sha256', REVISION)]:
            altered = deepcopy(exported)
            altered['files'][name][key] = value
            reject('export', altered)


def test_an_internally_checksummed_but_non_grouped_export_is_rejected(local):
    accounts, _, _ = local
    capsule = _build(accounts)
    run = _call(accounts, 'submit', capsule=capsule, request_id='one')['run_id']
    assert analysis_queue.work_once(accounts)
    args = {'capsule': capsule, 'run': run}
    result = _call(accounts, 'export', **args)
    for name, content in [
        ('groups.json', json.dumps([{'raw': PRIVATE}])),
        ('groups.json', '[]'),
        ('chart.svg', '<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'),
        ('chart.svg', '<svg xmlns="http://www.w3.org/2000/svg"><text>not grouped</text></svg>'),
        ('report.txt', 'field,value\nprivate,123\n'),
    ]:
        forged = _changed_artifact(result, name, content)
        _denied('integrity_error', validate_result, 'export', args, forged)
