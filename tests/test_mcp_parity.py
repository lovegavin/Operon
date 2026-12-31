"""Audit the four URL catalogs under docs/protocol/{identity,remote-connection}.md."""

import asyncio
import json
from pathlib import Path
import ssl
import subprocess
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from operonsi import command_catalog, mcp_server, module_cli, root_cli
from operonsi.accounts import Accounts, AccountsError
from src.web.v0 import commands, create_app
from test_workspace_contract_review import active_gateway


# Independently pin the root command names and the subsets visible by URL.
COMMANDS = {
    'account': ('bootstrap create delete disable enable list password recover reset set-role set-storage storage '
                'transfer-owner unlock'),
    'analysis': ('assets build-files cancel check compare discover draft export export-capsule export-graph files '
                 'import-capsule import-graph inspect inspect-capsule jobs list preview result run save show status '
                 'submit trace'),
    'api-token': 'issue list revoke',
    'asset': 'deploy generate inventory list remove status',
    'auth': 'login logout profile',
    'canvas': 'close create get list update',
    'capsule': 'extract list receipts save-record',
    'elevated': 'issue list revoke',
    'env': 'status',
    'graph': 'list show',
    'host': 'run serve service',
    'library-build': 'build',
    'library-installer': 'list uninstall',
    'library': 'adopt apply review',
    'mail': 'bind contacts delete draft list read review save send settings submit trash unbind verify',
    'mailbox': 'ls',
    'mcp-token': 'issue list revoke',
    'module': 'describe help list pages',
    'operator': 'list readers show',
    'receipt': 'ls show wait',
    'root': 'audit backup gc mode restore shared-mount status targets tls',
    'run': 'journal status',
    'studio': 'package',
    'transfer': 'cancel finish get put start',
    'version': 'version',
    'workspace': 'change edit inspect list paste receipt save-capsule save-graph text',
}
IDS = {f'{family}.{verb}' for family, verbs in COMMANDS.items() for verb in verbs.split()}
OUTSIDE_EXECUTE = {
    'account.bootstrap', 'account.recover', 'auth.login', 'auth.logout', 'elevated.issue', 'elevated.list',
    'elevated.revoke', 'host.run', 'host.serve', 'host.service', 'library-build.build', 'mailbox.ls',
    'root.audit', 'root.backup', 'root.gc', 'root.mode', 'root.restore', 'root.shared-mount', 'root.tls',
}
SESSION_ONLY = {
    'account.password', 'api-token.issue', 'api-token.list', 'api-token.revoke', 'mail.bind', 'mail.unbind',
    'mail.verify', 'mcp-token.issue', 'mcp-token.list', 'mcp-token.revoke',
}
OWNER_ONLY = {'account.set-role', 'account.transfer-owner'}
ADMIN_ONLY = {
    'account.create', 'account.delete', 'account.disable', 'account.enable', 'account.reset', 'account.set-storage',
    'account.unlock', 'asset.deploy', 'asset.generate', 'asset.inventory', 'asset.remove', 'library-installer.uninstall',
    'library.adopt', 'library.apply', 'library.review', 'mail.review', 'studio.package',
}
COUNTS = {'owner': (111, 101), 'admin': (109, 99), 'user': (92, 82)}
SOURCES = {
    'analysis.import-graph': 'document', 'analysis.inspect-capsule': 'plan',
    'analysis.import-capsule': 'plan', 'analysis.compare': 'reference',
}
RETIRED = {
    'remote.add', 'remote.check', 'remote.connect', 'remote.list', 'remote.login', 'remote.logout', 'remote.remove',
    'remote.show', 'remote.use', 'analysis.link', 'analysis.delegate', 'analysis.review', 'analysis.collect',
    'analysis.cancel-remote', 'analysis.request-assets', 'analysis.request-plan', 'analysis.asset-requests',
    'analysis.save-asset-request', 'analysis.verify-assets', 'analysis.import-csv', 'analysis.stage-file',
    'analysis.build', 'root.uninstall', 'root.update', 'mailbox.put', 'asset.add', 'asset.resolve', 'host.status',
    'library-installer.install', 'library-installer.fetch-assets', 'library-installer.fetch-status',
    'library-installer.verify-assets', 'library-installer.deploy-assets', 'library-installer.search', 'mcp.serve',
}

