"""Keep healthy saved work discoverable without executing it. See docs/protocol/capsule-run.md."""

import json

import pytest

from operonsi import analysis
from operonsi.analysis_queue import LocalQueue
from operonsi.accounts import Accounts
from operonsi.capsules import exchange
from operonsi.workspace_actions import perform, validate_result
from runtime_assets import install
from test_analysis_queue import failure, snapshot
from test_analysis_surfaces import analysts
from test_analysis_sync_recovery import directory_link


COLUMNS = {'group': '店', 'value': '金额'}
PRIVATE = 'private-invalid-9071'


def _group(ws, text, group, value, *, base_revision=None):
    graph = analysis._group_graph(group, value)
    revision = ws.save(json.dumps(graph), base_revision=base_revision, _keep_current=True)['revision']
    capsule = ws.build(revision, json.dumps({'csv': text}))['capsule_id']
    return ws.run(capsule)


def _prepare(ws):
    install(ws.data)
    first, second = [_group(ws, f'店,金额\n{label},{number}', **COLUMNS)
                     for number, label in enumerate(('甲', '乙'), 1)]
    # Quick analyses share a graph ID and preserve its first current revision.
    other = _group(ws, '月份,数量\n六月,6', '月份', '数量', base_revision=first['revision'])
    assert [g['revision'] for g in ws.list()['graphs'] if g['current']] == [first['revision']]
    old = ws.show(first['revision'])['graph']
    newer = ws.save(json.dumps({**old, 'name': '再编辑'}), base_revision=first['revision'])
    return first, second, newer, other


def _match(row):
    return {k: row[k] for k in ('capsule_id', 'revision', 'run_id', 'status')}


def _damage(ws, row, newer, item):
    directory = ws.capsules / row['capsule_id']
    paths = {
        'plan': directory / 'plan.json',
        'missing': directory / 'plan.json',
        'run': directory / 'runs' / (row['run_id'] + '.json'),
        'revision': ws.graphs / (row['revision'] + '.json'),
        'current': ws.graphs / (newer['revision'] + '.json'),
        'pointer': ws.graphs / 'current' / analysis._digest(newer['graph']['graph_id']),
    }
    target = paths[item]
    if item == 'missing':
        target.unlink()
    else:
        target.write_bytes(analysis._encode({'unverified': PRIVATE}))
    return target


@pytest.mark.parametrize('defect', ['plan', 'missing', 'run', 'revision', 'current', 'pointer'])
def test_history_survives_individual_damage_without_auto_repair_or_replay(tmp_path, monkeypatch, defect):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    first, second, newer, other = _prepare(ws)
    healthy = ws.export(second['capsule_id'], second['run_id'])
    damaged = _damage(ws, first, newer, defect)
    before = snapshot(ws.base)

    def forbidden(*args, **kwargs):
        pytest.fail('history must not publish, repair, execute or consult a library')

    monkeypatch.setattr(analysis, '_create', forbidden)
    monkeypatch.setattr(analysis, '_catalog', forbidden)
    monkeypatch.setattr(analysis.interpreter, 'execute', forbidden)
    history = ws.list()
    by_columns = ws.list(**COLUMNS)
    assert PRIVATE not in json.dumps([history, by_columns]) and str(tmp_path) not in str([history, by_columns])
    assert history.get('unavailable_count', 0) == (0 if defect == 'run' else 1)
    assert {r['capsule_id'] for r in history['capsules']} == (
        {second['capsule_id'], other['capsule_id']} |
        (set() if defect in ('plan', 'missing') else {first['capsule_id']}))
    assert len(history['graphs']) == (2 if defect in ('current', 'revision') else 3)
    latest = [g['revision'] for g in history['graphs'] if g['current']]
    if defect in ('pointer', 'current'):
        assert not latest
    else:
        assert latest == [newer['revision']]
    assert ws.export(second['capsule_id'], second['run_id']) == healthy
    folder = ws.capsules / second['capsule_id']
    downloads = ws.export_capsule(second['capsule_id'], second['run_id'])['files']
    assert set(downloads) == {exchange.NAME, 'record.json'}
    assert downloads[exchange.NAME] == exchange.attachment((folder / 'plan.json').read_bytes())
    assert downloads['record.json']['content'].encode() == (folder / 'runs' / (second['run_id'] + '.json')).read_bytes()
    if defect in ('plan', 'missing', 'run'):
        assert by_columns == {**COLUMNS, 'matches': [_match(second)], 'unavailable_count': 1}
        for export in (ws.export, ws.export_capsule):
            failure({'missing': 'not_found', 'plan': 'invalid_plan', 'run': 'integrity_error'}[defect],
                    export, first['capsule_id'], first['run_id'])
        if defect == 'run':
            assert set(ws.export_capsule(first['capsule_id'])['files']) == {exchange.NAME}
    else:
        assert by_columns == {**COLUMNS, 'matches': sorted([_match(first), _match(second)], key=lambda r: r['capsule_id'])}
    unrelated = ws.list(group='月份', value='数量')
    assert unrelated['matches'] == [_match(other)]
    assert unrelated.get('unavailable_count', 0) == int(defect in ('plan', 'missing'))
    assert snapshot(ws.base) == before
    if defect == 'missing':
        assert not damaged.exists()


