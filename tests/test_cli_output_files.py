"""CLI file delivery for verified results. See docs/protocol/capsule-run.md."""

import hashlib
import io
import json
import os
from contextlib import contextmanager, redirect_stdout
from pathlib import Path

import pytest

from operonsi import analysis, command_catalog, entry, mcp_server, root_cli
from operonsi.bytecode import io_path
from test_analysis_queue import snapshot
from test_analysis_surfaces import analysts, provisioned
from test_analysis_sync_recovery import directory_link


CSV = '地区,净额\r\n"南,区",9\r\n北,-2\r\n北,6\r\n'


def _args(record):
    return {'capsule': record['capsule_id'], 'run': record['run_id']}


def _make(alice):
    return _args(alice.cli('group', csv=CSV, group='地区', value='净额'))


@pytest.mark.usefixtures("provisioned")
def test_writer_export_selects_one_verified_final_port(analysts, tmp_path, record_property):
    from operonsi.libraries import install_library, uninstall_library
    from scripts.build_official_library import LIBRARY, build
    from test_official_form_formats import _node

    alice, bob = analysts
    install_library(tmp_path / 'data', build(tmp_path / 'wheel'))
    graph = dict(graph_id='writers', inputs={'table': {'type': 'text', 'file': 'source.csv'}},
                 nodes=[_node('read_table', 'input.table', format='csv_no_header',
                              column_names='id,value', info_columns='id'),
                        _node('scale_features', 'read_table.form', dim='sample'),
                        _node('to_csv', 'scale_features.form'),
                        {**_node('to_csv', 'read_table.form'), 'id': 'unscaled'}],
                 outputs={'CON': 'to_csv.csv'})
    invalid = dict(graph, outputs=dict(graph['outputs'], other='scale_features.form'))
    for submit in (alice.cli, alice.http, alice.mcp):
        submit('save', graph=json.dumps(invalid), error='invalid_graph')
    revision = alice.mcp('save', graph=json.dumps(graph))['revision']
    inputs = json.dumps({'table': '001,2\n1,6\n"西,侧",\n'})
    capsule = alice.cli('build', revision=revision, inputs=inputs)['capsule_id']
    record = alice.http('run', capsule=capsule)
    assert record['result'].keys() == {'CON', 'unscaled.csv'}
    assert all('form' not in step['outputs'] for step in record['steps'])
    ids = _args(record)
    uninstall_library(tmp_path / 'data', LIBRARY['name'], LIBRARY['version'])
    expected = 'value,id\r\n-1.0,001\r\n1.0,1\r\n,"西,侧"\r\n'.encode()
    before = snapshot(tmp_path / 'data/analysis')
    bundle = alice.cli('export', **ids, output='CON')
    assert bundle == {**{k: record[k] for k in ('capsule_id', 'run_id', 'revision', 'result_sha256', 'status')},
                      'output': 'CON', 'files': {'result.csv': {
                          'content': expected.decode(), 'bytes': len(expected), 'media_type': 'text/csv',
                          'sha256': hashlib.sha256(expected).hexdigest()}}}
    for read in (alice.http, alice.mcp, alice.cli):
        assert read('export', **ids, output='CON') == bundle
        raw = read('export', **ids, output='unscaled.csv')
        assert raw['files']['result.csv']['content'] == 'value,id\r\n2.0,001\r\n6.0,1\r\n,"西,侧"\r\n'
        read('export', **ids, output='scale_features.form', error='invalid_argument')
        read('export', **ids, output='to_csv.csv', error='invalid_argument')
        read('export', **ids, output='CON', format='json', error='invalid_argument')
    bob.http('export', **ids, output='CON', error='not_found')
    dest = tmp_path / '结果'
    saved = alice.cli('export', **ids, output='CON', output_dir=str(dest))
    assert list(dest.iterdir()) == [dest / 'result.csv']
    hashes = verify_saved(saved, dest, bundle)
    assert alice.cli('export', **ids, output='CON', output_dir=str(dest)) == saved
    alice.cli('export', **ids, output='unscaled.csv', output_dir=str(dest), error='output_conflict')
    assert (dest / 'result.csv').read_bytes() == expected
    assert snapshot(tmp_path / 'data/analysis') == before
    record_property('writer_delivery', json.dumps(dict(**ids, revision=revision, output='CON',
                                                      files=hashes, acceptance=False)))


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
@pytest.mark.usefixtures("provisioned")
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
        if format_args:
            assert bundle['files'].keys() == {'outputs.json'}
        else:
            assert bundle['groups_source'] == 'grouped.groups' and 'group_log' not in bundle
            assert bundle['files'].keys() == {'chart.svg', 'report.txt'}
        summary = alice.cli('export', **ids, **format_args, output_dir=arg)
        verify_saved(summary, path, bundle)
        stamps = {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in io_path(path).iterdir()}
        assert alice.cli('export', **ids, **format_args, output_dir=arg) == summary
        assert {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in io_path(path).iterdir()} == stamps
    assert set(stamps) == {'report.txt', 'chart.svg', 'outputs.json'}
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
@pytest.mark.usefixtures("provisioned")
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
@pytest.mark.usefixtures("provisioned")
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
@pytest.mark.usefixtures("provisioned")
def test_no_export_into_root_storage_or_unspecified_location(analysts, tmp_path, monkeypatch, target):
    alice, _ = analysts
    ids = _make(alice)
    monkeypatch.chdir(tmp_path)
    alice.cli('export', **ids, output_dir=target, error='invalid_output_dir')
    assert not (tmp_path / 'chart.svg').exists()
    assert ' ' not in {p.name for p in tmp_path.iterdir()}  # Win32 normalizes a trailing space.
    if target.strip():
        assert not (tmp_path / target).exists()


