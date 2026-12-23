"""Account-owned, byte-exact multi-file builds under docs/protocol/capsule.md."""

import hashlib
import json
import os
import subprocess

import pytest

from operon import analysis, analysis_files
from operon.accounts import Accounts


MARK = 'private-column-2026'
SALES = f'\ufeffgroup,value,comment\r\n"西,一",8,{MARK}\r\n"西,一",-2,\r\n'.encode()
COST = b'group,value\nA,4\nA,7\n'


@pytest.fixture
def ws(tmp_path):
    return analysis.Workspace(tmp_path / 'data', {'username': 'alice', 'created_at': 'now'})


def put(workspace, path, data=SALES):
    source = analysis_files.directory(workspace) / path
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(data)
    return source


def save(workspace, *keys):
    graph = analysis.discover()['example']['graph']
    graph['inputs'] = {key: {'file': key + '.csv', 'type': 'text'} for key in keys}
    graph['nodes'] = [{'id': 'group_' + key, 'operator': {'name': 'table.group', 'version': '1.0.0'},
                       'inputs': {'csv': 'input.' + key}, 'params': {'group': 'group', 'value': 'value'}}
                      for key in keys]
    graph['outputs'] = {key: 'group_' + key + '.groups' for key in keys}
    return workspace.save(json.dumps(graph))['revision']


def denied(code, function, workspace, *args):
    with pytest.raises(analysis.AnalysisError) as exc:
        function(workspace, *args)
    error = exc.value
    assert error.code == code and error.details is None
    assert MARK not in str(error) and str(workspace.data) not in str(error)


def test_real_account_recreation_does_not_reuse_an_input_directory(tmp_path):
    data = tmp_path / 'data'
    accounts = Accounts(data, tmp_path / 'secrets')
    old = analysis.Workspace(data, accounts.create('alice')['account'])
    put(old, 'invoice.csv')
    old_binding = analysis_files.inspect_file(old, 'invoice.csv')
    old_revision = save(old, 'csv')
    accounts.delete('alice')
    legacy = data / 'workspaces/alice'
    legacy.mkdir(parents=True)
    (legacy / 'invoice.csv').write_bytes(SALES)
    for user, role in [('alice', 'agent'), ('bob', 'owner')]:
        current = analysis.Workspace(data, accounts.create(user, role)['account'])
        folder = analysis_files.directory(current)
        assert folder == current.base / 'inputs' and folder != analysis_files.directory(old)
        assert analysis_files.list_files(current) == {'directories': [], 'files': []}
        denied('not_found', analysis_files.inspect_file, current, old_binding['path'])
        denied('not_found', analysis_files.build, current, old_revision, {'csv': old_binding})
        assert not folder.exists()
        revision = save(current, 'csv')
        denied('not_found', analysis_files.build, current, revision, {'csv': old_binding})
        put(current, 'invoice.csv', COST)
        denied('input_changed', analysis_files.build, current, revision, {'csv': old_binding})
        assert not current.list()['capsules']


def test_list_inspect_freeze_and_run_preserve_original_files_only_in_plan(ws, monkeypatch):
    invoice = put(ws, '12 月/销售.CSV')
    costs = put(ws, 'cost.csv', COST)
    put(ws, 'notes.txt', b'not an input')
    root = analysis_files.list_files(ws)
    assert root == {'directories': ['12 月'], 'files': [{'path': 'cost.csv', 'bytes': len(COST)}]}
    nested = analysis_files.list_files(ws, root['directories'][0])
    assert nested == {'directories': [], 'files': [{'path': '12 月/销售.CSV', 'bytes': len(SALES)}]}
    files = {'sales': analysis_files.inspect_file(ws, nested['files'][0]['path']),
             'cost': analysis_files.inspect_file(ws, root['files'][0]['path'])}
    for row, key, data in [(nested, 'sales', SALES), (root, 'cost', COST)]:
        assert files[key] == {**row['files'][0], 'sha256': hashlib.sha256(data).hexdigest()}
    revision = save(ws, 'cost', 'sales')
    save(ws, 'newer')
    result = analysis_files.build(ws, revision, files)
    assert result.keys() == {'revision', 'capsule_id'} and result['revision'] == revision
    assert MARK not in json.dumps([root, nested, files, result], ensure_ascii=False)
    assert invoice.read_bytes() == SALES and costs.read_bytes() == COST
    assert result == ws.build(revision, json.dumps({'sales': SALES.decode(), 'cost': COST.decode()}))
    capsule = result['capsule_id']
    plan_file = ws.capsules / capsule / 'plan.json'
    plan = plan_file.read_bytes()
    assert '12 月/销售.CSV' not in plan.decode()
    assert not (plan_file.parent / 'runs').exists()
    _, raw, _ = ws._verified(capsule)
    assert {key: value.encode() for key, value in raw.items()} == {'sales': SALES, 'cost': COST}
    invoice.write_bytes(COST)
    costs.unlink()
    monkeypatch.setattr(analysis, 'TABLES', ws.data / 'uninstalled')
    record = ws.run(capsule)
    assert record['result'] == {
        'sales': [{'group': '西,一', 'count': 2, 'sum': 6, 'mean': 3}],
        'cost': [{'group': 'A', 'count': 2, 'sum': 11, 'mean': 5.5}],
    }
    assert MARK not in json.dumps(record) and plan_file.read_bytes() == plan


@pytest.mark.parametrize('path', [
    None, b'in.csv', '.', '..', 'folder/../in.csv', 'folder/./in.csv', 'folder//in.csv',
    '/in.csv', r'..\in.csv', 'C:/in.csv', '//host/share/in.csv', 'con.csv', 'in.csv:stream.csv',
    'in.csv ', 'in.csv\x00.csv', 'bad\ud800/in.csv',
])
def test_only_portable_relative_paths(ws, path):
    put(ws, 'in.csv')
    denied('invalid_argument', analysis_files.list_files, ws, path)
    denied('invalid_argument', analysis_files.inspect_file, ws, path)


