"""CLI file delivery for verified results. See docs/protocol/capsule-run.md."""

import hashlib
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from operon import analysis, command_catalog, entry, mcp_server, root_cli
from operon.bytecode import io_path
from test_analysis_queue import snapshot
from test_analysis_surfaces import analysts
from test_analysis_sync_recovery import directory_link


CSV = '地区,净额\r\n"南,区",9\r\n北,-2\r\n北,6\r\n'


def _args(record):
    return {'capsule': record['capsule_id'], 'run': record['run_id']}


def _make(alice):
    return _args(alice.cli('group', csv=CSV, group='地区', value='净额'))


def verify_saved(summary, folder, bundle):
    expected = {k: v for k, v in bundle.items() if k != 'files'}
    records = {name: {k: v for k, v in item.items() if k != 'content'} for name, item in bundle['files'].items()}
    assert summary == {**expected, 'output_dir': str(folder.absolute()), 'files': records}
    for name, item in records.items():
        file = io_path(folder / name)
        data = file.read_bytes()
        assert data == bundle['files'][name]['content'].encode('utf-8')
        assert file.stat().st_nlink == 1 and not file.is_symlink()
        assert len(data) == item['bytes'] and hashlib.sha256(data).hexdigest() == item['sha256']
    return {name: item['sha256'] for name, item in records.items()}


@pytest.mark.parametrize('kind', ['new', 'existing', 'relative', 'long'])
def test_save_verified_utf8_files_and_named_outputs_without_changing_history(analysts, tmp_path, monkeypatch, kind):
    alice, bob = analysts
    ids = _make(alice)
    path = Path('导出 副本') / '12 月'
    monkeypatch.chdir(tmp_path)
    if kind == 'long':
        for _ in range(11):
            path /= '一段较长的目录名用于测试保存结果时的路径处理和字节验证'
    if kind == 'existing':
        path.mkdir(parents=True)
    arg = str(path if kind == 'relative' else path.absolute())
    before = snapshot(tmp_path / 'data/analysis')
    bob.cli('export', **ids, output_dir=arg, error='not_found')
    assert not io_path(path).exists() or not list(io_path(path).iterdir())
    for format_args in ({}, {'format': 'json'}):
        bundle = alice.http('export', **ids, **format_args)
        assert bundle == alice.mcp('export', **ids, **format_args) == alice.cli('export', **ids, **format_args)
        summary = alice.cli('export', **ids, **format_args, output_dir=arg)
        verify_saved(summary, path, bundle)
        stamps = {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in io_path(path).iterdir()}
        assert alice.cli('export', **ids, **format_args, output_dir=arg) == summary
        assert {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in io_path(path).iterdir()} == stamps
    assert set(stamps) == {'groups.json', 'report.txt', 'chart.svg', 'outputs.json'}
    assert json.loads(io_path(path / 'outputs.json').read_bytes()) == alice.cli('result', **ids)['result']
    assert snapshot(tmp_path / 'data/analysis') == before


def test_cli_help_explains_where_to_save_and_only_console_parser_accepts_paths(tmp_path):
    for family in ('analysis', 'workspace'):
        capture = io.StringIO()
        with redirect_stdout(capture):
            assert entry.main([family, 'export', '--help']) == 0
        assert '--output-dir' in capture.getvalue() and 'local' in capture.getvalue()
        spec = command_catalog.load_catalog().by_id(family + '.export')
        assert 'output_dir' not in {p.name for p in spec.args}
        assert 'output_dir' not in mcp_server.input_schema(spec)['properties']
        extras = [] if family == 'analysis' else ['--target', 'lab', '--expected-root-id', 'abc',
                                                  '--expected-account', 'alice']
        arg = [family, 'export', *extras, '--capsule', 'no', '--run', 'no', '--output-dir', str(tmp_path / 'server')]
        out, err = io.StringIO(), io.StringIO()
        assert root_cli.main(['--root', str(tmp_path), '--json', '--token', 'invalid', *arg],
                             stdout=out, stderr=err) == root_cli.EXIT_USAGE
        assert not (tmp_path / 'server').exists()


@pytest.mark.parametrize('family', ['analysis', 'workspace'])
def test_web_and_mcp_never_accept_a_local_destination(analysts, tmp_path, family):
    alice, _ = analysts
    ids = _make(alice)
    target = tmp_path / 'never'
    args = {**ids, 'output_dir': str(target)}
    if family == 'workspace':
        args.update(target='lab', expected_account='alice', expected_root_id='example')
    response = alice.client.post('/api/execute', headers={'Authorization': 'Bearer ' + alice.token},
                                 json={'command': family + '.export', 'args': args})
    assert 400 <= response.status_code < 500
    assert 'output_dir' in response.text
    accounts = root_cli.Accounts(tmp_path / 'data', tmp_path / 'secrets')
    key = accounts.issue_mcp_key('alice', scope=family + '.export')['key']
    reply = mcp_server.dispatch_tool(tmp_path, key, family + '.export', args)
    assert reply['error']['code'] == 'invalid_arguments'
    if family == 'analysis':
        value = '--output-dir=' + str(target)
        for read in (alice.http, alice.mcp):
            read('export', **ids, format=value, error='invalid_argument')
    assert not target.exists()


