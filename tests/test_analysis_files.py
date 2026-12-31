"""Account-owned, byte-exact multi-file builds under docs/protocol/capsule.md."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import subprocess
import threading

import pytest

from operonsi import analysis, analysis_files
from operonsi.accounts import Accounts
from runtime_assets import install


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


def save(workspace, *keys, base=None):
    graph = analysis.discover()['example']['graph']
    graph['inputs'] = {key: {'file': key + '.csv', 'type': 'text'} for key in keys}
    graph['nodes'] = [{'id': 'group_' + key, 'operator': {'library_id': 'tables', 'library_version': '1.4.2', 'operator_id': 'table.group'},
                       'inputs': {'csv': 'input.' + key}, 'params': {'group': 'group', 'value': 'value'}}
                      for key in keys]
    graph['outputs'] = {}
    return workspace.save(json.dumps(graph), base_revision=base)['revision']


def denied(code, function, workspace, *args):
    with pytest.raises(analysis.AnalysisError) as exc:
        function(workspace, *args)
    error = exc.value
    assert error.code == code and error.details is None
    assert MARK not in str(error) and str(workspace.data) not in str(error)


@pytest.mark.parametrize('existing', ['missing', 'empty', 'populated', 'collision'])
def test_legacy_inputs_follow_identity_and_preserve_data_directory(tmp_path, existing):
    from operonsi import workspace_operations, workspace_storage

    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap('owner')['account']
    row = accounts.create('alice')['account']
    ws = analysis.Workspace(accounts.data_root, row, root=tmp_path)
    personal = accounts.workspace_directory(ws.data, 'alice', created_at=ws.created_at)
    current = personal / 'data'
    initial = current.stat()
    legacy = ws.base / 'inputs'
    (legacy / 'folder').mkdir(parents=True)
    (legacy / 'folder/file.csv').write_bytes(SALES)
    (legacy / 'file.csv').write_bytes(COST)
    if existing == 'missing':
        current.rmdir()
    if existing == 'populated':
        (current / 'other.txt').write_bytes(b'keep')
    if existing == 'collision':
        (current / 'file.csv').write_bytes(SALES)
        (current / 'inputs').mkdir()
        (current / 'inputs/marker').write_bytes(b'keep')
    workspace_storage.configure(accounts, owner, 'alice', row['created_at'], 1, 0)
    before = ws.storage.summary()

    def run(_):
        return workspace_operations.execute(tmp_path, accounts, row, 'workspace.list',
                                            {'path': '~/data/'}, authorize=lambda: row)

    with ThreadPoolExecutor(max_workers=3) as pool:
        pages = list(pool.map(run, range(3)))
    assert all(p['entries'] == pages[0]['entries'] for p in pages)
    assert not legacy.exists()
    if existing != 'missing':
        assert os.path.samestat(initial, current.stat())
    restored = current
    if existing == 'collision':
        assert (current / 'file.csv').read_bytes() == SALES
        assert (current / 'inputs/marker').read_bytes() == b'keep'
        restored = current / 'inputs-2'
    if existing == 'populated':
        assert (current / 'other.txt').read_bytes() == b'keep'
    assert (restored / 'file.csv').read_bytes() == COST
    assert (restored / 'folder/file.csv').read_bytes() == SALES
    assert ws.storage.summary() == before
    assert run(0)['entries'] == pages[0]['entries']
    assert not (current / 'inputs-3').exists()


def test_legacy_inputs_do_not_transfer_to_a_recreated_name(tmp_path):
    from operonsi.file_browse import provision

    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    ws = analysis.Workspace(accounts.data_root, accounts.create('alice')['account'])
    old = ws.base / 'inputs'
    old.mkdir(parents=True)
    (old / 'file.csv').write_bytes(SALES)
    accounts.delete('alice')
    fresh = analysis.Workspace(accounts.data_root, accounts.create('alice')['account'])
    denied('permission_denied', provision, ws)
    provision(fresh)
    assert not list(analysis_files.directory(fresh).iterdir())
    assert (old / 'file.csv').read_bytes() == SALES


@pytest.mark.parametrize('unsafe', ['hardlink', 'directory_link', 'target_file'])
def test_legacy_inputs_reject_unsafe_entries_without_moving_other_files(tmp_path, unsafe):
    from operonsi.file_browse import provision

    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    ws = analysis.Workspace(accounts.data_root, accounts.create('alice')['account'])
    current = analysis_files.directory(ws)
    source = ws.base / 'inputs'
    source.mkdir(parents=True)
    (source / 'valid.csv').write_bytes(COST)
    external = tmp_path / 'outside'
    external.mkdir()
    (external / 'private.csv').write_bytes(SALES)
    if unsafe == 'hardlink':
        (source / 'foreign.csv').hardlink_to(external / 'private.csv')
    elif unsafe == 'directory_link':
        try:
            (source / 'link').symlink_to(external, target_is_directory=True)
        except OSError as error:
            if os.name == 'nt' and error.winerror == 1314:
                pytest.skip('Windows requires permission to create symbolic links')
            raise
    else:
        current.rmdir()
        current.write_bytes(b'keep')
    with pytest.raises(analysis.AnalysisError):
        provision(ws)
    assert (source / 'valid.csv').read_bytes() == COST
    assert (external / 'private.csv').read_bytes() == SALES
    if unsafe == 'target_file':
        assert current.read_bytes() == b'keep'
    else:
        assert not list(current.iterdir())


def test_real_account_recreation_does_not_reuse_an_input_directory(tmp_path):
    data = tmp_path / 'data'
    accounts = Accounts(data, tmp_path / 'secrets')
    old = analysis.Workspace(data, accounts.create('alice')['account'])
    put(old, 'invoice.csv')
    old_binding = analysis_files.inspect_file(old, 'invoice.csv')
    old_revision = save(old, 'csv')
    accounts.delete('alice')
    legacy = data / 'workspaces/alice'
    legacy.mkdir(parents=True, exist_ok=True)
    (legacy / 'invoice.csv').write_bytes(SALES)
    for user, role in [('alice', 'agent'), ('bob', 'user')]:
        current = analysis.Workspace(data, accounts.create(user, role)['account'])
        folder = analysis_files.directory(current)
        assert folder == Accounts.workspace_directory(data, user, created_at=current.created_at) / 'data'
        assert folder != legacy / 'data'
        assert analysis_files.list_files(current) == {'directories': [], 'files': []}
        denied('not_found', analysis_files.inspect_file, current, old_binding['path'])
        denied('not_found', analysis_files.build, current, old_revision, {'csv': old_binding})
        assert folder.is_dir() and not list(folder.iterdir())
        revision = save(current, 'csv')
        denied('not_found', analysis_files.build, current, revision, {'csv': old_binding})
        imported = analysis_files.import_csv(current, 'invoice.csv', COST.decode())
        assert imported == analysis_files.inspect_file(current, 'invoice.csv')
        denied('permission_denied', analysis_files.inspect_file, old, 'invoice.csv')
        assert (legacy / 'invoice.csv').read_bytes() == SALES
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
    save(ws, 'newer', base=revision)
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
    install(ws.data)
    record = ws.run(capsule)
    assert record['result'] == {}
    assert {step['id'].removeprefix('group_'): step['outputs']['groups'] for step in record['steps']} == {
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
    denied('invalid_argument', analysis_files.import_csv, ws, path, SALES.decode())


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
        denied('input_unavailable', analysis_files.import_csv, ws, name, SALES.decode())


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
    denied('input_unavailable', analysis_files.import_csv, ws, 'reports/new/another.csv', COST.decode())
    assert list(outside.iterdir()) == [outside / 'private.csv']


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


def test_import_preserves_exact_bytes_and_freezes_on_build(ws):
    path = '门店 1/12 月/销售.CSV'
    expected = {'path': path, 'bytes': len(SALES), 'sha256': hashlib.sha256(SALES).hexdigest()}
    assert analysis_files.import_csv(ws, path, SALES.decode()) == expected
    source = analysis_files.directory(ws) / path
    stamp = source.stat()
    assert source.read_bytes() == SALES and stamp.st_nlink == 1
    if os.name == 'posix':
        assert stamp.st_mode & 0o777 == 0o600
        for folder in (ws.data, ws.base.parent, ws.base, *list(source.parents)[:3]):
            assert folder.stat().st_mode & 0o777 == 0o700
    assert analysis_files.inspect_file(ws, path) == expected
    assert analysis_files.import_csv(ws, path, SALES.decode()) == expected
    for change in (COST.decode(), SALES.decode().removeprefix('\ufeff'), SALES.decode().replace('\r\n', '\n')):
        denied('input_conflict', analysis_files.import_csv, ws, path, change)
    assert os.path.samestat(stamp, source.stat()) and stamp.st_mtime_ns == source.stat().st_mtime_ns
    assert list(source.parent.iterdir()) == [source]
    built = analysis_files.build(ws, save(ws, 'csv'), {'csv': expected})
    source.unlink()
    assert ws._verified(built['capsule_id'])[1] == {'csv': SALES.decode()}
    install(ws.data)
    assert ws.run(built['capsule_id'])['steps'][0]['outputs']['groups'][0]['sum'] == 6


def test_import_checks_strict_raw_byte_budget_before_creating_any_directory(ws):
    exact = MARK + '测' * ((analysis._MAX_INPUT - len(MARK)) // 3)
    exact += 'x' * (analysis._MAX_INPUT - len(exact.encode()))
    for value in (None, False, SALES, '', '\ufeff \r\n', MARK + '\x00', MARK + '\udc80', exact + 'x',
                  'x' * (analysis._MAX_INPUT + 1)):
        denied('invalid_inputs', analysis_files.import_csv, ws, 'new/new.csv', value)
    for path in ('', 'report.txt', 'folder/LPT¹.CSV', 'x' * 252 + '.csv', 'nested/../name.csv'):
        denied('invalid_argument', analysis_files.import_csv, ws, path, SALES.decode())
    assert not ws.data.exists()
    actual = analysis_files.import_csv(ws, 'new/new.csv', exact)
    assert actual['bytes'] == analysis._MAX_INPUT
    assert actual == analysis_files.inspect_file(ws, 'new/new.csv')


@pytest.mark.parametrize('old', [b'', b'\xff', b'x' * (analysis._MAX_INPUT + 1)], ids=['empty', 'binary', 'large'])
def test_import_never_replaces_unreadable_csv_content(ws, old):
    source = put(ws, 'previous.csv', old)
    denied('input_conflict', analysis_files.import_csv, ws, 'previous.csv', SALES.decode())
    assert source.read_bytes() == old


@pytest.mark.parametrize('different, named', [
    (True, False), (False, False),
    pytest.param(False, True, marks=pytest.mark.skipif(os.name != 'posix', reason='POSIX named staging')),
])
def test_simultaneous_imports_publish_one_whole_file(ws, monkeypatch, different, named):
    if named:
        monkeypatch.delattr(os, 'O_TMPFILE', raising=False)
    path = 'new/month/sales.csv'
    barrier = threading.Barrier(8)

    def writer(index):
        raw = (COST if index % 2 and different else SALES) * 1000
        barrier.wait(timeout=20)
        try:
            result = analysis_files.import_csv(ws, path, raw.decode())
        except analysis.AnalysisError as error:
            assert error.code == 'input_conflict'
            result = None
        return raw, result

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(writer, range(8)))
    winner = analysis_files.inspect_file(ws, path)
    source = analysis_files.directory(ws) / path
    data = source.read_bytes()
    assert sum(result is not None for _, result in rows) == (4 if different else 8)
    for raw, result in rows:
        assert result == (winner if raw == data else None)
    assert source.stat().st_nlink == 1
    assert list(source.parent.iterdir()) == [source]


def test_import_flush_failure_keeps_the_destination_invisible(ws, monkeypatch):
    path = 'nested/failed.csv'
    source = analysis_files.directory(ws) / path
    seen = []

    def fail(fd):
        seen.append(os.fstat(fd).st_size)
        assert not source.exists()
        assert analysis_files.list_files(ws, 'nested')['files'] == []
        raise OSError(f'{MARK} {source}')

    monkeypatch.setattr(os, 'fsync', fail)
    denied('input_unavailable', analysis_files.import_csv, ws, path, SALES.decode())
    assert seen == [len(SALES)]
    assert list(source.parent.iterdir()) == []


def test_import_does_not_replace_a_late_winner(ws, monkeypatch):
    path = 'nested/sale.csv'
    source = analysis_files.directory(ws) / path
    sync = os.fsync

    def publish_first(fd):
        sync(fd)
        source.write_bytes(COST)

    monkeypatch.setattr(os, 'fsync', publish_first)
    denied('input_conflict', analysis_files.import_csv, ws, path, SALES.decode())
    assert list(source.parent.iterdir()) == [source] and source.read_bytes() == COST


@pytest.mark.skipif(os.name != 'posix', reason='A pinned Windows directory cannot be renamed')
def test_replaced_parent_during_import_never_receives_a_file(ws, monkeypatch):
    nested = analysis_files.directory(ws) / 'nested'
    moved = nested.with_name('moved')
    other = ws.data / 'other'
    sync = os.fsync

    def replace(fd):
        sync(fd)
        nested.rename(moved)
        other.mkdir()
        nested.symlink_to(other, target_is_directory=True)

    monkeypatch.setattr(os, 'fsync', replace)
    denied('input_changed', analysis_files.import_csv, ws, 'nested/secret.csv', SALES.decode())
    assert list(moved.iterdir()) == [] and list(other.iterdir()) == []


@pytest.mark.skipif(os.name != 'nt', reason='Windows pins directories against renaming')
def test_windows_keeps_input_ancestors_pinned_until_publication(ws, monkeypatch):
    nested = analysis_files.directory(ws) / 'pinned'
    sync = os.fsync
    attempts = []

    def check(fd):
        sync(fd)
        for path in (ws.data, ws.base.parent, ws.base, nested.parent, nested):
            with pytest.raises(PermissionError):
                path.rename(path.with_name('moved'))
            attempts.append(path)

    monkeypatch.setattr(os, 'fsync', check)
    assert analysis_files.import_csv(ws, 'pinned/a.csv', COST.decode())['bytes'] == len(COST)
    assert len(attempts) == 5


@pytest.mark.parametrize('local', [True, False])
def test_saved_selection_is_private_and_required_in_both_modes(ws, tmp_path, local):
    revision = save(ws, 'sales', 'cost')
    graph = ws.show(revision)['graph']
    assert graph['inputs'] == {'sales': {'type': 'text'}, 'cost': {'type': 'text'}}
    source = put(ws, 'sales.csv')
    put(ws, 'cost.csv', COST)
    files = {k: analysis_files.inspect_file(ws, k + '.csv') for k in graph['inputs']}

    def package(digest=None):
        return analysis_files.build(ws, revision, {}, local_inputs=local, binding_sha256=digest)['capsule_id']

    def select(values):
        previous = ws.show(revision, graph_inputs=True).get("binding_sha256")
        result = ws.save(json.dumps(graph), files=values, base_revision=revision, base_binding=previous)
        assert result['revision'] == revision
        assert 'files' not in result and 'sales.csv' not in json.dumps(result)
        return result['binding_sha256']

    with pytest.raises(analysis.AnalysisError, match='Bind every'):
        package()
    partial = select({'sales': files['sales']})
    with pytest.raises(analysis.AnalysisError, match='Bind every'):
        package(partial)
    digest = select(files)
    assert 'files' not in ws.show(revision)
    assert ws.show(revision, graph_inputs=True)['files'] == files
    cap = package(digest)
    assert 'sales.csv' not in (ws.capsules / cap / 'plan.json').read_text()
    assert ws._runnable(cap)[1]['sales'] == SALES.decode()
    for other in (analysis.Workspace(ws.data, {'username':'bob', 'created_at':'now'}),
                  analysis.Workspace(tmp_path / 'elsewhere/data', {'username':'alice', 'created_at':'now'})):
        assert other.save(json.dumps(graph))['revision'] == revision
        assert other.show(revision, graph_inputs=True)['files'] == {}
        with pytest.raises(analysis.AnalysisError):
            analysis_files.build(other, revision, {}, local_inputs=local, binding_sha256=digest)
    changed = select({**files, 'sales': files['cost']})
    assert changed != digest
    with pytest.raises(analysis.AnalysisError, match='selection changed'):
        package(digest)
    assert package(changed) != cap and ws._runnable(cap)[1]['sales'] == SALES.decode()
    select(files)
    source.write_bytes(COST)
    assert ws.show(revision, graph_inputs=True)['files'] == {'cost': files['cost']}
    with pytest.raises(analysis.AnalysisError) as error:
        package(digest)
    assert error.value.code == 'input_changed'
    source.write_bytes(SALES)
    select({})
    with pytest.raises(analysis.AnalysisError, match='Bind every'):
        package()