def test_multiple_bad_items_are_counted_without_exposing_other_accounts(analysts, monkeypatch):
    alice, bob = analysts
    accounts = Accounts(alice.root / 'data', alice.root / 'secrets')
    ws = analysis.Workspace(accounts.data_root, accounts._peer_account('alice'))
    first, second, newer, _ = _prepare(ws)
    _damage(ws, first, newer, 'plan')
    _damage(ws, first, newer, 'revision')
    _damage(ws, second, newer, 'run')
    before = snapshot(ws.base)
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('unexpected library read'))
    for surface in (alice.cli, alice.http, alice.mcp):
        history = surface('list')
        assert history['unavailable_count'] == 2
        assert len(history['capsules']) == 2 and len(history['graphs']) == 2
        assert surface('list', **COLUMNS) == {**COLUMNS, 'matches': [], 'unavailable_count': 2}
        assert PRIVATE not in str(history)
        surface('export', capsule=second['capsule_id'], run=second['run_id'], error='integrity_error')
    for surface in (bob.cli, bob.http, bob.mcp):
        assert surface('list') == {'graphs': [], 'capsules': []}
        assert surface('list', **COLUMNS) == {**COLUMNS, 'matches': []}
    assert before == snapshot(ws.base)


def test_ssh_history_adds_unverified_saves_and_jobs_without_hiding_other_runs(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    queue = LocalQueue(accounts, accounts.create('alice')['account'])
    ws = queue.workspace
    first, second, newer, _ = _prepare(ws)
    queued = queue.submit(second['capsule_id'], 'keep')
    rejected = queue.submit(second['capsule_id'], 'broken')
    index = queue.base / 'queue' / (rejected['run_id'] + '.json')
    index.write_bytes(b'{')
    _damage(ws, first, newer, 'plan')
    _damage(ws, first, newer, 'revision')
    before = snapshot(ws.base)
    history = perform(accounts, 'alice', 'list', {})
    assert history == {**ws.list(), 'jobs': [queued], 'unavailable_count': 3}
    assert PRIVATE not in str(history) and rejected['run_id'] not in str(history)
    validate_result('list', {}, history)
    local = ws.export(second['capsule_id'], second['run_id'])
    assert local['groups_source'] == 'grouped.groups' and local['files'].keys() == {'chart.svg', 'report.txt'}
    groups = second['steps'][0]['outputs']['groups']
    remote = perform(accounts, 'alice', 'export', {'capsule': second['capsule_id'], 'run': second['run_id']})
    assert remote == dict(local, group_log={'groups': groups, 'sha256': analysis._digest(groups)})
    assert snapshot(ws.base) == before


@pytest.mark.parametrize('bad', ['missing', 'wrong_target', 'no_file', 'bad_document'])
def test_missing_or_invalid_current_revision_never_promotes_an_older_save(tmp_path, bad):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    _, _, newer, _ = _prepare(ws)
    graph = {**newer['graph'], 'graph_id': 'another'}
    valid = ws.save(json.dumps(graph))
    pointer = ws.graphs / 'current' / analysis._digest(newer['graph']['graph_id'])
    if bad == 'missing':
        pointer.unlink()
    elif bad == 'wrong_target':
        pointer.write_bytes(analysis._encode({'graph_id': newer['graph']['graph_id'], 'revision': valid['revision']}))
    elif bad == 'no_file':
        (ws.graphs / (newer['revision'] + '.json')).unlink()
    else:
        pointer.write_bytes(b'[]')
    before = snapshot(ws.base)
    result = ws.list()
    assert [g['revision'] for g in result['graphs'] if g['current']] == [valid['revision']]
    assert result['unavailable_count'] == 1
    assert snapshot(ws.base) == before


@pytest.mark.parametrize('bad', ['graphs', 'current', 'capsules', 'capsule', 'runs', 'account'])
def test_linked_storage_never_opens_a_foreign_history(tmp_path, monkeypatch, bad):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    first, second, newer, _ = _prepare(ws)
    cap = ws.capsules / first['capsule_id']
    directory = {'graphs': ws.graphs, 'current': ws.graphs / 'current', 'capsules': ws.capsules,
                 'capsule': cap, 'runs': cap / 'runs', 'account': ws.base}[bad]
    foreign = tmp_path / 'other'
    directory.rename(foreign)
    before = snapshot(foreign)
    directory_link(directory, foreign)
    read = analysis._read

    def guarded(path):
        assert directory not in path.parents
        return read(path)

    monkeypatch.setattr(analysis, '_read', guarded)
    if bad in ('graphs', 'capsules', 'account'):
        failure('integrity_error', ws.list)
    else:
        assert ws.list()['unavailable_count'] == 1
    if bad in ('graphs', 'current', 'account'):
        failure('integrity_error', ws.save, json.dumps(newer['graph']))
        if bad != 'current':
            failure('integrity_error', ws.show, first['revision'])
    if bad in ('capsule', 'capsules', 'runs', 'account'):
        failure('integrity_error', ws.export, first['capsule_id'], first['run_id'])
        failure('integrity_error', ws.result, first['capsule_id'], first['run_id'])
        if bad in ('capsules', 'account'):
            with pytest.raises(analysis.AnalysisError, match='Unexpected entry'):
                ws.list(**COLUMNS)
        else:
            assert ws.list(**COLUMNS) == {**COLUMNS, 'matches': [_match(second)], 'unavailable_count': 1}
    else:
        assert len(ws.list(**COLUMNS)['matches']) == 2
    assert snapshot(foreign) == before


@pytest.mark.parametrize('kind', ['truncated', 'directory', 'unreadable', 'other_record'])
def test_one_invalid_run_preserves_verified_siblings_and_inventory_never_opens_runs(tmp_path, monkeypatch, kind):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    install(ws.data)
    first = _group(ws, '店,金额\n甲,1', **COLUMNS)
    other = ws.run(first['capsule_id'])
    folder = ws.capsules / first['capsule_id'] / 'runs'
    path = folder / (first['run_id'] + '.json')
    if kind == 'truncated':
        path.write_bytes(b'{"record":')
    elif kind == 'directory':
        path.unlink()
        path.mkdir()
    elif kind == 'other_record':
        path.write_bytes((folder / (other['run_id'] + '.json')).read_bytes())
    before = snapshot(ws.base)
    read = analysis._read
    opened = []

    def guarded(file):
        if folder == file.parent:
            opened.append(file)
        if file == path and kind == 'unreadable':
            raise PermissionError(PRIVATE)
        return read(file)

    monkeypatch.setattr(analysis, '_read', guarded)
    inventory = ws.list()
    ids = [other['run_id']] if kind == 'directory' else sorted([first['run_id'], other['run_id']])
    assert inventory['capsules'][0]['runs'] == ids and not opened
    assert inventory.get('unavailable_count', 0) == int(kind == 'directory')
    assert ws.list(**COLUMNS) == {**COLUMNS, 'matches': [_match(other)], 'unavailable_count': 1}
    assert len(opened) == 2 and path in opened
    assert snapshot(ws.base) == before