@pytest.mark.parametrize('kind', ['conflict', 'symlink', 'parent', 'hardlink', 'directory', 'file'])
def test_do_not_replace_existing_outputs_or_traverse_links(analysts, tmp_path, kind):
    alice, _ = analysts
    ids = _make(alice)
    original = tmp_path / '用户原件'
    original.mkdir()
    note = original / 'report.txt'
    note.write_bytes(b'keep this file')
    folder = tmp_path / 'save'
    if kind == 'file':
        folder.write_bytes(b'keep')
    elif kind == 'parent':
        directory_link(folder, original)
        folder /= 'child'
    else:
        folder.mkdir()
        filename = folder / 'report.txt'
        if kind == 'directory':
            filename.mkdir()
        elif kind == 'symlink':
            directory_link(filename, original)
        elif kind == 'hardlink':
            os.link(note, filename)
        else:
            filename.write_bytes(b'keep this report')
    before = snapshot(original)
    actual = original if kind == 'parent' else folder
    contents = snapshot(actual) if actual.is_dir() else actual.read_bytes()
    alice.cli('export', **ids, output_dir=str(folder),
              error='output_unavailable' if kind in ('parent', 'file') else 'output_conflict')
    assert snapshot(original) == before
    assert (snapshot(actual) if actual.is_dir() else actual.read_bytes()) == contents


@pytest.mark.parametrize('target', ['', ' ', 'data/analysis/export', 'secrets/results'])
def test_no_export_into_root_storage_or_unspecified_location(analysts, tmp_path, monkeypatch, target):
    alice, _ = analysts
    ids = _make(alice)
    monkeypatch.chdir(tmp_path)
    alice.cli('export', **ids, output_dir=target, error='invalid_output_dir')
    assert not (tmp_path / 'chart.svg').exists()
    assert ' ' not in {p.name for p in tmp_path.iterdir()}  # Win32 normalizes a trailing space.
    if target.strip():
        assert not (tmp_path / target).exists()


def test_failed_or_changed_records_do_not_create_output_paths(analysts, tmp_path):
    alice, _ = analysts
    ids = _make(alice)
    failed = alice.cli('group', csv='x,y\na,oops', group='x', value='y', error='step_failed')['details']
    dest = tmp_path / 'bad'
    alice.cli('export', **_args(failed), output_dir=str(dest), error='step_failed')
    alice.cli('export', **ids, format='svg', output_dir=str(dest), error='invalid_argument')
    record, = (tmp_path / 'data/analysis').rglob(ids['run'] + '.json')
    record.write_bytes(b'{}')
    alice.cli('export', **ids, output_dir=str(dest), error='integrity_error')
    assert not dest.exists()


@pytest.mark.parametrize('case', ['name', 'missing', 'extra', 'size', 'hash', 'media', 'named'])
def test_recheck_artifact_names_types_and_bytes_before_writing(analysts, tmp_path, case, monkeypatch):
    alice, _ = analysts
    ids = _make(alice)
    opts = {'format': 'json'} if case == 'named' else {}
    bundle = alice.cli('export', **ids, **opts)
    files = bundle['files']
    if case == 'name':
        files['../escaped.txt'] = files.pop('report.txt')
    elif case == 'missing':
        del files['report.txt']
    elif case == 'extra':
        files['extra.txt'] = files['report.txt']
    elif case == 'named':
        bundle['result_sha256'] = '0' * 64
    else:
        key, value = {'size': ('bytes', True), 'hash': ('sha256', '0' * 64), 'media': ('media_type', 'text/html')}[case]
        files['report.txt'][key] = value
    monkeypatch.setattr(analysis.Workspace, 'export', lambda *args, **kwargs: bundle)
    dest = tmp_path / 'rejected'
    alice.cli('export', **ids, **opts, output_dir=str(dest), error='integrity_error')
    assert not dest.exists() and not (tmp_path / 'escaped.txt').exists()