PARITY = {
    'GET /api/catalog': IDS - OUTSIDE_EXECUTE,
    'POST /api/execute': IDS - OUTSIDE_EXECUTE,
    'POST /api/auth/login': {'auth.login'},
    'POST /api/auth/logout': {'auth.logout'},
    'POST /api/elevated': {'elevated.issue'},
    'GET /api/status': {'root.status'},
    'GET /api/libraries': {'library-installer.list'},
    'POST /api/libraries/uninstall': {'library-installer.uninstall'},
    'GET /api/receipts': {'receipt.ls'},
    'GET /api/receipts/{receipt_id}': {'receipt.show'},
    'GET /api/asset-plans': {'asset.inventory'},
    'GET /api/studio/update': {'studio.package'},
    'POST /api/studio/update/import': {'studio.package'},
    'POST /api/studio/update/install': {'studio.package'},
    'GET /api/workspace/text': {'workspace.text'},
    'PUT /api/workspace/text': {'workspace.edit'},
    'POST /api/workspace/files': {'workspace.change'},
    'POST /api/workspace/upload': {'transfer.start', 'transfer.put', 'transfer.finish'},
    'GET /api/workspace/download': {'transfer.start', 'transfer.get', 'transfer.finish'},
}
ALLOWLIST = {
    'POST /api/files/inspect': 'Verify a picker selection against its file type or reader ports.',
    'GET /api/files': 'Browse the account workspace using the Studio picker.',
    'GET /api/preferences': 'Read private appearance and startup settings.',
    'POST /api/preferences': 'Save private appearance and startup settings.',
    'GET /api/mcp-service': 'Inspect the MCP URL for the active Studio instance.',
    'POST /api/asset-files/verify': 'Verify files required by a specific installed library.',
    'GET /health': 'Check liveness before sign-in.',
    'GET /ready': 'Check the local launcher startup state.',
    'GET /api/bootstrap': 'Display the anonymous browser bootstrap state.',
    'GET /api/tasks': 'List existing browser task handles.',
    'GET /api/tasks/{task_id}': 'Read the progress of an existing Studio task.',
    'POST /api/asset-plans/delete': 'Delete a managed shared plan as an administrator.',
    'GET /api/receipts/{receipt_id}/console': 'Stream the Studio console for one receipt.',
    'POST /api/studio/update/check': 'Reject the retired remote release check.',
    'GET /api/libraries/release': 'Navigate to the public operator library release.',
    'GET /api/downloads': 'List available public release files.',
    'GET /downloads': 'Display the public launcher download page.',
    'GET /downloads/{name}': 'Deliver a specific public binary release.',
}


def _tool(command_id):
    return command_id.replace('.', '__').replace('-', '_')


def _headers(key):
    return {'Authorization': 'Bearer ' + key}


def _commands(body):
    rows = {entry['id']: entry for entry in body['commands']}
    assert len(rows) == len(body['commands'])
    return rows


def _catalog(client, key):
    return _commands(client.get('/api/catalog', headers=_headers(key)).raise_for_status().json())


def _execute(client, key, command, **args):
    return client.post('/api/execute', headers=_headers(key), json={'command': command, 'args': args})


def _cli(client, name, *operation):
    return subprocess.run(
        [sys.executable, '-B', '-m', 'operonsi', '--url', str(client.base_url), '--user', name,
         '--ca-file', str(client.test_ca), '--password-stdin', *operation], input=name.title() + '-Test-12345\n', capture_output=True,
        encoding='utf-8', cwd=Path(__file__).resolve().parents[1], timeout=30)


