"""Exercise docs/protocol/graph.md and capsule-run.md across live Studio and CLI."""

import asyncio
import hashlib
import json
import os
import queue
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.etree import ElementTree

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from operon.accounts import Accounts
from operon.serve import create_gateway
from src.web.v0 import create_app


@contextmanager
def _serve_studio(app, sock, **options):
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', **options))
    worker = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(.05)
        assert server.started
        yield
    finally:
        server.should_exit = True
        worker.join(10)


@pytest.fixture
def offline_service():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        yield sock


@pytest.fixture
def operator_runtime(tmp_path):
    from runtime_assets import install
    return install(tmp_path / 'data')


@pytest.fixture
def first_password():
    return queue.Queue()


@pytest.fixture
def studio_chrome(monkeypatch):
    chrome = shutil.which('google-chrome') or shutil.which('chromium')
    if not chrome and sys.platform == 'darwin':
        candidates = (base / (name + '.app') / 'Contents/MacOS' / name
                      for base in (Path('/Applications'), Path.home() / 'Applications')
                      for name in ('Google Chrome', 'Chromium', 'Microsoft Edge'))
        chrome = next((str(path) for path in candidates if path.is_file() and os.access(path, os.X_OK)), None)
    if not chrome and sys.platform == 'win32':
        chrome = shutil.which('chrome.exe') or shutil.which('msedge.exe')
        for base in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
            if chrome or not os.environ.get(base):
                continue
            for binary in ('Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe'):
                candidate = Path(os.environ[base]) / binary
                if candidate.is_file():
                    chrome = str(candidate)
                    break
    if not chrome:
        pytest.skip('Chrome or Chromium required for live Studio regression')
    for name in ('OPERON_DATA', 'OPERON_SECRETS', 'OPERON_ROOT', 'OPERON_DATA_ROOT'):
        monkeypatch.delenv(name, raising=False)
    return chrome


@contextmanager
def _drop_studio_replies(url, root, observations):
    """Break Chromium's connection only after the real service has replied."""
    count = exports = deployments = 0
    assert url.startswith('http://127.0.0.1:')
    origin = url.removesuffix('/_driver')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def forward(self):
            nonlocal count, exports, deployments
            body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            headers = {k: self.headers[k] for k in ('Authorization', 'Content-Type') if k in self.headers}
            reply = local.request(self.command, origin + self.path, content=body, headers=headers)
            request = json.loads(body) if self.path in ('/api/tasks', '/api/execute') and body else {}
            command = request.get('command')
            truncate = False
            if self.path == '/api/tasks' and command == 'library-installer.deploy-assets' and request.get('ticket'):
                deployments += 1
                if deployments <= 2:
                    task = reply.json().get('task') or {}
                    observations.put({'transport': 'disconnect' if deployments == 1 else 'truncate',
                                      'request': request.get('request_id'), 'task': task.get('task_id')})
                    if deployments == 1:
                        return
                    truncate = True
            if command in ('analysis.group', 'analysis.run'):
                count += 1
                paths = list((root / 'data/analysis').glob('*/capsules/*/runs/*.json'))
                record = reply.json()['result'] or {}
                observations.put({'submission': command, 'args': request['args'], 'count': len(paths),
                                  'committed': record.get('run_id') if any(
                                      json.loads(path.read_bytes())['record'] == record for path in paths) else None})
                if count in (1, 5, 6):
                    return
                truncate = count == 2
            if command == 'analysis.export':
                exports += 1
                truncate = exports == 1
            self.send_response(reply.status_code)
            if 'content-type' in reply.headers:
                self.send_header('Content-Type', reply.headers['content-type'])
            self.send_header('Content-Length', str(len(reply.content)))
            self.end_headers()
            self.wfile.write(reply.content[:4] if truncate else reply.content)

        do_GET = do_POST = forward

    with httpx.Client(trust_env=False, timeout=20) as local, ThreadingHTTPServer(('127.0.0.1', 0), Handler) as proxy:
        worker = threading.Thread(target=proxy.serve_forever, daemon=True)
        worker.start()
        try:
            yield f'http://127.0.0.1:{proxy.server_port}/_driver'
        finally:
            proxy.shutdown()
            worker.join(5)


@pytest.fixture
def live_studio(tmp_path, monkeypatch, request, studio_chrome):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    setup = request.getfixturevalue('first_password') if request.param == 'await firstLogin()' else None
    if setup is None:
        accounts.create('owner', 'owner', password='Owner-Test-12345')
        accounts.create('alice', 'agent', password='Alice-Test-12345')
        accounts.create('bob', 'agent', password='Bob-Test-12345')
    if request.param in ('await region()', 'await region(true)'):
        actor = request.getfixturevalue('actor')
        if actor == 'curator':
            accounts.create('curator', 'admin', password='Curator-Test-12345')
        source = tmp_path / 'data/workspaces' / actor / '基础数据'
        source.mkdir(parents=True)
        from runtime_assets import runtime_path
        shutil.copyfile(runtime_path(), source / '运行时.zip')
        (source / '错误.csv').write_bytes(b'incorrect')
        shutil.copyfile(Path(__file__).parents[1] / 'assets/tables/m49-regions.csv', source / '大区.csv')
    if request.param in ('await checkPeer()', 'await reviewPeer()'):
        from operon.root_remote import RemoteAdapter

        peer = tmp_path / 'peer workspace'
        remote = Accounts(peer / 'data', peer / 'secrets')
        remote.create('supervisor', 'owner', password='Supervisor-Test-12345')
        remote.create('worker', 'agent', password='Worker-Test-12345')
        command = shlex.join([sys.executable, '-B', '-m', 'operon.root_cli', '--root', str(peer), '__remote-exec'])
        RemoteAdapter(tmp_path, tmp_path / 'data', actor='owner').add('lab', 'loopback', exec=command)
        RemoteAdapter(tmp_path, tmp_path / 'data', actor='alice').login('lab', 'Worker-Test-12345', username='worker')
    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    profile = tmp_path / 'chrome' / 'Default'
    profile.mkdir(parents=True)
    (profile / 'Preferences').write_text(json.dumps({
        'download': {'default_directory': str(downloads), 'prompt_for_download': False},
        'profile': {'default_content_setting_values': {'automatic_downloads': 1}},
    }), encoding='utf-8')

    # The parent frame exchanges observations and test-only responses with pytest.
    assistant = request.param == 'await assistant()'
    observations = queue.Queue()
    resume = threading.Event()

    scenario = request.param(request) if callable(request.param) else request.param
    user = 'Alice'

    def driver():
        landing = '"canvas"' if '/* canvas */' in scenario else '"analysis"'
        signin = f'await login("{user}", {landing});' if setup is None else ''
        return '<!doctype html><meta charset="utf-8"><iframe src="/"></iframe>' + DRIVER.replace('/* scenario */', signin + scenario)

    def observe(data: dict):
        observations.put(data)
        if setup is not None and 'commands' in data:
            return setup.get(timeout=30)
        if {'revision', 'downloading', 'granted', 'probe', 'review', 'config', 'lease'} & data.keys():
            resume.wait(60)
            resume.clear()

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{sock.getsockname()[1]}/_driver'
        if request.param == 'await addService()':
            user = 'Owner'
            listener = request.getfixturevalue('offline_service')
            scenario = f"await addService('HTTPS://127.0.0.1:{listener.getsockname()[1]}')"
        if assistant:
            endpoint = url.removesuffix('_driver') + 'mcp'
            monkeypatch.setenv('OPERON_MCP_URL', endpoint)
            gateway = create_gateway(tmp_path, allow_configured_mcp=True, advertised_endpoint=endpoint)
        else:
            gateway = create_app(tmp_path)
        app = FastAPI(lifespan=gateway.router.lifespan_context)
        app.get('/_driver', response_class=HTMLResponse)(driver)
        app.post('/_observe')(observe)
        app.mount('/', gateway)
        browser_url = (_drop_studio_replies(url, tmp_path, observations)
                       if scenario.startswith(('await recoverReply(', '/* deploy with lost replies */')) else nullcontext(url))
        with _serve_studio(app, sock), browser_url as driver_url:
            with subprocess.Popen([studio_chrome, '--headless', '--no-first-run', '--disable-background-networking',
                                   f'--user-data-dir={tmp_path / "chrome"}', driver_url],
                                  env={**os.environ, 'HOME': str(tmp_path)}) as browser:
                try:
                    yield observations, resume, accounts, url.removesuffix('/_driver')
                finally:
                    resume.set()
                    if setup is not None:
                        setup.put(None)
                    browser.terminate()


@pytest.mark.parametrize('live_studio', ['await firstLogin()'], indirect=True, ids=['first-owner'])
@pytest.mark.parametrize('username', ['admin', 'Reader'])
def test_studio_first_owner_follows_setup_commands_and_signs_in(live_studio, first_password, tmp_path, username,
                                                              record_property):
    observations, _, _, url = live_studio
    setup = observations.get(timeout=30)
    commands = ['operon account bootstrap-token', 'operon account bootstrap']
    assert setup.get('commands') == commands, setup
    assert all(word in setup['zh'] for word in ('所有者', '--root', '恢复密钥', 'admin', '默认账户名', '初始密码'))
    assert all(word in setup['en'] for word in ('owner', '--root', 'recovery secret', 'admin', 'default username', 'one-time password'))
    for lang, portable in (('zh', '解压版'), ('en', 'portable')):
        before, _ = setup[lang].split(commands[0], 1)
        assert all(word in before for word in (portable, 'PATH', 'PowerShell', r'.\operon.cmd', 'Linux', './operon'))
        assert '--root' in before
    assert '即使' in setup['zh'] and 'even if' in setup['en']
    assert all(str(tmp_path) not in setup[lang] for lang in ('zh', 'en'))
    for command in setup['commands']:
        if username != 'admin' and command == 'operon account bootstrap':
            command += ' --user ' + username
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-m', 'operon.entry', '--root', str(tmp_path),
                               *command.split()[1:]], capture_output=True, encoding='utf-8', timeout=15, check=True)
    password, = [line.removeprefix('One-time password: ') for line in proc.stdout.splitlines()
                 if line.startswith('One-time password: ')]
    assert not (tmp_path / 'data/root/bootstrap-token').exists()
    first_password.put({'password': password, 'username': username})
    seen = observations.get(timeout=30)
    identities = seen.pop('identities')
    record_property('owner_identity', json.dumps(identities))
    assert seen == {'owner': username, 'language': 'en'}
    assert identities == [[lang, username, username] for lang in ('en', 'zh-CN', 'en')]
    assert httpx.get(url + '/api/bootstrap', trust_env=False).json()['bootstrap_required'] is False


@pytest.mark.parametrize('live_studio', [
    pytest.param(f"await loginLayout('{page}', {width}, {height})", id=f'{page}-{width}x{height}')
    for page in ('analysis', 'canvas') for width, height in ((758, 426), (758, 480), (1280, 980))
], indirect=True)
def test_login_visible_after_scrolled_sign_out(live_studio, record_property):
    observations, _, _, _ = live_studio
    seen = observations.get(timeout=45)
    assert 'error' not in seen, seen
    record_property('login_layout', json.dumps(seen))
    assert seen['before'] == seen['maxScroll']
    if seen['height'] < 500:
        assert seen['before'] > 0
    for screen in seen['screens']:
        assert not screen['canvas'] and screen['appHidden'], screen
        assert screen['heading'] == screen['action'] == ('登录' if screen['lang'] == 'zh-CN' else 'Sign in')
        assert screen['header'] <= screen['brand'] < screen['title'] < screen['account'] < screen['password'], screen
        assert screen['password'] < screen['button'] <= seen['height'], screen
    assert {s['lang'] for s in seen['screens']} == {'zh-CN', 'en'}
    if seen['page'] == 'canvas':
        assert seen['navigation'] == [
            dict(action=action, hash=page, title='Sign in · Operon 1.0.2', cleared=True, requests=[])
            for action, page in (('back', '#/analysis'), ('forward', '#/canvas'))
        ]
        assert seen['reopened'] == dict(account='bob', page='#/canvas', title='Canvas · Operon 1.0.2',
                                        administrator=False)


@pytest.mark.parametrize('live_studio', ['await handoff()'], indirect=True, ids=['cli'])
def test_studio_save_cli_run_studio_lookup(operator_runtime, live_studio, tmp_path, record_property):
    observations, resume, _, _ = live_studio

    def cli(*args, stdin=None):
        process = subprocess.run([sys.executable, '-m', 'operon.entry', '--root', str(tmp_path), '--json', *args],
                                 input=stdin, cwd=Path(__file__).resolve().parents[1],
                                 capture_output=True, encoding='utf-8', timeout=15)
        assert process.returncode == 0, process.stderr
        return json.loads(process.stdout)

    saved = observations.get(timeout=30)
    assert 'revision' in saved, saved
    assert cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')['logged_in']
    inputs = json.dumps({'csv': 'team,cost\nA&B,2\nA&B,8\nEast,-4\n'})
    built = cli('analysis', 'build', '--revision', saved['revision'], '--inputs', inputs)
    assert built['revision'] == saved['revision']
    run = cli('analysis', 'run', '--capsule', built['capsule_id'])
    assert run['status'] == 'succeeded' and run['capsule_id'] == built['capsule_id']
    resume.set()
    assert observations.get(timeout=30) == {
        'capsule': run['capsule_id'], 'run': run['run_id'],
        'rows': [['A&B', '2', '10', '5'], ['East', '1', '-4', '-4']],
        'report': run['result']['report'], 'chart': run['result']['chart'],
        'nodes': [step['id'] for step in run['steps']],
        'first': run['steps'][0]['outputs']['groups'],
        'calls': ['analysis.export', 'analysis.result'],
    }
    assert cli('analysis', 'list')['capsules'][0]['runs'] == [run['run_id']]
    record_property('studio_group_steps', json.dumps({
        'capsule': run['capsule_id'], 'run': run['run_id'], 'revision': run['revision'],
        'result_sha256': run['result_sha256'], 'steps': [s['outputs_sha256'] for s in run['steps']],
    }))


