"""Numeric regressions and frozen implementation identity per docs/protocol/operator-library.md."""

import hashlib
import json
from pathlib import Path
import shutil

import pytest

from operon import analysis
from operon.libraries import build_library_wheel, install_library, uninstall_library
from test_analysis_checkpoints import _fail_at, _parent
from test_analysis_queue import failure, stored


HEADER = 'group,value\n'
CANCEL = 'F,9007199254740993\nF,-9007199254740992\n'
MIXED = 'A,1\nA,   \nB,0.000001\nC,0\nC,\nD,1e-400\nE,5e-324\nE,0\n' + CANCEL + 'G,1.0000000000001\n'


@pytest.fixture
def ws(tmp_path):
    return analysis.Workspace(tmp_path / 'data', {'username': 'alice', 'created_at': 'test'})


@pytest.mark.parametrize('rows,expected', [
    (CANCEL, 1.0), ('F,-9007199254740992\nF,9007199254740993\n', 1.0),
    ('F,0e-999999999\nF,-0\n', 0.0), ('F,-5e-324\n', -5e-324),
    ('F,0.1\nF,0.2\nF,-0.3\n', 0.0),
    ('F,1e308\nF,1e308\nF,-1e308\n', 1e308),
    ('F,1e308\nF,0.125\nF,-1e308\n', 0.125),
    ('F,1.0000000000000000000000000000000000000001\nF,-1\n', 1e-40),
    ('F,5e-324\n', 5e-324),
])
def test_group_sum_before_float_conversion(ws, rows, expected, record_property):
    run = ws.group(HEADER + rows, 'group', 'value')
    count = len(rows.splitlines())
    groups = [dict(group='F', count=count, sum=expected, mean=expected / count)]
    record_property('numeric', json.dumps(dict(csv=HEADER + rows, expected=groups, record=run, acceptance=False)))
    assert run['result']['groups'] == run['steps'][0]['outputs']['groups'] == groups
    assert [s['operator']['version'] for s in run['steps']] == ['1.0.1', '1.0.0', '1.0.0']
    files = ws.export(run['capsule_id'], run['run_id'])['files']
    assert json.loads(files['groups.json']['content']) == groups


@pytest.mark.parametrize('rows,message', [
    (MIXED, 'line 7'), ('D,1e-400\n', 'line 2'), ('D,-1e-400\n', 'line 2'),
    ('D,1e-308\nD,-9.999999999999999e-309\n', 'sum'), ('D,1__2\n', 'line 2'),
    ('E,5e-324\nE,0\n', 'mean'), ('E,-5e-324\nE,0\n', 'mean'),
    ('F,1e308\nF,1e308\n', 'sum'), ('F,1e-9999999999999999999999\n', 'line 2'),
])
def test_unrepresentable_group_stops_before_chart_and_report(ws, rows, message, record_property, monkeypatch):
    calls = _fail_at(monkeypatch, 100)
    error = failure('step_failed', ws.group, HEADER + rows, 'group', 'value', 'invalid')
    assert failure('step_failed', ws.group, HEADER + rows, 'group', 'value', 'invalid').details == error.details
    assert calls == ['table.group']
    ids = error.details['capsule_id'], error.details['run_id']
    record = stored(ws, *ids)
    record_property('numeric_failure', json.dumps(dict(csv=HEADER + rows, record=record, acceptance=False)))
    assert record['status'] == 'failed' and message in record['error']['message']
    step, = record['steps']
    assert step['id'] == 'grouped' and step['status'] == 'failed'
    assert 'outputs' not in step and 'result' not in record and not any((ws.base / 'cache').iterdir())
    assert failure('step_failed', ws.export, *ids).details == error.details


