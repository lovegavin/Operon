"""Live installed-library health and frozen replay under docs/protocol/operator-library.md."""

import json
import os
import sys

import pytest

from operonsi import analysis
from scripts import portable_tables
from scripts.build_windows_setup import build_table_wheel
from test_analysis_surfaces import analysts


BASE = ['table.group', 'chart.bar', 'report.summary']
REGION = 'table.m49_region'
ALL = [*BASE, REGION]


@pytest.fixture(scope='module')
def wheel(tmp_path_factory):
    return build_table_wheel(tmp_path_factory.mktemp('table-release'))


@pytest.fixture
def tables(tmp_path, monkeypatch, wheel):
    directory = tmp_path / '表格 安装' / 'library' / 'tables'
    portable_tables.install(wheel, directory)
    monkeypatch.setattr(analysis, 'TABLES', directory)
    return directory


def test_installed_and_source_catalogs_supply_the_same_material(tmp_path, wheel):
    directory = tmp_path / 'library/tables'
    portable_tables.install(wheel, directory)
    source = analysis._catalog()
    installed = analysis._Catalog(directory)
    assert source.public() == installed.public() == status()
    assert source == installed and source.companions == installed.companions
    assert not (directory / 'setup.py').exists() and not (directory / 'pyproject.toml').exists()


def status(state='ready', *, operators=ALL, missing=(), invalid=(), portable=None):
    return {'state': state, 'library_id': 'tables', 'library_version': '1.3.0',
            'operators': list(operators), 'missing': list(missing),
            'invalid': list(invalid), 'portable': portable}


def test_filter_does_not_hide_library_state_and_updates_do_not_need_a_restart(tables, tmp_path, monkeypatch):
    assert analysis.table_library() == status()
    assert analysis.discover(query='地区代码')['table_library'] == status()
    results = analysis.discover(library_version='nonexistent')
    assert results['operators'] == [] and results['table_library'] == status()
    results['table_library']['operators'].clear()
    assert analysis.table_library() == status()

    removed = tmp_path / 'separate-site' / 'library' / 'tables'
    removed.parent.mkdir(parents=True)
    tables.rename(removed)
    monkeypatch.syspath_prepend(str(removed.parents[1]))
    assert analysis.discover()['table_library'] == status('absent', operators=[], missing=BASE)
    assert not tables.exists()
    tables.mkdir()
    assert analysis.table_library() == status('incomplete', operators=[], missing=BASE)
    for name in BASE:
        (removed / name).rename(tables / name)
    assert analysis.table_library() == status(operators=BASE)
    assert analysis.discover()['example'] and analysis.discover(operator_id=REGION)['example'] is None
    (removed / REGION).rename(tables / REGION)
    assert analysis.discover()['table_library'] == status()


def test_detect_portable_only_with_bundled_launchers(tables, tmp_path, monkeypatch):
    prefix = tmp_path / 'OperonSI' / 'python'
    prefix.mkdir(parents=True)
    monkeypatch.setattr(sys, 'prefix', str(prefix))
    (prefix.parent / 'tables.py').touch()
    assert analysis.table_library() == status()
    (prefix.parent / ('tables.cmd' if os.name == 'nt' else 'tables')).touch()
    portable = {'win32': 'windows', 'linux': 'linux'}.get(sys.platform)
    assert analysis.discover(query='missing')['table_library'] == status(portable=portable)
    monkeypatch.setattr(sys, 'prefix', str(prefix.parent / 'venv'))
    assert analysis.table_library() == status()


@pytest.mark.parametrize('filename', ['operator.py', 'operator.json', 'operator.md', 'asset-plan.json', 'validation.json'])
@pytest.mark.parametrize('name', ALL)
def test_missing_required_member_is_distinct_from_missing_optional_directory(tables, name, filename):
    path = tables / name / filename
    data = path.read_bytes()
    path.unlink()
    expected = status('incomplete', operators=[n for n in ALL if n != name], missing=[name])
    assert analysis.table_library() == expected
    filtered = analysis.discover(operator_id=name)
    assert filtered['operators'] == [] and filtered['example'] is None
    assert filtered['table_library'] == expected
    assert bool(analysis.discover()['example']) == (name == REGION)
    path.write_bytes(data)
    assert analysis.table_library() == status()


@pytest.mark.parametrize('damage', ['source', 'version', 'duplicate', 'oversize', 'directory',
                                    'operator.md', 'asset-plan.json', 'validation.json'])
