"""Exercise docs/protocol/graph.md and capsule-run.md across live Studio and CLI."""

import asyncio
import hashlib
import json
import os
import queue
import shutil
import socket
import ssl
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
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from operonsi.accounts import Accounts
from operonsi.serve import create_gateway
from src.web.v0 import create_app


_STUDIO_URLS = {}


def _studio_ca(root):
    return ssl.create_default_context(cafile=str(root / "data/OperonSI-Trust.cer"))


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
    for name in ('OPERONSI_DATA', 'OPERONSI_SECRETS', 'OPERONSI_ROOT', 'OPERONSI_DATA_ROOT'):
        monkeypatch.delenv(name, raising=False)
    return chrome


@contextmanager
def _drop_studio_replies(url, root, observations):
    """Break Chromium's connection only after the real service has replied."""
    count = exports = deployments = 0
    assert url.startswith('https://127.0.0.1:')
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
            if command == 'analysis.submit':
                count += 1
                result = reply.json().get('result') or {}
                observations.put({'submission': command, 'args': request['args'], 'run': result.get('run_id')})
                if count == 1:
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

    from operonsi.lan_identity import ensure_identity
    cert, key, ca = ensure_identity(root, ["127.0.0.1"])
    with httpx.Client(trust_env=False, timeout=20, verify=ssl.create_default_context(cafile=str(ca))) as local, ThreadingHTTPServer(('127.0.0.1', 0), Handler) as proxy:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        proxy.socket = context.wrap_socket(proxy.socket, server_side=True)
        worker = threading.Thread(target=proxy.serve_forever, daemon=True)
        worker.start()
        try:
            yield f'https://127.0.0.1:{proxy.server_port}/_driver'
        finally:
            proxy.shutdown()
            worker.join(5)