def test_upgrade_leaves_old_revision_and_frozen_replay_intact(ws, tmp_path, monkeypatch, record_property):
    legacy = tmp_path / 'tables'
    shutil.copytree(analysis.TABLES, legacy, ignore=shutil.ignore_patterns('table.group'))
    shutil.copytree(Path(__file__).parent / 'fixtures/table_group_1_0_0', legacy / 'table.group')
    args = HEADER + CANCEL, 'group', 'value'
    with monkeypatch.context() as patch:
        patch.setattr(analysis, 'TABLES', legacy)
        original = ws.group(*args, 'original')
        capsule = original['capsule_id']
        saved = ws.show(original['revision'])
        assert saved['graph'] == analysis.discover()['example']['graph']
        assert original['steps'][0]['operator']['version'] == '1.0.0'
        assert original['result']['groups'] == [dict(group='F', count=2, sum=0.0, mean=0.0)]
        parent = _parent(ws, capsule, patch)
    plan = ws.capsules / capsule / 'plan.json'
    snapshots = {p: p.read_bytes() for p in [plan, *(plan.parent / 'runs').glob('*.json')]}
    assert len(snapshots) == 3
    fresh = ws.group(*args, 'updated')
    assert fresh['result']['groups'] == [dict(group='F', count=2, sum=1.0, mean=0.5)]
    assert fresh['steps'][0]['operator']['version'] == '1.0.1'
    assert all(original[k] != fresh[k] for k in ('revision', 'capsule_id', 'run_id'))
    assert ws.show(original['revision']) == saved
    failure('build_failed', ws.build, original['revision'], json.dumps({'csv': args[0]}))
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('unexpected library lookup'))
    calls = _fail_at(monkeypatch, 100)
    assert ws.group(*args, 'original') == original and not calls
    assert ws._current_revision('grouped_csv') == fresh['revision']
    resumed = ws.run(capsule, 'resume', resume_from=parent)
    assert resumed['reused_steps'] == 1 and resumed['resume_from'] == parent
    assert calls == ['chart.bar', 'report.summary']
    full = ws.run(capsule, 'full')
    assert calls[2:] == ['table.group', 'chart.bar', 'report.summary']
    assert len({parent, original['run_id'], resumed['run_id'], full['run_id']}) == 4
    assert original['steps'] == resumed['steps'] == full['steps']
    assert original['result'] == resumed['result'] == full['result']
    assert ws.export(capsule, full['run_id'])['files'] == ws.export(capsule, original['run_id'])['files']
    assert all(p.read_bytes() == data for p, data in snapshots.items())
    record_property('upgrade', json.dumps(dict(csv=args[0], original=original, fresh=fresh, full=full,
                    parent=stored(ws, capsule, parent), resume=resumed, calls=calls, acceptance=False,
                    original_plan_sha256=hashlib.sha256(snapshots[plan]).hexdigest())))


LEGACY = Path(__file__).parent / 'fixtures/table_group_1_0_0'


def _install_group(data, folder, release, *, changed=False):
    root = data.parent / ('source-' + release)
    (root / 'operators').mkdir(parents=True)
    meta = json.loads((folder / 'operator.json').read_bytes())
    source = (folder / 'operator.py').read_bytes() + (b'\n# changed\n' if changed else b'')
    (root / 'operators/group.py').write_bytes(source)
    manifest = dict(library=dict(name='table', version=release),
                    operators=[dict(meta, title='Group', entry='operators.group:run')])
    (root / 'library.json').write_bytes(json.dumps(manifest).encode())
    install_library(data, build_library_wheel(root))


def _tables(tmp_path, monkeypatch, folder):
    path = shutil.copytree(analysis.TABLES, tmp_path / 'standalone', ignore=shutil.ignore_patterns('table.group'))
    if folder:
        shutil.copytree(folder, path / 'table.group')
    monkeypatch.setattr(analysis, 'TABLES', path)
    return path


@pytest.mark.parametrize('standalone', ['1.0.0', '1.0.1'])
def test_freeze_both_group_versions_from_different_libraries(ws, tmp_path, monkeypatch, record_property, standalone):
    dirs = {'1.0.0': LEGACY, '1.0.1': analysis.TABLES / 'table.group'}
    other, = set(dirs) - {standalone}
    _install_group(ws.data, dirs[other], '7.0.0')
    _tables(tmp_path, monkeypatch, dirs[standalone])
    catalog = analysis.discover(data=ws.data)
    assert catalog['table_implementations']['table.group'] == standalone
    plan = ws.asset_plan({'username': 'alice'}, names=['table.group'])
    assert plan['source']['implementations'] == {'table.group': standalone}
    region = analysis.discover(data=ws.data, name='table.m49_region', version='1.0.0')
    for found in (catalog, region):
        op, = [n['operator'] for n in found['example']['graph']['nodes'] if n['operator']['name'] == 'table.group']
        assert op['version'] == '1.0.1'
    quick = ws.group(HEADER + CANCEL, 'group', 'value')
    assert quick['result']['groups'] == [dict(group='F', count=2, sum=1.0, mean=0.5)]
    nodes = []
    for key, version in [('old', '1.0.0'), ('new', '1.0.1')]:
        exact = analysis.discover(data=ws.data, name='table.group', version=version)
        node = exact['example']['graph']['nodes'][0]
        assert node['operator'] == {'name': 'table.group', 'version': version}
        nodes.append(dict(node, id=key))
    graph = dict(graph_id='comparison', inputs={'csv': {'type': 'text', 'file': 'data.csv'}},
                 nodes=nodes, outputs={n['id']: n['id'] + '.groups' for n in nodes})
    saved = ws.save(json.dumps(graph))
    cap = ws.build(saved['revision'], json.dumps({'csv': HEADER + CANCEL}))['capsule_id']
    uninstall_library(ws.data, 'table', '7.0.0')
    monkeypatch.setattr(analysis, 'TABLES', tmp_path / 'absent')
    assert not analysis.discover(data=ws.data)['operators']
    versions = ws.asset_plan({'username': 'alice'}, capsule=cap)['source']['implementations']
    assert versions == {'table.group@' + v: v for v in dirs}
    run = ws.run(cap)
    assert run['result'] == {'old': [dict(group='F', count=2, sum=0.0, mean=0.0)], 'new': quick['result']['groups']}
    record_property('coexistence', json.dumps(dict(standalone=standalone, implementations=versions, graph=saved,
                    csv=HEADER + CANCEL, quick=quick, record=run, acceptance=False)))


