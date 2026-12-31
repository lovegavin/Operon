"""Numeric regressions and frozen implementation identity per docs/protocol/operator-library.md."""

from decimal import Decimal, localcontext
import hashlib
import json
from pathlib import Path
import shutil
import sys
from xml.etree import ElementTree

import pytest

from operonsi import analysis
from operonsi.libraries import build_library_wheel, install_library, uninstall_library
from library_fixtures import measure_reader
from runtime_assets import install
from operonsi.assets.local_files import _entry
from test_analysis_checkpoints import _fail_at, _parent
from test_analysis_queue import failure, stored


MAX = int(sys.float_info.max)
TINY = 2.0**-1074
HEADER = 'group,value\n'
CANCEL = 'F,9007199254740993\nF,-9007199254740992\n'
MIXED = 'A,1\nA,   \nB,0.000001\nC,0\nC,\nD,1e-400\nE,4e-324\nE,0\n' + CANCEL + 'G,1.0000000000001\n'


@pytest.fixture
def ws(tmp_path):
    install(tmp_path / "data")
    return analysis.Workspace(tmp_path / 'data', {'username': 'alice', 'created_at': 'test'})


@pytest.mark.parametrize('rows,expected', [
    (CANCEL, 1.0), ('F,-9007199254740992\nF,9007199254740993\n', 1.0),
    ('F,0e-999999999\nF,-0\n', 0.0), ('F,-5e-324\n', -5e-324),
    ('F,0.1\nF,0.2\nF,-0.3\n', 0.0),
    ('F,1e308\nF,1e308\nF,-1e308\n', 10**308),
    ('F,1e308\nF,0.125\nF,-1e308\n', 0.125),
    ('F,1.0000000000000000000000000000000000000001\nF,-1\n', 1e-40),
    ('F,5e-324\n', 5e-324),
])
def test_group_sum_before_float_conversion(ws, rows, expected, record_property):
    run = ws.group(HEADER + rows, 'group', 'value')
    count = len(rows.splitlines())
    groups = [dict(group='F', count=count, sum=expected, mean=expected / count)]
    record_property('numeric', json.dumps(dict(csv=HEADER + rows, expected=groups, record=run, acceptance=False)))
    assert set(run['result']) == {'chart', 'report'} and run['steps'][0]['outputs']['groups'] == groups
    assert [s['operator'] for s in run['steps']] == [
        dict(_group_ref(), operator_id=name) for name in ('table.group', 'chart.bar', 'report.summary')]
    files = ws.export(run['capsule_id'], run['run_id'])['files']
    assert set(files) == {'chart.svg', 'report.txt'}
    assert ws.result(run['capsule_id'], run['run_id'])['steps'][0]['outputs']['groups'] == groups