@pytest.mark.usefixtures("provisioned")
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
@pytest.mark.usefixtures("provisioned")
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
@pytest.mark.usefixtures("provisioned")
def test_mid_save_error_rolls_back_only_this_invocations_own_files(analysts, tmp_path, monkeypatch, case):
    from operonsi import analysis_export

    alice, _ = analysts
    ids = _make(alice)
    directory = tmp_path / 'receipt'
    directory.mkdir()
    other = directory / 'notes.csv'
    other.write_bytes(b'keep')
    write = analysis_export._write_staged
    writes = []

    def interrupt(stream, temp, data):
        writes.append(temp)
        assert not any((directory / name).exists() for name in ('groups.json', 'chart.svg', 'report.txt'))
        info = write(stream, temp, data)
        if len(writes) == 2 and case == 'flush':
            raise OSError('simulated flush failure')
        if len(writes) == 2 and case == 'late-winner':
            (directory / 'report.txt').write_bytes(b'another user')
        return info

    from operonsi import analysis_files
    original = analysis_files._lstat

    def interrupt_read(path, parent):
        if (case in ('replace-first', 'edit-first') and path.name == 'chart.svg' and path.exists()
                and path.read_bytes() != b'another user'):
            if case == 'edit-first':
                path.write_bytes(b'another user')
            else:
                replacement = directory / 'other'
                replacement.write_bytes(b'another user')
                replacement.replace(path)
        return original(path, parent)

    monkeypatch.setattr(analysis_files, '_lstat', interrupt_read)
    monkeypatch.setattr(analysis_export, '_write_staged', interrupt)
    expected = 'output_conflict' if case in ('late-winner', 'edit-first') else 'output_unavailable'
    alice.cli('export', **ids, output_dir=str(directory), error=expected)
    assert len(writes) == 2
    expected_files = {'notes.csv': b'keep'}
    if case != 'flush':
        expected_files['report.txt' if case == 'late-winner' else 'chart.svg'] = b'another user'
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == expected_files