@pytest.mark.parametrize('case,code', [('conflict', 'operator_ambiguous'), ('unsupported', 'invalid_plan'),
                                       ('damaged', 'library_invalid')])
def test_quick_never_downgrades_or_publishes_on_current_failure(ws, tmp_path, monkeypatch, record_property, case, code):
    current = analysis.TABLES / 'table.group'
    _install_group(ws.data, LEGACY, '6.0.0')
    standalone = _tables(tmp_path, monkeypatch, None if case == 'unsupported' else current)
    if case == 'damaged':
        (standalone / 'table.group/operator.py').write_bytes(b'# damaged\n')
    else:
        _install_group(ws.data, current, '7.0.0', changed=True)
    report = analysis.discover(data=ws.data)
    assert report['example'] is None
    error = failure(code, ws.group, HEADER + CANCEL, 'group', 'value')
    assert not ws.graphs.exists() and not ws.capsules.exists()
    exact = analysis.discover(data=ws.data, name='table.group', version='1.0.0')
    saved = ws.save(json.dumps(exact['example']['graph']))
    cap = ws.build(saved['revision'], json.dumps({'csv': HEADER + CANCEL}))['capsule_id']
    explicit = ws.run(cap)
    assert explicit['steps'][0]['operator']['version'] == '1.0.0'
    assert explicit['result']['groups'] == [dict(group='F', count=2, sum=0.0, mean=0.0)]
    record_property('no_downgrade', json.dumps(dict(case=case, code=error.code, explicit=explicit,
                    csv=HEADER + CANCEL, acceptance=False)))


def test_quick_rechecks_approval_before_freezing(ws, tmp_path, monkeypatch, record_property):
    current = analysis.TABLES / 'table.group'
    _tables(tmp_path, monkeypatch, LEGACY)
    _install_group(ws.data, current, '7.0.0')
    save = ws.save
    saved = []

    def replace_after_save(*args, **kwargs):
        result = save(*args, **kwargs)
        saved.append(result)
        uninstall_library(ws.data, 'table', '7.0.0')
        _install_group(ws.data, current, '8.0.0', changed=True)
        return result

    monkeypatch.setattr(ws, 'save', replace_after_save)
    error = failure('invalid_plan', ws.group, HEADER + CANCEL, 'group', 'value')
    revision, = saved
    assert revision['graph']['nodes'][0]['operator'] == {'name': 'table.group', 'version': '1.0.1'}
    assert ws.show(revision['revision']) == revision and not ws.capsules.exists()
    record_property('changed_before_freeze', json.dumps(dict(graph=revision, code=error.code, acceptance=False)))


def test_old_conflict_does_not_hide_current_table_plan(ws):
    _install_group(ws.data, LEGACY, '6.0.0')
    _install_group(ws.data, LEGACY, '7.0.0', changed=True)
    failure('operator_ambiguous', lambda: analysis.discover(name='table.group', version='1.0.0', data=ws.data))
    plan = ws.asset_plan({'username': 'alice'}, names=['table.group'])
    assert plan['source']['implementations'] == {'table.group': '1.0.1'}
    assert ws.group(HEADER + CANCEL, 'group', 'value')['result']['groups'][0]['sum'] == 1.0