def _mcp(client, key, denied=()):
    async def inspect():
        tls = ssl.create_default_context(cafile=str(client.test_ca))
        async with httpx.AsyncClient(headers=_headers(key), verify=tls, trust_env=False) as http:
            async with streamable_http_client(str(client.base_url.join('/mcp')), http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = (await session.list_tools()).tools
                    for name, args in denied:
                        reply = await session.call_tool(_tool(name), args)
                        assert reply.isError, name
                    tools = {item.name: item for item in listed}
                    assert len(tools) == len(listed)
                    return tools

    return asyncio.run(inspect())


@pytest.fixture(scope='module')
def gateway(tmp_path_factory):
    root = tmp_path_factory.mktemp('parity')
    accounts = Accounts(root / 'data', root / 'secrets')
    accounts.mint_bootstrap_token()
    first = accounts.bootstrap('owner')
    accounts.change_password('owner', first['password'], 'Owner-Test-12345')
    for user in ('user', 'admin'):
        accounts.create(user, password=user.title() + '-Test-12345')
    accounts.set_role(first['account'], 'admin', 'admin')
    with active_gateway(root) as client:
        client.test_ca = root / "data/OperonSI-Trust.cer"
        yield accounts, client


@pytest.fixture(scope='module')
def surfaces(gateway):
    accounts, client = gateway
    results = {}
    for role in COUNTS:
        login = client.post('/api/auth/login', json={'account': role, 'password': role.title() + '-Test-12345'})
        session = login.raise_for_status().json()['token']
        cli = _cli(client, role, 'catalog')
        assert cli.returncode == 0, cli.stderr
        studio = _catalog(client, session)
        assert _commands(json.loads(cli.stdout)) == studio
        keys = {}
        for kind in ('api', 'mcp'):
            issue = _execute(client, session, kind + '-token.issue', scope='@all')
            keys[kind] = issue.raise_for_status().json()['result']['key']
        api, tools = _catalog(client, keys['api']), _mcp(client, keys['mcp'])
        explicit = ','.join(sorted(IDS | {'workspace.upload', 'workspace.download'}))
        assert _catalog(client, accounts.issue_api_key(role, scope=explicit)['key']) == api
        assert _mcp(client, accounts.issue_mcp_key(role, scope=explicit)['key']) == tools
        results[role] = studio, api, tools
    return results


def test_api_method_count_is_pinned(surfaces, record_property):
    assert len(IDS) == 130
    assert {spec.id for spec in command_catalog.load_catalog().commands} == IDS
    assert not (RETIRED & IDS)
    matrix = {}
    for role, (studio, api, mcp) in surfaces.items():
        expected = IDS - OUTSIDE_EXECUTE
        if role != 'owner':
            expected -= OWNER_ONLY
        if role == 'user':
            expected -= ADMIN_ONLY
        assert studio.keys() == expected
        assert api.keys() == expected - SESSION_ONLY
        assert mcp.keys() == {_tool(name) for name in api}
        assert (len(studio), len(api)) == COUNTS[role]
        assert len(mcp) == len(api)
        matrix[role] = {'studio': len(studio), 'cli': len(studio), 'api': len(api), 'mcp': len(mcp)}
    record_property('catalog', json.dumps(dict(counts=matrix, session_only=sorted(SESSION_ONLY),
                                               administrator=sorted(ADMIN_ONLY), owner=sorted(OWNER_ONLY))))


def test_every_api_method_is_classified(tmp_path):
    routes = [f'{method} {route.path}' for route in create_app(tmp_path).routes
              if route.name != 'openapi' for method in getattr(route, 'methods', ())]
    assert len(routes) == len(set(routes)) == 37
    assert set(routes) == PARITY.keys() | ALLOWLIST.keys()
    assert not PARITY.keys() & ALLOWLIST.keys()
    for route, command_ids in PARITY.items():
        assert command_ids and command_ids <= IDS, route
    assert all(len(reason.strip()) >= 20 for reason in ALLOWLIST.values())
    assert len(set(ALLOWLIST.values())) == len(ALLOWLIST)


def _check_arguments(row, schema):
    props = schema['properties']
    required = set(schema.get('required', []))
    assert schema['type'] == 'object' and schema['additionalProperties'] is False
    assert required <= props.keys()
    assert ('ticket' in props) == ('ticket' in required) == (row['ticket'] == 'command')
    if 'input_schema' in row:
        assert row['input_schema'] == schema
        return
    assert {item['name'] for item in row['args']} == props.keys() - {'json', 'ticket'}, row['id']
    if 'json' in props:
        assert props['json']['type'] == 'boolean' and 'json' not in required
    for arg in row['args']:
        key = arg['name']
        field = props[key]
        assert field['description'].strip() == arg['help'].strip()
        assert (key in required) == arg['required'], (row['id'], key)
        if arg['repeatable']:
            assert field['type'] == 'array'
            field = field['items']
        assert field['type'] == arg['type'] and field.get('enum') == arg['enum'], (row['id'], key)
    if row['id'] in SOURCES:
        assert 'source_path' in required and SOURCES[row['id']] not in props


def test_every_mapped_tool_exists(surfaces):
    for role, (studio, api, mcp) in surfaces.items():
        for name, row in studio.items():
            assert row['to_ui'] and row['summary'].strip()
            assert row['requires_receipt'] == row['mutates'] == (row['kind'] == 'invoke')
            assert row['ticket'] in ('none', 'command')
            assert 'owner' not in row['roles'] and ('user' if role == 'user' else 'admin') in row['roles']
            family, verb = name.split('.')
            assert (row['family'], row['verb']) == (family, '' if name == 'version.version' else verb)
            if name in SESSION_ONLY:
                continue
            program = api[name]
            assert {k: v for k, v in program.items() if k != 'summary'} == {
                k: v for k, v in row.items() if k != 'summary'}
            tool = mcp[_tool(name)]
            assert program['summary'].startswith(row['summary'])
            assert tool.description == f"{program['summary']} (command {name})"
            _check_arguments(program, tool.inputSchema)
        library = mcp['library_installer__list'].inputSchema['properties']
        assert ('official' in library) == (role != 'user')


@pytest.mark.parametrize('hidden', [
    {'analysis.list': {'group', 'value', 'capsule'}, 'analysis.show': {'graph_inputs'},
     'analysis.jobs': {'expanded'}, 'analysis.save': {'files'}, 'analysis.preview': set(),
     'analysis.export-capsule': {'run'}},
    {'analysis.preview': {'expanded'}, 'analysis.submit': {'resume_from'}, 'analysis.run': {'resume_from'}},
])
def test_scoped_catalogs_hide_unavailable_arguments(gateway, surfaces, hidden):
    accounts, client = gateway
    scope = ','.join(sorted(hidden))
    api_key = accounts.issue_api_key('user', scope=scope)['key']
    mcp_key = accounts.issue_mcp_key('user', scope=scope)['key']
    api, tools = _catalog(client, api_key), _mcp(client, mcp_key)
    assert api.keys() == hidden.keys()
    assert tools.keys() == {_tool(name) for name in hidden}
    for name, removed in hidden.items():
        full = surfaces['user'][1][name]
        assert {arg['name'] for arg in api[name]['args']} == {arg['name'] for arg in full['args']} - removed
        tool = tools[_tool(name)]
        assert tool.description == f"{api[name]['summary']} (command {name})"
        _check_arguments(api[name], tool.inputSchema)
        for field in removed:
            reply = _execute(client, api_key, name, **{field: True})
            assert reply.status_code == 403 and reply.json()['error']['code'] == 'permission_denied'


@pytest.mark.parametrize('directions', [('upload',), ('download',), ('upload', 'download')])
def test_mail_and_transfer_fields_follow_file_permissions(gateway, directions):
    accounts, client = gateway
    commands = ['mail.read', 'mail.send', 'mail.submit', 'mail.draft', 'transfer.start']
    scope = ','.join(commands + ['workspace.' + direction for direction in directions])
    api_key = accounts.issue_api_key('user', scope=scope)['key']
    mcp_key = accounts.issue_mcp_key('user', scope=scope)['key']
    api = _catalog(client, api_key)
    denied = [('transfer.start', {'direction': d, 'path': '~/data/probe'})
              for d in ('upload', 'download') if d not in directions]
    if 'download' not in directions:
        denied.extend((name, {'attachments': ['~/data/probe']}) for name in ('mail.send', 'mail.draft'))
    tools = _mcp(client, mcp_key, denied)
    for name, args in denied:
        assert _execute(client, api_key, name, **args).status_code == 403
    for name in commands:
        _check_arguments(api[name], tools[_tool(name)].inputSchema)
    for name in ('mail.draft', 'mail.send', 'mail.submit'):
        fields = api[name]['input_schema']['properties']
        assert ('attachments' in fields) == (name != 'mail.submit' and 'download' in directions)
        assert ('confirm_private' in fields) == (name != 'mail.draft' and 'download' in directions)
    transfer = api['transfer.start']['input_schema']
    assert transfer['properties']['direction']['enum'] == list(directions)
    for field in ('sha256', 'bytes'):
        assert (field in transfer['properties']) == ('upload' in directions)
        assert (field in transfer['required']) == (directions == ('upload',))


def test_account_wide_scope_tracks_role_and_revocation(gateway, surfaces):
    accounts, client = gateway
    user = 'worker'
    added = accounts.create(user, password='Worker-Test-12345')['account']
    owner, = accounts.list(only='owner')
    for invalid in ('*,@all', '@all,analysis.run'):
        for issue in (accounts.issue_api_key, accounts.issue_mcp_key):
            with pytest.raises(AccountsError) as exc:
                issue(user, scope=invalid)
            assert exc.value.code == 'scope_invalid'
    api = accounts.issue_api_key(user, scope='@all')
    mcp = accounts.issue_mcp_key(user, scope='@all')
    for role in ('user', 'admin', 'user'):
        if role != added['role']:
            accounts.set_role(owner, user, role, created_at=added['created_at'])
        added, = accounts.list(only=user)
        assert added['role'] == role
        assert _catalog(client, api['key']) == surfaces[role][1]
        assert _mcp(client, mcp['key']) == surfaces[role][2]
    assert _execute(client, api['key'], 'asset.inventory').status_code == 403
    _mcp(client, mcp['key'], [('asset.inventory', {})])
    accounts.revoke_mcp_key(api['key_id'], kind='api')
    accounts.revoke_mcp_key(mcp['key_id'])
    assert client.get('/api/catalog', headers=_headers(api['key'])).status_code == 401
    assert client.post('/mcp', headers=_headers(mcp['key']), json={}).status_code == 401


def test_delegation_and_host_operations_remain_unavailable(gateway):
    accounts, client = gateway
    session = client.post('/api/auth/login', json={'account': 'owner', 'password': 'Owner-Test-12345'}).json()['token']
    api = accounts.issue_api_key('owner', scope='@all')['key']
    mcp = accounts.issue_mcp_key('owner', scope='@all')['key']
    for name in sorted(RETIRED | OUTSIDE_EXECUTE):
        for key in (session, api):
            response = _execute(client, key, name)
            assert response.status_code in (403, 404), (name, response.text)
    for name in SESSION_ONLY:
        assert _execute(client, api, name).status_code == 403
    for family, verb in [('remote', 'add'), ('analysis', 'delegate'), ('asset', 'add'), ('root', 'uninstall')]:
        reply = _cli(client, 'owner', family, verb)
        assert reply.returncode != 0 and json.loads(reply.stderr)['error']['code'] == 'unknown_command'
    _mcp(client, mcp, [(name, {}) for name in sorted(RETIRED | OUTSIDE_EXECUTE | SESSION_ONLY)])
    for route in ('/api/packages/stage', '/api/plans', '/api/asset-plans/save', '/api/compute/run',
                  '/api/compute/access', '/api/tasks'):
        assert client.post(route, headers=_headers(session), json={}).status_code in (404, 405)


def test_invalid_arguments_rejected_before_invocation(gateway):
    accounts, client = gateway
    api = accounts.issue_api_key('owner', scope='@all')['key']
    mcp = accounts.issue_mcp_key('owner', scope='@all')['key']
    bad = [
        ('account.create', {'name': 'invalid', 'role': 'admin'}),
        ('receipt.show', {'id': 'example', 'remote': 'lab'}),
        ('analysis.import-graph', {'document': '{}'}),
        ('library.review', {'file': '~/data/package.whl', 'target': 'remote'}),
        ('workspace.list', {'exec': 'unused'}),
    ]
    for name, args in bad:
        denied = _execute(client, api, name, **args)
        assert denied.status_code in (400, 403), (name, denied.text)
    _mcp(client, mcp, bad)
    assert not accounts.list(only='invalid')
    assert not accounts.list_elevated()


def _value(arg):
    if arg['enum']:
        return arg['enum'][0]
    if arg['repeatable']:
        return ['item-one', 'item-two']
    return {'object': {}, 'integer': 4, 'number': 2.5, 'string': 'demo_' + arg['name'], 'boolean': True}[arg['type']]


def test_every_cli_backed_tool_calls_its_route(surfaces, tmp_path):
    """Parse all declared fields without running destructive commands or opening listeners."""
    _, http, mcp = surfaces['owner']
    parser = root_cli._build_parser()
    catalog = command_catalog.load_catalog()
    for name, row in http.items():
        spec = catalog.by_id(name)
        if spec.owner == 'url':
            assert row['input_schema'] == mcp[_tool(name)].inputSchema
            continue
        family, verb = name.split('.')
        assert mcp_server._cli_target(spec) == (family, verb)
        assert (row['family'], row['verb']) == (family, '' if name == 'version.version' else verb)
        args = {item['name']: _value(item) for item in row['args']}
        assert not spec.file_flag
        tool_args = dict(args)
        for prompt in ('old', 'new', 'password_stdin'):
            tool_args.pop(prompt, None)
        schema = mcp[_tool(name)].inputSchema
        public = {k for k, v in schema['properties'].items() if k != 'ticket' and not v.get('writeOnly')}
        if 'json' in public:
            # HTTP always requests JSON. MCP also accepts the CLI's global switch.
            assert schema['properties']['json']['type'] == 'boolean'
            tool_args['json'] = True
        assert tool_args.keys() == public, name
        if name in SOURCES:
            args[SOURCES[name]] = args.pop('source_path')
            tool_args[SOURCES[name]] = tool_args.pop('source_path')
        tails = [commands.argv_for(spec, args), mcp_server._build_arguments(spec, tool_args)]
        if family not in root_cli.FAMILY_MODULES:
            words = [family] if name == 'version.version' else [family, verb]
            for arg in row['args']:
                for other in (arg['enum'] or [])[1:]:
                    # The argument parser must accept every advertised choice.
                    parser.parse_args(words + commands.argv_for(spec, {**args, arg['name']: other}))
        for tail in tails:
            _, _, _, _, tail = root_cli._split_globals(tail)
            if family == 'run':
                assert verb in ('status', 'journal')
                assert root_cli._history_id(verb, tail) == args['run']
            elif family in root_cli.FAMILY_MODULES:
                assert root_cli._family_module(family, verb) == family
                _, manifest = module_cli.resolve_module(tmp_path, family)
                cmd = module_cli.resolve_command(manifest, verb)
                assert module_cli.build_payload(cmd, tail) == {k: v for k, v in args.items() if k != 'file'}
            else:
                parsed = parser.parse_args(words + tail)
                actual = getattr(parsed, family.replace('-', '_') + '_command', None)
                assert (parsed.command, actual) == (family, row['verb'] or None)
                handler = root_cli._HANDLERS[(family, actual)]
                assert callable(getattr(root_cli.RootApp, handler)), name
