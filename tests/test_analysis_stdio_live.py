"""Real stdio/CLI/loopback handoff for docs/protocol/{graph,capsule-run}.md."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from xml.etree import ElementTree

import httpx
import pytest
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from operonsi.accounts import Accounts
from src.web.v0 import create_app
from test_analysis_surfaces import provisioned


pytestmark = pytest.mark.usefixtures("provisioned")
SOURCE = Path(__file__).resolve().parents[1]
CSV = ('门店,收入,支出\r\n"东,""一""",7,2\r\n北&西,-5,\r\n'
       '"东,""一""",,8\r\n北&西,2,3\r\n"东,""一""",3,-1\r\n')
INPUTS = json.dumps({'csv': CSV}, ensure_ascii=False)


@pytest.fixture
def live_root(tmp_path, monkeypatch):
    for name in tuple(os.environ):
        if name.startswith('OPERONSI_'):
            monkeypatch.delenv(name, raising=False)
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    accounts.create('owner', 'owner')
    password = 'Agent-Test-12345'
    accounts.create('agent1', 'agent', password=password)
    base = ['-B', '-m', 'operonsi.entry', '--root', str(tmp_path)]

    def command(*args, stdin=''):
        proc = subprocess.run([sys.executable, *base, '--json', *args], cwd=SOURCE,
                              input=stdin, encoding='utf-8', capture_output=True, timeout=20)
        assert proc.returncode == 0, (args[:2], proc.returncode)
        return json.loads(proc.stdout)

    assert command('login', '--user', 'agent1', '--password-stdin', stdin=password + '\n')['logged_in']

    def cli(verb, **args):
        flags = [part for key, value in args.items() for part in ('--' + key, value)]
        return command('analysis', verb, *flags)

    server = uvicorn.Server(uvicorn.Config(create_app(tmp_path), log_level='error'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{sock.getsockname()[1]}'
        worker = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started and worker.is_alive() and time.monotonic() < deadline:
                time.sleep(.05)
            assert server.started
            with httpx.Client(base_url=url, trust_env=False, timeout=15) as client:
                login = client.post('/api/auth/login', json={'account': 'agent1', 'password': password})
                login.raise_for_status()
                client.headers['Authorization'] = 'Bearer ' + login.json()['token']

                def api(verb, **args):
                    response = client.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
                    response.raise_for_status()
                    body = response.json()
                    assert body['ok'] and body['exit_code'] == 0, body.get('error')
                    return body['result']

                yield accounts, base, cli, api
        finally:
            server.should_exit = True
            worker.join(10)
            assert not worker.is_alive()


@asynccontextmanager
async def stdio(base, key):
    config = StdioServerParameters(command=sys.executable, cwd=str(SOURCE),
                                   args=[*base, 'mcp', 'serve'], env={'OPERONSI_MCP_TOKEN': key})
    async with stdio_client(config) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert {'analysis__' + verb for verb in 'discover save show build preview run list result'.split()} <= tools
            assert 'analysis__group' not in tools
            assert all(name.startswith('analysis__') for name in tools)

            async def call(verb, **args):
                reply = await session.call_tool('analysis__' + verb, args)
                assert not reply.isError, reply.content
                return json.loads(reply.content[0].text)

            yield session, call


def test_stdio_reconnect_revision_handoff_and_live_revocation(live_root):
    accounts, base, cli, api = live_root
    issued = accounts.issue_mcp_key('agent1', scope='analysis.*')

    async def journey():
        async with stdio(base, issued['key']) as (_, call):
            discovery = await call('discover')
            assert discovery['target'] == 'local'
            graph = discovery['example']['graph']
            node = next(n for n in graph['nodes'] if n['operator']['operator_id'] == 'table.group')
            node['params'] = {'group': '门店', 'value': '收入'}
            income = await call('save', graph=json.dumps(graph, ensure_ascii=False))
            first = income['revision']
            built = await call('build', revision=first, inputs=INPUTS)
            capsule = built['capsule_id']
            preview = await call('preview', capsule=capsule)
            assert preview == cli('preview', capsule=capsule) == api('preview', capsule=capsule)
            assert preview['revision'] == first and preview['capsule_id'] == capsule
            assert preview['input_bytes'] == len(CSV.encode('utf-8')) < preview['plan_bytes']
            assert preview['cost'] is preview['target'] is None and preview['sent'] is False
            assert (await call('list'))['capsules'][0]['runs'] == []
            run = await call('run', capsule=capsule)
            assert run['status'] == 'succeeded' and run['revision'] == first
            assert run['capsule_id'] == capsule
            result = run['result']
            assert set(result) == {'chart', 'report'}
            assert run['steps'][0]['outputs']['groups'] == [
                {'group': '东,"一"', 'count': 2, 'sum': 10, 'mean': 5},
                {'group': '北&西', 'count': 2, 'sum': -3, 'mean': -1.5},
            ]
            svg = ElementTree.fromstring(result['chart'])
            assert {'东,"一": 5', '北&西: -1.5'} <= set(svg.itertext())
            assert '共 2 组，4 个有效值' in result['report']
            assert '"北&西"：有效值 2 个，合计 -3，均值 -1.5' in result['report']
            assert await call('result', capsule=capsule, run=run['run_id']) == run

        assert api('result', capsule=capsule, run=run['run_id']) == run
        assert cli('list')['capsules'][0]['runs'] == [run['run_id']]
        again = cli('run', capsule=capsule)
        assert again['run_id'] != run['run_id'] and again['result'] == result

        # Edit the same graph while the original stdio process is gone.
        node['params']['value'] = '支出'
        expense = api('save', graph=json.dumps(graph, ensure_ascii=False))
        second = expense['revision']
        assert second != first and cli('show', revision=first) == income
        other = cli('build', revision=second, inputs=INPUTS)['capsule_id']
        assert other != capsule
        spent = api('run', capsule=other)
        assert spent['status'] == 'succeeded' and spent['revision'] == second
        assert spent['steps'][0]['outputs']['groups'] == [
            {'group': '东,"一"', 'count': 3, 'sum': 9, 'mean': 3},
            {'group': '北&西', 'count': 1, 'sum': 3, 'mean': 3},
        ]

        async with stdio(base, issued['key']) as (session, call):
            assert await call('show', revision=first) == income
            assert await call('show', revision=second) == expense
            for record in (run, again, spent):
                assert await call('result', capsule=record['capsule_id'], run=record['run_id']) == record
            index = await call('list')
            assert {row['capsule_id']: sorted(row['runs']) for row in index['capsules']} == {
                capsule: sorted([run['run_id'], again['run_id']]), other: [spent['run_id']],
            }
            accounts.revoke_mcp_key(issued['key_id'])
            denied = await session.call_tool('analysis__run', {'capsule': capsule})
            assert denied.isError and json.loads(denied.content[0].text)['error']['code'] == 'unauthorized'
            assert not (await session.list_tools()).tools
            assert api('list') == index

    asyncio.run(asyncio.wait_for(journey(), timeout=60))


def _revision(api, group, value):
    graph = api('discover')['example']['graph']
    reader = next(n for n in graph['nodes'] if n['operator']['operator_id'] == 'table.group')
    reader['params'] = {'group': group, 'value': value}
    return api('save', graph=json.dumps(graph, ensure_ascii=False))['revision']


def test_removed_group_shortcut_and_graph_reuse_across_clients(live_root):
    accounts, base, cli, api = live_root
    issued = accounts.issue_mcp_key('agent1', scope='analysis.*')
    rejected = subprocess.run([sys.executable, *base, '--json', 'analysis', 'group', '--csv-stdin',
                               '--group', '门店', '--value', '收入'],
                              cwd=SOURCE, input=CSV.encode(), capture_output=True, timeout=20)
    assert rejected.returncode and not api('list')['graphs']

    async def journey():
        async with stdio(base, issued['key']) as (session, call):
            reply = await session.call_tool('analysis__group', dict(csv=CSV, group='门店', value='收入'))
            assert reply.isError
            assert await call('list') == {'graphs': [], 'capsules': []}
            revision = _revision(api, '门店', '收入')
            plan = await call('build', revision=revision, inputs=INPUTS)
            record = await call('run', capsule=plan['capsule_id'])
            assert record['status'] == 'succeeded'
            assert record['steps'][0]['outputs']['groups'] == [
                {'group': '东,"一"', 'count': 2, 'sum': 10, 'mean': 5},
                {'group': '北&西', 'count': 2, 'sum': -3, 'mean': -1.5},
            ]
            capsule = record['capsule_id']
            assert api('result', capsule=capsule, run=record['run_id']) == record
            assert cli('list')['capsules'][0]['runs'] == [record['run_id']]
            ids = {record['run_id']}
            for invoke in (cli, api):
                assert invoke('build', revision=revision, inputs=INPUTS) == plan
                other = invoke('run', capsule=capsule)
                assert other['capsule_id'] == capsule and other['revision'] == record['revision']
                assert other['result'] == record['result']
                ids.add(other['run_id'])
            assert len(ids) == 3
            history = await call('list')
            assert len(history['graphs']) == len(history['capsules']) == 1
            assert set(history['capsules'][0]['runs']) == ids

    asyncio.run(asyncio.wait_for(journey(), timeout=40))


def test_csv_stdin_is_bounded_and_preserves_raw_input(live_root):
    accounts, base, cli, api = live_root
    raw = ('\ufeff' + CSV).encode('utf-8')
    revision = _revision(api, '门店', '收入')
    args = ['--revision', revision]

    def pipe(verb, *args, data=raw):
        return subprocess.run([sys.executable, *base, '--json', 'analysis', verb, '--csv-stdin', *args],
                              cwd=SOURCE, input=data, capture_output=True, timeout=20)

    initial = api('list')
    for invalid in (b'', b'\xef\xbb\xbf \r\n', b'\xff', b'a\x00b', b'x' * 1048577, b'"' * 550000):
        rejected = pipe('build', *args, data=invalid)
        assert rejected.returncode and json.loads(rejected.stderr)['error']['code'] == 'invalid_inputs'
    assert pipe('build', *args, '--inputs', INPUTS).returncode != 0
    assert api('list') == initial

    proc = pipe('build', *args)
    assert proc.returncode == 0, proc.stderr
    capsule = json.loads(proc.stdout)['capsule_id']
    record = api('run', capsule=capsule)
    assert record['revision'] == revision
    assert api('preview', capsule=capsule)['input_bytes'] == len(raw)
    assert api('build', revision=revision, inputs=json.dumps({'csv': raw.decode()}))['capsule_id'] == capsule
    assert api('result', capsule=capsule, run=record['run_id']) == record

    async def recover():
        issued = accounts.issue_mcp_key('agent1', scope='analysis.*')
        async with stdio(base, issued['key']) as (session, call):
            specs = (await session.list_tools()).tools
            for spec in specs:
                assert 'csv_stdin' not in spec.inputSchema.get('properties', {})
            assert await call('result', capsule=capsule, run=record['run_id']) == record

    asyncio.run(asyncio.wait_for(recover(), timeout=30))
    assert cli('list')['capsules'][0]['runs'] == [record['run_id']]


def test_csv_pipe_at_json_limit_with_large_rows(live_root):
    _, base, _, api = live_root
    limit = api('discover')['max_inputs_json_bytes']
    csv = '\ufeff店,收入,备注\r\n' + ('西,2,' + 'x' * 1000 + '\r\n') * 1000
    used = len(json.dumps({'csv': csv}, ensure_ascii=False, separators=(',', ':')).encode())
    raw = (csv + '西,2,' + 'x' * (limit - used - len('西,2,'.encode()))).encode()
    revision = _revision(api, '店', '收入')
    cmd = [sys.executable, *base, '--json', 'analysis', 'build', '--csv-stdin', '--revision', revision]
    over = subprocess.run(cmd, cwd=SOURCE, input=raw + b'x', capture_output=True, timeout=20)
    assert over.returncode and json.loads(over.stderr)['error']['code'] == 'invalid_inputs'
    assert not api('list')['capsules']
    built = json.loads(subprocess.check_output(cmd, cwd=SOURCE, input=raw, timeout=20))
    record = api('run', capsule=built['capsule_id'])
    assert record['steps'][0]['outputs']['groups'] == [{'group': '西', 'count': 1001, 'sum': 2002, 'mean': 2}]
    assert api('build', revision=revision, inputs=json.dumps(
        {'csv': raw.decode()}, ensure_ascii=False, separators=(',', ':')))['capsule_id'] == record['capsule_id']