@pytest.fixture
def live_studio(tmp_path, monkeypatch, request, studio_chrome):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    setup = request.getfixturevalue('first_password') if request.param == 'await firstLogin()' else None
    if setup is None:
        accounts.mint_bootstrap_token()
        first = accounts.bootstrap('owner')
        accounts.change_password('owner', first['password'], 'Owner-Test-12345')
        accounts.create('alice', password='Alice-Test-12345')
        accounts.create('bob', password='Bob-Test-12345')
    if request.param in ('await region()', 'await region(true)'):
        actor = request.getfixturevalue('actor')
        if actor == 'curator':
            accounts.create('curator', password='Curator-Test-12345')
            accounts.set_role(first['account'], 'curator', 'admin')
        from operonsi.assets import official

        source = Path(__file__).parents[1] / 'assets/tables/m49-regions.csv'
        content = source.read_bytes()
        digest = hashlib.sha256(content).hexdigest()

        def offline_source(client, entry, url, headers):
            assert entry['sha256'] == digest
            assert url in [row['url'] for row in official.sources(digest, len(content))]
            return httpx.Response(200, content=content, request=httpx.Request('GET', url))

        monkeypatch.setattr(official, 'open_response', offline_source)
    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    profile = tmp_path / 'chrome' / 'Default'
    profile.mkdir(parents=True)
    (profile / 'Preferences').write_text(json.dumps({
        'download': {'default_directory': str(downloads), 'prompt_for_download': False},
        'profile': {'default_content_setting_values': {'automatic_downloads': 1}},
    }), encoding='utf-8')

    # The parent frame exchanges observations and test-only responses with pytest.
    assistant = request.param in ("await assistant()", "await assistant('https://lab.example.org/cluster/mcp')")
    observations = queue.Queue()
    resume = threading.Event()

    scenario = request.param(request) if callable(request.param) else request.param
    user = 'Alice'

    def stage_fixture(data: dict):
        if "exchange" in data:
            import base64

            suffix = data["suffix"]
            assert suffix in (".json", ".opcapsule", ".opgraph", ".whl", ".csv")
            content = base64.b64decode(data["exchange"], validate=True)
            name = "exchange-" + hashlib.sha256(content).hexdigest()[:16] + suffix
            actor = accounts._peer_account(data["actor"])
            folder = accounts.workspace_directory(accounts.data_root, actor["username"], created_at=actor["created_at"])
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(content)
            return {"path": "~/" + name}
        # Only the pytest driver can prepare test files. The Studio application receives paths only.
        from operonsi import analysis, analysis_files
        assert data["suffix"] in (".csv", ".tsv", ".mtx", ".json")
        content = data["content"].encode("utf-8")
        name = "test-" + hashlib.sha256(content).hexdigest()[:16] + data["suffix"]
        ws = analysis.Workspace(accounts.data_root, accounts._peer_account("alice"), root=tmp_path)
        directory = analysis_files.directory(ws)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_bytes(content)
        return {"name": name}

    def driver():
        signin = f'await login("{user}", "canvas");' if setup is None else ''
        driver_js = DRIVER.replace('/* root */', json.dumps(str(tmp_path))).replace('/* sep */', json.dumps(os.sep))
        return '<!doctype html><meta charset="utf-8"><iframe src="/"></iframe>' + driver_js.replace('/* scenario */', signin + '{\n' + scenario + '\n}')

    def observe(data: dict):
        observations.put(data)
        if setup is not None and 'commands' in data:
            return setup.get(timeout=30)
        if {'revision', 'downloading', 'granted', 'probe', 'review', 'config', 'lease'} & data.keys():
            resume.wait(60)
            resume.clear()

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        from operonsi.lan_identity import ensure_identity
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        import base64
        cert, key, trust = ensure_identity(tmp_path, ["127.0.0.1"])
        pub = x509.load_pem_x509_certificate(cert.read_bytes()).public_key()
        spki = pub.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        pin = base64.b64encode(hashlib.sha256(spki).digest()).decode("ascii")
        url = f'https://127.0.0.1:{sock.getsockname()[1]}/_driver'
        if assistant:
            # The SSH destination advertises a different port from the forwarded browser.
            endpoint = ('https://127.0.0.1:8765/mcp' if scenario == 'await assistant()'
                        else 'https://lab.example.org/cluster/mcp')
            monkeypatch.setenv('OPERONSI_MCP_URL', endpoint)
            gateway = create_gateway(tmp_path, allow_configured_mcp=True, advertised_endpoint=endpoint)
        else:
            gateway = create_gateway(tmp_path, allow_configured_mcp=True,
                                     advertised_endpoint=url.removesuffix('/_driver') + '/mcp')
        monkeypatch.setitem(_STUDIO_URLS, tmp_path, url.removesuffix('/_driver'))
        app = FastAPI(lifespan=gateway.router.lifespan_context)
        app.get('/_driver', response_class=HTMLResponse)(driver)
        app.post('/_observe')(observe)
        app.post('/_fixture')(stage_fixture)

        @app.get('/_test_input_dir')
        def test_input_dir():
            from operonsi import analysis, analysis_files
            ws = analysis.Workspace(accounts.data_root, accounts._peer_account("alice"), root=tmp_path)
            from operonsi.file_browse import public_path
            return {"input_dir": public_path(ws, analysis_files.directory(ws))}

        app.mount('/', gateway)
        browser_url = (_drop_studio_replies(url, tmp_path, observations)
                       if scenario.startswith(('await recoverReply(', '/* deploy with lost replies */')) else nullcontext(url))
        with _serve_studio(app, sock, ssl_certfile=cert, ssl_keyfile=key), browser_url as driver_url:
            with subprocess.Popen([studio_chrome, '--headless', '--no-first-run', '--disable-background-networking',
                                   '--ignore-certificate-errors-spki-list=' + pin,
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
    commands = ['operonsi account bootstrap-token', 'operonsi account bootstrap']
    assert setup.get('commands') == commands, setup
    assert all(word in setup['zh'] for word in ('所有者', '--root', '恢复密钥', 'admin', '默认账户名', '初始密码'))
    assert all(word in setup['en'] for word in ('owner', '--root', 'recovery secret', 'admin', 'default username', 'one-time password'))
    for lang, portable in (('zh', '解压版'), ('en', 'portable')):
        before, _ = setup[lang].split(commands[0], 1)
        assert all(word in before for word in (portable, 'PATH', 'PowerShell', r'.\operonsi.cmd', 'Linux', './operonsi'))
        assert '--root' in before
    assert '即使' in setup['zh'] and 'even if' in setup['en']
    assert all(str(tmp_path) not in setup[lang] for lang in ('zh', 'en'))
    for command in setup['commands']:
        if username != 'admin' and command == 'operonsi account bootstrap':
            command += ' --user ' + username
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-m', 'operonsi.entry', '--root', str(tmp_path),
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
    assert httpx.get(url + '/api/bootstrap', trust_env=False, verify=_studio_ca(tmp_path)).json()['bootstrap_required'] is False


@pytest.mark.parametrize('live_studio', [
    pytest.param(f"await loginLayout('{page}', {width}, {height})", id=f'{page}-{width}x{height}')
    for page in ('profile', 'canvas') for width, height in ((758, 426), (758, 480), (1280, 980))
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
            dict(action=action, hash=page, title='Sign in · OperonSI 1.1.1', cleared=True, requests=[])
            for action, page in (('back', '#/profile'), ('forward', ''))
        ]
        assert seen['reopened'] == dict(account='bob', page='#/canvas', title='bob · 画布 · OperonSI 1.1.1',
                                        administrator=False)


@pytest.mark.parametrize('live_studio', ['await handoff()'], indirect=True, ids=['cli'])
def test_studio_save_cli_run_studio_lookup(operator_runtime, live_studio, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    cli = _studio_cli(tmp_path, 'alice')
    saved = observations.get(timeout=30)
    assert 'revision' in saved, saved
    shown = cli('analysis', 'show', revision=saved['revision'], graph_inputs=True)
    assert shown['files']['source1']['path'] == saved['path']
    assert saved['path'] not in json.dumps(shown['graph'])
    built = cli('analysis', 'build-files', revision=saved['revision'], files={}, binding_sha256=shown['binding_sha256'])
    assert built['revision'] == saved['revision']
    job = cli('analysis', 'submit', capsule=built['capsule_id'], request_id='studio_cli_handoff_01')
    resume.set()
    seen = observations.get(timeout=45)
    assert 'error' not in seen, seen
    run = cli('analysis', 'result', capsule=built['capsule_id'], run=job['run_id'])
    assert run['status'] == 'succeeded' and run['capsule_id'] == built['capsule_id']
    assert seen == {
        'capsule': run['capsule_id'], 'run': run['run_id'],
        'rows': [['A&B', '2', '10', '5'], ['East', '1', '-4', '-4']],
        'report': run['result']['report'], 'chart': run['result']['chart'],
        'nodes': [step['id'] for step in run['steps']],
        'groups': run['steps'][0]['outputs']['groups'],
    }
    assert cli('analysis', 'list')['capsules'][0]['runs'] == [run['run_id']]
    record_property('studio_group_steps', json.dumps({
        'capsule': run['capsule_id'], 'run': run['run_id'], 'revision': run['revision'],
        'result_sha256': run['result_sha256'], 'steps': [s['outputs_sha256'] for s in run['steps']],
    }))


@pytest.mark.parametrize('live_studio', ['await concurrentEditor()'], indirect=True, ids=['conflict'])
def test_studio_reviews_concurrent_graph_edits_without_losing_csv(live_studio, tmp_path):
    observations, resume, _, url = live_studio
    with httpx.Client(base_url=url, trust_env=False, timeout=10, verify=_studio_ca(tmp_path)) as client:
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
            shown = command('show', revision=previous, graph_inputs=True)
            graph = shown['graph']
            next(node for node in graph['nodes'] if node['id'] == 'n1')['params']['value'] = value
            saved = command('save', graph=json.dumps(graph), files=shown['files'],
                            base_revision=previous, base_binding=shown['binding_sha256'])
            resume.set()
            reviewed = observations.get(timeout=30)
            assert reviewed.get('revision') == saved['revision'] and reviewed['value'] == value, reviewed
            previous = saved['revision']
        assert len(command('list')['graphs']) == 3
        resume.set()
        merged = observations.get(timeout=30)
        assert 'kept' in merged, merged
        history = command('list')
        assert len(history['graphs']) == 4 and not history['capsules']
        assert [row['revision'] for row in history['graphs'] if row['current']] == [merged['kept']]
        graph = command('show', revision=merged['kept'])['graph']
        assert next(n for n in graph['nodes'] if n['id'] == 'n1')['params']['value'] == '实收'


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
    password = account.capitalize() + '-Test-12345'

    def cli(module, verb, *options, **args):
        assert len(options) % 2 == 0
        for name, value in zip(options[::2], options[1::2]):
            key = name.removeprefix('--').replace('-', '_')
            args[key] = json.loads(value) if key in ('files', 'inputs') else value
        command = [sys.executable, '-B', '-X', 'utf8', '-m', 'operonsi', '--url', _STUDIO_URLS[root], '--ca-file', str(root / 'data/OperonSI-Trust.cer'),
                   '--user', account, '--password-stdin', module, verb, '--args', json.dumps(args)]
        proc = subprocess.run(command, input=(password + '\n').encode(), capture_output=True, timeout=30)
        assert proc.returncode == 0, (module, verb, proc.stderr.decode())
        result = json.loads(proc.stdout)
        assert result['ok'], result
        return result['result']

    return cli


def verify_exports(root, accounts, url, observed, files, *, account='alice', verify=True, download_names=None):
    ids = {'capsule': observed['capsule'], 'run': observed['run']}
    password = account.capitalize() + '-Test-12345'
    if verify is True and url.startswith("https://"):
        verify = _studio_ca(root)
    with httpx.Client(base_url=url, trust_env=False, timeout=15, verify=verify) as client:
        client.headers['Authorization'] = 'Bearer ' + accounts.issue_api_key(account, scope='@results')['key']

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
            data = (files / (download_names or {}).get(name, name)).read_bytes()
            assert data == item['content'].encode('utf-8')
            assert item['bytes'] == len(data) and item['sha256'] == hashlib.sha256(data).hexdigest()

        cli = _studio_cli(root, account)
        assert cli('analysis', 'export', '--capsule', ids['capsule'], '--run', ids['run']) == bundle

        async def via_mcp():
            key = accounts.issue_mcp_key(account, scope='analysis.export')['key']
            async with httpx.AsyncClient(headers={'Authorization': 'Bearer ' + key}, trust_env=False,
                                         verify=verify) as connection:
                async with streamable_http_client(url + '/mcp', http_client=connection) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        assert [tool.name for tool in (await session.list_tools()).tools] == ['analysis__export']
                        reply = await session.call_tool('analysis__export', ids)
                        assert not reply.isError and json.loads(reply.content[0].text) == bundle

        asyncio.run(asyncio.wait_for(via_mcp(), timeout=30))
        assert api('list', {}) == before
        return before


@pytest.mark.parametrize(('live_studio', 'actor'), [('await region()', 'curator'), ('await region(true)', 'owner')],
                         indirect=['live_studio'], ids=['m49-library-admin', 'm49-library-owner'])
def test_studio_m49_search_shared_file_recovery_and_export(operator_runtime, live_studio, actor, tmp_path, record_property):
    from operonsi.assets import official
    from operonsi.operator_runtime_asset import SHA256

    observations, resume, accounts, url = live_studio
    download = observations.get(timeout=90)
    assert download.get('downloading'), download
    source = Path(__file__).parents[1] / 'assets/tables/m49-regions.csv'
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert digest in download['verified']
    shared, = (tmp_path / 'data/root-workspace/asset-plans').glob('*.json')
    saved = json.loads(shared.read_bytes())
    assert saved['plan_id'] == download['planID'] and saved['created_by']['username'] == actor
    assert not saved.get('capsule_id') and saved['source']['type'] == 'library'
    assert {entry['sha256'] for entry in saved['entries']} == {digest, SHA256}
    for entry in saved['entries']:
        assert entry['sources'] == official.sources(entry['sha256'], entry['size'])
    assert download['generated'] == [{'library':'tables','version':saved['source']['library_version'],
                                      'operators':['table.m49_region']}]
    assert [row['confirm'] for row in download['deployments']] == [False, True]
    from operonsi.assets.inspection import reference
    expected = reference(saved)
    assert all({k: row[k] for k in expected} == expected for row in download['deployments'])
    record_property('capsule_handoff', json.dumps(download))
    installed = tmp_path / 'data/assets/blobs' / digest
    assert not source.samefile(installed) and installed.read_bytes() == source.read_bytes()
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
    cli = _studio_cli(tmp_path, 'alice')
    record = cli('analysis', 'result', capsule=observed['capsule'], run=observed['run'])
    assert record['result']['report'] == observed['report']
    for file, raw in [('original', '\ufeff店名,销售额\r\n南店,5\r\n南店,7\r\n'), ('edited', '店名,销售额\n北店,99\n')]:
        item = cli('analysis', 'inspect', path=observed[file + 'Path'], graph_inputs=True)
        assert item['sha256'] == hashlib.sha256(raw.encode()).hexdigest()
        built = cli('analysis', 'build-files', revision=record['revision'], files={'source1': item})
        assert built['capsule_id'] == observed['capsule' if file == 'original' else 'edited']
    assert observed['edited'] != observed['capsule']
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
    seen = observations.get(timeout=45)
    assert seen == {'account': 'bob', 'rows': [['新店', '1', '42', '42']]}, seen.get('error')


def test_studio_csv_real_file_picker_and_browser_drag(studio_chrome, tmp_path):
    """Chromium reads real disk paths. Drag events come from Chromium, not a desktop file manager."""
    node = shutil.which('node') or Path.home() / '.local/node/bin/node'
    if not Path(node).is_file() or subprocess.run([node, '-e', 'process.exit(typeof WebSocket === "function" ? 0 : 1)']).returncode:
        pytest.skip('Node with built-in WebSocket required for Chromium file transfer')
    from runtime_assets import install
    root = tmp_path / 'workspace'
    install(root / 'data')
    accounts = Accounts(root / 'data', root / 'secrets')
    accounts.create('alice', password='Alice-Test-12345')
    folder = tmp_path / '本地 12月 #1'
    directory = folder / '目录.csv'
    directory.mkdir(parents=True)
    selected = directory / '销售额 25% & +.CSV'
    dropped = folder / '拖入 12月.csv'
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
                    for file in (selected, dropped):
                        assert (root / 'data/workspaces/alice' / file.name).read_bytes() == file.read_bytes()
                finally:
                    browser.terminate()


@pytest.mark.parametrize('live_studio', ['await recoverReply(false)', 'await recoverReply(true)'],
                         indirect=True, ids=['same-id-retry', 'reload-queue'])
def test_studio_recovers_committed_runs_after_lost_responses(operator_runtime, live_studio, tmp_path, record_property):
    observations, _, _, _ = live_studio
    attempts = []
    while True:
        seen = observations.get(timeout=45)
        assert 'error' not in seen, seen
        if 'submission' not in seen:
            break
        assert seen['submission'] == 'analysis.submit' and seen['run'], seen
        attempts.append(seen)
    assert len(attempts) == (2 if seen['reload'] else 4)
    assert attempts[0] == attempts[1]
    if not seen['reload']:
        assert attempts[0] == attempts[2]
        assert attempts[3]['args']['request_id'] != attempts[0]['args']['request_id']
    assert {row['args']['capsule'] for row in attempts} == {seen['capsule']}
    assert len({row['run'] for row in attempts}) == (1 if seen['reload'] else 2)
    assert set(seen['runs']) == {row['run'] for row in attempts}
    assert all('csv' not in row['args'] for row in attempts)
    files = list((tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json'))
    assert {file.stem for file in files} == set(seen['runs'])
    for file in files:
        record = json.loads(file.read_bytes())['record']
        assert record['steps'][0]['outputs']['groups'] == [dict(group='East-only', count=1, sum=7, mean=7)]
    record_property('writes_and_retries', len(attempts))
    record_property('distinct_runs', len(seen['runs']))


@pytest.mark.parametrize('live_studio', ['await unavailableReply()'], indirect=True, ids=['active-and-revoked'])
def test_studio_unfinished_request_does_not_survive_revocation(operator_runtime, live_studio, tmp_path):
    from operonsi.analysis import Workspace, _digest, _worker_lease

    observations, resume, accounts, _ = live_studio
    workspace = Workspace(tmp_path / 'data', accounts._peer_account('alice'), root=tmp_path)
    first = observations.get(timeout=30)
    assert first.get('lease') == 'active' and first.get('id'), first
    job = workspace.base / 'requests' / _digest([workspace.base.name, first['id']])
    job.mkdir(parents=True, exist_ok=True)
    with _worker_lease(job) as acquired:
        assert acquired
        resume.set()
        assert observations.get(timeout=30) == {'lease': 'blocked', 'id': first['id']}
    accounts.disable('alice')
    resume.set()
    assert observations.get(timeout=30) == {'revoked': True}
    assert not list((workspace.base / 'queue').glob('*.json'))
    assert not list((workspace.base / 'capsules').glob('*/runs/*.json'))


@pytest.mark.parametrize('live_studio', [r"""
  await chartCanvas('部门,预算,实收\n甲,90,2\n乙,70,3\n甲,60,8\n','部门','实收');
  await saveChart();
  const original = await runChart();
  const win = doc.defaultView, card = canvasEl('receipt').querySelector('[data-output="chart"]');
  const image = card.querySelector('img');
  await image.decode();
  const url = image.src, lateError = image.onerror;
  const broken = win.URL.createObjectURL(new win.Blob(['broken'], {type:'image/svg+xml'}));
  let failed = false;
  image.addEventListener('error',event=>{ failed = event.isTrusted; },{once:true});
  try {
    image.srcset = broken;
    await wait('browser preview failure',()=>failed && card.querySelector('.canvas-chart-error'));
  } finally {
    win.URL.revokeObjectURL(broken);
  }
  const messages = [card.querySelector('.canvas-chart-error').textContent];
  check(messages[0].includes('SVG') && !image.isConnected && canvasEl('receipt').dataset.state==='succeeded',
        'preview failure does not change verified result');
  card.click();
  const view = canvasEl('output-view');
  check(view.querySelector('pre').textContent===original.chart && view.querySelector('.canvas-chart-legend'),
        'original SVG and labels remain available');
  const restored = view.querySelector('img');
  await restored.decode();
  lateError();
  check(restored.isConnected && restored.naturalWidth>0 && restored.src!==url,
        'ignore stale image error after fresh render');
  cPress('close-review');
  await downloadChart();
  await logout();
  lateError();
  check(!canvasEl('receipt').textContent && await fetch(url).then(()=>false,()=>true),'revoke chart on logout');
  await observe({...original,messages});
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


@pytest.mark.parametrize('live_studio', ['await retiredShortcut()'], indirect=True, ids=['retired-shortcut'])
def test_retired_group_shortcut_is_unavailable_on_studio_and_http(live_studio, tmp_path):
    observations, _, _, url = live_studio
    assert observations.get(timeout=30) == {'retired': True}
    with httpx.Client(base_url=url, trust_env=False, timeout=15, verify=_studio_ca(tmp_path)) as client:
        auth = client.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        client.headers['Authorization'] = 'Bearer ' + auth.raise_for_status().json()['token']
        response = client.post('/api/execute', json={'command': 'analysis.group',
                               'args': {'csv': 'x,y\nA,1\n', 'group': 'x', 'value': 'y'}})
        assert response.status_code in (400, 403, 404, 422) or response.json()['ok'] is False
        history = client.post('/api/execute', json={'command': 'analysis.list', 'args': {}})
        assert history.raise_for_status().json()['result'] == {'graphs': [], 'capsules': []}


@pytest.mark.parametrize('live_studio', ["await assistant('https://lab.example.org/cluster/mcp')"], indirect=True)
def test_forwarded_studio_copies_configured_public_mcp_url(live_studio):
    observations, resume, _, _ = live_studio
    issued = observations.get(timeout=45)
    assert 'config' in issued, issued.get('error')
    config = issued.pop('config')['mcpServers']['operonsi']
    assert config['url'] == 'https://lab.example.org/cluster/mcp'
    resume.set()


@pytest.mark.parametrize('live_studio', ['await assistant()'], indirect=True, ids=['assistant'])
def test_studio_personal_mcp_config_revoke_and_read_history(operator_runtime, live_studio, tmp_path):
    from operonsi import analysis
    from test_analysis_history_recovery import _group

    observations, resume, accounts, url = live_studio
    issued = observations.get(timeout=45)
    assert 'config' in issued, issued.get('error')
    config = issued.pop('config')['mcpServers']['operonsi']
    assert config['type'] == 'http' and config['url'] == url + '/mcp'
    row, = accounts.list_mcp_keys()
    assert row['sub'] == 'alice' and row['expires_at']
    assert set(row['scope'].split(',')) == {'analysis.' + v for v in ('discover', 'list', 'result', 'export')}
    ws = analysis.Workspace(accounts.data_root, accounts._peer_account('alice'), root=tmp_path)
    run = _group(ws, 'region,sales\nNorth,4\nNorth,8\n', 'region', 'sales')
    assert run['steps'][0]['outputs']['groups'] == [{'group': 'North', 'count': 2, 'sum': 12, 'mean': 6}]

    verify = _studio_ca(tmp_path)

    async def history():
        async with httpx.AsyncClient(headers=config['headers'], trust_env=False, verify=verify) as client:
            async with streamable_http_client(config['url'], http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = {t.name for t in (await session.list_tools()).tools}
                    assert tools == {name.replace('.', '__') for name in row['scope'].split(',')}
                    assert 'analysis__group' not in tools
                    reply = await session.call_tool('analysis__list', {})
                    assert not reply.isError
                    assert json.loads(reply.content[0].text)['capsules'][0]['capsule_id'] == run['capsule_id']

    asyncio.run(asyncio.wait_for(history(), timeout=30))
    resume.set()
    readonly = observations.get(timeout=45)
    assert 'config' in readonly, readonly.get('error')
    reader = readonly.pop('config')['mcpServers']['operonsi']
    assert reader['url'] == config['url']
    assert httpx.post(config['url'], headers=config['headers'], json={}, trust_env=False, verify=verify).status_code == 401

    async def recover():
        async with httpx.AsyncClient(headers=reader['headers'], trust_env=False, verify=verify) as client:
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
    editor = draft.pop('config')['mcpServers']['operonsi']
    assert editor['url'] == config['url']
    issued, = accounts.list_mcp_keys()
    assert issued['sub'] == 'alice'
    assert set(issued['scope'].split(',')) == {
        'analysis.' + v for v in ('discover', 'draft', 'show', 'check', 'preview')}
    resume.set()
    full = observations.get(timeout=45)
    assert 'config' in full, full.get('error')
    client = full.pop('config')['mcpServers']['operonsi']
    assert client['url'] == config['url']
    issued, = accounts.list_mcp_keys()
    assert (issued['sub'], issued['scope']) == ('alice', '@all')

    async def all_tools():
        async with httpx.AsyncClient(headers=client['headers'], trust_env=False, verify=verify) as http:
            async with streamable_http_client(client['url'], http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = {t.name for t in (await session.list_tools()).tools}
                    assert {'analysis__import_capsule', 'analysis__submit', 'analysis__export_capsule'} <= tools
                    assert not {'root__update', 'root__uninstall', 'account__reset'} & tools

    asyncio.run(asyncio.wait_for(all_tools(), timeout=30))
    resume.set()
    observed = observations.get(timeout=45)
    assert observed == {'revoked': True, 'personal': True}, observed
    assert httpx.post(client['url'], headers=client['headers'], json={}, trust_env=False, verify=verify).status_code == 401
    assert not accounts.list_mcp_keys()
    assert httpx.post(reader['url'], headers=reader['headers'], json={}, trust_env=False, verify=verify).status_code == 401
    assert httpx.post(editor['url'], headers=editor['headers'], json={}, trust_env=False, verify=verify).status_code == 401


@pytest.mark.parametrize('live_studio', ['await checkSingleService()'], indirect=True, ids=['one-origin'])
def test_studio_rejects_delegated_addresses_without_contacting_them(live_studio, offline_service, tmp_path):
    observations, _, accounts, url = live_studio
    seen = observations.get(timeout=30)
    assert seen == {'account': 'alice', 'origin': url}, seen
    assert not (tmp_path / 'data/incoming').exists()
    assert not list((tmp_path / 'Downloads').iterdir())
    endpoint = f'https://127.0.0.1:{offline_service.getsockname()[1]}/'
    with httpx.Client(base_url=url, trust_env=False, verify=_studio_ca(tmp_path)) as web:
        for label in ('Alice', 'Owner'):
            username = label.lower()
            login = web.post('/api/auth/login', json={'account': username, 'password': label + '-Test-12345'})
            web.headers['Authorization'] = 'Bearer ' + login.json()['token']
            history = web.post('/api/execute', json={'command': 'analysis.list', 'args': {}})
            assert history.json()['result'] == {'graphs': [], 'capsules': []}
            for command in ('remote.add', 'remote.connect', 'analysis.delegate'):
                response = web.post('/api/execute', json={'command': command, 'args': {'url': endpoint}})
                assert response.status_code in (400, 403, 404)
                assert response.json()['error']['code']
            assert not accounts.list_mcp_keys(username=username)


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
    while (!ready()) {
      if (!doc.querySelector('#fatal').hidden) throw Error(doc.querySelector('#fatal').textContent);
      if (Date.now() > end) throw Error(step + ': ' + (doc.querySelector('#canvas-inspector')?.innerText || '').slice(0,350) + doc.querySelector('#login-error').textContent + doc.querySelector('#canvas-status').textContent + doc.querySelector('#account-detail').textContent);
      await new Promise(resolve => setTimeout(resolve, 50));
    }
  }
  const check = (ok, step) => { if (!ok) throw Error(step + ': ' + doc.querySelector('#canvas-status').textContent); };
  function pasteText(area, text) {
    const w = doc.defaultView;
    area.focus();
    area.select();
    const data = new w.DataTransfer();
    data.setData('text/plain', text);
    check(area.dispatchEvent(new w.ClipboardEvent('paste', {clipboardData:data, bubbles:true, cancelable:true})),
        'pasting text enabled');
    const options = {bubbles:true, inputType:'insertFromPaste', data:text};
    area.dispatchEvent(new w.InputEvent('beforeinput', options));
    area.setRangeText(text, 0, area.value.length, 'end');
    area.dispatchEvent(new w.InputEvent('input', options));
    check(area.value === text.replace(/\r\n?/g, '\n'), 'text available for editing');
  }
  const testRoot = /* root */, nativeSep = /* sep */;
  function navigateServer(path) {
    const modal = doc.querySelector('#server-input-picker[open]');
    modal.querySelector('[data-address]').value = path;
    modal.querySelector('[data-navigate]').requestSubmit();
  }
  async function selectImport(button, path, list=false) {
    const modal = () => doc.querySelector('#server-input-picker[open]');
    const ready = () => modal() && !modal().querySelector('[data-refresh]').disabled;
    button.click();
    await wait('server import picker', ready);
    check(!modal().querySelector('input[type=file]'), 'personal picker has no browser file chooser');
    if (list) {
      const index = path.lastIndexOf(nativeSep);
      const folder = path.slice(0,index), file = path.slice(index+1);
      navigateServer(folder);
      await wait('import directory', () => ready() && modal().querySelector('[data-address]').value === folder);
      const row = [...modal().querySelectorAll('.asset-file-name')].find(el => el.textContent === file);
      check(row, 'server import file listed ' + file);
      row.click();
    } else navigateServer(path);
    await wait('server file selected ' + path, () => !modal());
  }
  async function exchangeFixture(content, suffix) {
    const buffer = new Uint8Array(await new Blob([content]).arrayBuffer());
    let binary = '';
    for (let i = 0; i < buffer.length; i += 32768)
      binary += String.fromCharCode(...buffer.subarray(i, i+32768));
    const reply = await fetch('/_fixture', {method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({exchange:btoa(binary), suffix, actor:doc.querySelector("#whoami").textContent})});
    check(reply.ok, 'prepare file on Studio host');
    return (await reply.json()).path;
  }
  async function fixtureFile(content, suffix='.csv') {
    const result = await fetch('/_fixture', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({content, suffix})});
    check(result.ok, 'prepare server test file');
    return (await result.json()).name;
  }
  function fileField(port='') {
    return doc.querySelector('#canvas-inspector ' + (port ? '[data-reader-port="' + port + '"] ' : '') + '[data-server-path]');
  }
  async function bindPath(path, port='') {
    const field = fileField(port);
    check(field && !field.disabled, 'path control ' + port);
    field.value = path;
    for (const type of ['input','change']) field.dispatchEvent(new doc.defaultView.Event(type, {bubbles:true}));
    await wait('bound ' + path, () => !field.isConnected && fileField(port)?.value === path &&
      (!path || fileField(port).title.startsWith('SHA-256 ')));
    return path;
  }
  async function bindFixture(port, text, suffix) {
    return bindPath(await fixtureFile(text, suffix), port);
  }
  function dragInput(from, to, port) {
    const out = doc.querySelector('.workflow-node[data-node="' + from + '"] .port-out');
    const target = doc.querySelector('.port-in[data-node="' + to + '"][data-input="' + port + '"]');
    check(out && target, 'available file edge');
    for (const [type,el] of [['mousedown',out],['mousemove',target],['mouseup',target]]) {
      el.dispatchEvent(new doc.defaultView.MouseEvent(type, {bubbles:true,cancelable:true,buttons:type==='mouseup'?0:1}));
    }
  }
  async function goToInputs() {
    const {input_dir} = await (await fetch('/_test_input_dir')).json();
    navigateServer(input_dir);
    await wait('account input directory', () => doc.querySelector('#server-input-picker [data-folder]')?.textContent === '~/data/' &&
      !doc.querySelector('#server-input-picker [data-refresh]').disabled);
  }
  async function selectServer(button, path) {
    check(button && !button.matches(':disabled'), 'server input available');
    button.click();
    const modal = () => doc.querySelector('#server-input-picker[open]');
    const folder = () => modal()?.querySelector('[data-folder]').textContent;
    const ready = () => modal() && !modal().querySelector('[data-refresh]').disabled;
    await wait('server picker', ready);
    if (folder() !== '~/data/') await goToInputs();
    const parts = path.split('/');
    for (const [i, name] of parts.entries()) {
      const isDirectory = i < parts.length - 1;
      const row = [...modal().querySelectorAll('.asset-file-name')].find(el =>
          el.textContent === name + (isDirectory ? '/' : ''));
      check(row, 'listed server entry ' + name);
      row.click();
      if (isDirectory) await wait('browse ' + name, ready);
    }
    await wait('selected ' + path, () => !modal());
  }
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
    if (['remotes', 'profile', 'preferences', 'accounts', 'update', 'workspace'].includes(page)) {
      const link = doc.querySelector('#menu-' + page);
      if (doc.querySelector('#profile-menu').hidden) doc.querySelector('#profile-menu-toggle').click();
      check(link?.getClientRects().length && !doc.querySelector('#nav a[href="#/' + page + '"]'),
        'only in personal menu: ' + page);
      link.click();
      await wait('personal ' + page, () => !doc.querySelector('#page-' + page).hidden);
      return;
    }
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
      await workspacePage('profile');
      return;
    }
    if (landing) {
      await wait('canvas', () => doc.querySelector('#page-canvas').getClientRects().length);
      check(doc.querySelector('#page-overview').hidden && !doc.querySelector('#page-analysis'),
        'only the graph workspace opens on sign-in');
    }
  }
  async function logout() {
    doc.querySelector('#profile-menu-toggle').click();
    doc.querySelector('#logout').click();
    await wait('logout', () => !doc.querySelector('#login-view').hidden);
    check(!doc.querySelector('#canvas-inspector [data-input-text]') &&
          !doc.querySelector('#capsule-inputs [data-server-path]') &&
          !doc.querySelector('#server-input-picker[open]'), 'logout input cleanup');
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
    check(!doc.querySelector('#menu-accounts').hidden && !doc.querySelector('#login-password').value, 'first owner');
    await workspacePage('preferences');
    const lang = doc.querySelector('#lang'), identities = [];
    check(lang.getClientRects().length, 'language picker in preferences');
    const toggle = doc.querySelector('#profile-menu-toggle'), menu = doc.querySelector('#menu-identity');
    for (const code of ['en', 'zh', 'en']) {
      lang.value = code;
      lang.dispatchEvent(new Event('change', {bubbles:true}));
      toggle.click();
      await wait('identity menu', () => menu.getClientRects().length);
      await new Promise(resolve => requestAnimationFrame(resolve));
      await wait('saved language', () => /已保存|Saved/.test(doc.querySelector('#preferences-status').textContent));
      identities.push([doc.documentElement.lang, doc.querySelector('#whoami').textContent, menu.textContent]);
      toggle.click();
    }
    await logout();
    check(hint.hidden, 'hide first-time instructions after setup');
    await observe({owner, language:lang.value, identities});
  }
  async function checkSingleService() {
    for (const user of ['alice', 'owner', 'alice']) {
      if (doc.querySelector('#whoami').textContent !== user) {
        await logout();
        await login(user[0].toUpperCase() + user.slice(1), true);
      }
      await workspacePage('remotes');
      await wait('single URL', () => doc.querySelector('#studio-url').textContent === doc.location.origin &&
        doc.querySelector('#mcp-url').textContent === doc.location.origin + '/mcp');
      check(!doc.querySelector('#remote-add,#remote-name,#remote-url,#run-target option[value=lab]'),
        'no remote account or delegation controls');
    }
    await observe({account:doc.querySelector('#whoami').textContent, origin:doc.location.origin});
  }
  async function assistant(expected = location.origin + '/mcp') {
    const el = id => doc.getElementById(id);
    const openProfile = async () => {
      el('profile-menu-toggle').click(); el('menu-profile').click();
      await wait('profile', () => !el('page-profile').hidden);
    };
    await openProfile();
    await wait('personal service', () => !el('profile-mcp').hidden &&
      /独立连接|connects independently/.test(el('personal-mcp-status').textContent));
    check(el('token-account').readOnly && el('token-account').value === 'alice', 'personal control');
    check(el('token-preset').value === 'analysis' && el('token-scope').disabled &&
          el('token-expires').value === '7d', 'restricted default');
    for (const selected of ['analysis', 'results', 'draft', 'all']) {
      if (selected !== 'analysis') {
        const preset = el('token-preset');
        preset.value = 'custom'; preset.dispatchEvent(new Event('change'));
        const choices = ['analysis','results','draft','all'];
        check(!el('token-scope').disabled && choices.every(key => el('token-' + key + '-note').hidden), 'custom');
        el('token-scope').value = '*';
        preset.value = selected; preset.dispatchEvent(new Event('change'));
        check(el('token-scope').disabled && choices.every(key =>
          el('token-' + key + '-note').hidden === (key !== selected)), 'only selected note');
        const translations = selected === 'all' ? [['zh','全部可用命令'], ['en','all commands']] :
          selected === 'results' ? [['zh','不能运行分析'], ['en','Cannot run analyses']] :
          [['zh','不能修改已有图'], ['en','Cannot edit existing graphs']];
        for (const [lang, expected] of translations) {
          el('lang').value = lang; el('lang').dispatchEvent(new Event('change', {bubbles:true}));
          await wait(lang, () => el('token-' + selected + '-note').textContent.includes(expected));
          check(preset.value === selected, 'language preserves scope');
        }
      }
      el('token-issue').click();
      const revoke = () => doc.querySelector('button[data-revoke]'), text = el('token-client-config-text');
      const status = () => el('personal-mcp-status').textContent;
      await wait('issue', () => revoke() && text.textContent);
      const config = JSON.parse(text.textContent), id = revoke().dataset.revoke;
      const endpoint = el('personal-mcp-endpoint');
      check(!endpoint.hidden && endpoint.textContent === expected &&
        config.mcpServers.operonsi.url === endpoint.textContent, 'use the client-facing MCP endpoint');
      check(!status().includes(id) && !doc.querySelector('[data-select-mcp]'), 'each key works independently');
      check(!doc.querySelector('#token-example,#token-results-example,#token-draft-example') &&
            !el('token-copy-config').disabled, 'copy configuration without tutorial prompts');
      check(text.textContent && !el('token-client-config').hidden, 'still copyable');
      await observe({config});
      doc.defaultView.confirm = message => message.includes(id);
      doc.querySelector(`[data-revoke="${id}"]`).click();
      await wait('revoke', () => !doc.querySelector('[data-revoke]') && !status().includes(id));
      check(!text.textContent && el('token-client-config').hidden && !doc.querySelector('.profile-token-badge'), 'clear configuration');
    }
    await logout(); await login('Owner', false, true);
    await wait('owner token list', () => el('token-account').value === 'owner' &&
      /独立连接|connects independently/.test(el('personal-mcp-status').textContent));
    check(!el('token-client-config-text').textContent && !el('token-rows').textContent, 'private tokens');
    await observe({revoked:true, personal:true});
  }
  const canvasEl = id => doc.querySelector('#canvas-' + id);
  const work = selector => doc.querySelector('#page-workspace ' + selector);
  const cReady = () => !doc.querySelector('#page-canvas').inert && canvasEl('tab-list').querySelector('[aria-selected="true"]');
  const cRevision = () => canvasEl('revision').textContent.trim();
  const cCalls = [];
  const callsOf = verb => cCalls.filter(row => row.command === 'analysis.' + verb);
  const cParam = key => canvasEl('inspector').querySelector('[data-param="' + key + '"]');
  const cParams = () => JSON.parse(canvasEl('inspector').querySelector('[data-params-json]').value);
  let tracing = false;
  function cTrace() {
    if (tracing) return;
    tracing = true;
    const win = doc.defaultView, send = win.fetch;
    win.fetch = async function(url, init) {
      if (url !== '/api/execute') return send.call(win, url, init);
      const row = JSON.parse(init.body);
      cCalls.push(row);
      const response = await send.call(win, url, init);
      if (response.ok) row.result = (await response.clone().json()).result;
      return response;
    };
  }
  function cPress(id) {
    const el = canvasEl(id);
    check(el && !el.hidden && !el.matches(':disabled') && !el.closest('[inert]'), 'canvas ' + id);
    el.click();
  }
  function cEdit(el, value) {
    check(el && !el.matches(':disabled'), 'edit ' + value);
    el.value = value;
    check(el.value === value, 'field supports ' + value);
    el.dispatchEvent(new doc.defaultView.Event(el.matches('select') ? 'change' : 'input',{bubbles:true}));
  }
  function setParams(params) {
    const field = canvasEl('inspector').querySelector('[data-params-json]');
    field.closest('details').open = true;
    cEdit(field, JSON.stringify(params));
    field.dispatchEvent(new doc.defaultView.Event('change', {bubbles:true}));
    for (const [key, value] of Object.entries(params)) check(cParams()[key] === value, 'exact parameter ' + key);
  }
  function cNode(name='n1') {
    const node = doc.querySelector('.workflow-node[data-node="' + name + '"]');
    check(node, 'canvas node ' + name);
    node.click();
  }
  async function chartCanvas(csv, group, value, {regional=false, id='grouped_csv', path=null}={}) {
    const operator = id => canvasEl('palette').querySelector('[data-operator="' + id + '"]');
    await wait('current canvas', () => cReady() && operator('table.group'));
    cTrace();
    doc.getElementById('canvas-details').click();
    cEdit(canvasEl('graph-id'), id);
    doc.getElementById('canvas-details').click();
    operator(regional ? 'table.m49_region' : 'table.group').click();
    const file = await bindPath(path || await exchangeFixture(csv,'.csv'), 'csv');
    check(!doc.querySelector('#page-canvas input[type=file]'), 'file input belongs to workspace');
    setParams({[regional?'column':'group']:group,value});
    for (const [op,port,alias] of [['chart.bar','svg','chart'], ['report.summary','report','report']]) {
      operator(op).click();
      const field = selector => canvasEl('inspector').querySelector(selector);
      cEdit(field('[data-connection="groups"]'), 'n1.form');
      cEdit(field('[data-final="' + port + '"]'), alias);
    }
    cNode();
    return file;
  }
  async function saveChart() {
    const previous = callsOf('save').length;
    cPress('save');
    await wait('graph saved', () => callsOf('save').length > previous && cReady());
    const reply = callsOf('save').at(-1).result;
    check(reply && reply.revision === cRevision() && !canvasEl('build').disabled,
      'saved revision and binding ' + canvasEl('result').textContent);
    return cRevision();
  }
  async function openChart(id) {
    cPress('open');
    const button = () => doc.querySelector('[data-canvas-graph-load="'+id+'"]');
    await wait('saved revision', () => button() && cReady());
    button().click();
    await wait('open exact revision', () => cReady() && cRevision() === id && !canvasEl('build').disabled);
    cNode();
  }
  async function reviewChart(rerun=false) {
    const submissions = callsOf('submit').length;
    cPress(rerun ? 'rerun' : 'build');
    await wait('preview frozen graph', () => cReady() && canvasEl('review-dialog').open &&
      canvasEl('review-dialog').dataset.view === 'preview' && !canvasEl('confirm-submit')?.disabled);
    const capsule = callsOf('preview').at(-1).args.capsule;
    check(canvasEl('review-dialog').textContent.includes(capsule) && callsOf('submit').length === submissions,
      'preview before explicit submit');
    return capsule;
  }
  async function readChart(previous='') {
    const receipt = canvasEl('receipt');
    await wait('completed run', () => receipt.dataset.run && receipt.dataset.run !== previous &&
      ['succeeded','failed'].includes(receipt.dataset.state) && canvasEl('rerun'));
    check(receipt.dataset.state === 'succeeded', 'run success ' + receipt.innerText.slice(0,200));
    const {capsule,run} = receipt.dataset;
    const {chart,report} = JSON.parse(canvasEl('outputs').textContent);
    const steps = Array.from(canvasEl('steps').querySelectorAll('[data-step]'), item => ({
      id:item.dataset.step, outputs:JSON.parse(item.querySelector('pre').textContent)
    }));
    check(steps.length===3 && steps[1].outputs.svg===chart && steps[2].outputs.report===report,
          'step log agrees with final outputs');
    const groups = steps[0].outputs.groups;
    const rows = groups.map(row=>['group','count','sum','mean'].map(key=>String(row[key])));
    const log = receipt.querySelector('[data-source="n1.groups"]');
    check(log, 'groups available in step log');
    log.click();
    const raw = JSON.parse(canvasEl('output-view').querySelector('pre').textContent);
    check(JSON.stringify(groups) === JSON.stringify(raw),'full group log');
    cPress('close-review');
    return {capsule,run,rows,report,chart,groups,nodes:steps.map(s=>s.id)};
  }
  async function runChart(rerun=false) {
    const previous = canvasEl('receipt').dataset.run;
    const capsule = await reviewChart(rerun);
    cPress('confirm-submit');
    const record = await readChart(previous);
    check(record.capsule === capsule, 'reviewed capsule ran');
    return record;
  }
  function cHint(name) {
    const field = cParam(name), hint = field.nextElementSibling;
    return [field.value, !hint.hidden, hint.textContent];
  }
  function cRuns(capsule) {
    return [...canvasEl('job-list').querySelectorAll('[data-capsule="'+capsule+'"]')].map(row=>row.dataset.run).sort();
  }
  async function nextChart() {
    const old = cReady().dataset.canvasId;
    cPress('tab-new');
    await wait('new canvas',()=>cReady() && cReady().dataset.canvasId !== old);
  }
  async function restoreChart(run) {
    await wait('job list active', () => cReady() && !canvasEl('reload-jobs').disabled);
    cPress('reload-jobs');
    const entry = () => canvasEl('job-list').querySelector(run ? '[data-run="'+run+'"]':'[data-run]');
    await wait('persisted run listed', () => !canvasEl('reload-jobs').disabled && entry());
    entry().click();
    const restored = await readChart();
    check(!run || restored.run === run, 'selected persisted run');
    return restored;
  }
  async function downloadChart(info={}) {
    cPress('extract');
    const checked = [...canvasEl('extract-files').querySelectorAll('input:checked')].map(e=>e.value);
    check(checked.sort().join() === 'chart,report', 'only writer outputs can be extracted');
    cPress('extract-save');
    const accept = () => doc.querySelector('.personal-picker[open] [data-accept]');
    await wait('personal destination', () => accept() && !accept().disabled);
    check(doc.querySelector('.personal-picker code').textContent === '~/data/', 'personal data folder');
    accept().click();
    await wait('workspace extraction', () => canvasEl('extracted').querySelectorAll('p').length === 2);
    const paths = [...canvasEl('extracted').querySelectorAll('p')].map(p=>p.textContent.split(' · ')[0]);
    cPress('close-review');
    await workspacePage('workspace');
    const dir = () => [...doc.querySelectorAll('#page-workspace .ws-dir')].find(el=>el.textContent==='data/');
    await wait('workspace loaded', () => dir() || work('[data-cwd]')?.textContent === '~/data/');
    if (dir()) dir().click();
    for (const path of paths) {
      const selected = () => work('input[data-select-path="' + path + '"]');
      await wait('download extracted file ' + path, () => selected() && !work('[data-upload]').disabled);
      const buttons = [...selected().closest('tr').querySelectorAll('button')];
      const actions = buttons.filter(button => /^(下载|Download)$/.test(button.textContent.trim()));
      check(actions.length === 1 && !actions[0].disabled, 'unique enabled download action');
      const button = actions[0];
      button.click();
      await wait('finish download', () => !doc.querySelector('#page-workspace[aria-busy]') && work('[data-transfer]').hidden);
    }
    await observe({downloading:true,...info});
    await workspacePage('canvas');
    await wait('return to canvas',cReady);
  }
  async function region(ownerScope=false) {
    const q = selector => doc.querySelector(selector), win = doc.defaultView;
    const csv = (ownerScope ? '\ufeff' : '') + '大区,金额\n142,4\n002,3\n142,8\n';
    const raw = ownerScope ? csv.replaceAll('\n','\r\n') : csv;
    await chartCanvas(raw, '大区', '金额');
    await saveChart();
    const plain = await runChart();
    check(plain.rows[0][0] === '002','raw region codes');
    await nextChart();
    await chartCanvas(raw, '大区','金额',{regional:true,id:'grouped_m49_csv'});
    const revision = await saveChart(), capsule = await reviewChart();
    cPress('confirm-submit');
    const receipt = canvasEl('receipt');
    await wait('missing asset receipt',()=>receipt.dataset.capsule===capsule &&
               receipt.dataset.state==='failed' && canvasEl('rerun'));
    const failed = receipt.dataset.run;
    const failure = callsOf('result').find(row=>row.args.run===failed)?.result?.record;
    check(failure?.error?.reason === 'asset_not_found','missing pinned region data');
    async function assets() {
      win.location.hash='#/assets';
      await wait('asset page',()=>!q('#page-assets').hidden);
    }
    await assets();
    check(q('#asset-authoring').hidden && q('#asset-inventory').hidden, 'no plan creation for ordinary account');
    await logout();
    await login(ownerScope?'Owner':'Curator',true);
    await assets();
    const select = () => q('[data-asset-operator][value="table.m49_region"]');
    await wait('installed operator selector',()=>select() && !select().disabled);
    select().click();
    q('#asset-resolve-library').click();
    await wait('managed library plan',()=>q('[data-review-plan]'));
    q('[data-review-plan]').click();
    await wait('asset preview',()=>!q('#asset-plan-run').disabled);
    const verified = q('#asset-preview-items').textContent;
    check(q('#asset-preview-path').textContent.startsWith('@root/asset-plans/') &&
      !q('#asset-resolve-capsule') && !q('#asset-upload-submit') && !q('#asset-plan-save'),
      'shared managed plan only');
    q('#asset-plan-run').click();
    await wait('confirmed deployment',()=>q('#asset-deployment').hidden && !q('#asset-saved-refresh').disabled);
    check(!q('#asset-status').classList.contains('error'),'asset deployment '+q('#asset-status').textContent);
    const generated = cCalls.filter(c=>c.command==='asset.generate').map(c=>c.args);
    const deployments = cCalls.filter(c=>c.command==='asset.deploy').map(c=>c.args);
    const planID = deployments.at(-1).plan_id;
    await logout();
    await login('Alice',true);
    const old = () => q('#canvas-job-list [data-run="'+failed+'"]');
    await wait('return to original failed run',()=>cReady() && old());
    old().click();
    await wait('failure remains available',()=>receipt.dataset.run===failed && canvasEl('rerun'));
    const result = await runChart(true);
    check(result.capsule === capsule && result.run !== failed,'same capsule after verified deployment');
    await downloadChart({capsule,failed,revision,verified,generated,deployments,planID});
    await observe(result);
  }
  async function importFile() {
    const originalPath = await chartCanvas('\ufeff店名,销售额\r\n南店,5\r\n南店,7\r\n','店名','销售额');
    const revision = await saveChart();
    const record = await runChart();
    cNode();
    const editedPath = await bindPath(await exchangeFixture('店名,销售额\n北店,99\n','.csv'), 'csv');
    check((await saveChart()) === revision,'binding changes leave graph identity unchanged');
    const edited = await reviewChart();
    check(edited !== record.capsule && callsOf('submit').length === 1, 'new frozen source, no implicit run');
    await observe({...record,originalPath,editedPath,edited});
  }
  async function dropFile() {
    const win = doc.defaultView, page = doc.querySelector('#page-workspace');
    async function drop(name, text) {
      const dataTransfer = new win.DataTransfer();
      dataTransfer.items.add(new win.File([text], name, {type:'text/csv'}));
      await wait('workspace ready', () => work('[data-cwd]')?.textContent==='~/' && !page.hasAttribute('aria-busy'));
      page.dispatchEvent(new win.DragEvent('drop', {bubbles:true,cancelable:true,dataTransfer}));
      await wait('transfer completed',()=>!page.hasAttribute('aria-busy'));
    }
    const name = '门店.csv';
    await workspacePage('workspace');
    await drop(name,'店名,销售额\n私有店,10\n');
    check(work('input[data-select-path="~/门店.csv"]'), 'private file uploaded');
    await drop(name,'店名,销售额\n别的,17\n');
    check(work('[data-note]').classList.contains('error'), 'upload refuses existing name');
    await drop('notes.txt','text');
    await logout();
    await login('Bob',true);
    await workspacePage('workspace');
    await wait('second account',()=>work('[data-cwd]')?.textContent==='~/');
    check(!work('input[data-select-path="~/门店.csv"]') && !work('input[data-select-path="~/notes.txt"]'),
          'private workspace isolation');
    await drop(name,'店名,销售额\n新店,42\n');
    await workspacePage('canvas');
    await wait('ready canvas', cReady);
    const tab = cReady().dataset.canvasId;
    cPress('tab-new');
    await wait('fresh canvas', () => cReady() && cReady().dataset.canvasId!==tab);
    await chartCanvas('','店名','销售额',{path:'~/门店.csv'});
    await saveChart();
    const {rows} = await runChart();
    await observe({account:doc.querySelector('#whoami').textContent, rows});
  }
  async function unavailableReply() {
    await chartCanvas('group,value\nmy-data,12\n','group','value');
    await saveChart();
    await reviewChart();
    const win = doc.defaultView, send = win.fetch;
    let id;
    win.fetch = async (url, init) => {
      if (url === '/api/execute') {
        const {command,args} = JSON.parse(init.body);
        if (command === 'analysis.submit' && !id) {
          id = args.request_id;
          await observe({lease:'active',id});
        }
      }
      return send.call(win,url,init);
    };
    cPress('confirm-submit');
    await wait('request blocked',()=>id && canvasEl('refresh') && !canvasEl('refresh').disabled);
    check(canvasEl('receipt').textContent.includes(id) && !canvasEl('receipt').dataset.run, 'retry original submission');
    const refresh = canvasEl('refresh');
    await observe({lease:'blocked',id});
    // A concurrent canvas or receipt poll can observe the revocation first.
    if (refresh.isConnected && !refresh.disabled && doc.getElementById('login-view').hidden) refresh.click();
    await wait('revoked session', () => !doc.getElementById('login-view').hidden);
    check(!canvasEl('receipt').textContent && !canvasEl('job-list').textContent &&
          !fileField('csv') && !win.sessionStorage.getItem('operonsi.token'),'private data cleared');
    await observe({revoked:true});
  }
  async function recoverReply(reload) {
    await chartCanvas('\ufeffgroup,value\r\nEast-only,7\r\n','group','value');
    await saveChart();
    const capsule = await reviewChart();
    cPress('confirm-submit');
    let original;
    for (const count of [1,2]) {
      await wait('response interrupted',()=>callsOf('submit').length===count &&
                 canvasEl('refresh') && !canvasEl('refresh').disabled);
      const id = callsOf('submit').at(-1).args.request_id;
      if (!original) original = id;
      check(id===original && canvasEl('receipt').textContent.includes(id) && !canvasEl('receipt').dataset.run,
            'lost reply retains a retryable request ID');
      if (count===1 || !reload) cPress('refresh');
    }
    let first;
    if (reload) {
      await logout();
      await login('Alice',true);
      first = await restoreChart();
    } else first = await readChart();
    check(first.capsule===capsule,'same committed job');
    const runs = [first.run];
    if (!reload) runs.push((await runChart(true)).run);
    await observe({capsule,runs,reload});
  }
  async function retiredShortcut() {
    for (const lang of ['zh', 'en']) {
      await workspacePage('profile');
      const picker = doc.querySelector('#lang');
      picker.value = lang;
      picker.dispatchEvent(new Event('change', {bubbles:true}));
      doc.defaultView.location.hash = '#/analysis';
      await wait('old bookmark', () => doc.defaultView.location.hash === '#/canvas' && !doc.querySelector('#page-canvas').hidden);
      check(!doc.querySelector('#page-analysis, #analysis-quick, a[href="#/analysis"]'), 'retired CSV route and controls');
    }
    await observe({retired:true});
  }
  async function concurrentEditor() {
    const path = await chartCanvas('部门,预算,应收,含税,实收\n甲,9,8,7,6\n','部门','预算');
    const first = await saveChart();
    cNode();
    cEdit(cParam('value'),'实收');
    await observe({revision:first});
    for (const action of ['save','keep']) {
      cPress(action);
      await wait('newer revision',()=>cReady() && !canvasEl('compare').hidden);
      check(canvasEl('keep').hidden, 'new conflict must be reviewed again');
      cPress('compare');
      await wait('compare saved and local bindings',()=>cReady() && !canvasEl('keep').hidden);
      const {revision,graph} = callsOf('show').at(-1).result;
      const review = JSON.parse(canvasEl('result').textContent);
      check(review.current_bindings.source1.path===path && review.pending_bindings.source1.path===path &&
        cParams().value==='实收', 'keep draft and binding through conflicts');
      await observe({revision,value:graph.nodes.find(n=>n.id==='n1').params.value});
    }
    cPress('keep');
    await wait('apply reviewed edit',()=>cReady() && cRevision() && cRevision()!==first);
    check(fileField('csv').value === path, 'same workspace file after review');
    await observe({kept:cRevision()});
  }
  async function loginLayout(page, width, height) {
    const win = doc.defaultView, frame = win.frameElement, q = sel => doc.querySelector(sel);
    frame.width = width; frame.height = height;
    const canvas = () => doc.body.classList.contains('canvas-mode');
    const ready = () => !q('#app-view').hidden && !q('#page-canvas').hidden && canvas() &&
      q('#canvas-palette [data-operator="table.group"]');
    await workspacePage('profile');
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
      for (const [action, target] of [['back', '#/profile'], ['forward', '']]) {
        const start = requests.length;
        win.history[action]();
        await wait('signed-out ' + action, () => win.location.hash === target);
        await new Promise(resolve => setTimeout(resolve, 400));
        measure();
        navigation.push({action, hash:win.location.hash, title:doc.title,
          cleared:!q('#login-view').hidden && q('#app-view').hidden && !canvas() &&
            !q('#whoami').textContent && !q('#menu-identity').textContent && !q('#login-password').value &&
            !win.sessionStorage.getItem('operonsi.token') && !q('#canvas-downloads a[download]'),
          requests:requests.slice(start)});
      }
      win.fetch = send;
      q('#login-account').value = 'bob';
      q('#login-password').value = 'Bob-Test-12345';
      q('#login-form').requestSubmit();
      await wait('reopen canvas', () => ready() && doc.title === 'bob · 画布 · OperonSI 1.1.1');
      const restricted = ['root-audit-panel','library-installer','library-actions','topbar-accounts','menu-accounts'];
      reopened = {account:q('#whoami').textContent, page:win.location.hash, title:doc.title,
        administrator:restricted.some(id => !!q('#' + id) && !q('#' + id).hidden)};
    }
    await observe({page, width:win.innerWidth, height:win.innerHeight, maxScroll, before, screens, navigation, reopened});
  }
  async function handoff() {
    const path = await chartCanvas('team,cost\nA&B,2\nA&B,8\nEast,-4\n','team','cost');
    await observe({revision:await saveChart(),path});
    const record = await restoreChart();
    check(!callsOf('submit').length && callsOf('result').some(c => c.args.run === record.run),
      'Studio loaded the CLI receipt without submitting again');
    await observe(record);
  }
  async function roundTrip() {
    await chartCanvas('地区,预算,金额\n华东,50,5\n华东,70,7\n华西,100,-3\n','地区','预算');
    const first = await saveChart();
    cNode();
    cEdit(cParam('value'),'金额');
    const second = await saveChart();
    check(first !== second, 'changed graph creates a revision');
    await openChart(first);
    check(cParams().value === '预算', 'old revision readable');
    await openChart(second);
    check(cParams().value === '金额', 'current revision readable');
    const original = await runChart();
    await downloadChart();
    await logout();
    await login('Bob',true);
    await wait('private queue loaded', () => cReady() && !canvasEl('reload-jobs').disabled);
    check(!canvasEl('job-list').querySelector('[data-run]') && !doc.body.innerText.includes(original.run),
          'other account cannot see receipt');
    await logout();
    await login('Alice',true);
    const restored = await restoreChart(original.run);
    check(JSON.stringify(restored)===JSON.stringify(original), 'persisted output');
    const again = await runChart(true);
    check(again.run!==original.run && JSON.stringify({...again,run:original.run})===JSON.stringify(original),
          'same frozen result, distinct run');
    await observe(original);
  }
  /* scenario */
}
window.onload = () => exercise().catch(error => observe({error:String(error), stack:error.stack}));
</script>"""


@pytest.mark.parametrize('live_studio', [r"""
  const csv = '\ufeff部门,团队,"实\r\n收","实\n收","实\r收",实收,实\\n收\r\nA,B,8,6,9,4,2\r\n';
  await chartCanvas(csv,'部门','实\r\n收');
  const inspector = cHint('value')[2];
  async function read(rerun=false) {
    cNode();
    const id = cRevision(), params = cParams(), shown = cHint('value')[2];
    const {capsule,run,rows,groups} = await runChart(rerun);
    return {id,params,shown,capsule,run,rows,groups};
  }
  const first = await saveChart(), before = await read();
  cNode();
  cEdit(cParam('group'),'团队');
  check(cParams().value==='实\r\n收','editing group must preserve CRLF in the other column');
  const second = await saveChart(), after = await read(), fast = await read(true);
  const matches = cRuns(after.capsule);
  const reopened = [];
  for (const id of [first,second]) {
    await openChart(id);
    reopened.push({id:cRevision(),params:cParams()});
  }
  const writes = cCalls.filter(row=>/^analysis\.(save|build-files|build|submit|run|group)$/.test(row.command))
                       .map(row=>row.command.slice(9));
  await observe({csv,inspector,first,second,before,after,fast,matches,reopened,writes});
"""], indirect=True, ids=['quoted-headers'])
def test_studio_edit_one_column_keeps_the_other_quoted_header(operator_runtime, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'error' not in seen, seen
    before, after, fast = (seen[k] for k in ('before', 'after', 'fast'))
    key = 'inputs/' + hashlib.sha256(b'source1').hexdigest() + '.txt'
    frozen = {p.parent.name: hashlib.sha256(json.loads(p.read_bytes())['files'][key].encode()).hexdigest()
              for p in (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')}
    record_property('quoted_headers', json.dumps(dict(seen, frozen=frozen, synthetic=True, acceptance=False)))
    assert seen['writes'] == ['save', 'build-files', 'submit', 'save', 'build-files', 'submit', 'submit']
    assert [r['id'] for r in (before, after, fast)] == [seen['first'], seen['second'], seen['second']]
    assert len({r['run'] for r in (before, after, fast)}) == 3
    assert before['capsule'] != after['capsule'] == fast['capsule']
    assert frozen == dict.fromkeys([before['capsule'], after['capsule']], hashlib.sha256(seen['csv'].encode()).hexdigest())
    assert sorted(seen['matches']) == sorted([after['run'], fast['run']])
    matches = _studio_cli(tmp_path, 'alice')('analysis', 'list', group='团队', value='实\r\n收')['matches']
    assert sorted(item['run_id'] for item in matches) == seen['matches']
    assert seen['reopened'] == [{k: r[k] for k in ('id', 'params')} for r in (before, after)]
    for record, column, label in ((before, '部门', 'A'), (after, '团队', 'B'), (fast, '团队', 'B')):
        assert record['rows'] == [[label, '1', '8', '8']], seen
        assert record['groups'] == [dict(group=label, count=1, sum=8, mean=8)]
        assert record['params'] == dict(group=column, value='实\r\n收')
    assert all(text and text != '实收' for text in (seen['inspector'], before['shown'], after['shown'], fast['shown']))


@pytest.mark.parametrize('live_studio', [r"""
  const csv = '"团\r队","团\n队",团队,null\r\nB,C,A,8\r\n';
  await chartCanvas(csv,'团队','null');
  const typed = [];
  for (const text of ['123','true','null','实\\n收','实\n收','实收']) {
    cEdit(cParam('value'),text);
    typed.push(cParams().value);
  }
  const group='团\r队', value='实\r\n收';
  setParams({group,value});
  const hints = [cHint('group')[2],cHint('value')[2]];
  const quoted = await saveChart();
  await openChart(quoted);
  hints.push(cHint('group')[2],cHint('value')[2]);
  cEdit(cParam('value'),'null');
  const standard = await saveChart();
  const views = [{columns:cParams()}];
  await nextChart();
  await chartCanvas(csv,group,'null',{id:'grouped_m49_csv',regional:true});
  const regional = await saveChart();
  views.push({region:cParams()});
  await openChart(regional);
  views.push({region:cParams()});
  await openChart(standard);
  views.push({columns:cParams()});
  const {rows,capsule,run} = await runChart();
  cNode();
  views.push({columns:cParams()});
  await observe({typed,hints,views,csv,capsule,run,rows,regional});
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
  const csv = '\ufeff部门,\ufeff部门,\ufeff实收,实收,\\ufeff实收\r\nA,B,8,4,2\r\n';
  const exact = '\ufeff实收', literal = '\\ufeff实收', other = '\ufeff部门';
  await chartCanvas(csv,'部门',exact);
  const hints = [];
  for (const value of [literal,'实收',exact]) {
    cEdit(cParam('value'),value);
    hints.push(cHint('value'));
  }
  const saved = await saveChart();
  async function read(rerun=false) {
    cNode();
    const columns = [cHint('group'),cHint('value')], id = cRevision();
    const {capsule,run,rows,groups,chart,report} = await runChart(rerun);
    const preview = callsOf('preview').at(-1).result;
    const job = callsOf('submit').at(-1).result;
    const record = callsOf('result').find(row=>row.args.run===run).result;
    const receipt = [record.revision,job.capsule_id,job.run_id];
    return {id,capsule,run,columns,receipt,rows,groups,chart,report,graph:preview.graph};
  }
  const original = await read(), first = cRuns(original.capsule), fast = await read(true);
  await downloadChart();
  await openChart(saved);
  const edited = await read();
  const matches = cRuns(edited.capsule);
  async function change(group,value) {
    cNode();
    setParams({group,value});
    await saveChart();
    return read();
  }
  const plain = await change('部门','实收'), escaped = await change('部门',literal);
  const reverse = await change(other,exact);
  const byPlain = cRuns(plain.capsule), byLiteral = cRuns(escaped.capsule), byGroup = cRuns(reverse.capsule);
  await nextChart();
  await chartCanvas(csv,other,exact,{id:'grouped_m49_csv',regional:true});
  const region = await saveChart();
  await openChart(region);
  const regional = callsOf('show').at(-1).result.graph.nodes.map(n=>n.params);
  await observe({csv,saved,hints,original,fast,edited,plain,escaped,reverse,first,matches,byPlain,byLiteral,byGroup,regional});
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
    key = 'inputs/' + hashlib.sha256(b'source1').hexdigest() + '.txt'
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
    cli = _studio_cli(tmp_path, 'alice')
    for lookup, g, v in [('matches', group, exact), ('byPlain', group, plain), ('byLiteral', group, literal),
                      ('byGroup', other, exact)]:
        matched = cli('analysis', 'list', group=g, value=v)['matches']
        assert seen[lookup] == sorted(row['run_id'] for row in matched)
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
            if step['id'] == 'n1':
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