@pytest.mark.parametrize('rows,message', [
    (MIXED, 'line 7'), ('D,1e-400\n', 'line 2'), ('D,-1e-400\n', 'line 2'),
    ('D,1e-308\nD,-9.999999999999999e-309\n', 'sum'), ('D,1__2\n', 'line 2'),
    ('E,4e-324\nE,0\n', 'mean'), ('E,-4e-324\nE,0\n', 'mean'),
    ('F,1.7976931348623158e308\n', 'sum'), (f'F,{MAX}\nF,1\n', 'sum'),
    (f'F,-{MAX}\nF,-1\n', 'sum'), (f'F,{MAX}.5\n', 'sum'),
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


@pytest.mark.parametrize('values,total,mean', [
    (['5e-324', '0'], TINY, TINY), (['-5e-324', '0'], -TINY, -TINY),
    (['0.1'] * 3, 0.3, 0.1), (['-0.1'] * 3, -0.3, -0.1),
    ([str(2**53), str(2**53 + 2)], 2**54 + 2, 2**53 + 1),
    ([str(2**53), str(2**53 + 1)], 2**54 + 1, float(2**53)),
    ([str(2**52), str(2**52 + 2)], 2**53 + 2, float(2**52 + 1)),
    ([str(MAX), '1', str(-MAX)], 1.0, 1 / 3),
    ([str(MAX), '0', '0'], MAX, MAX / 3),
    ([str(MAX - 2**969) + '.5'] + ['0'] * 22, float(MAX), (2 * (MAX - 2**969) + 1) / 46),
])
def test_independently_rounded_group_results_export(ws, values, total, mean, record_property):
    csv = HEADER + ''.join(f'F,{x}\n' for x in values)
    run = ws.group(csv, 'group', 'value')
    files = ws.export(run['capsule_id'], run['run_id'])['files']
    assert set(files) == {'chart.svg', 'report.txt'}
    expected = [dict(group='F', count=len(values), sum=total, mean=mean)]
    # JSON distinguishes a preserved integer from an equal rounded float.
    assert json.dumps(ws.result(run['capsule_id'], run['run_id'])['steps'][0]['outputs']['groups'], sort_keys=True) == json.dumps(expected, sort_keys=True)
    record_property('rounded_groups', json.dumps(dict(csv=csv, expected=expected, record=run, acceptance=False)))


@pytest.mark.parametrize('sign', [-1, 1])
def test_group_rounding_intervals_respect_subnormal_ties(ws, sign):
    with localcontext() as context:
        context.prec = 1200
        value = Decimal.from_float(sign * TINY) * Decimal('4.5')
    # Exactly 4.5 units rounds to 4 while the mean of 1.5 units rounds to 2.
    run = ws.group(HEADER + f'F,{value}\nF,0\nF,0\n', 'group', 'value')
    files = ws.export(run['capsule_id'], run['run_id'])['files']
    assert set(files) == {'chart.svg', 'report.txt'}
    assert ws.result(run['capsule_id'], run['run_id'])['steps'][0]['outputs']['groups'] == [
        dict(group='F', count=3, sum=4 * sign * TINY, mean=2 * sign * TINY)]
    # A proposed sum and mean of 1 unit each would require both ties to round to odd.
    assert not analysis._rounded_groups_agree(sign * TINY, 3, sign * TINY)


@pytest.mark.parametrize('total,count,mean', [
    (0.3, 3, 0.10000000000000003), (0.0, 2, TINY), (TINY, 2, 0.0),
    (2**54 + 2, 2, float(2**53)), (2**54 + 2, 2, 2**53),
    (2**54 + 1, 2, 2**53 + 1), (2**54 + 1, 2, float(2**53 + 2)),
    (MAX + 1, 1, MAX + 1), (float('inf'), 1, float('inf')),
])
def test_impossible_group_pairs_fail_export_validation(total, count, mean):
    assert not analysis._valid_groups([dict(group='F', count=count, sum=total, mean=mean)])


def test_group_keys_and_integer_captions_survive_all_exports(ws, record_property):
    values = {'A': 2**53 - 1, ' A': 2**53, 'A ': 2**53 + 1, ' A ': -(2**53 + 1),
              'A B': 2**60, 'A  B': 2**60 + 1, '001': -MAX, '1': MAX,
              '9007199254740992': 1, '9007199254740993': 2}
    csv = HEADER + ''.join(f'"{name}",{value}\n' for name, value in values.items())
    run = ws.group(csv, 'group', 'value')
    files = ws.export(run['capsule_id'], run['run_id'])['files']
    assert set(files) == {'chart.svg', 'report.txt'}
    groups = ws.result(run['capsule_id'], run['run_id'])['steps'][0]['outputs']['groups']
    assert [row['group'] for row in groups] == sorted(values)
    report = files['report.txt']['content']
    chart = ElementTree.fromstring(files['chart.svg']['content'])
    ns = '{http://www.w3.org/2000/svg}'
    captions = {}
    for group, bar in zip(groups, chart.findall(ns + 'g'), strict=True):
        key = group['group']
        value = values[key]
        assert group == dict(group=key, count=1, sum=value, mean=value)
        assert f'"{key}"：有效值 1 个，合计 {value}，均值 {value}。' in report
        label, caption = bar.findall(ns + 'text')
        captions[key] = label.text
        assert caption.text == str(value)
        assert int(caption.get('x')) + 9 * len(caption.text) < int(chart.get('width'))
        assert bar.findtext(ns + 'title') == f'{key}: {value}'
    assert len(set(' '.join(s.split()) for s in captions.values())) == len(values)
    assert captions['001'] == '001' and captions['1'] == '1'
    record_property('keys_and_captions', json.dumps(dict(csv=csv, record=run, acceptance=False)))


def _group_ref(library='tables', release='1.4.2'):
    return {'library_id': library, 'library_version': release, 'operator_id': 'table.group'}


def _install_group(ws, ref, *, legacy=False, approve=None):
    # Only this test pins the earlier arithmetic implementation under a new library identity.
    folder = Path(__file__).parent / 'fixtures/table_group_1_0_0' if legacy else analysis.TABLES / 'table.group'
    source = (folder / 'operator.py').read_bytes()
    if legacy:
        assert hashlib.sha256(source).hexdigest() == '4505ce1e90e7f130a75d2e6cd459ea96497670fca924cbb8e9c25d8c732367b3'
        # Exercise the prior arithmetic under an isolated test binding with current Form ports.
        source = source.replace(b"    return {'groups': groups}", b"""    return {'groups': groups, 'form': {
        'dims': ['sample', 'feature'], 'info': {'missing_code': None}, 'axis_info': {},
        'labels': {'sample': {r['group']: i for i, r in enumerate(groups)},
                   'feature': {'count': 0, 'sum': 1, 'mean': 2}},
        'data': [[r[k] for k in ('count', 'sum', 'mean')] for r in groups]}}""")
    meta = json.loads((analysis.TABLES / 'table.group/operator.json').read_bytes())
    fields = {k: v for k, v in meta.items() if k not in ref}
    root = ws.data.parent / (ref['library_id'] + '-' + ref['library_version'])
    (root / 'operators').mkdir(parents=True)
    (root / 'operators/group.py').write_bytes(source)
    manifest = dict(library=dict(name=ref['library_id'], version=ref['library_version']),
                    operators=[dict(fields, id='table.group', title='Group', entry='operators.group:run')])
    (root / 'library.json').write_bytes(json.dumps(manifest).encode())
    from sales_library import _write
    target = measure_reader(root, 'operators/group.py', manifest['library'], manifest['operators'][0])
    _write(target / 'asset-plan.json', {'type': 'operator', 'operator': 'table.group'},
           [_entry(asset, asset['mount']) for asset in meta['assets']])
    install_library(ws.data, build_library_wheel(root))
    if approve is not None:
        assert legacy
        digest = hashlib.sha256(source).hexdigest()
        approve.setitem(analysis.interpreter._APPROVED, analysis._identity(ref),
                        (analysis._digest({**fields, **ref}), digest))


def test_upgrade_leaves_old_revision_and_frozen_replay_intact(ws, monkeypatch, record_property):
    args = HEADER + CANCEL, 'group', 'value'
    old = _group_ref(release='1.0.1')
    _install_group(ws, old, legacy=True, approve=monkeypatch)
    graph = analysis._group_graph(*args[1:])
    graph['nodes'][0]['operator'] = old
    saved = ws.save(json.dumps(graph))
    capsule = ws.build(saved['revision'], json.dumps({'csv': args[0]}))['capsule_id']
    original = ws.run(capsule, 'original')
    assert original['steps'][0]['operator'] == old
    assert original['steps'][0]['outputs']['groups'] == [dict(group='F', count=2, sum=0.0, mean=0.0)]
    parent = _parent(ws, capsule, monkeypatch)
    uninstall_library(ws.data, 'tables', '1.0.1')
    plan = ws.capsules / capsule / 'plan.json'
    snapshots = {p: p.read_bytes() for p in [plan, *(plan.parent / 'runs').glob('*.json')]}
    assert len(snapshots) == 3
    fresh = ws.group(*args, 'updated')
    assert fresh['steps'][0]['outputs']['groups'] == [dict(group='F', count=2, sum=1.0, mean=0.5)]
    assert fresh['steps'][0]['operator'] == _group_ref()
    assert all(original[k] != fresh[k] for k in ('revision', 'capsule_id', 'run_id'))
    assert ws.show(original['revision']) == saved
    failure('build_failed', ws.build, original['revision'], json.dumps({'csv': args[0]}))
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('unexpected library lookup'))
    calls = _fail_at(monkeypatch, 100)
    assert ws.run(capsule, 'original') == original and not calls
    assert ws._current_revision('grouped_csv') == saved['revision']
    assert ws.show(fresh['revision'])['graph']['nodes'][0]['operator'] == _group_ref()
    resumed = ws.run(capsule, 'resume', resume_from=parent)
    assert resumed['reused_steps'] == 1 and resumed['resume_from'] == parent
    assert calls == ['chart.bar', 'report.summary']
    full = ws.run(capsule, 'full')
    assert calls[2:] == ['table.group', 'chart.bar', 'report.summary']
    assert len({parent, original['run_id'], resumed['run_id'], full['run_id']}) == 4
    assert original['steps'] == resumed['steps'] == full['steps']
    assert original['result'] == resumed['result'] == full['result']
    assert ws.export(capsule, full['run_id'], format='json')['files'] == ws.export(capsule, original['run_id'], format='json')['files']
    assert all(p.read_bytes() == data for p, data in snapshots.items())
    record_property('upgrade', json.dumps(dict(csv=args[0], original=original, fresh=fresh, full=full,
                    parent=stored(ws, capsule, parent), resume=resumed, calls=calls, acceptance=False,
                    original_plan_sha256=hashlib.sha256(snapshots[plan]).hexdigest())))


@pytest.mark.parametrize('other', [_group_ref('external'), _group_ref(release='7.0.0')])
def test_freeze_explicit_implementations_of_same_id(ws, tmp_path, monkeypatch, record_property, other):
    _install_group(ws, other, legacy=True, approve=monkeypatch)
    catalog = analysis.discover(data=ws.data, operator_id='table.group')
    assert len(catalog['operators']) == 2
    assert not catalog.get('ambiguous_operators')
    assert catalog['example']['graph']['nodes'][0]['operator'] == _group_ref()
    quick = ws.group(HEADER + CANCEL, 'group', 'value')
    assert quick['steps'][0]['outputs']['groups'] == [dict(group='F', count=2, sum=1.0, mean=0.5)]
    nodes = []
    for name, ref in [('old', other), ('new', _group_ref())]:
        exact = analysis.discover(data=ws.data, **ref)
        op, = exact['operators']
        assert {k: op[k] for k in ref} == ref
        nodes.append(dict(analysis._group_graph('group', 'value')['nodes'][0], id=name, operator=ref))
    graph = dict(graph_id='comparison', inputs={'csv': {'type': 'text', 'file': 'data.csv'}},
                 nodes=nodes, outputs={})
    saved = ws.save(json.dumps(graph))
    cap = ws.build(saved['revision'], json.dumps({'csv': HEADER + CANCEL}))['capsule_id']
    uninstall_library(ws.data, other['library_id'], other['library_version'])
    monkeypatch.setattr(analysis, 'TABLES', tmp_path / 'absent')
    assert not analysis.discover(data=ws.data)['operators']
    versions = ws.asset_plan({'username': 'alice'}, capsule=cap)['source']['implementations']
    assert versions == {'{library_id}@{library_version}:{operator_id}'.format(**r): r for r in (other, _group_ref())}
    run = ws.run(cap)
    assert run['result'] == {}
    assert {s['id']: s['outputs']['groups'] for s in run['steps']} == {'old': [dict(group='F', count=2, sum=0.0, mean=0.0)], 'new': quick['steps'][0]['outputs']['groups']}
    assert {s['id']: s['operator'] for s in run['steps']} == {'old': other, 'new': _group_ref()}
    record_property('coexistence', json.dumps(dict(implementations=versions, graph=saved,
                    csv=HEADER + CANCEL, quick=quick, record=run, acceptance=False)))


@pytest.mark.parametrize('damage,code', [('missing', 'invalid_graph'), ('changed', 'library_invalid')])
def test_quick_never_substitutes_another_available_release(ws, tmp_path, monkeypatch, damage, code):
    _install_group(ws, _group_ref(release='1.0.1'), legacy=True, approve=monkeypatch)
    _install_group(ws, _group_ref('other'))
    standalone = shutil.copytree(analysis.TABLES, tmp_path / 'standalone')
    monkeypatch.setattr(analysis, 'TABLES', standalone)
    current = standalone / 'table.group/operator.py'
    if damage == 'missing':
        current.unlink()
    else:
        current.write_bytes(b'# damaged\n')
    assert analysis.discover(data=ws.data)['example'] is None
    failure(code, ws.group, HEADER + CANCEL, 'group', 'value')
    assert not ws.graphs.exists() and not ws.capsules.exists()


def test_quick_rechecks_approval_before_freezing(ws, tmp_path, monkeypatch, record_property):
    standalone = shutil.copytree(analysis.TABLES, tmp_path / 'standalone')
    monkeypatch.setattr(analysis, 'TABLES', standalone)
    save = ws.save
    saved = []

    def replace_after_save(*args, **kwargs):
        result = save(*args, **kwargs)
        saved.append(result)
        (standalone / 'table.group/operator.py').write_bytes(b'# changed after saving\n')
        return result

    monkeypatch.setattr(ws, 'save', replace_after_save)
    error = failure('library_invalid', ws.group, HEADER + CANCEL, 'group', 'value')
    revision, = saved
    assert revision['graph']['nodes'][0]['operator'] == _group_ref()
    assert ws.show(revision['revision']) == revision and not ws.capsules.exists()
    record_property('changed_before_freeze', json.dumps(dict(graph=revision, code=error.code, acceptance=False)))


def test_same_local_id_does_not_confer_approval_or_change_table_plan(ws):
    other = _group_ref('external')
    _install_group(ws, other)
    found = analysis.discover(data=ws.data, **other)
    assert found['unsupported_operators'] == [other] and found['example'] is None
    plan = ws.asset_plan({'username': 'alice'}, names=['table.group'], version='1.4.2')
    assert plan['source']['implementations'] == {'tables@1.4.2:table.group': _group_ref()}
    assert ws.group(HEADER + CANCEL, 'group', 'value')['steps'][0]['outputs']['groups'][0]['sum'] == 1.0