def test_no_file_contents_or_csv_errors_leak(ws):
    denied('invalid_argument', analysis_files.inspect_file, ws, '')
    put(ws, 'private.txt')
    denied('invalid_argument', analysis_files.inspect_file, ws, 'private.txt')
    revision = save(ws, 'csv')
    for data in (b'', b'\xef\xbb\xbf\r\n', SALES + b'\0', SALES + b'\xff', SALES * 30000):
        put(ws, 'broken.csv', data)
        denied('invalid_inputs', analysis_files.inspect_file, ws, 'broken.csv')
        binding = {'path': 'broken.csv', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        denied('invalid_inputs', analysis_files.build, ws, revision, {'csv': binding})
    assert not ws.capsules.exists()


def test_all_inputs_need_matching_metadata_before_publication(ws):
    source = put(ws, 'chosen.csv')
    revision = save(ws, 'csv')
    binding = analysis_files.inspect_file(ws, source.name)
    for files in (None, {}, 'text', [], {'csv': binding, 'extra': binding}, {'wrong': binding}):
        denied('invalid_inputs', analysis_files.build, ws, revision, files)
    for value in (source.name, {}, None, {**binding, 'raw': SALES.decode()}, {**binding, 'bytes': True},
                  {**binding, 'bytes': -1}, {**binding, 'sha256': MARK}, {**binding, 'sha256': 0}):
        denied('invalid_inputs', analysis_files.build, ws, revision, {'csv': value})
    for item in ({**binding, 'bytes': len(SALES) + 1}, {**binding, 'sha256': '0' * 64}):
        denied('input_changed', analysis_files.build, ws, revision, {'csv': item})
    original = source.stat()
    source.write_bytes(SALES.replace(b',8,', b',9,'))
    os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))
    denied('input_changed', analysis_files.build, ws, revision, {'csv': binding})
    source.unlink()
    denied('not_found', analysis_files.build, ws, revision, {'csv': binding})
    assert not ws.capsules.exists()


def test_total_canonical_json_budget_counts_multibyte_characters_and_escapes(ws):
    revision = save(ws, 'one', 'two')
    first = SALES.decode() + '测' * 11000
    put(ws, 'one.csv', first.encode())
    one = analysis_files.inspect_file(ws, 'one.csv')
    length = analysis._MAX_INPUT - len(analysis._encode({'one': first, 'two': ''}))
    size = length // 2
    text = '"' * size + 'z' * (length - 2 * size)
    for add in ('x', ''):
        put(ws, 'two.csv', (text + add).encode())
        files = {'one': one, 'two': analysis_files.inspect_file(ws, 'two.csv')}
        assert sum(item['bytes'] for item in files.values()) < analysis._MAX_INPUT
        if add:
            denied('invalid_inputs', analysis_files.build, ws, revision, files)
            assert not ws.capsules.exists()
        else:
            built = analysis_files.build(ws, revision, files)
            assert ws._verified(built['capsule_id'])[1] == {'one': first, 'two': text}


def test_hardlinks_and_non_files_are_not_inputs(ws):
    source = put(ws, 'source.csv')
    source.with_name('alias.csv').hardlink_to(source)
    source.with_name('folder.csv').mkdir()
    names = ['source.csv', 'alias.csv', 'folder.csv']
    if os.name == 'posix':
        source.with_name('symlink.csv').symlink_to(source)
        os.mkfifo(source.with_name('pipe.csv'))
        names.extend(['pipe.csv', 'symlink.csv'])
    assert analysis_files.list_files(ws) == {'directories': ['folder.csv'], 'files': []}
    for name in names:
        denied('input_unavailable', analysis_files.inspect_file, ws, name)


@pytest.mark.parametrize('component', ['analysis', 'account', 'inputs', 'nested'])
def test_linked_directories_never_expose_another_workspace(ws, component):
    folder = analysis_files.directory(ws)
    link = {'analysis': ws.base.parent, 'account': ws.base, 'inputs': folder,
            'nested': folder / 'reports'}[component]
    target = ws.data / 'other'
    outside = target / (folder / 'reports').relative_to(link)
    outside.mkdir(parents=True)
    (outside / 'private.csv').write_bytes(SALES)
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(target)], check=True, timeout=10)
    else:
        link.symlink_to(target, target_is_directory=True)
    if component == 'nested':
        assert analysis_files.list_files(ws) == {'directories': [], 'files': []}
    denied('input_unavailable', analysis_files.list_files, ws, 'reports')
    denied('input_unavailable', analysis_files.inspect_file, ws, 'reports/private.csv')


@pytest.mark.parametrize('during', [1, 2])
def test_changes_during_any_read_cannot_publish_a_mixed_snapshot(ws, monkeypatch, during):
    first = put(ws, 'first.csv')
    second = put(ws, 'second.csv', COST)
    revision = save(ws, 'first', 'second')
    files = {path.stem: analysis_files.inspect_file(ws, path.name) for path in (first, second)}
    read = analysis_files.read_csv_stream
    calls = 0

    def change(stream):
        nonlocal calls
        calls += 1
        text = read(stream)
        if calls == during:
            first.write_bytes(COST)
        return text

    monkeypatch.setattr(analysis_files, 'read_csv_stream', change)
    denied('input_unavailable' if os.name == 'nt' else 'input_changed', analysis_files.build, ws, revision, files)
    assert calls == during and not ws.capsules.exists()