@pytest.mark.parametrize('case', ['flush', 'late-winner', 'replace-first', 'edit-first'])
def test_mid_save_error_rolls_back_only_this_invocations_own_files(analysts, tmp_path, monkeypatch, case):
    import stat

    alice, _ = analysts
    ids = _make(alice)
    directory = tmp_path / 'receipt'
    directory.mkdir()
    other = directory / 'notes.csv'
    other.write_bytes(b'keep')
    sync = os.fsync
    writes = []

    def interrupt(fd):
        if stat.S_ISREG(os.fstat(fd).st_mode):
            writes.append(fd)
            assert not any((directory / name).exists() for name in ('groups.json', 'chart.svg', 'report.txt'))
            if len(writes) == 2 and case == 'flush':
                raise OSError('simulated partial write')
            if len(writes) == 3 and case == 'late-winner':
                (directory / 'chart.svg').write_bytes(b'another user')
        sync(fd)

    from operon import analysis_files
    original = analysis_files._lstat

    def interrupt_read(path, parent):
        if (case in ('replace-first', 'edit-first') and path.name == 'groups.json' and path.exists()
                and path.read_bytes() != b'another user'):
            if case == 'edit-first':
                path.write_bytes(b'another user')
            else:
                replacement = directory / 'other'
                replacement.write_bytes(b'another user')
                replacement.replace(path)
        return original(path, parent)

    monkeypatch.setattr(analysis_files, '_lstat', interrupt_read)
    monkeypatch.setattr(os, 'fsync', interrupt)
    expected = 'output_conflict' if case in ('late-winner', 'edit-first') else 'output_unavailable'
    alice.cli('export', **ids, output_dir=str(directory), error=expected)
    assert len(writes) == (2 if case == 'flush' else 3)
    expected_files = {'notes.csv': b'keep'}
    if case != 'flush':
        expected_files['chart.svg' if case == 'late-winner' else 'groups.json'] = b'another user'
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == expected_files


def test_concurrent_different_exports_never_mix_sets(analysts, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from operon.analysis_export import save_export

    alice, _ = analysts
    records = [_args(alice.cli('group', csv=CSV.replace(',9', f',{i}'), group='地区', value='净额'))
               for i in range(3)]
    candidates = [alice.cli('export', **ids) for ids in records]
    directory = tmp_path / '同一目录'
    barrier = Barrier(len(records))

    def writer(bundle):
        barrier.wait(timeout=15)
        try:
            return save_export(bundle, str(directory), named=False, protected=())
        except analysis.AnalysisError as error:
            assert error.code == 'output_conflict'
            return None

    with ThreadPoolExecutor(max_workers=len(records)) as pool:
        rows = list(pool.map(writer, candidates))
    winner, = [(r, data) for r, data in zip(rows, candidates) if r]
    verify_saved(winner[0], directory, winner[1])
    assert {p.name for p in directory.iterdir()} == set(winner[1]['files'])


@pytest.mark.parametrize('name', ['groups.json', 'chart.svg', 'report.txt'])
def test_partial_matching_set_is_never_mixed_with_other_files(analysts, tmp_path, name):
    alice, _ = analysts
    ids = _make(alice)
    dest = tmp_path / 'partial'
    dest.mkdir()
    bundle = alice.cli('export', **ids)
    (dest / name).write_bytes(bundle['files'][name]['content'].encode())
    before = snapshot(dest)
    alice.cli('export', **ids, output_dir=str(dest), error='output_conflict')
    assert snapshot(dest) == before


def test_output_parent_is_pinned_during_save(analysts, tmp_path, monkeypatch):
    import stat

    alice, _ = analysts
    ids = _make(alice)
    folder = tmp_path / 'original'
    moved = tmp_path / 'moved'
    foreign = tmp_path / 'foreign'
    foreign.mkdir()
    sync = os.fsync
    attempted = []

    def move(fd):
        sync(fd)
        if attempted or not stat.S_ISREG(os.fstat(fd).st_mode):
            return
        attempted.append(True)
        if os.name == 'nt':
            with pytest.raises(PermissionError):
                folder.rename(moved)
        else:
            folder.rename(moved)
            directory_link(folder, foreign)

    monkeypatch.setattr(os, 'fsync', move)
    if os.name == 'nt':
        verify_saved(alice.cli('export', **ids, output_dir=str(folder)), folder, alice.cli('export', **ids))
    else:
        alice.cli('export', **ids, output_dir=str(folder), error='output_unavailable')
        assert not list(moved.iterdir())
    assert attempted and not list(foreign.iterdir())


def test_concurrent_cli_processes_save_one_whole_export(analysts, tmp_path):
    import subprocess
    import sys
    from test_root_targets_visibility import _login

    alice, _ = analysts
    cases = [_args(alice.cli('group', csv=CSV.replace(',9', f',{i}'), group='地区', value='净额'))
             for i in range(4)]
    _login(tmp_path, 'alice', 'alice-Test-12345')
    dest = tmp_path / '同名导出'
    args = [sys.executable, '-B', '-m', 'operon.entry', '--json', '--root', str(tmp_path),
            'analysis', 'export', '--output-dir', str(dest)]
    clients = [subprocess.Popen([*args, '--capsule', c['capsule'], '--run', c['run']],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE) for c in cases]
    done = []
    for client, ids in zip(clients, cases):
        out, error = client.communicate(timeout=35)
        if not client.returncode:
            done.append((json.loads(out), ids))
        else:
            assert not out and json.loads(error)['error']['code'] == 'output_conflict'
    (receipt, winner), = done
    verify_saved(receipt, dest, alice.cli('export', **winner))
    assert {p.name for p in dest.iterdir()} == {'chart.svg', 'groups.json', 'report.txt'}
