"""Point users at their own saved work without opening plans or results. See docs/protocol/capsule.md."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from operonsi import analysis, mcp_server, root_inventory
from operonsi.accounts import Accounts
from runtime_assets import install, supply_portable
from test_analysis_http_mcp import gateway
from test_analysis_queue import snapshot
from test_analysis_sync_recovery import directory_link
from test_codex_mcp_live import _codex, _payload, native_client
from test_root_targets_visibility import _invoke, _login, _seed
from test_studio_analysis_live import studio_chrome
from test_web_v0 import _owner_headers
from src.web.v0 import create_app


def _local(payload):
    local, = (r for r in payload['targets'] if r['local'])
    return local


def _cli(root):
    code, output, _ = _invoke(root, ['--json', 'root', 'targets'])
    assert code == 0
    return _local(json.loads(output))


def _via_key(root, key):
    return _local(mcp_server.dispatch_tool(root, key, 'root.targets', {}))


@pytest.fixture
def reader(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    accounts.create('owner', 'owner', password='Owner-Test-12345')
    user = accounts.create('alice', 'agent', password='Alice-Test-12345')['account']
    _login(tmp_path, 'alice', 'Alice-Test-12345')
    return accounts, analysis.Workspace(accounts.data_root, user)


@pytest.mark.parametrize('state', ['empty', 'revision', 'orphan', 'frozen', 'no_graph', 'unavailable'])
def test_local_handoff_uses_only_own_analysis_index_and_no_legacy_or_remote_search(
        tmp_path, reader, monkeypatch, state):
    accounts, ws = reader
    if state in ('revision', 'orphan'):
        saved = ws.save(json.dumps(analysis._group_graph('甲', '乙')))
        if state == 'orphan':
            (ws.graphs / (saved['revision'] + '.json')).rename(tmp_path / 'offline')
            assert ws.list() == {'graphs': [], 'capsules': [], 'unavailable_count': 1}
    elif state in ('frozen', 'no_graph'):
        install(ws.data)
        first = ws.group('甲,乙\nprivate-entry-128,11', '甲', '乙')
        if state == 'no_graph':
            ws.graphs.rename(tmp_path / 'offline')
    elif state == 'unavailable':
        ws.base.parent.mkdir()
        other = tmp_path / 'offline'
        other.mkdir()
        directory_link(ws.base, other)
    else:
        (ws.base / 'requests').mkdir(parents=True)
        (ws.base / 'graphs').mkdir()
        (ws.graphs / 'edit.lock').touch()
        (ws.graphs / 'draft.json').write_bytes(b'{}')
        (ws.base / 'capsules' / 'cap_incomplete').mkdir(parents=True)
    expected = 'present' if state not in ('empty', 'unavailable') else state
    next_action = {'empty': 'analysis.discover', 'unavailable': None}.get(state, 'analysis.list')
    own_key, owner_key = (accounts.issue_mcp_key(a)['key'] for a in ('alice', 'owner'))
    before = snapshot(ws.base)
    monkeypatch.setattr(analysis, 'TABLES', tmp_path / 'removed')
    monkeypatch.setattr(analysis, '_read', lambda *_: pytest.fail('discovery must not open analysis bodies'))
    monkeypatch.setattr(analysis.Workspace, 'list', lambda *_: pytest.fail('discovery must not verify every plan'))
    with TestClient(create_app(tmp_path)) as web:
        headers = _owner_headers(web, username='alice', password='Alice-Test-12345')
        response = web.post('/api/execute', headers=headers, json={'command': 'root.targets', 'args': {}})
        local = _local(response.raise_for_status().json()['result'])
        for row in (_cli(tmp_path), local, _via_key(tmp_path, own_key)):
            assert row['analysis_history'] == expected and row['next_action'] == next_action
            assert row['table_library']['state'] == 'absent'
            for private in ('private-entry-128', str(ws.base), 'grouped_csv', 'plan.json'):
                assert private not in json.dumps(row)
            if state in ('frozen', 'no_graph'):
                assert not any(first[k] in str(row) for k in ('run_id', 'capsule_id', 'revision'))
        owner = _via_key(tmp_path, owner_key)
        assert owner['analysis_history'] == 'empty' and owner['next_action'] == 'analysis.discover'
    code, text, _ = _invoke(tmp_path, ['root', 'targets'])
    assert code == 0 and f'analysis history: {expected}' in text and 'historical capsules' in text
    assert snapshot(ws.base) == before


def test_only_a_historical_capsule_does_not_lead_to_an_empty_analysis_search(tmp_path):
    root, accounts, ids = _seed(tmp_path)
    _login(root, 'analyst80', 'analyst-pass-1')
    local = _cli(root)
    assert local['analysis_history'] == 'empty' and local['next_action'] == 'capsule.list'
    assert [c['capsule_id'] for c in local['capsules']] == [ids['analyst80']]
    code, text, _ = _invoke(root, ['--json', 'capsule', 'list'])
    assert code == 0 and ids['analyst80'] in text and ids['lima80'] not in text
    user = accounts._peer_account('analyst80')
    ws = analysis.Workspace(accounts.data_root, user)
    ws.save(json.dumps(analysis._group_graph('区域', '收入')))
    assert _cli(root)['next_action'] == 'analysis.list'
    key = accounts.issue_mcp_key('analyst80', scope='root.targets,capsule.list')['key']
    scoped = _via_key(root, key)
    assert scoped['next_action'] == 'capsule.list' and 'analysis_history' not in scoped


@pytest.mark.parametrize('scope, expected', [
    ('root.targets', None),
    ('root.targets,analysis.discover', 'analysis.discover'),
    ('root.targets,analysis.list', 'analysis.list'),
    ('root.targets,analysis.*', 'analysis.list'),
])
def test_target_discovery_uses_only_the_history_scopes_granted_to_codex(tmp_path, monkeypatch, scope, expected):
    root, accounts, ids = _seed(tmp_path)
    account = accounts._peer_account('analyst80')
    ws = analysis.Workspace(accounts.data_root, account)
    install(ws.data)
    ws.group('区域,收入\n甲,1', '区域', '收入')
    key = accounts.issue_mcp_key('analyst80', scope=scope)['key']

    def deny(*args, **kwargs):
        pytest.fail('target discovery read an index outside the granted scope')

    monkeypatch.setattr(root_inventory, '_capsule_rows', deny)
    if expected != 'analysis.list':
        monkeypatch.setattr(analysis.Workspace, 'history_state', deny)
    local = _via_key(root, key)
    assert local['next_action'] == expected
    assert not local.get('capsules') and ids['analyst80'] not in str(local)
    if expected == 'analysis.list':
        assert local['analysis_history'] == 'present'
    else:
        assert 'analysis_history' not in local


def test_recreated_user_does_not_inherit_the_hint_and_signed_out_targets_do_not_probe(tmp_path, reader, monkeypatch):
    accounts, ws = reader
    install(ws.data)
    ws.group('区域,收入\n甲,1', '区域', '收入')
    assert _cli(tmp_path)['analysis_history'] == 'present'
    accounts.delete('alice')
    accounts.create('alice', 'agent', password='Fresh-Test-12345')
    _login(tmp_path, 'alice', 'Fresh-Test-12345')
    assert _cli(tmp_path)['analysis_history'] == 'empty'
    assert _invoke(tmp_path, ['logout'])[0] == 0
    monkeypatch.setattr(analysis.Workspace, 'history_state', lambda *_: pytest.fail('unsigned history read'))
    code, output, error = _invoke(tmp_path, ['--json', 'root', 'targets'])
    assert code == 3 and not output and json.loads(error)['error']['code'] == 'not_logged_in'
    assert 'analysis_history' not in error


@native_client
@pytest.mark.parametrize('gateway', [('root.targets,analysis.list', False)], indirect=True)
def test_codex_uses_the_hinted_tool_without_opening_a_run(gateway, tmp_path, record_property):
    config, admin, cli, key_id = gateway
    install(tmp_path / 'data')
    cli('logout')
    cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')
    row = cli('analysis', 'group', '--group', '地区', '--value', '金额', '--csv', '地区,金额\n甲,2')
    expected = cli('analysis', 'list')
    with _codex(config, tmp_path / '入口', family='root') as (tools, call):
        assert set(tools) == {'root__targets', 'analysis__list'}
        local = _local(_payload(call('targets')))
        assert local['analysis_history'] == 'present' and local['next_action'] == 'analysis.list'
        assert row['run_id'] not in json.dumps(local)
    with _codex(config, tmp_path / '接手') as (tools, call):
        assert _payload(call(local['next_action'].split('.')[1])) == expected
    assert cli('analysis', 'list') == expected
    cli('logout')
    cli('login', '--user', 'owner', '--password-stdin', stdin='Owner-Test-12345\n')
    limited = cli('mcp-token', 'issue', '--account', 'alice', '--scope', 'root.targets')
    admin.post('/api/mcp-service', json={'key_id': limited['key_id']}).raise_for_status()
    cli('mcp-token', 'revoke', key_id)
    with _codex(limited['mcp_config']['mcpServers']['operonsi'], tmp_path / '仅位置', family='root') as (tools, call):
        assert set(tools) == {'root__targets'}
        restricted = _local(_payload(call('targets')))
        assert 'analysis_history' not in restricted and restricted['next_action'] is None
    cli('mcp-token', 'revoke', limited['key_id'])
    record_property('entry', json.dumps({'next': local['next_action'], 'visible': len(expected['capsules']),
                                        'restricted': restricted['next_action']}))


@native_client
def test_reopen_from_overview_after_removal_with_one_damaged_run(tmp_path, record_property, studio_chrome):
    from test_codex_portable_peer_live import Initiator, _browser, _login as login_web, _verify_downloads
    from test_codex_queue_live import _select
    from test_codex_sync_recovery_live import _tables

    app = Initiator(tmp_path, record_property)
    cli = app.call
    portable = app.proof['mode'] == 'portable'
    if portable:
        app.login('owner', app.owner)
        try:
            supply_portable(app, tmp_path)
        finally:
            cli('logout')
    else:
        install(app.root / 'data')
    app.login('alice', app.analyst)
    try:
        initial = _local(cli('root', 'targets'))
        assert initial['analysis_history'] == 'empty' and initial['next_action'] == 'analysis.discover'
        if portable:
            _tables(app, 'install')
        table = '地区,净额\n"南,区",9\n北,-2\n北,6\n'
        first = cli('analysis', 'group', '--group', '地区', '--value', '净额', '--csv-stdin', stdin=table)
        capsule, run = first['capsule_id'], first['run_id']
        sibling = cli('analysis', 'run', '--capsule', capsule)
        bundle = cli('analysis', 'export', '--capsule', capsule, '--run', run)
    finally:
        cli('logout')
    if portable:
        _tables(app, 'remove')
    base, = (app.root / 'data/analysis').iterdir()
    damaged = base / 'capsules' / capsule / 'runs' / (sibling['run_id'] + '.json')
    damaged.write_bytes(b'{}')
    before = snapshot(base)
    scope = 'root.targets,analysis.list,analysis.result,analysis.export'
    with app.serve() as web:
        app.login('owner', app.owner)
        try:
            login_web(web, 'owner', app.owner)
            config, key_id = _select(cli, web, scope)
            try:
                started = time.monotonic()
                with _codex(config, tmp_path / '位置', family='root') as (tools, call):
                    assert set(tools) == {'root__targets', 'analysis__list', 'analysis__result', 'analysis__export'}
                    local = _local(_payload(call('targets')))
                    seconds = round(time.monotonic() - started, 3)
                    assert local['analysis_history'] == 'present' and local['next_action'] == 'analysis.list'
                    if portable:
                        assert local['table_library']['state'] == 'absent'
                with _codex(config, tmp_path / '只读') as (_, call):
                    search = _payload(call('list', group='地区', value='净额'))
                    assert search['unavailable_count'] == 1 and [r['run_id'] for r in search['matches']] == [run]
                    assert _payload(call('result', capsule=capsule, run=run)) == first
                    assert _payload(call('export', capsule=capsule, run=run)) == bundle
            finally:
                cli('mcp-token', 'revoke', key_id)
                assert web.post('/mcp', headers=config['headers'], json={}).status_code == 401
                web.post('/api/auth/logout', json={}).raise_for_status()
        finally:
            cli('logout')
    with app.serve() as web:
        login_web(web, 'alice', app.analyst)
        try:
            result = web.post('/api/execute', json={'command': 'root.targets', 'args': {}})
            assert _local(result.raise_for_status().json()['result'])['analysis_history'] == 'present'
            reply = web.post('/api/execute', json={'command': 'analysis.export', 'args': {'capsule': capsule, 'run': run}})
            assert reply.raise_for_status().json()['result'] == bundle
        finally:
            web.post('/api/auth/logout', json={}).raise_for_status()
        with _browser(web, tmp_path, studio_chrome) as browser:
            shown = browser('history', password=app.analyst, capsule=capsule, run=run)
            verified = _verify_downloads(browser, tmp_path, shown, capsule, run, bundle)
    from test_cli_output_files import resume_delivery

    app.login('alice', app.analyst)
    try:
        path = tmp_path / '分析 导出' / '已复核'
        flags = ('--capsule', capsule, '--run', run)
        copied, resumed = {}, []
        for extra in ((), ('--format', 'json')):
            reference = cli('analysis', 'export', *flags, *extra)
            args = ('analysis', 'export', *flags, *extra, '--output-dir', str(path))
            stage = 'outputs.json' if extra else ('chart.svg' if 'groups_source' in reference else 'groups.json')
            first_copy, proof = resume_delivery(app, tmp_path / ('paused-' + stage), path, stage, args, reference)
            resumed.append(proof)
            copied.update(proof['files'])
            unchanged = snapshot(path)
            assert cli(*args) == first_copy
            assert snapshot(path) == unchanged
        assert {name: copied[name] for name in bundle['files']} == verified['files']
        assert copied['outputs.json'] == first['result_sha256']
        record_property('cli_resume', json.dumps(resumed))
        record_property('cli_saved', json.dumps({'run': run, 'files': copied, 'repeat_unchanged': True}))
    finally:
        cli('logout')
    assert snapshot(base) == before
    assert not (app.root / 'data/root/session.json').exists()
    record_property('reopen', json.dumps({'seconds': seconds, 'verified': verified,
                                         'unavailable_count': search['unavailable_count'], 'library_removed': portable}))