@pytest.mark.parametrize('live_studio', ['await concurrentEditor()'], indirect=True, ids=['conflict'])
def test_studio_reviews_concurrent_graph_edits_without_losing_csv(live_studio):
    observations, resume, _, url = live_studio
    with httpx.Client(base_url=url, trust_env=False, timeout=10) as client:
        response = client.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        client.headers['Authorization'] = 'Bearer ' + response.raise_for_status().json()['token']

        def command(verb, **args):
            reply = client.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            data = reply.raise_for_status().json()
            assert data['ok'], data
            return data['result']

        original = observations.get(timeout=30)
        assert 'revision' in original, original
        previous = original['revision']
        for value in ('应收', '含税'):
            graph = command('show', revision=previous)['graph']
            next(node for node in graph['nodes'] if node['id'] == 'grouped')['params']['value'] = value
            saved = command('save', graph=json.dumps(graph), base_revision=previous)
            resume.set()
            reviewed = observations.get(timeout=30)
            assert reviewed.get('revision') == saved['revision'], reviewed
            previous = saved['revision']
        assert len(command('list')['graphs']) == 3
        resume.set()
        merged = observations.get(timeout=30)
        assert 'kept' in merged, merged
        history = command('list')
        assert len(history['graphs']) == 4 and not history['capsules']
        assert [row['revision'] for row in history['graphs'] if row['current']] == [merged['kept']]
        graph = command('show', revision=merged['kept'])['graph']
        assert next(n for n in graph['nodes'] if n['id'] == 'grouped')['params']['value'] == '实收'


def wait_for_downloads(tmp_path, names=('chart.svg', 'report.txt')):
    files = tmp_path / 'Downloads'
    deadline = time.monotonic() + 10
    for name in names:
        while not (files / name).is_file() and time.monotonic() < deadline:
            time.sleep(.05)
        assert (files / name).is_file(), (name, list(files.iterdir()))
    return files


@pytest.mark.parametrize('live_studio', ['await roundTrip()'], indirect=True, ids=['ui'])
def test_studio_revise_recover_download_switch_and_rerun(operator_runtime, live_studio, tmp_path):
    observations, resume, accounts, url = live_studio
    download = observations.get(timeout=60)
    assert download == {'downloading': True}, download
    files = wait_for_downloads(tmp_path)
    resume.set()
    observed = observations.get(timeout=60)
    assert 'error' not in observed, observed
    assert observed['rows'] == [['华东', '2', '12', '6'], ['华西', '1', '-3', '-3']]
    path, = (tmp_path / 'data/analysis').glob(f"*/capsules/{observed['capsule']}/runs/{observed['run']}.json")
    assert not (files / 'groups.json').exists()
    assert json.loads(path.read_bytes())['record']['steps'][0]['outputs']['groups'] == [
        {'group': '华东', 'count': 2, 'sum': 12, 'mean': 6},
        {'group': '华西', 'count': 1, 'sum': -3, 'mean': -3},
    ]
    assert (files / 'report.txt').read_bytes() == observed['report'].encode()
    assert (files / 'chart.svg').read_bytes() == observed['chart'].encode()
    verify_exports(tmp_path, accounts, url, observed, files)
    labels = set(ElementTree.fromstring(observed['chart']).itertext())
    assert {'华东: 6', '华西: -3'} <= labels
    assert '共 2 组，3 个有效值' in observed['report']
    assert '"华东"：有效值 2 个，合计 12，均值 6' in observed['report']
    assert '"华西"：有效值 1 个，合计 -3，均值 -3' in observed['report']


def _studio_cli(root, account):
    def cli(*args, stdin=''):
        command = [sys.executable, '-B', '-X', 'utf8', '-m', 'operon.entry', '--root', str(root), '--json']
        proc = subprocess.run([*command, *args], input=stdin.encode(), capture_output=True, timeout=20)
        if proc.returncode:
            pytest.fail(f"{args[:2]} exited with code {proc.returncode}", pytrace=False)
        return json.loads(proc.stdout)

    password = account.capitalize() + '-Test-12345'
    login = cli('login', '--user', account, '--password-stdin', stdin=password + '\n')
    assert login['logged_in'] and login['username'] == account
    return cli


def verify_exports(root, accounts, url, observed, files, *, account='alice', verify=True):
    ids = {'capsule': observed['capsule'], 'run': observed['run']}
    password = account.capitalize() + '-Test-12345'
    with httpx.Client(base_url=url, trust_env=False, timeout=15, verify=verify) as client:
        login = client.post('/api/auth/login', json={'account': account, 'password': password})
        login.raise_for_status()
        client.headers['Authorization'] = 'Bearer ' + login.json()['token']

        def api(verb, args):
            reply = client.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            reply.raise_for_status()
            assert reply.json()['ok']
            return reply.json()['result']

        before = api('list', {})
        bundle = api('export', ids)
        assert bundle['run_id'] == ids['run'] and bundle['capsule_id'] == ids['capsule']
        assert bundle['status'] == 'succeeded'
        assert set(bundle['files']) == {'chart.svg', 'report.txt'} and not (files / 'groups.json').exists()
        record = api('result', ids)
        first = record['steps'][0]
        assert bundle['groups_source'] == first['id'] + '.groups'
        assert first['outputs'].keys() == {'groups'} and first['port_sha256'].keys() == {'groups', 'form'}
        assert record['result'] == dict(chart=observed['chart'], report=observed['report'])
        assert record['result_sha256'] == bundle['result_sha256']
        for name, item in bundle['files'].items():
            data = (files / name).read_bytes()
            assert data == item['content'].encode('utf-8')
            assert item['bytes'] == len(data) and item['sha256'] == hashlib.sha256(data).hexdigest()

        base = ['-B', '-m', 'operon.entry', '--root', str(root)]
        cli = _studio_cli(root, account)
        assert cli('analysis', 'export', '--capsule', ids['capsule'], '--run', ids['run']) == bundle

        async def via_stdio():
            key = accounts.issue_mcp_key(account, scope='analysis.export')['key']
            config = StdioServerParameters(command=sys.executable, args=[*base, 'mcp', 'serve'],
                                           env={'OPERON_MCP_TOKEN': key})
            async with stdio_client(config) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    assert [tool.name for tool in (await session.list_tools()).tools] == ['analysis__export']
                    reply = await session.call_tool('analysis__export', ids)
                    assert not reply.isError and json.loads(reply.content[0].text) == bundle

        asyncio.run(asyncio.wait_for(via_stdio(), timeout=30))
        assert api('list', {}) == before
        return before


@pytest.mark.parametrize(('live_studio', 'actor'), [('await region()', 'curator'), ('await region(true)', 'owner')],
                         indirect=['live_studio'], ids=['m49-library-admin', 'm49-capsule-owner'])
def test_studio_m49_search_shared_file_recovery_and_export(operator_runtime, live_studio, actor, tmp_path, record_property):
    from operon.assets import plan
    observations, resume, accounts, url = live_studio
    download = observations.get(timeout=90)
    assert download.get('downloading'), download
    source = tmp_path / 'data/workspaces' / actor / '基础数据/大区.csv'
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert digest in download['missing'] and digest in download['verified']
    saved, = plan.list_plans(tmp_path / 'data')
    assert saved['plan_id'] == download['planID'] and saved['created_by']['username'] == 'alice'
    assert saved['capsule_id'] == download['capsule'] and saved['source']['type'] == 'capsule'
    from operon.assets import official
    from operon.operator_runtime_asset import SHA256
    assert {entry['sha256'] for entry in saved['entries']} == {digest, SHA256}
    for entry in saved['entries']:
        assert entry['sources'] == official.sources(entry['sha256'], entry['size'])
    assert download['confirmed_requests'] == [{'capsule': saved['capsule_id'], 'save': True}]
    record_property('capsule_handoff', json.dumps({
        'actor': actor, 'capsule': saved['capsule_id'], 'plan': saved['plan_id'], 'sha256': digest,
        'confirmed_requests': download['confirmed_requests'], 'failed': download['failed'],
        'simulated_unconfirmed': 5 if actor == 'curator' else 0,
    }))
    assert source.samefile(tmp_path / 'data/assets/blobs' / digest)
    files = wait_for_downloads(tmp_path)
    resume.set()
    observed = observations.get(timeout=30)
    assert observed.get('rows') == [['Africa', '1', '3', '3'], ['Asia', '2', '12', '6']], observed
    history = verify_exports(tmp_path, accounts, url, observed, files)
    assert {g['graph_id'] for g in history['graphs']} == {'grouped_csv', 'grouped_m49_csv'}
    assert len(history['capsules']) == 2
    capsule, = [item for item in history['capsules'] if item['capsule_id'] == observed['capsule']]
    assert capsule['revision'] == download['revision']
    assert set(capsule['runs']) == {download['failed'], observed['run']}
    assert 'Asia: 6' in set(ElementTree.fromstring(files.joinpath('chart.svg').read_bytes()).itertext())
    assert '"Africa"' in files.joinpath('report.txt').read_text(encoding='utf-8')


@pytest.mark.parametrize('live_studio', ['await importFile()'], indirect=True, ids=['file'])
def test_local_file_import_and_cli_identity(operator_runtime, live_studio, tmp_path, record_property):
    observations, _, _, _ = live_studio
    observed = observations.get(timeout=45)
    assert 'error' not in observed, observed
    assert observed['rows'] == [['南店', '2', '12', '6']]
    data = '\ufeff店名,销售额\r\n南店,5\r\n南店,7\r\n'.encode()

    def cli(*args, stdin=b''):
        process = subprocess.run([sys.executable, '-B', '-m', 'operon.entry', '--root', str(tmp_path),
                                  '--json', *args], input=stdin, capture_output=True, timeout=20, check=True)
        return json.loads(process.stdout)

    cli('login', '--user', 'alice', '--password-stdin', stdin=b'Alice-Test-12345\n')
    record = cli('analysis', 'result', '--capsule', observed['capsule'], '--run', observed['run'])
    assert record['result']['report'] == observed['report']
    built = cli('analysis', 'build', '--revision', record['revision'], '--csv-stdin', stdin=data)
    assert built['capsule_id'] == observed['capsule']
    edited = cli('analysis', 'build', '--revision', record['revision'], '--csv-stdin',
                 stdin='店名,销售额\n北店,99\n'.encode())
    assert edited['capsule_id'] == observed['edited'] != observed['capsule']
    capsules = cli('analysis', 'list')['capsules']
    assert len(capsules) == 2
    assert {item['capsule_id']: item['runs'] for item in capsules} == {
        observed['capsule']: [observed['run']], observed['edited']: []}
    assert all(item['revision'] == record['revision'] for item in capsules)
    record_property('file_capsules', json.dumps(dict(original=observed['capsule'], edited=observed['edited'],
                    history=capsules, run=observed['run'], acceptance=False)))


@pytest.mark.parametrize('live_studio', ['await dropFile()'], indirect=True, ids=['drop'])
def test_studio_csv_drop_validation_size_and_session_isolation(operator_runtime, live_studio):
    observations, _, _, _ = live_studio
    assert observations.get(timeout=45) == {'account': 'bob', 'rows': [['新店', '1', '42', '42']]}


def test_studio_csv_real_file_picker_and_browser_drag(studio_chrome, tmp_path):
    """Chromium reads real disk paths. Drag events come from Chromium, not a desktop file manager."""
    node = shutil.which('node') or Path.home() / '.local/node/bin/node'
    if not Path(node).is_file() or subprocess.run([node, '-e', 'process.exit(typeof WebSocket === "function" ? 0 : 1)']).returncode:
        pytest.skip('Node with built-in WebSocket required for Chromium file transfer')
    from runtime_assets import install
    root = tmp_path / 'workspace'
    install(root / 'data')
    Accounts(root / 'data', root / 'secrets').create('alice', 'agent', password='Alice-Test-12345')
    folder = tmp_path / '本地 12月 #1'
    directory = folder / '目录.csv'
    directory.mkdir(parents=True)
    selected = directory / '销售额 25% & +.CSV'
    dropped = folder / selected.name
    selected.write_bytes('店名,销售额\n旧店,20\n'.encode())
    dropped.write_bytes('\ufeff店名,销售额\r\n东店,5\r\n东店,11\r\n'.encode())
    profile = tmp_path / 'chrome'
    driver = Path(__file__).with_name('studio_csv_files.mjs')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{sock.getsockname()[1]}/'
        with _serve_studio(create_app(root), sock):
            with subprocess.Popen([studio_chrome, '--headless', '--no-first-run', '--disable-background-networking',
                                   '--remote-debugging-port=0', '--window-size=1366,1024', f'--user-data-dir={profile}', url],
                                  env={**os.environ, 'HOME': str(tmp_path)}) as browser:
                try:
                    completed = subprocess.run([node, driver, url, profile, selected, dropped, directory],
                                               capture_output=True, encoding='utf-8', timeout=60)
                    assert completed.returncode == 0, completed.stderr
                finally:
                    browser.terminate()


@pytest.mark.parametrize(('live_studio', 'verb'), [
    ('await recoverReply("quick")', 'group'), ('await recoverReply("run")', 'run')
], indirect=['live_studio'], ids=['group', 'run'])
def test_studio_recovers_committed_runs_after_lost_responses(operator_runtime, live_studio, verb, record_property):
    observations, _, _, _ = live_studio
    attempts = []
    for _ in range(6):
        row = observations.get(timeout=30)
        assert row.get('submission') == 'analysis.' + verb and row['committed'], row
        attempts.append(row)
    seen = observations.get(timeout=30)
    assert 'error' not in seen and 'first' in seen, seen
    assert [row['count'] for row in attempts] == [1, 1, 1, 2, 3, 4]
    assert attempts[0] == attempts[1] == attempts[2]
    unique = attempts[2:]
    ids = [row['args']['request_id'] for row in unique]
    assert [ids[0], *ids[2:]] == seen['ids']
    assert len(set(ids)) == len(set(row['committed'] for row in unique)) == 4
    assert seen['first'] == unique[0]['committed'] and seen['next'] == unique[1]['committed']
    assert set(seen['runs']) == {row['committed'] for row in unique}
    expected = ({'csv': '\ufeffgroup,value\r\nEast-only,7\r\n', 'group': 'group', 'value': 'value'}
                if verb == 'group' else {'capsule': seen['capsule']})
    for row in attempts:
        assert {k: v for k, v in row['args'].items() if k != 'request_id'} == expected
    record_property('writes_and_retries', len(attempts))
    record_property('distinct_runs', len(seen['runs']))


@pytest.mark.parametrize('live_studio', ['await unavailableReply()'], indirect=True, ids=['active-and-revoked'])
def test_studio_unfinished_request_does_not_survive_revocation(operator_runtime, live_studio, tmp_path):
    from operon.analysis import Workspace, _digest, _worker_lease

    observations, resume, accounts, _ = live_studio
    workspace = Workspace(tmp_path / 'data', accounts.list(only='alice')[0])
    for event in ('conflict', 'revoked'):
        first = observations.get(timeout=30)
        assert first.get('lease') == event and first.get('id'), first
        job = workspace.base / 'requests' / _digest([workspace.base.name, first['id']])
        job.mkdir(parents=True)
        with _worker_lease(job) as acquired:
            assert acquired
            resume.set()
            assert observations.get(timeout=30) == {'lease': 'active', 'id': first['id']}
        if event == 'conflict':
            workspace.group('group,value\nother,3\n', 'group', 'value', request_id=first['id'])
        else:
            accounts.disable('alice')
        resume.set()
    assert observations.get(timeout=30) == {'revoked': True}
    saved, = workspace.list()['capsules']
    assert len(saved['runs']) == 1