@pytest.mark.usefixtures("provisioned")
def test_concurrent_different_exports_never_mix_sets(analysts, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from operonsi.analysis_export import save_export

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


@pytest.mark.parametrize('name', ['chart.svg', 'report.txt'])
@pytest.mark.usefixtures("provisioned")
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


@pytest.mark.usefixtures("provisioned")
def test_output_parent_is_pinned_during_save(analysts, tmp_path, monkeypatch):
    from operonsi import analysis_export

    alice, _ = analysts
    ids = _make(alice)
    folder = tmp_path / 'original'
    moved = tmp_path / 'moved'
    foreign = tmp_path / 'foreign'
    foreign.mkdir()
    write = analysis_export._write_staged
    attempted = []

    def move(stream, temp, data):
        info = write(stream, temp, data)
        if attempted:
            return info
        attempted.append(True)
        if os.name == 'nt':
            with pytest.raises(PermissionError):
                folder.rename(moved)
        else:
            folder.rename(moved)
            directory_link(folder, foreign)
        return info

    monkeypatch.setattr(analysis_export, '_write_staged', move)
    if os.name == 'nt':
        verify_saved(alice.cli('export', **ids, output_dir=str(folder)), folder, alice.cli('export', **ids))
    else:
        alice.cli('export', **ids, output_dir=str(folder), error='output_unavailable')
        assert not list(moved.iterdir())
    assert attempted and not list(foreign.iterdir())


@pytest.mark.usefixtures("provisioned")
def test_concurrent_cli_processes_save_one_whole_export(analysts, tmp_path):
    import subprocess
    import sys
    from test_root_targets_visibility import _login

    alice, _ = analysts
    cases = [_args(alice.cli('group', csv=CSV.replace(',9', f',{i}'), group='地区', value='净额'))
             for i in range(4)]
    _login(tmp_path, 'alice', 'alice-Test-12345')
    dest = tmp_path / '同名导出'
    args = [sys.executable, '-B', '-m', 'operonsi.entry', '--json', '--root', str(tmp_path),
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
    assert {p.name for p in dest.iterdir()} == {'chart.svg', 'report.txt'}


# Stop after a real exclusive publication and before CLI output. The process
# is killed by its parent, so Python context manager cleanup cannot run.
_PAUSE_EXPORT = """
from operonsi import analysis_export, analysis_files, entry
from pathlib import Path
import os, sys, time

marker, folder, stage, *args = sys.argv[1:]
def stall():
    Path(marker).touch()
    time.sleep(90)

original = analysis_files._lstat
def pause(path, fd):
    state = original(path, fd)
    if path.name == stage and path.parent == Path(folder):
        stall()
    return state

write, link = analysis_export._write_staged, os.link
def flushed(stream, temp, data):
    info = write(stream, temp, data)
    if stage == 'flushed' and Path(temp).name.endswith('-chart.svg.tmp'):
        stall()
    return info

def linked(src, dst, **kwargs):
    link(src, dst, **kwargs)
    if stage == 'linked' and dst == 'chart.svg':
        stall()

move = analysis_export._move_staged
def moving(folder, parent, verify, temp, staged, name):
    if stage == 'before-final' and name == 'report.txt':
        stall()
    return move(folder, parent, verify, temp, staged, name)

analysis_files._lstat = pause
analysis_export._move_staged = moving
analysis_export._write_staged, os.link = flushed, linked
sys.exit(entry.main(args))
"""


@contextmanager
def _paused_export(marker, folder, stage, args, *, prefix, env=None, cwd=None):
    import subprocess
    import time

    cmd = [*prefix, '-c', _PAUSE_EXPORT, str(marker), str(folder), stage, *args]
    assert not marker.exists()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                          env=env, cwd=cwd) as process:
        try:
            deadline = time.monotonic() + 60
            while not marker.exists():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(.02)
            yield
        finally:
            if process.poll() is None:
                process.kill()
            output, _ = process.communicate(timeout=15)
        assert process.returncode and not output


def resume_delivery(app, marker, directory, stage, args, reference):
    """Kill the installed CLI after real publication and retry with the normal launcher."""
    assert '--output-dir' in args and str(directory) in args
    command = ['--root', str(app.root), '--json', *args]
    prefix = app.host[:app.host.index('-m')]
    before = snapshot(directory)
    with _paused_export(marker, directory, stage, command, prefix=prefix, cwd=app.cwd, env=app.env):
        pass
    if stage == 'outputs.json':
        names = ['outputs.json']
    elif 'groups_source' in reference:
        names = ['chart.svg', 'report.txt']
    else:
        names = ['groups.json', 'chart.svg', 'report.txt']
    assert reference['files'].keys() == set(names)
    visible = names[:names.index(stage) + 1]
    saved = {p: row for p, row in snapshot(directory).items() if p.name in reference['files']}
    assert set(saved) == {Path(name) for name in visible}
    assert len(list(directory.glob('.operonsi-*.tmp'))) == len(names) - len(visible)
    for name, (_, content) in saved.items():
        assert content == reference['files'][name.name]['content'].encode('utf-8')
    summary = app.call(*args)
    hashes = verify_saved(summary, directory, reference)
    after = snapshot(directory)
    assert all(after[p] == row for p, row in {**before, **saved}.items())
    assert set(after) == set(before) | {Path(name) for name in names}
    return summary, {'run': reference['run_id'], 'files': hashes, 'published': visible,
                     'timestamps_unchanged': True}


def _export_args(root, ids, directory, stage):
    extra = ['--format', 'json'] if stage == 'outputs.json' else []
    return ['--root', str(root), '--json', 'analysis', 'export', '--capsule', ids['capsule'],
            '--run', ids['run'], '--output-dir', str(directory), *extra]


def _crash_export(tmp_path, ids, directory, stage):
    import sys

    args = _export_args(tmp_path, ids, directory, stage)
    with _paused_export(tmp_path / ('paused-' + stage), directory, stage, args, prefix=[sys.executable, '-B']):
        pass
    return args


@pytest.mark.parametrize('stage', ['chart.svg', 'report.txt', 'outputs.json'])
@pytest.mark.usefixtures("provisioned")
def test_interrupted_export_resumes_only_its_own_verified_bytes(analysts, tmp_path, stage, record_property):
    import subprocess
    import sys
    from test_root_targets_visibility import _login

    alice, _ = analysts
    ids = _make(alice)
    _login(tmp_path, 'alice', 'alice-Test-12345')
    special = {'format': 'json'} if stage == 'outputs.json' else {}
    expected = alice.cli('export', **ids, **special)
    folder = tmp_path / '中断后的结果'
    folder.mkdir()
    (folder / 'my notes').write_bytes(b'do not touch')
    before = snapshot(tmp_path / 'data/analysis')
    args = _crash_export(tmp_path, ids, folder, stage)
    unfinished = {k: v for k, v in snapshot(folder).items() if k.name in expected['files']}
    assert Path(stage) in unfinished
    order = ('outputs.json',) if special else ('chart.svg', 'report.txt')
    assert set(unfinished) == {Path(s) for s in order[:order.index(stage) + 1]}
    proc = subprocess.run([sys.executable, '-B', '-m', 'operonsi.entry', *args], capture_output=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    hashes = verify_saved(json.loads(proc.stdout), folder, expected)
    assert set(p.name for p in folder.iterdir()) == {'my notes', *hashes}
    after = snapshot(folder)
    assert (folder / 'my notes').read_bytes() == b'do not touch'
    assert all(after[k] == v for k, v in unfinished.items())
    assert snapshot(tmp_path / 'data/analysis') == before
    record_property('interrupted_' + stage, json.dumps({'published': len(unfinished), 'files': hashes,
                                                        'run': ids['run'], 'capsule': ids['capsule']}))


@pytest.mark.parametrize('stage', ['flushed', pytest.param('linked', marks=pytest.mark.skipif(
    os.name != 'posix', reason='Windows rename has no two-link interval'))])
@pytest.mark.usefixtures("provisioned")
def test_retry_after_a_flushed_staging_file_or_interrupted_link(analysts, tmp_path, stage):
    from test_root_targets_visibility import _login

    alice, _ = analysts
    ids = _make(alice)
    _login(tmp_path, 'alice', 'alice-Test-12345')
    expected = alice.cli('export', **ids)
    folder = tmp_path / '早期恢复'
    _crash_export(tmp_path, ids, folder, stage)
    pending = list(folder.glob('.operonsi-*.tmp'))
    if stage == 'linked':
        assert len(pending) == 2 and (folder / 'chart.svg').stat().st_nlink == 2
    else:
        assert len(pending) == 1 and not (folder / 'chart.svg').exists()
    verify_saved(alice.cli('export', **ids, output_dir=str(folder)), folder, expected)
    assert set(p.name for p in folder.iterdir()) == set(expected['files'])


@pytest.mark.parametrize('case', ['different-run', 'moved', 'tampered', 'changed', 'link', 'missing', 'foreign-link'])
@pytest.mark.usefixtures("provisioned")
def test_wrong_run_directory_or_modified_staging_never_adopted(analysts, tmp_path, case):
    import shutil
    from test_root_targets_visibility import _login

    alice, _ = analysts
    ids = _make(alice)
    _login(tmp_path, 'alice', 'alice-Test-12345')
    folder = tmp_path / '恢复边界'
    _crash_export(tmp_path, ids, folder, 'chart.svg')
    pending, = folder.glob('.operonsi-*-report.txt.tmp')
    foreign = tmp_path / 'foreign'
    foreign.mkdir()
    if case == 'different-run':
        ids = _args(alice.cli('run', capsule=ids['capsule']))
    elif case == 'moved':
        folder = shutil.copytree(folder, tmp_path / 'another')
    elif case == 'changed':
        (folder / 'chart.svg').write_bytes(b'manual')
    elif case == 'tampered':
        pending.write_bytes(b'!' + pending.read_bytes()[1:])
    elif case == 'foreign-link':
        os.link(folder / 'chart.svg', foreign / 'copy')
    else:
        pending.rename(foreign / 'original')
        if case == 'link':
            directory_link(pending, foreign)
    before, other = snapshot(folder), snapshot(foreign)
    alice.cli('export', **ids, output_dir=str(folder), error='output_conflict')
    assert snapshot(folder) == before and snapshot(foreign) == other
    assert not (folder / 'report.txt').exists()


@pytest.mark.parametrize('case', ['truncated', 'different-run', 'copied'])
@pytest.mark.usefixtures("provisioned")
def test_first_stage_never_resumes_incomplete_bytes_or_another_delivery(analysts, tmp_path, case):
    import shutil
    from test_root_targets_visibility import _login

    alice, _ = analysts
    ids = _make(alice)
    _login(tmp_path, 'alice', 'alice-Test-12345')
    folder = tmp_path / '中途'
    _crash_export(tmp_path, ids, folder, 'flushed')
    pending, = folder.iterdir()
    if case == 'truncated':
        pending.write_bytes(pending.read_bytes()[:5])
    elif case == 'different-run':
        ids = _args(alice.cli('run', capsule=ids['capsule']))
    else:
        folder = shutil.copytree(folder, tmp_path / 'copy')
    before = snapshot(folder)
    alice.cli('export', **ids, output_dir=str(folder), error='output_conflict')
    assert snapshot(folder) == before
    fresh = tmp_path / '重新导出'
    verify_saved(alice.cli('export', **ids, output_dir=str(fresh)), fresh, alice.cli('export', **ids))


@pytest.mark.parametrize('stage', ['flushed', 'chart.svg'])
@pytest.mark.usefixtures("provisioned")
def test_resume_remains_retryable_if_publication_fails_again(analysts, tmp_path, monkeypatch, stage):
    from test_root_targets_visibility import _login

    alice, _ = analysts
    ids = _make(alice)
    _login(tmp_path, 'alice', 'alice-Test-12345')
    folder = tmp_path / '连续中断'
    _crash_export(tmp_path, ids, folder, stage)
    original = snapshot(folder)
    action = 'rename' if os.name == 'nt' else 'link'
    publish = getattr(os, action)
    attempts = []

    def interrupt(src, dst, **kwargs):
        if Path(dst).name == 'report.txt':
            attempts.append(True)
            raise OSError('publication interrupted')
        publish(src, dst, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, action, interrupt)
        alice.cli('export', **ids, output_dir=str(folder), error='output_unavailable')
    assert attempts == [True]
    expected = alice.cli('export', **ids)
    verify_saved(alice.cli('export', **ids, output_dir=str(folder)), folder, expected)
    assert set(p.name for p in folder.iterdir()) == set(expected['files'])
    assert all(snapshot(folder)[name] == original[name] for name in original if name.name in expected['files'])


@pytest.mark.parametrize('stage', ['flushed', 'chart.svg'])
@pytest.mark.usefixtures("provisioned")
def test_other_client_cannot_take_the_live_writers_staging_files(analysts, tmp_path, stage):
    import sys
    from test_root_targets_visibility import _login

    alice, _ = analysts
    ids = _make(alice)
    _login(tmp_path, 'alice', 'alice-Test-12345')
    folder = tmp_path / '活跃导出'
    args = _export_args(tmp_path, ids, folder, stage)
    with _paused_export(tmp_path / 'paused', folder, stage, args, prefix=[sys.executable, '-B']):
        names = set(p.name for p in folder.iterdir())
        alice.cli('export', **ids, output_dir=str(folder), error='output_conflict')
        assert set(p.name for p in folder.iterdir()) == names
        other = tmp_path / '另一目录'
        verify_saved(alice.cli('export', **ids, output_dir=str(other)), other, alice.cli('export', **ids))
    verify_saved(alice.cli('export', **ids, output_dir=str(folder)), folder, alice.cli('export', **ids))
    assert set(p.name for p in folder.iterdir()) == {'chart.svg', 'report.txt'}


@pytest.mark.usefixtures("provisioned")
def test_recheck_prior_staging_bytes_before_publication(analysts, tmp_path, monkeypatch):
    from operonsi import analysis_export
    from test_root_targets_visibility import _login

    alice, _ = analysts
    ids = _make(alice)
    _login(tmp_path, 'alice', 'alice-Test-12345')
    folder = tmp_path / '发布前'
    _crash_export(tmp_path, ids, folder, 'flushed')
    first, = folder.iterdir()
    changed = b'!' + first.read_bytes()[1:]
    write = analysis_export._write_staged

    def edit(stream, temp, data):
        info = write(stream, temp, data)
        first.write_bytes(changed)
        return info

    monkeypatch.setattr(analysis_export, '_write_staged', edit)
    alice.cli('export', **ids, output_dir=str(folder), error='output_conflict')
    assert first.read_bytes() == changed and not (folder / 'chart.svg').exists()


@pytest.mark.usefixtures("provisioned")
def test_only_one_client_completes_recovery_after_another_interruption(analysts, tmp_path):
    import sys
    from test_root_targets_visibility import _login

    alice, _ = analysts
    ids = _make(alice)
    _login(tmp_path, 'alice', 'alice-Test-12345')
    directory = tmp_path / '接手恢复'
    args = _crash_export(tmp_path, ids, directory, 'chart.svg')
    first = snapshot(directory)[Path('chart.svg')]
    with _paused_export(tmp_path / 'resuming', directory, 'before-final', args, prefix=[sys.executable, '-B']):
        before = snapshot(directory)
        alice.cli('export', **ids, output_dir=str(directory), error='output_conflict')
        assert snapshot(directory) == before and not (directory / 'report.txt').exists()
    bundle = alice.cli('export', **ids)
    verify_saved(alice.cli('export', **ids, output_dir=str(directory)), directory, bundle)
    assert snapshot(directory)[Path('chart.svg')] == first
    assert set(p.name for p in directory.iterdir()) == set(bundle['files'])


@pytest.mark.skipif(os.name != 'posix', reason='Windows publishes by rename')
@pytest.mark.usefixtures("provisioned")
def test_error_while_detaching_second_name_does_not_strand_a_partial_set(analysts, tmp_path, monkeypatch):
    alice, _ = analysts
    ids = _make(alice)
    folder = tmp_path / '短暂错误'
    events = []
    unlink = os.unlink

    def fail_once(path, **kwargs):
        if not events and str(path).endswith('-chart.svg.tmp'):
            events.append(True)
            raise OSError('temporary failure')
        unlink(path, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'unlink', fail_once)
        alice.cli('export', **ids, output_dir=str(folder), error='output_unavailable')
    assert events
    bundle = alice.cli('export', **ids)
    verify_saved(alice.cli('export', **ids, output_dir=str(folder)), folder, bundle)
    assert set(p.name for p in folder.iterdir()) == set(bundle['files'])