def test_unrelated_bad_m49_does_not_block_grouping_and_cannot_be_frozen(tables, tmp_path, damage):
    example = analysis.discover(operator_id=REGION)['example']
    ws = analysis.Workspace(tmp_path / 'data', {'username': 'alice', 'created_at': 'test'})
    graph, inputs = json.dumps(example['graph']), json.dumps(example['inputs'])
    saved = ws.save(graph)
    capsule = ws.build(saved['revision'], inputs)['capsule_id']
    if damage in ('source', 'oversize'):
        source = tables / REGION / 'operator.py'
        source.write_bytes(source.read_bytes() + (b'\n' if damage == 'source' else b' ' * (1024 * 1024)))
    elif damage in ('operator.md', 'asset-plan.json', 'validation.json'):
        (tables / REGION / damage).write_bytes((tables / 'table.group' / damage).read_bytes())
    else:
        path = tables / REGION / 'operator.json'
        if damage == 'version':
            meta = json.loads(path.read_bytes())
            meta['version'] = '2.0.0'
            path.write_bytes(analysis._encode(meta))
        elif damage == 'duplicate':
            path.write_bytes(path.read_bytes().replace(b'{', b'{"operator_id":"duplicate",', 1))
        else:
            path.unlink()
            path.mkdir()

    expected = status('invalid', operators=BASE, invalid=[REGION])
    assert analysis.table_library() == expected
    assert analysis.discover(operator_id='table.group')['table_library'] == expected
    assert analysis.discover()['example']['graph']['graph_id'] == 'grouped_csv'
    assert REGION not in {op['operator_id'] for op in analysis.discover(query='M49')['operators']}
    assert analysis.discover(query='m49-regions.csv')['operators'] == []
    for method, args in ((analysis.discover, (None, REGION)), (ws.save, (graph,)),
                         (ws.build, (saved['revision'], inputs)), (ws.assets, ())):
        with pytest.raises(analysis.AnalysisError) as error:
            method(*args)
        assert error.value.code == 'library_invalid' and REGION in str(error.value)
        assert str(tables) not in str(error.value)
    assert ws.show(saved['revision']) == saved
    assert len(ws.list()['capsules']) == 1
    assert ws.assets(capsule)['files'][0]['mount'] == 'm49-regions.csv'
    with pytest.raises(analysis.AnalysisError) as error:
        ws.run(capsule)
    assert error.value.code == 'environment_failed'
    record = ws.group('分组,金额\nA,7\nA,3\n', '分组', '金额')
    assert record['steps'][0]['outputs']['groups'][0]['sum'] == 10


@pytest.mark.parametrize('level', ['library', 'tables', 'operator', 'operator.py', 'operator.json',
                                   'operator.md', 'asset-plan.json', 'validation.json'])
def test_links_never_substitute_for_installed_members(tables, level, tmp_path):
    directories = {'library': tables.parent, 'tables': tables, 'operator': tables / REGION}
    path = directories.get(level, tables / REGION / level)
    actual = tmp_path / 'outside'
    path.rename(actual)
    if os.name == 'nt' and actual.is_dir():
        import _winapi
        _winapi.CreateJunction(str(actual), str(path))
    else:
        try:
            path.symlink_to(actual, target_is_directory=actual.is_dir())
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 1314:
                raise
            pytest.skip('Creating file symlinks on Windows requires Developer Mode or elevated rights')
    if level in ('library', 'tables'):
        expected = status('invalid', operators=[], invalid=ALL)
    else:
        expected = status('invalid', operators=BASE, invalid=[REGION])
    assert analysis.table_library() == expected
    assert analysis.discover()['table_library'] == expected
    with pytest.raises(analysis.AnalysisError) as error:
        analysis.discover(operator_id=REGION)
    assert error.value.code == 'library_invalid'


def test_same_health_and_live_repair_across_http_mcp_cli(tables, analysts):
    alice, _ = analysts
    first = alice.mcp('group', csv='label,price\nA,3\n', group='label', value='price')
    source = tables / 'chart.bar' / 'operator.py'
    original = source.read_bytes()
    source.write_bytes(original + b'\n')
    (tables / REGION / 'operator.json').unlink()
    expected = status('invalid', operators=['table.group', 'report.summary'], missing=[REGION], invalid=['chart.bar'])
    for read in (alice.cli, alice.http, alice.mcp):
        report = read('discover', operator_id='table.group')
        assert report['example'] is None and report['table_library'] == expected
        assert str(tables) not in json.dumps(report)
        read('discover', operator_id='chart.bar', error='library_invalid')
        read('group', csv='a,b\n1,3', group='a', value='b', error='library_invalid')
    assert alice.http('run', capsule=first['capsule_id'])['result'] == first['result']
    assert alice.cli('result', capsule=first['capsule_id'], run=first['run_id']) == first
    source.write_bytes(original)
    assert alice.mcp('discover')['table_library'] == status('incomplete', operators=BASE, missing=[REGION])
    assert alice.http('group', csv='label,price\nA,3\n', group='label', value='price')['result'] == first['result']