@pytest.mark.parametrize('live_studio', [r"""
  input('group', '部门'); input('value', '实收');
  input('csv', '部门,预算,实收\n甲,90,2\n乙,70,3\n甲,60,8\n');
  await click('quick');
  const original = await result(), image = field('chart'), link = field('download-chart');
  const url = link.href, lateError = image.onerror, status = field('status').textContent;
  const win = doc.defaultView, broken = win.URL.createObjectURL(new win.Blob(['broken'], {type:'image/svg+xml'}));
  // Fail only the browser preview. The verified download must remain usable.
  let failed = false;
  image.addEventListener('error', event => { failed = event.isTrusted; }, {once:true});
  try {
    image.srcset = broken;
    await wait('native image error', () => failed);
  } finally {
    image.removeAttribute('srcset');
    win.URL.revokeObjectURL(broken);
  }
  const warning = field('chart-error'), messages = {};
  check(warning?.checkVisibility() && !image.checkVisibility() && !image.hasAttribute('src') &&
        field('status').textContent === status, 'explain unavailable grouped chart without failing run');
  for (const [lang, text] of [['en','table above'], ['zh','上方表格']]) {
    const picker = doc.querySelector('#lang');
    picker.value = lang; picker.dispatchEvent(new Event('change', {bubbles:true}));
    messages[lang] = warning.innerText;
    check(messages[lang].includes(text) && messages[lang].includes('SVG'), 'chart fallback ' + lang);
  }
  const rows = Array.from(field('rows').rows, row => Array.from(row.cells, cell => cell.textContent));
  check(field('rows').checkVisibility() && JSON.stringify(rows) === JSON.stringify(original.rows) &&
        field('report').textContent === original.report && link.href === url && link.checkVisibility(),
        'keep table, report and original download');
  for (const name of ['chart','report']) field('download-' + name).click();
  await observe({downloading:true});
  await click('lookup');
  const restored = await result(), next = link.href;
  lateError();
  check(JSON.stringify(restored) === JSON.stringify(original) && warning.hidden && image.checkVisibility() &&
        image.naturalWidth > 0 && image.src === next && next !== url &&
        await fetch(url).then(() => false, () => true), 'recover by lookup and ignore old image error');
  const afterLogout = image.onerror;
  await logout();
  afterLogout();
  check(warning.hidden && !image.hasAttribute('src') && !image.onerror &&
        await fetch(next).then(() => false, () => true), 'clear preview and revoke download on logout');
  await observe({...original, messages});
"""], indirect=True, ids=['grouped-chart'])
def test_grouped_chart_error_preserves_verified_export(operator_runtime, live_studio, tmp_path, record_property):
    observations, resume, accounts, url = live_studio
    download = observations.get(timeout=45)
    assert download == {'downloading': True}, download
    files = wait_for_downloads(tmp_path)
    resume.set()
    seen = observations.get(timeout=45)
    assert 'error' not in seen, seen
    assert seen['rows'] == [['乙', '1', '3', '3'], ['甲', '2', '10', '5']]
    history = verify_exports(tmp_path, accounts, url, seen, files)
    capsule, = history['capsules']
    assert capsule['capsule_id'] == seen['capsule'] and capsule['runs'] == [seen['run']]
    record_property('grouped_chart_recovery', json.dumps({
        'capsule': seen['capsule'], 'run': seen['run'], 'messages': seen['messages'],
        'downloads': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files.iterdir() if p.is_file()},
    }))


@pytest.mark.parametrize('live_studio', ['await quick()'], indirect=True, ids=['quick'])
def test_one_click_group_and_recover(operator_runtime, live_studio):
    observations, _, _, _ = live_studio
    observed = observations.get(timeout=45)
    assert 'error' not in observed, observed
    assert observed['rows'] == [['甲', '2', '8', '4']]
    assert '甲: 4' in set(ElementTree.fromstring(observed['chart']).itertext())
    assert '共 1 组，2 个有效值' in observed['report']


@pytest.mark.parametrize('live_studio', ['await assistant()'], indirect=True, ids=['assistant'])
def test_studio_assistant_config_group_revoke_and_recover(operator_runtime, live_studio):
    observations, resume, accounts, url = live_studio
    issued = observations.get(timeout=45)
    assert 'config' in issued, issued.get('error')
    config = issued.pop('config')['mcpServers']['operon']
    assert config['type'] == 'http' and config['url'] == url + '/mcp'
    row, = accounts.list_mcp_keys()
    assert row['sub'] == 'alice' and row['expires_at']
    assert set(row['scope'].split(',')) == {'analysis.' + v for v in ('discover', 'group', 'list', 'result', 'export')}

    async def analyze():
        async with httpx.AsyncClient(headers=config['headers'], trust_env=False) as client:
            async with streamable_http_client(config['url'], http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = {t.name: t for t in (await session.list_tools()).tools}
                    assert set(tools) == {name.replace('.', '__') for name in row['scope'].split(',')}
                    args = {'csv': 'region,sales\nNorth,4\nNorth,8\n', 'group': 'region', 'value': 'sales'}
                    assert set(tools['analysis__group'].inputSchema['required']) == args.keys()
                    reply = await session.call_tool('analysis__group', args)
                    assert not reply.isError
                    return json.loads(reply.content[0].text)

    run = asyncio.run(asyncio.wait_for(analyze(), timeout=30))
    assert set(run['result']) == {'chart', 'report'}
    assert run['steps'][0]['outputs']['groups'] == [{'group': 'North', 'count': 2, 'sum': 12, 'mean': 6}]
    resume.set()
    readonly = observations.get(timeout=45)
    assert 'config' in readonly, readonly.get('error')
    reader = readonly.pop('config')['mcpServers']['operon']
    assert reader['url'] == config['url']
    assert httpx.post(config['url'], headers=config['headers'], json={}, trust_env=False).status_code == 401

    async def recover():
        async with httpx.AsyncClient(headers=reader['headers'], trust_env=False) as client:
            async with streamable_http_client(reader['url'], http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert {t.name for t in (await session.list_tools()).tools} == {
                        'analysis__list', 'analysis__result', 'analysis__export'}
                    found = await session.call_tool('analysis__list', {'group': 'region', 'value': 'sales'})
                    match, = json.loads(found.content[0].text)['matches']
                    ids = {'capsule': match['capsule_id'], 'run': match['run_id']}
                    result = await session.call_tool('analysis__result', ids)
                    assert json.loads(result.content[0].text) == run
                    bundle = await session.call_tool('analysis__export', ids)
                    assert json.loads(bundle.content[0].text)['result_sha256'] == run['result_sha256']

    asyncio.run(asyncio.wait_for(recover(), timeout=30))
    resume.set()
    draft = observations.get(timeout=45)
    assert 'config' in draft, draft.get('error')
    editor = draft.pop('config')['mcpServers']['operon']
    assert editor['url'] == config['url']
    issued, = accounts.list_mcp_keys()
    assert issued['sub'] == 'alice'
    assert set(issued['scope'].split(',')) == {
        'analysis.' + v for v in ('discover', 'draft', 'show', 'check', 'build', 'preview')}
    resume.set()
    observed = observations.get(timeout=45)
    assert observed == {'capsule': run['capsule_id'], 'run': run['run_id'],
                        'rows': [['North', '2', '12', '6']], 'report': run['result']['report'],
                        'chart': run['result']['chart']}
    assert not accounts.list_mcp_keys()
    assert httpx.post(reader['url'], headers=reader['headers'], json={}, trust_env=False).status_code == 401
    assert httpx.post(editor['url'], headers=editor['headers'], json={}, trust_env=False).status_code == 401


@pytest.mark.parametrize('live_studio', ['await allocation()'], indirect=True, ids=['compute-limits'])
def test_studio_confirm_limits_then_view_real_reservations(operator_runtime, live_studio, tmp_path):
    from operon import analysis
    from operon.analysis_delegation import Inbox, Outbox
    from operon.root_state import root_fingerprint

    observations, resume, accounts, _ = live_studio
    granted = observations.get(timeout=45)
    assert granted == {'granted': 'no limits'}, granted
    root_id = root_fingerprint(tmp_path)
    worker = Inbox(accounts, root_id, accounts.issue_remote_session('alice')['session_token'])
    assert worker.usage()['limits'] is None
    resume.set()
    configured = observations.get(timeout=45)
    assert configured == {'granted': 'allocated'}, configured
    assert worker.usage()['limits'] == dict(max_plan_bytes=131072, max_runs=7, max_running=2, step_budget=13)
    source = analysis.Workspace(tmp_path / 'source', {'username': 'reader', 'created_at': 'test'})
    example = analysis.discover()['example']
    revision = source.save(json.dumps(example['graph']))['revision']
    capsule = source.build(revision, json.dumps(example['inputs']))['capsule_id']
    out = Outbox(source)
    run = out.prepare(capsule, worker.target)
    request, plan = out.submission(run, worker.target)
    assert worker.submit(request, plan)['state'] == 'queued'
    resume.set()
    result = observations.get(timeout=45)
    assert 'usage' in result, result
    assert all(value in result['usage'] for value in
               ('1 / 7', '0 / 2', '3 / 13', 'Queued runs: 1', 'Check availability and cost', 'Compute locations')), result
    assert worker.status(request)['state'] == 'queued'
    assert worker.cancel(request)['state'] == 'cancelled'


@pytest.mark.parametrize('live_studio', ['await grants()'], indirect=True, ids=['compute-grants'])
def test_owner_grants_and_revokes_across_live_studio_and_worker(live_studio, tmp_path):
    from operon.analysis import AnalysisError
    from operon.analysis_delegation import Inbox
    from operon.root_state import root_fingerprint

    observations, resume, accounts, _ = live_studio
    session = accounts.issue_remote_session('alice')['session_token']
    assert observations.get(timeout=45) == {'granted': True}
    root_id = root_fingerprint(tmp_path)
    worker = Inbox(Accounts(tmp_path / 'data', tmp_path / 'secrets'), root_id, session)
    assert worker.target['account'] == 'alice'
    assert accounts.compute_binding('bob', root_id) is None
    resume.set()
    assert observations.get(timeout=45) == {'revoked': True}
    with pytest.raises(AnalysisError) as exc:
        Inbox(accounts, root_id, session)
    assert exc.value.code == 'permission_denied'
    assert accounts.verify_remote_session(session)['sub'] == 'alice'


@pytest.mark.parametrize('live_studio', ['await checkPeer()'], indirect=True, ids=['remote-access'])
def test_check_access_across_studio_and_scoped_stdio(live_studio, tmp_path):
    from operon.root_remote import RemoteAdapter
    from operon.root_state import root_fingerprint

    observations, resume, accounts, _ = live_studio
    peer = tmp_path / 'peer workspace'
    remote = Accounts(peer / 'data', peer / 'secrets')
    peer_id = root_fingerprint(peer)
    adapter = RemoteAdapter(tmp_path, tmp_path / 'data', actor='alice')
    profile = adapter.profile_path('lab')
    before = profile.read_bytes()
    config = StdioServerParameters(
        command=sys.executable, args=['-B', '-m', 'operon.entry', '--root', str(tmp_path), 'mcp', 'serve'],
        env={'OPERON_MCP_TOKEN': accounts.issue_mcp_key('alice', scope='remote.check')['key']},
    )

    async def check():
        async with stdio_client(config) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                assert [t.name for t in (await session.list_tools()).tools] == ['remote__check']
                for granted, change in ((False, True), (True, False), (False, None)):
                    seen = await asyncio.to_thread(observations.get, timeout=25)
                    assert seen == {'probe': granted}, seen
                    reply = await session.call_tool('remote__check', {'name': 'lab'})
                    assert not reply.isError
                    assert json.loads(reply.content[0].text) == {
                        'name': 'lab', 'account': 'worker', 'root_id': peer_id, 'signed_in': True,
                        'compute_granted': granted, 'analysis_submission': False, 'plan_sent': False,
                        'quota': None, 'cost': None, 'next_action': None,
                    }
                    if change is not None:
                        remote.set_compute_grant('worker', peer_id, granted=change, actor='supervisor')
                    else:
                        remote.revoke_remote_session(adapter._session_for(adapter.get('lab')))
                    resume.set()

    asyncio.run(asyncio.wait_for(check(), timeout=90))
    assert observations.get(timeout=25) == {'expired': True}
    assert profile.read_bytes() == before
    assert not (peer / 'data' / 'incoming').exists()


@pytest.mark.parametrize('live_studio', ['await reviewPeer()'], indirect=True, ids=['review'])
def test_review_plan_across_studio_and_scoped_stdio(operator_runtime, live_studio, tmp_path):
    from operon.root_remote import RemoteAdapter
    from operon.root_state import root_fingerprint

    observations, resume, accounts, _ = live_studio
    peer = tmp_path / 'peer workspace'
    remote = Accounts(peer / 'data', peer / 'secrets')
    peer_id = root_fingerprint(peer)
    adapter = RemoteAdapter(tmp_path, tmp_path / 'data', actor='alice')
    key = accounts.issue_mcp_key('alice', scope='analysis.review,remote.check')['key']
    config = StdioServerParameters(
        command=sys.executable, args=['-B', '-m', 'operon.entry', '--root', str(tmp_path), 'mcp', 'serve'],
        env={'OPERON_MCP_TOKEN': key},
    )

    async def review():
        async with stdio_client(config) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                assert {t.name for t in (await session.list_tools()).tools} == {'analysis__review', 'remote__check'}
                for granted in (False, True):
                    seen = await asyncio.to_thread(observations.get, timeout=30)
                    assert seen.get('review') is granted, seen
                    args = dict(capsule=seen['capsule'], target='lab', expected_root_id=peer_id, expected_account='worker')
                    reply = await session.call_tool('analysis__review', args)
                    assert not reply.isError, reply
                    data = json.loads(reply.content[0].text)
                    assert data['compute_granted'] is granted and data['sent'] is False
                    assert data['analysis_submission'] is False and data['quota'] is data['cost'] is None
                    assert data['target'] == {'name': 'lab', 'account': 'worker', 'root_id': peer_id}
                    assert all(s in seen['summary'] for s in (peer_id, data['revision'], str(data['plan_bytes'])))
                    if not granted:
                        remote.set_compute_grant('worker', peer_id, granted=True, actor='supervisor')
                    else:
                        remote.create('other', 'agent', password='Other-Test-12345')
                        adapter.login('lab', 'Other-Test-12345', username='other')
                    resume.set()

    asyncio.run(asyncio.wait_for(review(), timeout=90))
    assert observations.get(timeout=30) == {'changed': True}
    assert not (peer / 'data' / 'incoming').exists()


@pytest.mark.parametrize('live_studio', ['await addService()'], indirect=True, ids=['https'])
def test_studio_https_failure_keeps_address_for_retry_without_credentials(live_studio, offline_service, tmp_path):
    from operon import mcp_server

    observations, _, accounts, url = live_studio
    endpoint = f'https://127.0.0.1:{offline_service.getsockname()[1]}/'
    seen = observations.get(timeout=30)
    assert seen == {'account': 'alice', 'origin': url, 'address': endpoint}, seen
    assert not (tmp_path / 'data/incoming').exists()
    assert not list((tmp_path / 'Downloads').iterdir())
    with httpx.Client(base_url=url, trust_env=False) as web:
        login = web.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        web.headers['Authorization'] = 'Bearer ' + login.json()['token']
        history = web.post('/api/execute', json={'command': 'analysis.list', 'args': {}})
        assert history.json()['result'] == {'graphs': [], 'capsules': []}
        rows = web.post('/api/execute', json={'command': 'root.targets', 'args': {}}).json()['result']['targets']
        row, = [r for r in rows if not r['local']]
        assert row['service_address'] == endpoint and row['state'] == 'unverified'
        assert 'workspace_url' not in row and row['next_action'] is None
        assert not row['account'] and not row['accounts'] and row['analysis_submission'] is False
        assert row['transport_supported'] is True
        assert not any(row[k] for k in ('selectable', 'logged_in', 'identity_verified'))
        key = accounts.issue_mcp_key('alice', scope='root.targets')['key']
        assert row in mcp_server.dispatch_tool(tmp_path, key, 'root.targets', {})['targets']
        denied = web.post('/api/execute', json={'command': 'remote.remove', 'args': {'name': 'lab'}})
        assert denied.status_code == 403 or denied.json()['ok'] is False
        assert row in mcp_server.dispatch_tool(tmp_path, key, 'root.targets', {})['targets']


DRIVER = r"""<script>
const observe = data => fetch('/_observe', {method:'POST', headers:{'Content-Type':'application/json'},
                                         body:JSON.stringify(data)});
async function exercise() {
  const doc = document.querySelector('iframe')?.contentDocument || document;
  const field = name => doc.getElementById('analysis-' + name);
  const input = (name, value) => {
    field(name).value = value;
    field(name).dispatchEvent(new Event('input', {bubbles:true}));
  };
  async function wait(step, ready) {
    const end = Date.now() + 15000;
    while (!ready() || field('controls').disabled) {
      if (!doc.querySelector('#fatal').hidden) throw Error(doc.querySelector('#fatal').textContent);
      if (Date.now() > end) throw Error(step + ': ' + doc.querySelector('#login-error').textContent + field('status').textContent + doc.querySelector('#account-detail').textContent);
      await new Promise(resolve => setTimeout(resolve, 50));
    }
  }
  const check = (ok, step) => { if (!ok) throw Error(step + ': ' + field('status').textContent); };
  const options = name => Array.from(field(name).options, o => o.value).filter(Boolean);
  async function click(button) {
    if (['preview', 'review'].includes(button) && !field('transfer').open) {
      field('transfer').querySelector('summary').click();
      check(field(button).getClientRects().length, 'expand remote compute');
    }
    check(!field(button).matches(':disabled'), button + ' disabled');
    field(button).click();
    await wait(button, () => true);
  }
  async function workspacePage(page) {
    const menu = doc.querySelector('#workspace-navigation'), toggle = menu.querySelector('summary');
    if (!menu.open) toggle.click();
    const entries = [...menu.querySelectorAll('#nav a')].filter(item => item.getClientRects().length);
    check(entries.every(item => item.innerText.trim() && !['#/overview', '#/analysis', '#/root',
      '#/commands', '#/modules'].includes(item.hash)), 'no unnamed or legacy workspace links');
    const link = menu.querySelector('a[href="#/' + page + '"]');
    check(link?.getClientRects().length, 'visible workspace link: ' + page);
    link.click();
    if (menu.open) toggle.click();
    await wait('workspace ' + page, () => !doc.querySelector('#page-' + page).hidden);
  }
  function login(user, landing=false, profile=false) {
    return loginAs(user.toLowerCase(), user + '-Test-12345', landing, profile);
  }
  async function loginAs(username, password, landing, profile=false) {
    doc.querySelector('#login-account').value = username;
    doc.querySelector('#login-password').value = password;
    doc.querySelector('#login-form').requestSubmit();
    await wait('login', () => !doc.querySelector('#app-view').hidden);
    if (profile) {
      await wait('profile', () => !doc.querySelector('#page-profile').hidden);
      return;
    }
    if (landing) {
      await wait('canvas', () => doc.querySelector('#page-canvas').getClientRects().length);
      check(doc.querySelector('#page-overview').hidden && doc.querySelector('#page-analysis').hidden,
        'only the graph workspace opens on sign-in');
      if (landing === 'canvas') return;
      // Exercise the old CSV bookmark explicitly; it is not a workspace action.
      doc.defaultView.location.hash = '#/analysis';
    }
    await wait('analysis', () => !doc.querySelector('#page-analysis').hidden && !field('mode').disabled);
  }
  async function logout() {
    doc.querySelector('#profile-menu-toggle').click();
    doc.querySelector('#logout').click();
    await wait('logout', () => !doc.querySelector('#login-view').hidden);
    check(field('scope').hidden && !field('scope').textContent, 'logout preview cleanup');
    check(!field('csv').value && !field('report').textContent && field('result').hidden &&
          !field('download-chart').hasAttribute('href') && !options('saved').length, 'logout cleanup');
  }
  async function save() {
    await click('save');
    const rev = field('saved').value;
    check(rev && rev === field('revision').textContent, 'revision');
    return rev;
  }
  async function result() {
    check(!field('result').hidden, 'missing result');
    await field('chart').decode();
    return {capsule:field('capsule').value, run:field('run-id').value,
      rows:Array.from(field('rows').rows, row => Array.from(row.cells, cell => cell.textContent)),
      report:field('report').textContent, chart:await (await fetch(field('chart').src)).text()};
  }
  async function groupLog() {
    await click('load-steps');
    await wait('group log', () => !field('step-detail').hidden);
    check(field('step-output').value === 'groups' && !field('download-groups').hasAttribute('href'),
      'groups are in the step log');
    return JSON.parse(field('step-value').textContent);
  }
  async function firstLogin() {
    const hint = doc.querySelector('#bootstrap-hint');
    await wait('first owner instructions', () => !hint.hidden && hint.textContent.includes('bootstrap'));
    const zh = hint.innerText, picker = doc.querySelector('#login-lang');
    check(picker?.value === 'zh' && picker.getClientRects().length, 'login language picker');
    picker.value = 'en';
    picker.dispatchEvent(new Event('change', {bubbles:true}));
    const commands = hint.querySelector('pre').textContent.trim().split('\n');
    const response = await observe({commands, zh, en:hint.innerText});
    const {password, username} = await response.json();
    await loginAs(username, password, 'canvas');
    const owner = doc.querySelector('#whoami').textContent;
    check(!doc.querySelector('#topbar-accounts').hidden && !doc.querySelector('#login-password').value, 'first owner');
    await workspacePage('profile');
    const lang = doc.querySelector('#lang'), identities = [];
    check(lang.getClientRects().length, 'language picker in preferences');
    const toggle = doc.querySelector('#profile-menu-toggle'), menu = doc.querySelector('#menu-identity');
    for (const code of ['en', 'zh', 'en']) {
      lang.value = code;
      lang.dispatchEvent(new Event('change', {bubbles:true}));
      toggle.click();
      await wait('identity menu', () => menu.getClientRects().length);
      await new Promise(resolve => requestAnimationFrame(resolve));
      identities.push([doc.documentElement.lang, doc.querySelector('#whoami').textContent, menu.textContent]);
      toggle.click();
    }
    await logout();
    check(hint.hidden, 'hide first-time instructions after setup');
    await observe({owner, language:lang.value, identities});
  }
  async function addService(origin) {
    const remote = id => doc.getElementById('remote-' + id);
    const address = () => remote('rows').querySelector('.remote-target');
    const locations = () => doc.querySelector('a[href="#/remotes"]').click();
    const checkOnly = () => {
      check(!remote('rows').querySelector('a, [data-remote-login], [data-remote-check]') &&
            !doc.querySelector('#credential-dialog').open,
            'no navigation or remote login');
      check(!doc.querySelector('#run-target option[value=lab]') && !options('target').includes('lab'), 'no submission or check');
      check(address().innerText === new URL(origin).href && remote('rows').innerText.includes('尚未验证'),
            'unverified address');
    };
    locations();
    await wait('owner management', () => !doc.querySelector('#page-remotes').hidden && !remote('management').hidden);
    check(!remote('channel') && !remote('ssh') && remote('url').getClientRects().length &&
          remote('management').innerText.includes('HTTPS 主机名') &&
          doc.querySelector('#page-remotes').innerText.includes('请使用计算根的账号登录。在胶囊页选择运行位置。') &&
          doc.querySelector('#page-remotes a[href="#/capsules"]').getClientRects().length, 'HTTPS location only');
    remote('name').value = 'lab';
    remote('url').value = origin;
    remote('add').click();
    await wait('address saved', address);
    checkOnly();
    check(doc.querySelector('[data-remote-remove=lab]') && doc.querySelector('[data-remote-connect=lab]') &&
          remote('status').innerText.includes('未发送密码'), 'owner can retry or remove the address');
    remote('name').value = 'draft';
    remote('url').value = 'https://draft.invalid';
    doc.querySelector('a[href="#/analysis"]').click();
    await wait('analysis', () => !doc.querySelector('#page-analysis').hidden && !field('mode').disabled);
    await logout();
    await login('Alice');
    locations();
    await wait('shared address', () => !doc.querySelector('#page-remotes').hidden && address());
    check(remote('management').hidden && !doc.querySelector('[data-remote-remove=lab], [data-remote-connect=lab]'), 'agent controls');
    check(!remote('name').value && !remote('url').value, 'reset on account change');
    checkOnly();
    await observe({account:doc.querySelector('#whoami').textContent, origin:doc.location.origin, address:address().innerText});
  }
  async function checkPeer() {
    const lang = doc.querySelector('#lang');
    lang.value = 'en';
    lang.dispatchEvent(new Event('change', {bubbles:true}));
    doc.querySelector('a[href="#/remotes"]').click();
    const button = () => doc.querySelector('[data-remote-check=lab]');
    await wait('location', () => !doc.querySelector('#page-remotes').hidden && button());
    check(doc.querySelector('#remote-management').hidden, 'agent controls');
    const status = () => button().closest('.remote-root-row').querySelector('[data-remote-status]').textContent;
    async function probe(expected) {
      const clicked = button();
      clicked.click();
      await wait(expected, () => !clicked.disabled || !clicked.isConnected);
      check(clicked === button(), 'check interrupted by another location refresh');
      check(status().includes(expected), expected + ': ' + status());
    }
    for (const granted of [false, true, false]) {
      await probe(granted ? 'Compute access granted' : 'No compute grant');
      check(['Signed in as worker', 'submission unavailable', 'No plan sent'].every(t => status().includes(t)), 'scope');
      await observe({probe:granted});
    }
    await probe('Sign-in no longer valid');
    await observe({expired:true});
  }
  async function reviewPeer() {
    input('group','group'); input('value','value');
    const lang = doc.querySelector('#lang');
    lang.value = 'en'; lang.dispatchEvent(new Event('change', {bubbles:true}));
    input('csv', 'group,value\nlocal-only,42\n');
    await save(); await click('build');
    const capsule = field('capsule').value, select = field('target');
    check(capsule && !field('transfer').open && !select.value && field('review').disabled, 'explicit selection');
    select.value = 'lab'; select.dispatchEvent(new Event('change', {bubbles:true}));
    for (const granted of [false, true]) {
      await click('review');
      const summary = field('scope').textContent;
      check(!field('scope').hidden && !summary.includes('local-only') &&
        ['Signed in as worker', 'submission unavailable', 'Quota and cost unknown', 'No plan sent',
         granted ? 'Compute access granted' : 'No compute grant'].every(t => summary.includes(t)), 'review: ' + summary);
      await observe({review:granted, capsule, summary});
    }
    await click('review');
    check(field('scope').hidden && !field('scope').textContent && field('status').textContent.includes('account changed'), 'changed peer');
    await click('refresh');
    check(!select.value && select.textContent.includes('other') && field('review').disabled, 'require new selection');
    check(!field('run-id').value && !options('runs').length && field('capsule').value === capsule, 'no local fallback');
    await logout();
    check(!field('transfer').open && !options('target').length && !field('scope').textContent, 'clear peer identity');
    await observe({changed:true});
  }
  async function assistant() {
    const el = id => doc.getElementById(id);
    const openProfile = async () => {
      el('profile-menu-toggle').click(); el('menu-profile').click();
      await wait('profile', () => !el('page-profile').hidden);
    };
    await openProfile();
    check(el('profile-mcp').hidden, 'agent controls');
    await logout(); await login('Owner', false, true);
    await wait('service', () => el('mcp-service-url').textContent === location.origin + '/mcp');
    check(el('token-preset').value === 'analysis' && el('token-scope').disabled &&
          el('token-expires').value === '7d', 'restricted default');
    for (const selected of ['analysis', 'results', 'draft']) {
      if (selected !== 'analysis') {
        const preset = el('token-preset');
        preset.value = 'custom'; preset.dispatchEvent(new Event('change'));
        const choices = ['analysis','results','draft'];
        check(!el('token-scope').disabled && choices.every(key => el('token-' + key + '-note').hidden), 'custom');
        el('token-scope').value = '*';
        preset.value = selected; preset.dispatchEvent(new Event('change'));
        check(el('token-scope').disabled && choices.every(key =>
          el('token-' + key + '-note').hidden === (key !== selected)), 'only selected note');
        const translations = selected === 'results' ? [['zh','不能运行分析'], ['en','Cannot run analyses']] :
          [['zh','不能修改已有图'], ['en','Cannot edit existing graphs']];
        for (const [lang, expected] of translations) {
          el('lang').value = lang; el('lang').dispatchEvent(new Event('change', {bubbles:true}));
          await wait(lang, () => el('token-' + selected + '-note').textContent.includes(expected));
          check(preset.value === selected, 'language preserves scope');
        }
      }
      el('token-account').value = 'alice'; el('token-issue').click();
      const activate = el('token-activate'), text = el('token-client-config-text');
      await wait('issue', () => !activate.hidden && text.textContent);
      const config = JSON.parse(text.textContent), id = activate.dataset.keyId;
      check(!doc.querySelector('#token-example,#token-results-example,#token-draft-example') &&
            !el('token-copy-config').disabled, 'copy configuration without tutorial prompts');
      activate.click();
      await wait('enable', () => activate.hidden && el('mcp-service-state').textContent.includes(id));
      check(text.textContent && !el('token-client-config').hidden, 'still copyable');
      await observe({config});
      doc.defaultView.confirm = message => message.includes(id);
      doc.querySelector(`[data-revoke="${id}"]`).click();
      await wait('revoke', () => !doc.querySelector('[data-revoke]') && !el('mcp-service-state').textContent.includes(id));
      check(!text.textContent && el('token-client-config').hidden && !doc.querySelector('.profile-token-badge'), 'clear configuration');
    }
    await logout(); await login('Alice', false, true);
    doc.querySelector('a[href="#/analysis"]').click();
    await wait('recover', () => options('capsules').length);
    input('group', 'region'); input('value', 'sales'); input('csv', '');
    await click('find');
    check(options('matches').length === 1 && !field('run-id').value && field('lookup').disabled, 'no auto-open');
    field('matches').selectedIndex = 1;
    field('matches').dispatchEvent(new Event('change', {bubbles:true}));
    await click('lookup'); await observe(await result());
  }
  async function allocation() {
    const el = id => doc.getElementById(id);
    const form = el('compute-limits'), button = () => doc.querySelector('[data-limits-for="alice"]');
    check(form.hidden && !button(), 'no owner form');
    await logout(); await login('Owner');
    el('topbar-accounts').click();
    const grant = () => doc.querySelector('[data-account-action="grant-compute"][data-account-name="alice"]');
    await wait('grant', grant);
    check(!button(), 'no quotas before grant');
    const ticket = async (action, required) => {
      action();
      await wait('confirm ' + (el('account-detail').textContent || ''), () => el('credential-dialog').open);
      const detail = el('credential-detail').textContent;
      check(['alice','owner', ...required].every(part => detail.includes(part)), 'confirm target and exact limits: ' + detail);
    };
    const approve = () => {
      el('credential-input').value = 'Owner-Test-12345';
      el('credential-form').requestSubmit();
    };
    await ticket(() => grant().click(), []); approve();
    await wait('limits available', button);
    button().click();
    const keys = ['max_plan_bytes','max_runs','max_running','step_budget'];
    const values = ['131072','7','2','13'];
    const inputs = keys.map(name => form.elements.namedItem(name));
    check(!form.hidden && inputs.every(input => input.value === ''), 'no implicit budget');
    inputs.forEach((input,i) => {input.value = values[i];});
    const language = async value => {
      const oldButton = button();
      el('lang').value = value;
      el('lang').dispatchEvent(new Event('change', {bubbles:true}));
      const translated = button();
      check(translated && translated !== oldButton, 'translated owner actions');
      await wait('refreshed accounts', () => button() && button() !== translated);
      check(!form.hidden && inputs.every((input,i) => input.value === values[i]), 'retain draft after language switch');
    };
    await language('en'); await language('zh');
    inputs[0].value = '3.5'; form.requestSubmit();
    check(!el('credential-dialog').open && el('account-detail').textContent.includes('非负整数'), 'fraction blocked');
    inputs[0].value = values[0];
    await ticket(() => form.requestSubmit(), values);
    el('credential-cancel').click();
    await wait('cancel limits', () => !el('credential-dialog').open && !el('limits-submit').disabled);
    await observe({granted:'no limits'});
    doc.querySelector('a[href="#/commands"]').click();
    const item = () => doc.querySelector('#command-list [data-id="account.set-compute-limits"]');
    await wait('owner command', () => !el('page-commands').hidden && item());
    item().click();
    el('arg-name').value = 'alice';
    keys.forEach((name,i) => {el('arg-' + name).value = values[i];});
    await ticket(() => el('command-form').requestSubmit(), values);
    el('credential-cancel').click();
    await wait('cancel command', () => !el('credential-dialog').open);
    el('topbar-accounts').click();
    await wait('accounts again', () => !el('page-accounts').hidden && button() && form.hidden);
    button().click();
    check(inputs.every(input => !input.value), 'no write from cancelled command');
    inputs.forEach((input,i) => {input.value = values[i];});
    await ticket(() => form.requestSubmit(), values); approve();
    await wait('set limits', () => form.hidden && el('account-detail').textContent.includes('131072'));
    check(!el('credential-input').value, 'credential cleared');
    button().click();
    check(inputs.every((input,i) => input.value === values[i]), 'confirmed limits shown on reopen');
    await observe({granted:'allocated'});
    el('profile-menu-toggle').click(); el('menu-profile').click();
    await wait('owner profile', () => !el('page-profile').hidden && el('profile-rows').textContent.includes('owner'));
    await logout(); await login('Alice', false, true);
    check(form.hidden && !button() && inputs.every(input => !input.value), 'clear owner inputs');
    check(!item() && el('command-form').hidden && !el('arg-max_runs'), 'clear owner command form');
    await wait('profile ready', () => !el('page-profile').hidden && el('profile-rows').textContent.includes('alice'));
    el('profile-usage').click();
    const output = el('profile-usage-result');
    await wait('usage', () => !output.hidden);
    check(output.textContent.includes('3 / 13') && output.textContent.includes('核对接收状态和费用'), 'reserved steps: ' + output.textContent);
    el('lang').value = 'en'; el('lang').dispatchEvent(new Event('change', {bubbles:true}));
    const usage = output.textContent;
    await logout();
    check(output.hidden && !output.textContent, 'usage cleared');
    await observe({usage});
  }
  async function grants() {
    check(doc.querySelector('#topbar-accounts').hidden, 'agent cannot grant');
    await logout();
    await login('Owner');
    await workspacePage('accounts');
    const button = action => doc.querySelector(`[data-account-action="${action}-compute"][data-account-name="alice"]`);
    const confirm = async (action, next) => {
      await wait(action, () => button(action));
      button(action).click();
      await wait('ticket', () => doc.querySelector('#credential-dialog').open);
      const detail = doc.querySelector('#credential-detail').textContent;
      check(detail.includes('alice') && detail.includes('owner'), 'ticket identifies both accounts');
      doc.querySelector('#credential-input').value = 'Owner-Test-12345';
      doc.querySelector('#credential-form').requestSubmit();
      await wait(next, () => button(next));
      check(!doc.querySelector('#credential-input').value && !button(action), 'clear ticket and refresh');
    };
    await confirm('grant', 'revoke');
    await observe({granted:true});
    await confirm('revoke', 'grant');
    await observe({revoked:true});
  }
  async function region(ownerScope=false) {
    async function choose(name, value) {
      field(name).value = value;
      field(name).dispatchEvent(new Event('change', {bubbles:true}));
      await wait(name, () => true);
    }
    check(field('mode')?.value === 'standard' && field('link-controls').hidden, 'standard mode and no linking');
    const csv = (ownerScope ? '\ufeff' : '') + '大区,金额\n142,4\n002,3\n142,8\n';
    const raw = ownerScope ? csv.replaceAll('\n','\r\n') : csv;
    if (ownerScope) {
      const transfer = new DataTransfer();
      transfer.items.add(new File([raw], '大区 收入.csv', {type:'text/csv'}));
      field('file').files = transfer.files;
      field('file').dispatchEvent(new Event('change', {bubbles:true}));
      await wait('M49 file', () => true);
    } else input('csv', csv);
    input('group', '大区'); input('value', '金额');
    await click('quick');
    const plain = await result();
    check(plain.rows[0][0] === '002', 'raw codes');
    await click('capsule-files');
    check(field('file-list').textContent.includes('cpython') && field('link-controls').hidden, 'verified runtime in plain plan');
    field('library').open = true;
    input('query', '地区代码'); input('library_id', 'tables'); input('operator_id', 'table.m49_region'); input('library_version', '2.0.0');
    await click('search');
    check(!options('operator').length && !field('operator-meta').textContent, 'no exact match');
    input('library_version', '1.4.1'); await click('search');
    check(options('operator').length === 1 && field('description').textContent.includes('地区代码') &&
          field('operator-meta').textContent.includes('m49-regions.csv'), 'operator details');
    const lang = doc.querySelector('#lang');
    lang.value = 'en'; lang.dispatchEvent(new Event('change', {bubbles:true}));
    check(field('description').textContent.includes('three-digit') && field('csv').value === csv &&
          (await result()).run === plain.run, 'localized metadata without replacing the editor');
    await choose('mode','m49');
    check(field('csv').value === csv && field('group').value === '大区' && field('value').value === '金额' &&
          field('quick').disabled && field('result').hidden && !field('capsule').value, 'choose M49');
    input('group','临时');
    const temp = JSON.parse(field('graph').textContent);
    check(temp.nodes.find(n => n.operator.operator_id === 'table.m49_region').params.column === '临时', 'region binding');
    input('group','大区');
    const revision = await save();
    await click('build');
    const capsule = field('capsule').value;
    check(capsule && capsule !== plain.capsule, 'M49 capsule');
    await click('preview');
    check(field('scope').textContent.includes('table.m49_region') &&
      field('scope').textContent.includes('csv: ' + new TextEncoder().encode(raw).length + ' B'), 'frozen user CSV');
    await click('capsule-files');
    const missing = field('file-list').textContent;
    check(missing.includes('asset_not_found') && missing.includes(capsule) &&
          field('link-controls').hidden && !field('sources').children.length && !field('run-id').value, 'read only check');
    const frame = doc.defaultView, original = frame.fetch, resolved = [];
    frame.fetch = async (url, init) => {
      const req = JSON.parse(init?.body || '{}');
      if (req.command === 'asset.resolve') resolved.push(req.args);
      return original.call(frame, url, init);
    };
    await click('run');
    const failed = field('run-id').value;
    check(failed && field('result').hidden && field('status').textContent.includes('Check capsule files') &&
          field('status').textContent.includes('asset_not_found'), 'file check after environment failure');
    await click('capsule-files');
    check(!field('plan-help').hidden && !field('save-plan').disabled && !resolved.length &&
          !field('plan-id').textContent, 'explicit action required');
    const forward = frame.fetch;
    if (!ownerScope) {
      for (const problem of ['denied', 'other capsule', 'other owner', 'other file', 'lost reply']) {
        frame.fetch = async (url, init) => {
          const req = JSON.parse(init?.body || '{}');
          if (req.command !== 'asset.resolve') return forward(url, init);
          if (problem === 'denied') return new Response(JSON.stringify({ok:false,error:{code:'forbidden'}}));
          const response = await original.call(frame, url, init);
          if (problem === 'lost reply') throw new TypeError('lost reply');
          const outcome = await response.json(), plan = outcome.result.plan;
          if (problem === 'other capsule') plan.capsule_id = plain.capsule;
          if (problem === 'other owner') plan.created_by.username = 'bob';
          if (problem === 'other file') plan.entries[0].sha256 = '0'.repeat(64);
          return new Response(JSON.stringify(outcome));
        };
        await click('save-plan');
        check(!field('plan-id').textContent && !field('save-plan').disabled &&
              field('status').textContent.includes('Assets') && field('run-id').value === failed,
              'plan not confirmed ' + problem);
      }
      frame.fetch = forward;
    }
    await click('save-plan');
    const planID = field('plan-id').textContent;
    check(/^[a-f0-9]{64}$/.test(planID) && field('save-plan').disabled &&
          field('plan-note').textContent.includes('administrator') && field('run-id').value === failed &&
          field('csv').value === csv && field('result').hidden, 'saved capsule file plan only');
    lang.value = 'zh'; lang.dispatchEvent(new Event('change', {bubbles:true}));
    check(field('plan-note').textContent.includes('管理员') && field('plan-id').textContent === planID,
          'localize handoff without repeating the save');
    lang.value = 'en'; lang.dispatchEvent(new Event('change', {bubbles:true}));
    frame.fetch = original;
    if (!ownerScope) {
      input('capsule', plain.capsule);
      check(field('plan-help').hidden && !field('plan-id').textContent, 'clear plan on capsule change');
    }
    await logout(); await login(ownerScope ? 'Owner' : 'Curator');
    check(field('plan-help').hidden && !field('plan-id').textContent, 'clear plan on logout');
    check(!field('file-list').textContent && !field('query').value && !options('capsules').length, 'isolated admin');
    if (ownerScope) {
      input('capsule', capsule);
      await click('capsule-files');
      check(field('link-controls').hidden && field('file-list').hidden && field('status').textContent.includes('No such'),
            'owner cannot inspect another account’s capsule');
      await choose('mode','m49');
      input('group','region'); input('value','value');
      input('csv','region,value\n002,1\n142,4\n002,3\n');
      await save();
      await click('build');
      await click('capsule-files');
      const own = field('capsule').value;
      check(own && own !== capsule && field('file-list').textContent.includes(own), 'owner capsule requirements');
    } else {
      await click('library-files');
    }
    check(!field('link-controls').hidden && field('link').disabled, 'administrator link action');
    const source = field('sources').querySelector('input[placeholder="m49-regions.csv"]');
    const runtime = field('sources').querySelector('input[placeholder^="cpython-"]');
    check(source && runtime && !source.value && !runtime.value, 'explicit workspace paths');
    runtime.value = '基础数据/运行时.zip';
    runtime.dispatchEvent(new Event('input', {bubbles:true}));
    const win = doc.defaultView, send = win.fetch;
    for (const text of ['基础数据/错误.csv','基础数据/大区.csv']) {
      source.value = text;
      source.dispatchEvent(new Event('input', {bubbles:true}));
      if (ownerScope && text.includes('大区')) {
        win.fetch = async (url, options) => {
          if (url === '/api/execute' && JSON.parse(options.body).command === 'analysis.assets') {
            throw new TypeError('Lost connection during recheck');
          }
          return send.call(win, url, options);
        };
      }
      await click('link');
      if (text.includes('错误')) check(field('status').textContent.includes('asset_mismatch') &&
        field('file-list').textContent.includes('asset_not_found'), 'digest mismatch');
    }
    if (ownerScope) {
      win.fetch = send;
      check(field('status').textContent.includes('Files were linked') && field('file-list').hidden &&
        field('link-controls').hidden, 'link receipt survives verification outage');
      await click('capsule-files');
    }
    check(field('file-list').textContent.includes('Verified') && options('capsules').length === Number(ownerScope) &&
      !field('run-id').value && !options('runs').length && !field('sources').children.length, 'link and recheck without running');
    await logout(); await login('Alice');
    check(field('link-controls').hidden && !field('sources').children.length, 'clear admin paths');
    const newCSV = '大区,金额\n019,15\n';
    input('csv', newCSV); input('group','大区'); input('value','金额');
    await click('find');
    check(options('matches').length === 2, 'both graph types in history');
    await choose('matches', failed);
    check(field('matches').selectedOptions[0].text.includes('M49'), 'identify region run');
    await click('open-match');
    check(field('mode').value === 'm49' && field('quick').disabled && field('csv').value === newCSV &&
          field('revision').textContent === revision && field('capsule').value === capsule &&
          field('run-id').value === failed, 'resume M49 without replacing user data');
    await click('capsule-files');
    const verified = field('file-list').textContent;
    check(verified.includes('Verified') && !verified.includes('asset_not_found'), 'now available');
    await click('run');
    const success = await result();
    check(success.capsule === capsule && success.run !== failed && options('runs').length === 2, 'same plan rerun');
    for (const kind of ['chart','report']) field('download-' + kind).click();
    check(field('plan-help').hidden && !field('plan-id').textContent, 'clear plan when verified');
    await observe({downloading:true, missing, verified, revision, failed, capsule, confirmed_requests:resolved, planID});
    await choose('mode', 'standard');
    check(!field('quick').disabled && field('csv').value === newCSV && !field('file-list').textContent, 'back to standard');
    await choose('saved', revision); await click('open');
    check(field('mode').value === 'm49' && field('quick').disabled && field('csv').value === newCSV, 'reopen saved M49');
    check(!field('example') && field('csv').value === newCSV, 'no example replaces local data');
    await observe(success);
  }
  async function importFile() {
    const picker = field('file'), win = doc.defaultView;
    const csv = '\ufeff店名,销售额\r\n南店,5\r\n南店,7\r\n';
    async function choose(data) {
      check(!picker.matches(':disabled'), 'picker disabled');
      const transfer = new DataTransfer();
      transfer.items.add(new File([data], '门店 12月.csv', {type:'text/csv'}));
      picker.files = transfer.files;
      picker.dispatchEvent(new Event('change', {bubbles:true}));
      await wait('reading file', () => true);
    }
    const fetch = win.fetch;
    let requests = 0;
    win.fetch = (...args) => { requests++; return fetch.apply(win, args); };
    for (const data of ['', new Uint8Array([255]), 'a\0b', 'a'.repeat(1048577), '"'.repeat(530000)]) {
      input('csv','group,value\nA,4\n');
      await choose(data);
      check(!picker.value && !field('csv').value && field('quick').disabled && field('build').disabled &&
        field('status').textContent, 'rejected file clears sample');
    }
    await choose(csv);
    check(!requests && picker.files.length && field('csv').value === csv.replaceAll('\r\n','\n'), 'local preview');
    win.fetch = fetch;
    input('group','店名'); input('value','销售额');
    await save(); await click('build');
    const capsule = field('capsule').value;
    await click('quick');
    const original = await result();
    check(capsule && original.capsule === capsule, 'same raw file across both paths');
    await choose(new Uint8Array([255]));
    check(field('quick').disabled && field('build').disabled && field('run').disabled &&
      !field('run-id').value && field('result').hidden, 'invalid replacement clears result');
    await choose(csv); input('csv', '店名,销售额\n北店,99\n');
    check(!picker.value, 'editing clears file');
    await click('build');
    original.edited = field('capsule').value;
    check(original.edited && original.edited !== capsule, 'edited text wins');
    await choose(csv); await logout();
    check(!picker.value, 'file cleared at logout');
    await observe(original);
  }
  async function dropFile() {
    const zone = field('drop'), picker = field('file'), win = doc.defaultView;
    check(zone && zone.contains(picker) && zone.innerText.includes('拖'), 'CSV drop area');
    const csv = '店名,销售额\r\n旧店,9\r\n';
    function file(text, name='季度报表 1.CSV') {
      return new win.File([text], name, {type:'application/vnd.ms-excel'});
    }
    function drop(...items) {
      const transfer = new win.DataTransfer();
      for (const item of items) {
        if (typeof item === 'string') transfer.setData('text/uri-list', item);
        else transfer.items.add(item);
      }
      for (const type of ['dragover','drop']) {
        const event = new win.DragEvent(type, {dataTransfer:transfer, bubbles:true, cancelable:true});
        check(!zone.dispatchEvent(event), type + ' prevented');
      }
    }
    function empty() {
      check(!picker.value && !field('csv').value && field('quick').disabled && field('build').disabled &&
        !field('capsule').value && !field('run-id').value && field('result').hidden && field('scope').hidden &&
        !field('download-chart').hasAttribute('href') && field('status').textContent, 'clear invalid replacement');
    }
    input('csv',csv); input('group','店名'); input('value','销售额');
    await click('quick'); await click('preview');
    check(!field('scope').hidden && !field('result').hidden, 'initial result');
    const originalFetch = win.fetch;
    let requests = 0;
    win.fetch = (...args) => { requests++; return originalFetch.apply(win, args); };
    drop(file(csv), file(csv));
    await wait('reject multiple', () => true);
    empty();
    drop(file(csv));
    await wait('recover from multiple', () => true);
    check(picker.files.length === 1 && field('csv').value.includes('旧店'), 'loaded before URL drop');
    drop('file:///C:/private/table.csv');
    await wait('reject URL', () => true);
    empty();
    check(field('status').textContent.includes('链接'), 'link feedback');
    const encoder = new TextEncoder();
    const prefix = '\ufeff店名,销售额,备注\r\n' + ('南店,9,' + 'x'.repeat(1000) + '\r\n').repeat(1000) + '南店,9,';
    const boundary = prefix + 'x'.repeat(1048576 - encoder.encode(JSON.stringify({csv:prefix})).length);
    drop(file(boundary));
    await wait('exact JSON limit', () => true);
    check(!requests && field('csv').value === boundary.replaceAll('\r\n','\n'), 'exact limit');
    input('group','店名'); input('value','销售额');
    await click('quick');
    check((await result()).rows[0].join() === '南店,1001,9009,9', 'run at exact JSON limit');
    requests = 0;
    drop(file(boundary + ' '));
    await wait('JSON over limit', () => true);
    empty();
    check(field('status').textContent.includes('1 MiB'), 'limit feedback');
    const unreadable = file(csv);
    unreadable.arrayBuffer = async () => { throw Error('file removed'); };
    drop(unreadable);
    await wait('read error', () => true);
    empty();
    check(field('status').textContent.includes('UTF-8') && !field('status').textContent.includes('file removed'),
      'local error details');
    function pendingDrop() {
      const slow = file(csv);
      let resolve;
      slow.arrayBuffer = () => new Promise(done => { resolve = done; });
      drop(slow);
      check(resolve && field('controls').disabled, 'slow read started');
      return async () => {
        resolve(encoder.encode(csv).buffer);
        await new Promise(done => setTimeout(done, 0));
      };
    }
    const releaseFirst = pendingDrop();
    const next = '店名,销售额\n新店,42\n';
    drop(file(next));
    await wait('newer drop', () => true);
    await releaseFirst();
    check(field('csv').value === next && !requests, 'last local file wins');
    win.fetch = originalFetch;
    const releaseSecond = pendingDrop();
    await logout();
    await login('Bob');
    const sample = field('csv').value;
    await releaseSecond();
    check(!picker.value && !sample && !field('csv').value && !options('saved').length, 'discard previous session read');
    drop(file(next));
    await wait('read after login', () => true);
    input('group','店名'); input('value','销售额');
    await click('quick');
    await observe({account:doc.querySelector('#whoami').textContent, rows:(await result()).rows});
  }
  async function unavailableReply() {
    input('group','group'); input('value','value');
    const win = doc.defaultView, send = win.fetch;
    const lang = doc.getElementById('lang');
    lang.value = 'en'; lang.dispatchEvent(new Event('change', {bubbles:true}));
    input('csv', 'group,value\nmy-data,12\n');
    for (const lease of ['conflict','revoked']) {
      let id;
      win.fetch = async (url, options) => {
        const body = JSON.parse(options?.body || '{}');
        if (body.command === 'analysis.group' && !id) {
          id = body.args.request_id;
          await observe({lease, id});
        }
        return send.call(win, url, options);
      };
      await click('quick');
      check(field('pending').textContent.includes('still processing') && !field('retry').disabled &&
        field('request-id').textContent === id, 'active request');
      await observe({lease:'active', id});
      await click('retry');
      check(field('recovery').hidden && !field('request-id').textContent && !field('run-id').value, lease);
      if (lease === 'conflict') check(field('status').textContent.includes('different inputs'), 'conflict advice');
    }
    await wait('revoked session', () => !doc.getElementById('login-view').hidden);
    check(!field('csv').value && field('retry').disabled && !win.sessionStorage.getItem('operon.token'), 'cleared');
    await observe({revoked:true});
  }
  async function recoverReply(button) {
    input('group','group'); input('value','value');
    const win = doc.defaultView;
    const csv = '\ufeffgroup,value\r\nEast-only,7\r\n';
    const transfer = new win.DataTransfer();
    transfer.items.add(new win.File([csv], 'store.csv', {type:'text/csv'}));
    field('file').files = transfer.files;
    field('file').dispatchEvent(new Event('change', {bubbles:true}));
    await wait('local file', () => field('csv').value.includes('East-only'));
    if (button === 'run') { await save(); await click('build'); }
    const lang = locale => {
      doc.getElementById('lang').value = locale;
      doc.getElementById('lang').dispatchEvent(new Event('change', {bubbles:true}));
    };
    const requestId = () => field('request-id').textContent;
    const uncertain = () => {
      check(!field('recovery').hidden && !field('retry').disabled &&
        field('quick').disabled && field('run').disabled && field('result').hidden &&
        !field('run-id').value && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(requestId()), 'unconfirmed');
      for (const store of [win.sessionStorage, win.localStorage]) {
        check(!JSON.stringify(store).includes('East-only') && !JSON.stringify(store).includes(requestId()), 'memory only');
      }
      return requestId();
    };
    await click(button);
    const id = uncertain();
    lang('en');
    check(field('pending').textContent.includes('unconfirmed') &&
      field('retry').textContent === 'Retry with the same ID', 'English retry');
    lang('zh');
    check(field('pending').textContent.includes('尚未确认') && field('retry').textContent.includes('原请求号'),
      'Chinese retry');
    await click('refresh');
    check(uncertain() === id && options('capsules').length === 1, 'history without replay');
    const key = button === 'run' ? 'capsule' : 'value', original = field(key).value;
    input(key, original + '2');
    check(field('retry').disabled && !field('changed').hidden && field('quick').disabled &&
      field('run').disabled, 'changed parameters');
    field('retry').click();
    input(key, original);
    check(uncertain() === id && field('changed').hidden, 'restored parameters');
    await click('retry');
    check(uncertain() === id, 'truncated retry');
    lang('en');
    await click('retry');
    const first = field('run-id').value, capsule = field('capsule').value;
    check(first && capsule && field('recovery').hidden && !requestId() && !field('lookup').disabled &&
      field('result').hidden && field('status').textContent.includes('Look up result'), 'recover failed export');
    lang('zh');
    check(field('status').textContent.includes('查询结果'), 'localized lookup advice');
    await click('lookup');
    check((await result()).rows[0].join() === 'East-only,1,7,7' && field('run-id').value === first, 'lookup');
    await click(button);
    const next = (await result()).run;
    check(next !== first && options('runs').length === 2, 'intentional new run');
    await click(button);
    const abandoned = uncertain();
    await click('dismiss');
    check(field('recovery').hidden && !requestId() && !field(button).disabled, 'dismiss without resubmitting');
    await click(button);
    const finalId = uncertain();
    await logout();
    check(field('recovery').hidden && !requestId() && !field('pending').textContent, 'logout clears retry');
    await login('Bob');
    check(field('recovery').hidden && !requestId() && field('retry').disabled &&
      !field('csv').value.includes('East-only') && !options('capsules').length, 'account isolation');
    await logout();
    await login('Alice');
    check(field('recovery').hidden && !requestId() && field('retry').disabled, 'no retry after login');
    input('capsule', capsule);
    await observe({first, next, capsule, ids:[id, abandoned, finalId], runs:options('runs')});
  }
  async function quick() {
    input('group', '店名'); input('value', '金额'); input('csv', '');
    check(field('quick').disabled, 'empty CSV');
    input('csv', '店名,金额\n甲,错\n');
    await click('quick');
    const failed = field('run-id').value, revision = field('revision').textContent;
    check(failed && field('capsule').value && field('result').hidden &&
          field('status').textContent.includes('CSV line 2'), 'failure');
    await click('lookup');
    check(field('result').hidden && field('status').textContent.includes('CSV line 2'), 'failure lookup');
    input('csv', '店名,金额\n甲,2\n乙,\n甲,6\n');
    await click('quick');
    const original = await result();
    check(original.run !== failed && field('saved').value === revision && options('capsules').length === 2 &&
          options('runs').length === 1 && options('runs')[0] === original.run, 'quick history');
    await click('lookup');
    check(JSON.stringify(await result()) === JSON.stringify(original), 'quick lookup');
    await click('find');
    const matches = field('matches');
    check(!field('history').hidden && !matches.value && options('matches').length === 2 &&
          !field('capsule').value && field('result').hidden, 'choose between runs');
    for (const [run, status] of [[failed, 'failed'], [original.run, 'succeeded']]) {
      matches.value = run; matches.dispatchEvent(new Event('change', {bubbles:true}));
      check(matches.selectedOptions[0].dataset.status === status && field('run-id').value === run &&
            !field('lookup').disabled && field('result').hidden, 'select ' + status);
    }
    const lang = doc.querySelector('#lang');
    for (const [locale, text] of [['en', 'Succeeded'], ['zh', '成功']]) {
      lang.value = locale; lang.dispatchEvent(new Event('change', {bubbles:true}));
      check(matches.value === original.run && matches.selectedOptions[0].text.startsWith(text), 'translated selection');
    }
    await click('lookup');
    check(JSON.stringify(await result()) === JSON.stringify(original), 'filtered lookup');
    input('value', '不存在');
    check(field('history').hidden && !matches.options.length && !field('run-id').value, 'clear matches');
    await click('find');
    check(field('history').hidden && !field('capsule').value, 'no match');
    await click('quick');
    check(!field('capsule').value && !field('run-id').value && field('result').hidden &&
          !field('download-chart').hasAttribute('href'), 'invalid header clears output');
    await observe(original);
  }
  async function concurrentEditor() {
    const csv = '店名,预算,应收,含税,实收\n华东,12,10,11,9\n';
    input('csv', csv); input('group', '店名'); input('value', '预算');
    const first = await save();
    input('value', '实收');
    await observe({revision:first});
    for (const column of ['应收','含税']) {
      await click(column === '应收' ? 'save' : 'keep');
      check(!field('conflict').hidden && field('comparison').hidden && field('keep').disabled &&
        field('save').disabled && field('build').disabled && field('quick').disabled, 'review before retry');
      check(field('value').value === '实收' && field('csv').value === csv, 'draft retained');
      await click('compare');
      const other = JSON.parse(field('comparison').textContent);
      check(other.nodes.find(n => n.id === 'grouped').params.value === column, 'review current graph');
      check(field('value').value === '实收' && field('csv').value === csv, 'compare leaves draft intact');
      await observe({revision:field('newer').textContent});
    }
    await click('keep');
    const kept = field('revision').textContent;
    check(field('conflict').hidden && !field('comparison').textContent && !field('build').disabled &&
      options('saved').length === 4 && kept !== first && field('csv').value === csv, 'save draft');
    check(field('saved').querySelectorAll('[data-current]').length === 1 &&
      field('saved').selectedOptions[0].text.includes('最新保存'), 'identify latest save');
    field('saved').value = first;
    field('saved').dispatchEvent(new Event('change', {bubbles:true}));
    await click('open'); input('value', '另一个口径'); await click('save');
    await click('compare'); await click('adopt');
    check(field('conflict').hidden && field('revision').textContent === kept && field('csv').value === csv &&
      field('value').value === '实收' && field('saved').value === kept, 'adopt saved graph');
    await logout();
    check(field('conflict').hidden && !field('comparison').textContent && !field('newer').textContent, 'clear on logout');
    await observe({kept});
  }
  async function loginLayout(page, width, height) {
    const win = doc.defaultView, frame = win.frameElement, q = sel => doc.querySelector(sel);
    frame.width = width; frame.height = height;
    const canvas = () => doc.body.classList.contains('canvas-mode');
    const ready = () => !q('#app-view').hidden && !q('#page-canvas').hidden && canvas() &&
      q('#canvas-palette [data-operator="table.group"]');
    if (page === 'canvas') {
      await workspacePage('canvas');
      await wait('open canvas', ready);
    }
    const maxScroll = doc.documentElement.scrollHeight - win.innerHeight;
    win.scrollTo(0, maxScroll);
    const before = win.scrollY, screens = [], navigation = [];
    let reopened;
    await logout();
    const bounds = sel => q(sel).getBoundingClientRect();
    function measure() {
      screens.push({lang:doc.documentElement.lang, canvas:canvas(), appHidden:q('#app-view').hidden,
        heading:q('#login-view h1').innerText, action:q('#login-form button').innerText,
        header:bounds('.topbar').bottom, brand:bounds('.login-brand').top, title:bounds('#login-view h1').top,
        account:bounds('#login-account').top, password:bounds('#login-password').top,
        button:bounds('#login-form button').bottom, scroll:win.scrollY});
    }
    measure();
    q('#login-lang').value = 'en';
    q('#login-lang').dispatchEvent(new Event('change', {bubbles:true}));
    measure();
    if (page === 'canvas') {
      const send = win.fetch.bind(win), requests = [];
      win.fetch = async (url, options) => {
        const row = {path:new URL(url, win.location.href).pathname};
        requests.push(row);
        const response = await send(url, options);
        row.status = response.status;
        return response;
      };
      for (const [action, target] of [['back', '#/analysis'], ['forward', '#/canvas']]) {
        const start = requests.length;
        win.history[action]();
        await wait('signed-out ' + action, () => win.location.hash === target);
        await new Promise(resolve => setTimeout(resolve, 400));
        measure();
        navigation.push({action, hash:win.location.hash, title:doc.title,
          cleared:!q('#login-view').hidden && q('#app-view').hidden && !canvas() &&
            !q('#whoami').textContent && !q('#menu-identity').textContent && !q('#login-password').value &&
            !win.sessionStorage.getItem('operon.token') && !field('download-chart').hasAttribute('href'),
          requests:requests.slice(start)});
      }
      win.fetch = send;
      q('#login-account').value = 'bob';
      q('#login-password').value = 'Bob-Test-12345';
      q('#login-form').requestSubmit();
      await wait('reopen canvas', () => ready() && doc.title === 'Canvas · Operon 1.0.2');
      const restricted = ['root-audit-panel','library-installer','library-actions','topbar-accounts','menu-accounts'];
      reopened = {account:q('#whoami').textContent, page:win.location.hash, title:doc.title,
        administrator:restricted.some(id => q('#' + id)?.hidden !== true)};
    }
    await observe({page, width:win.innerWidth, height:win.innerHeight, maxScroll, before, screens, navigation, reopened});
  }
  async function handoff() {
    input('group', 'team'); input('value', 'cost');
    await observe({revision:await save()});
    await click('refresh');
    check(options('capsules').length === 1, 'history');
    input('capsule', options('capsules')[0]);
    input('run-id', options('runs')[0]);
    const win = doc.defaultView, send = win.fetch, calls = [];
    win.fetch = (url, init) => {
      const body = JSON.parse(init?.body || '{}');
      if (body.command?.startsWith('analysis.')) calls.push(body.command);
      return send.call(win, url, init);
    };
    await click('lookup');
    const view = await result();
    check(!field('steps').hidden && field('step-detail').hidden && calls.join() === 'analysis.export,analysis.result',
      'load the verified log with grouped results and defer rendering details');
    field('load-steps').click();
    await wait('grouped steps', () => !field('load-steps').disabled);
    check(!field('step-detail').hidden && field('step-operator').textContent === 'table.group', 'group step');
    const first = JSON.parse(field('step-value').textContent), nodes = options('step');
    const final = field('download-chart').href;
    field('step').value = 'chart';
    field('step').dispatchEvent(new Event('change', {bubbles:true}));
    const preview = field('step-chart'), source = field('step-source'), raw = field('step-value');
    check(preview && source && !source.open && source.contains(raw), 'chart with collapsed source');
    await preview.decode();
    const url = preview.src;
    check(field('step-labels').textContent === 'A&B: 5 · East: -4', 'readable labels from recorded chart');
    check(url.startsWith('blob:') && url !== final && preview.naturalWidth > 0 && preview.getClientRects().length &&
          raw.textContent === view.chart && !raw.childElementCount && (await (await fetch(url)).text()) === view.chart,
          'static chart matches export');
    source.querySelector('summary').click();
    check(source.open && raw.getClientRects().length, 'show original SVG');
    field('load-steps').click();
    check(!source.open && source.hidden && !preview.hasAttribute('src') && !raw.textContent &&
          !field('step-labels').textContent &&
          await fetch(url).then(() => false, () => true) && field('download-chart').href === final &&
          (await (await fetch(final)).text()) === view.chart, 'revoke only the step preview');
    await observe({...view, nodes, first, calls});
  }
  async function roundTrip() {
    const csv = '地区,预算,实收\n华东,100,4\n华西,50,-3\n华东,200,错误\n华西,50,\n';
    input('csv', csv); input('group','地区'); input('value','预算');
    const first = await save();
    input('value','实收');
    check(field('build').disabled, 'unsaved edits');
    const edited = await save();
    check(first !== edited && options('saved').length === 2, 'two revisions');
    for (const [rev, column] of [[first, '预算'], [edited, '实收']]) {
      field('saved').value = rev;
      field('saved').dispatchEvent(new Event('change', {bubbles:true}));
      await click('open');
      check(field('value').value === column && field('csv').value === csv, 'reopen ' + column);
    }
    await click('build');
    const bad = field('capsule').value;
    check(!field('transfer').open, 'remote checks start collapsed');
    await click('preview');
    const scope = field('scope').textContent;
    check(!field('scope').hidden && scope.includes(edited) && scope.includes('table.group') &&
          scope.includes('csv: ' + new TextEncoder().encode(csv).length + ' B') &&
          !scope.includes('华东') && !field('run-id').value && !options('runs').length, 'local preview');
    await click('run');
    const failed = field('run-id').value;
    const invalidNumber = () => /CSV line 4: expected a number.*实收/.test(field('status').textContent);
    check(bad && failed && field('result').hidden && invalidNumber() &&
          !field('download-groups').hasAttribute('href'), 'failed run');
    input('csv', csv.replace('错误','8'));
    check(field('run').disabled && !field('run-id').value, 'corrected input');
    check(field('preview').disabled && field('scope').hidden && !field('scope').textContent, 'invalidate preview');
    await click('build');
    const capsule = field('capsule').value;
    check(capsule && capsule !== bad && field('revision').textContent === edited, 'rebuilt capsule');
    await click('run');
    const original = await result();
    check(original.run && original.run !== failed, 'new success');
    for (const kind of ['chart','report']) field('download-' + kind).click();
    await click('preview');
    check(!field('scope').hidden && !field('result').hidden && field('run-id').value === original.run, 'preview after run');
    await observe({downloading:true});
    await logout();
    await login('Bob');
    check(!options('saved').length && !options('capsules').length && !field('csv').value.includes('华东'), 'Bob history');
    input('capsule', capsule); input('run-id', original.run);
    await click('preview');
    check(field('scope').hidden && /No such analysis record/.test(field('status').textContent), 'Bob preview');
    await click('lookup');
    check(field('result').hidden && !field('report').textContent &&
          field('status').textContent.includes('当前账户找不到这条记录'), 'Bob lookup');
    await logout();
    await login('Alice');
    check(options('saved').includes(edited) && options('capsules').includes(capsule), 'restored history');
    input('capsule', bad);
    check(options('runs').includes(failed), 'failed record retained');
    input('run-id', failed); await click('lookup');
    check(field('result').hidden && invalidNumber(), 'failed record lookup');
    input('capsule', capsule);
    check(options('runs').includes(original.run), 'success retained');
    input('run-id', original.run); await click('lookup');
    check(JSON.stringify(await result()) === JSON.stringify(original), 'restored output');
    await click('run');
    const again = await result();
    check(again.run && again.run !== original.run && options('runs').length === 2 &&
          options('runs').includes(original.run) && options('runs').includes(again.run), 'rerun appended');
    check(JSON.stringify({...again,run:original.run}) === JSON.stringify(original), 'repeatability');
    await observe(original);
  }
  /* scenario */
}
window.onload = () => exercise().catch(error => observe({error:String(error), stack:error.stack}));
</script>"""


@pytest.mark.parametrize('live_studio', [r"""
  const win = doc.defaultView, q = s => doc.querySelector(s), send = win.fetch, writes = [];
  const csv = '\ufeff部门,团队,"实\r\n收","实\n收","实\r收",实收,实\\n收\r\nA,B,8,6,9,4,2\r\n';
  win.fetch = (url, init) => {
    if (url === '/api/execute') {
      const {command} = JSON.parse(init.body);
      if (/^analysis\.(save|build|submit|run|group|delegate)$/.test(command)) writes.push(command.slice(9));
    }
    return send.call(win, url, init);
  };
  input('group','group'); input('value','value');
  const seed = await save(), current = () => q('#canvas-revision').textContent;
  q('#nav a[href="#/canvas"]').click();
  const load = () => q('[data-canvas-graph-load="' + seed + '"]');
  await wait('canvas', () => load() && q('#canvas-palette [data-operator="table.group"]'));
  load().click();
  await wait('load seed', () => current() === seed && !q('#page-canvas').inert);
  q('.workflow-node[data-node="grouped"]').click();
  q('.canvas-advanced summary').click();
  const editor = q('[data-params-json]');
  editor.value = JSON.stringify({group:'部门', value:'实\r\n收'});
  for (const type of ['input','change']) editor.dispatchEvent(new win.Event(type, {bubbles:true}));
  const inspector = q('#canvas-inspector [data-param="value"]').value;
  q('#canvas-save').click();
  await wait('save header', () => current() && current() !== seed && !q('#page-canvas').inert);
  const first = current();
  q('#nav a[href="#/analysis"]').click();
  await wait('revision list', () => options('saved').includes(first));
  const params = () => JSON.parse(field('graph').textContent).nodes.find(n => n.id === 'grouped').params;
  async function reopen(id) {
    field('saved').value = id;
    field('saved').dispatchEvent(new win.Event('change', {bubbles:true}));
    await click('open');
    return {id:field('revision').textContent, params:params()};
  }
  await reopen(first);
  const transfer = new win.DataTransfer();
  transfer.items.add(new win.File([csv], '部门.csv', {type:'text/csv'}));
  field('file').files = transfer.files;
  field('file').dispatchEvent(new win.Event('change', {bubbles:true}));
  await wait('read file', () => field('csv').value.includes('A,B,8'));
  async function analyze(fast=false) {
    if (fast) await click('quick');
    else { await click('build'); await click('run'); }
    const {capsule,run,rows} = await result();
    const groups = await groupLog();
    return {capsule,run,rows,groups,params:params(),id:field('revision').textContent,shown:field('value').value};
  }
  const before = await analyze();
  input('group', '团队');
  const second = await save(), after = await analyze(), fast = await analyze(true);
  await click('find');
  const matches = options('matches'), reopened = [await reopen(first), await reopen(second)];
  await observe({csv,inspector,writes,first,second,before,after,fast,matches,reopened});
"""], indirect=True, ids=['quoted-headers'])
def test_studio_edit_one_column_keeps_the_other_quoted_header(operator_runtime, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'error' not in seen, seen
    before, after, fast = (seen[k] for k in ('before', 'after', 'fast'))
    key = 'inputs/' + hashlib.sha256(b'csv').hexdigest() + '.txt'
    frozen = {p.parent.name: hashlib.sha256(json.loads(p.read_bytes())['files'][key].encode()).hexdigest()
              for p in (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')}
    record_property('quoted_headers', json.dumps(dict(seen, frozen=frozen, synthetic=True, acceptance=False)))
    assert seen['writes'] == ['save', 'save', 'build', 'run', 'save', 'build', 'run', 'group']
    assert [r['id'] for r in (before, after, fast)] == [seen['first'], seen['second'], seen['second']]
    assert len({r['run'] for r in (before, after, fast)}) == 3
    assert before['capsule'] != after['capsule'] == fast['capsule']
    assert frozen == dict.fromkeys([before['capsule'], after['capsule']], hashlib.sha256(seen['csv'].encode()).hexdigest())
    assert sorted(seen['matches']) == sorted([after['run'], fast['run']])
    assert seen['reopened'] == [{k: r[k] for k in ('id', 'params')} for r in (before, after)]
    for record, column, label in ((before, '部门', 'A'), (after, '团队', 'B'), (fast, '团队', 'B')):
        assert record['rows'] == [[label, '1', '8', '8']], seen
        assert record['groups'] == [dict(group=label, count=1, sum=8, mean=8)]
        assert record['params'] == dict(group=column, value='实\r\n收')
    assert all(text and text != '实收' for text in (seen['inspector'], before['shown'], after['shown'], fast['shown']))


@pytest.mark.parametrize('live_studio', [r"""
  const q = s => doc.querySelector(s), win = doc.defaultView;
  input('group','group'); input('value','value');
  const seed = await save(), current = () => q('#canvas-revision').textContent;
  q('#nav a[href="#/canvas"]').click();
  const load = () => q('[data-canvas-graph-load="' + seed + '"]');
  await wait('canvas', () => load() && q('#canvas-palette [data-operator="table.group"]'));
  load().click();
  await wait('load', () => current() === seed && !q('#page-canvas').inert);
  q('.workflow-node[data-node="grouped"]').click();
  q('.canvas-advanced summary').click();
  const inspect = name => q('#canvas-inspector [data-param="' + name + '"]');
  const edit = () => q('[data-params-json]');
  const visible = el => !!el.getClientRects().length && win.getComputedStyle(el).visibility === 'visible';
  function shown(el, raw) {
    const hint = el.nextElementSibling, multiline = /[\r\n]/.test(raw);
    check(visible(el) && el.value === raw.replace(/\r\n?/g,'\n'), 'field');
    check(visible(hint) === multiline && hint.textContent === (multiline ? JSON.stringify(raw) : ''), 'exact value');
    return hint.textContent;
  }
  const typed = [];
  for (const text of ['123','true','null','实\\n收','实\n收','实收']) {
    const el = inspect('value');
    el.value = text;
    el.dispatchEvent(new win.Event('input', {bubbles:true}));
    shown(el, text);
    typed.push(JSON.parse(edit().value).value);
  }
  const group = '团\r队', value = '实\r\n收';
  edit().value = JSON.stringify({group,value});
  for (const type of ['input','change']) edit().dispatchEvent(new win.Event(type, {bubbles:true}));
  const hints = [shown(inspect('group'),group), shown(inspect('value'),value)];
  q('#canvas-save').click();
  await wait('save', () => current() && current() !== seed && !q('#page-canvas').inert);
  const saved = current();
  q('#nav a[href="#/analysis"]').click();
  await wait('saved graph', () => options('saved').includes(saved));
  async function choose(name, id) {
    field(name).value = id;
    field(name).dispatchEvent(new win.Event('change', {bubbles:true}));
    await wait(name, () => true);
  }
  await choose('saved',saved); await click('open');
  hints.push(shown(field('group'),group), shown(field('value'),value));
  input('value','null');
  const views = [];
  function capture() {
    shown(field('group'),group); shown(field('value'),'null');
    const nodes = JSON.parse(field('graph').textContent).nodes;
    const params = name => nodes.find(n => n.operator.operator_id === name)?.params;
    views.push({columns:params('table.group'), region:params('table.m49_region')});
  }
  capture();
  await choose('mode','m49'); capture();
  const regional = await save();
  await choose('mode','standard');
  await choose('saved',regional); await click('open'); capture();
  await choose('mode','standard'); capture();
  const csv = '"团\r队","团\n队",团队,null\r\nB,C,A,8\r\n';
  const transfer = new win.DataTransfer();
  transfer.items.add(new win.File([csv], '团队.csv', {type:'text/csv'}));
  field('file').files = transfer.files;
  field('file').dispatchEvent(new win.Event('change', {bubbles:true}));
  await wait('CSV', () => field('csv').value.includes('B,C,A'));
  await click('quick'); capture();
  const {capsule,run,rows} = await result(), graph = JSON.parse(field('graph').textContent);
  await logout();
  for (const name of ['group','value']) {
    const el = field(name);
    check(!el.value && !el.nextElementSibling.textContent, 'cleared after logout');
  }
  await observe({typed,hints,views,csv,capsule,run,rows,graph,regional});
"""], indirect=True, ids=['quoted-group'])
def test_studio_string_parameters_and_exact_group_across_templates(operator_runtime, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'error' not in seen, seen
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    record_property('quoted_group', json.dumps(dict(seen, record=record, synthetic=True, acceptance=False)))
    assert seen['typed'] == ['123', 'true', 'null', '实\\n收', '实\n收', '实收']
    assert seen['hints'] == ['"团\\r队"', '"实\\r\\n收"'] * 2
    standard = dict(columns=dict(group='团\r队', value='null'))
    regional = dict(region=dict(column='团\r队', value='null'))
    assert seen['views'] == [standard, regional, regional, standard, standard]
    assert seen['rows'] == [['B', '1', '8', '8']]
    assert record['run_id'] == seen['run'] and record['capsule_id'] == seen['capsule']
    assert record['status'] == 'succeeded' and record['revision'] != seen['regional']
    grouped, chart, report = record['steps']
    assert grouped['outputs'] == {'groups': [dict(group='B', count=1, sum=8, mean=8)]}
    assert record['result'] == dict(chart=chart['outputs']['svg'], report=report['outputs']['report'])


@pytest.mark.parametrize('live_studio', [r"""
  const win = doc.defaultView, q = s => doc.querySelector(s);
  const csv = '\ufeff部门,\ufeff部门,\ufeff实收,实收,\\ufeff实收\r\nA,B,8,4,2\r\n';
  const exact = '\ufeff实收', literal = '\\ufeff实收';
  function shown(el) {
    const hint = el.nextElementSibling;
    const visible = e => !!e.getClientRects().length && win.getComputedStyle(e).visibility === 'visible';
    check(visible(el), 'column field');
    return [el.value, visible(hint), hint.textContent];
  }
  input('group','group'); input('value','value');
  const seed = await save(), current = () => q('#canvas-revision').textContent;
  q('#nav a[href="#/canvas"]').click();
  const load = () => q('[data-canvas-graph-load="' + seed + '"]');
  await wait('canvas', () => load() && q('#canvas-palette [data-operator="table.group"]'));
  load().click();
  await wait('load', () => current() === seed && !q('#page-canvas').inert);
  q('.workflow-node[data-node="grouped"]').click();
  function type(name, text) {
    const el = q('#canvas-inspector [data-param="' + name + '"]');
    el.value = text;
    el.dispatchEvent(new win.Event('input', {bubbles:true}));
    return shown(el);
  }
  type('group','部门');
  const hints = [type('value',literal), type('value','实收'), type('value',exact)];
  q('#canvas-save').click();
  await wait('save canvas', () => current() && current() !== seed && !q('#page-canvas').inert);
  const saved = current();
  q('#nav a[href="#/analysis"]').click();
  await wait('saved graph', () => options('saved').includes(saved));
  async function choose(name, value) {
    field(name).value = value;
    field(name).dispatchEvent(new win.Event('change', {bubbles:true}));
    await wait(name, () => true);
  }
  await choose('saved',saved); await click('open');
  const transfer = new win.DataTransfer();
  transfer.items.add(new win.File([csv], '部门.csv', {type:'text/csv'}));
  field('file').files = transfer.files;
  field('file').dispatchEvent(new win.Event('change', {bubbles:true}));
  await wait('read CSV', () => field('csv').value.includes('A,B,8,4,2'));
  const graph = () => JSON.parse(field('graph').textContent);
  const columns = () => [shown(field('group')), shown(field('value'))];
  async function analyze(quick) {
    if (quick) await click('quick');
    else { await click('build'); await click('run'); }
    const out = await result(), id = field('revision').textContent;
    const receipt = ['revision','capsule','run'].map(k => field('result-' + k).textContent);
    const groups = await groupLog();
    return {...out, groups, id, receipt, graph:graph(), columns:columns()};
  }
  async function find() {
    await click('find');
    return options('matches').sort();
  }
  const original = await analyze(false), first = await find(), fast = await analyze(true);
  for (const name of ['chart','report']) field('download-' + name).click();
  await observe({downloading:true});
  input('value','实收');
  const plain = await analyze(true);
  input('value',literal);
  const escaped = await analyze(true);
  input('value',exact);
  await save();
  const edited = await analyze(false), matches = await find();
  input('group','\ufeff部门');
  await choose('mode','m49');
  const regional = graph().nodes.map(n => n.params);
  await choose('mode','standard');
  const reverse = await analyze(true), byGroup = await find();
  input('group','部门'); input('value','实收');
  const byPlain = await find();
  input('value',literal);
  const byLiteral = await find();
  await observe({csv,saved,hints,original,fast,plain,escaped,edited,reverse,regional,first,matches,byGroup,byPlain,byLiteral});
"""], indirect=True, ids=['interior-feff'])
def test_studio_exact_column_after_csv_bom(operator_runtime, live_studio, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    download = observations.get(timeout=60)
    assert download == {'downloading': True}, download
    files = wait_for_downloads(tmp_path)
    downloads = {name: (files / name).read_bytes() for name in ('chart.svg', 'report.txt')}
    resume.set()
    seen = observations.get(timeout=60)
    assert 'error' not in seen, seen
    base = tmp_path / 'data/analysis'
    plans = {p.parent.name: json.loads(p.read_bytes()) for p in base.glob('*/capsules/*/plan.json')}
    records = {p.stem: json.loads(p.read_bytes()) for p in base.glob('*/capsules/*/runs/*.json')}
    digests = {k: hashlib.sha256(v).hexdigest() for k, v in downloads.items()}
    key = 'inputs/' + hashlib.sha256(b'csv').hexdigest() + '.txt'
    frozen = {k: p['manifest'][key] for k, p in plans.items()}
    record_property('interior_feff', json.dumps(dict(seen, records=records, downloads=digests, frozen=frozen,
                                                       synthetic=True, acceptance=False)))
    exact, literal, plain = '\ufeff实收', '\\ufeff实收', '实收'
    group, other = '部门', '\ufeff部门'
    cases = [('original', group, exact, 'A', 8), ('fast', group, exact, 'A', 8), ('edited', group, exact, 'A', 8),
             ('plain', group, plain, 'A', 4), ('escaped', group, literal, 'A', 2), ('reverse', other, exact, 'B', 8)]
    assert [seen[k]['rows'] for k, *_ in cases] == [[[label, '1', str(n), str(n)]] for _, _, _, label, n in cases]
    expected = {plain: '', group: '', exact: r'"\ufeff实收"', literal: r'"\\ufeff实收"', other: r'"\ufeff部门"'}

    def hint(text):
        return [text, bool(expected[text]), expected[text]]

    assert seen['hints'] == [hint(literal), hint(plain), hint(exact)]
    assert seen['regional'] == [dict(column=other, value=exact), {}, {}]
    assert seen['first'] == [seen['original']['run']]
    assert seen['matches'] == sorted(seen[k]['run'] for k in ('original', 'fast', 'edited'))
    for lookup, case in (('byGroup', 'reverse'), ('byPlain', 'plain'), ('byLiteral', 'escaped')):
        assert seen[lookup] == [seen[case]['run']]
    assert len(records) == len(cases) and set(records) == {seen[k]['run'] for k, *_ in cases}
    assert len(plans) == 4 and set(plans) == {seen[k]['capsule'] for k, *_ in cases}
    assert {seen[k]['id'] for k in ('original', 'fast', 'edited')} == {seen['saved']}
    assert len({seen[k]['capsule'] for k in ('original', 'fast', 'edited')}) == 1
    assert seen['csv'] == '\ufeff部门,\ufeff部门,\ufeff实收,实收,\\ufeff实收\r\nA,B,8,4,2\r\n'
    assert set(frozen.values()) == {hashlib.sha256(seen['csv'].encode()).hexdigest()}

    def encode(item):
        return json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()

    for name, column, value, label, number in cases:
        row = seen[name]
        cap, run, revision = row['capsule'], row['run'], row['id']
        plan, doc = plans[cap], records[run]
        record = doc['record']
        assert row['receipt'] == [revision, cap, run] == [record['revision'], record['capsule_id'], record['run_id']]
        assert row['columns'] == [hint(column), hint(value)]
        assert plan['capsule_id'] == cap == 'cap_' + hashlib.sha256(encode(plan['manifest'])).hexdigest()
        assert plan['files'][key] == seen['csv']
        assert plan['manifest']['graph.json'] == revision == hashlib.sha256(encode(row['graph'])).hexdigest()
        assert json.loads(plan['files']['graph.json']) == row['graph']
        nodes = row['graph']['nodes']
        assert nodes[0]['params'] == dict(group=column, value=value)
        assert record['status'] == 'succeeded' and doc['sha256'] == hashlib.sha256(encode(record)).hexdigest()
        for step, node in zip(record['steps'], nodes, strict=True):
            assert (step['id'], step['operator'], step['status']) == (node['id'], node['operator'], 'succeeded')
            for port, output in step['outputs'].items():
                assert step['port_sha256'][port] == hashlib.sha256(encode(output)).hexdigest()
            if step['id'] == 'grouped':
                assert step['port_sha256'].keys() == {'form', 'groups'} and step['outputs'].keys() == {'groups'}
            else:
                assert step['port_sha256'].keys() == step['outputs'].keys()
                assert step['outputs_sha256'] == hashlib.sha256(encode(step['outputs'])).hexdigest()
        grouped, chart, report = (s['outputs'] for s in record['steps'])
        assert grouped['groups'] == row['groups'] == [dict(group=label, count=1, sum=number, mean=number)]
        assert record['result'] == dict(chart=row['chart'], report=row['report'])
        assert record['result_sha256'] == hashlib.sha256(encode(record['result'])).hexdigest()
        assert chart['svg'] == row['chart'] and f'{label}: {number}' in ElementTree.fromstring(row['chart']).itertext()
        assert report['report'] == row['report'] and f'"{label}"：有效值 1 个，合计 {number}，均值 {number}' in row['report']
        if name == 'fast':
            assert downloads == {'chart.svg': row['chart'].encode(), 'report.txt': row['report'].encode()}
