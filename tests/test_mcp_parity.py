"""Compare the running Studio HTTP catalog and MCP SDK against the CLI routes."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session

from operon import command_catalog, mcp_server, module_cli, root_cli
from operon.accounts import Accounts
from src.web.v0 import commands, create_app


# Pin both names and counts independently of the adapters. A deletion or rename
# shared by the HTTP and MCP catalog loaders must still fail the audit.
COMMANDS = {
    'workspace': 'files inspect save build list submit status cancel export',
    'analysis': ('asset-requests assets build build-files cancel cancel-remote check collect compare delegate '
                 'discover draft export export-capsule export-graph files group import-capsule import-csv '
                 'import-graph inspect inspect-capsule '
                 'jobs link list preview request-assets result review run save save-asset-request show stage-file '
                 'status submit trace verify-assets'),
    'account': ('bootstrap compute-usage create delete disable enable grant-compute list password '
                'recover reset revoke-compute set-compute-limits unlock'),
    'auth': 'login logout profile',
    'root': 'audit backup gc mode restore shared-mount status targets tls uninstall update',
    'host': 'run serve service status',
    'elevated': 'issue list revoke',
    'remote': 'add check connect list login logout remove show use',
    'receipt': 'ls show wait',
    'mailbox': 'ls put',
    'operator': 'list readers show',
    'module': 'describe help list pages',
    'mcp-token': 'issue list revoke',
    'version': 'version',
    'asset': 'add list remove resolve status',
    'capsule': 'list',
    'env': 'status',
    'graph': 'list show',
    'library-build': 'build',
    'library-installer': 'deploy-assets fetch-assets fetch-status install list search uninstall verify-assets',
    'run': 'journal status',
}
IDS = {f'{family}.{verb}' for family, verbs in COMMANDS.items() for verb in verbs.split()}
COUNTS = {'owner': 127, 'admin': 105, 'agent': 83}

# The general bridge and the separately registered convenience endpoints.
PARITY = {
    'GET /api/catalog': IDS,
    'POST /api/execute': IDS,
    'POST /api/auth/login': {'auth.login'},
    'POST /api/auth/logout': {'auth.logout'},
    'POST /api/elevated': {'elevated.issue'},
    'GET /api/status': {'root.status'},
    'POST /api/tasks': {'library-installer.deploy-assets', 'analysis.build'},
    'GET /api/libraries': {'library-installer.list'},
    'POST /api/libraries/uninstall': {'library-installer.uninstall'},
    'GET /api/receipts': {'receipt.ls'},
    'GET /api/receipts/{receipt_id}': {'receipt.show'},
}
ALLOWLIST = {
    'POST /api/compute/access': 'Peer identity, scoped sign-in, compute grant and sign-out over HTTPS.',
    'GET /health': 'Liveness probe used before a command session exists.',
    'GET /ready': 'Startup and binding information for the local launcher.',
    'GET /api/bootstrap': 'Anonymous browser bootstrap and installation state.',
    'GET /api/tasks': 'Studio background task handles belong to the browser task queue.',
    'GET /api/tasks/{task_id}': 'Browser task progress is distinct from a published run record.',
    'GET /api/capsules/{capsule_id}': 'Studio detailed view of the visible native capsule document.',
    'POST /api/packages/stage': 'Upload a package from a browser before its install command.',
    'POST /api/plans': 'Upload a browser plan file to the Studio staging area.',
    'GET /api/plans': 'List files in the Studio plan staging area.',
    'GET /api/plans/{name}': 'Inspect a file previously uploaded through Studio.',
    'DELETE /api/plans/{name}': 'Remove a browser upload from Studio staging.',
    'GET /api/asset-plans': 'List asset plan documents for the Studio plan editor.',
    'GET /api/asset-files': 'Populate the Studio asset file picker.',
    'POST /api/asset-plans/save': 'Save the edited asset plan document in Studio.',
    'POST /api/asset-plans/delete': 'Remove a document managed by the Studio asset plan editor.',
    'GET /api/receipts/{receipt_id}/console': 'Stream the Studio console for one selected receipt.',
    'GET /api/mcp-service': 'Gateway key selection belongs to the management interface.',
    'POST /api/mcp-service': 'The active MCP client cannot switch its own gateway identity.',
    'GET /api/libraries/release': 'Fixed navigation link to the public operator library release.',
    'GET /api/downloads': 'Browser index of downloadable release files.',
    'GET /downloads': 'HTML launcher download page.',
    'GET /downloads/{name}': 'Binary release file delivered directly to a browser.',
}


def _tool(command_id):
    return command_id.replace('.', '__').replace('-', '_')


@pytest.fixture(scope='module')
def surfaces(tmp_path_factory):
    root = tmp_path_factory.mktemp('parity')
    accounts = Accounts(root / 'data', root / 'secrets')

    async def tools(key):
        async with create_connected_server_and_client_session(mcp_server.build_server(root, key)) as session:
            return (await session.list_tools()).tools

    results = {}
    with TestClient(create_app(root)) as client:
        for role in COUNTS:
            password = role + '-Test-12345'
            accounts.create(role, role, password=password)
            login = client.post('/api/auth/login', json={'account': role, 'password': password})
            token = login.raise_for_status().json()['token']
            response = client.get('/api/catalog', headers={'Authorization': 'Bearer ' + token})
            catalog = response.raise_for_status().json()['commands']
            # Exchange tools require named grants, even with the global wildcard.
            key = accounts.issue_mcp_key(role, scope=','.join(sorted(IDS)))['key']
            listed = asyncio.run(tools(key))
            assert len(listed) == len(catalog) == COUNTS[role]
            results[role] = ({entry['id']: entry for entry in catalog}, {item.name: item for item in listed})
    return results


def test_api_method_count_is_pinned(surfaces):
    assert len(IDS) == 127
    for role, (http, mcp) in surfaces.items():
        assert len(http) == len(mcp) == COUNTS[role]
    assert set(surfaces['owner'][0]) == IDS


def test_every_api_method_is_classified(tmp_path):
    routes = [f'{method} {route.path}' for route in create_app(tmp_path).routes
              if route.name != 'openapi' for method in getattr(route, 'methods', ())]
    assert len(routes) == len(set(routes)) == 34
    assert set(routes) == PARITY.keys() | ALLOWLIST.keys()
    enabled = [f'{method} {route.path}' for route in create_app(tmp_path, accept_capsules=True).routes
               if route.name != 'openapi' for method in getattr(route, 'methods', ())]
    assert len(enabled) == 35 and set(enabled) == set(routes) | {'POST /api/compute/run'}
    assert not PARITY.keys() & ALLOWLIST.keys()
    for route, command_ids in PARITY.items():
        assert command_ids and command_ids <= IDS, route


def _check_arguments(row, schema):
    props = schema['properties']
    required = set(schema.get('required', []))
    secrets = {
        'account.password': {'old_password', 'new_password'},
        'account.recover': {'new_password'},
        'auth.login': {'password'},
        'remote.login': {'password'},
        'elevated.issue': {'password'},
    }.get(row['id'], set())
    assert {key for key, field in props.items() if field.get('writeOnly')} == secrets
    for key in secrets:
        assert props[key]['type'] == 'string'
        assert (key in required) == (row['id'] != 'account.recover')
    for arg in row['args']:
        key = arg['name']
        if key in {'old', 'new', 'password_stdin'}:
            assert key not in props and secrets
            continue
        if key == 'file':
            key = arg['flag'][2:].replace('-', '_')
        field = props[key]
        assert (key in required) == arg['required'], (row['id'], key)
        if arg['repeatable']:
            assert field['type'] == 'array'
            field = field['items']
        assert field['type'] == arg['type'] and field.get('enum') == arg['enum'], (row['id'], key)


def test_every_mapped_tool_exists(surfaces):
    owner = surfaces['owner'][0]
    for role, (http, mcp) in surfaces.items():
        expected = {name for name, row in owner.items() if role == 'owner' or role in row['roles']}
        assert http.keys() == expected
        assert mcp.keys() == {_tool(name) for name in expected}
        for name, row in http.items():
            assert row == owner[name] and row['to_ui']
            assert row['requires_receipt'] == row['mutates'] == (row['kind'] == 'invoke')
            assert row['ticket'] in ('none', 'command', 'plan')
            schema = mcp[_tool(name)].inputSchema
            assert schema['additionalProperties'] is False
            _check_arguments(row, schema)
            assert ('ticket' in schema['properties']) == (row['ticket'] != 'none')
            if row['ticket'] != 'none':
                required = row['ticket'] == 'plan' or name in {
                    'account.grant-compute', 'account.revoke-compute', 'account.set-compute-limits',
                    'library-installer.deploy-assets'}
                assert ('ticket' in schema.get('required', [])) == required, name


def _value(arg):
    if arg['enum']:
        return arg['enum'][0]
    if arg['repeatable']:
        return ['item-one', 'item-two']
    return {'object': {}, 'integer': 4, 'number': 2.5, 'string': 'demo_' + arg['name'], 'boolean': True}[arg['type']]


def test_every_mapped_tool_calls_its_route(surfaces, tmp_path):
    """Parse all declared fields without running destructive commands or opening listeners."""
    http, mcp = surfaces['owner']
    parser = root_cli._build_parser()
    catalog = command_catalog.load_catalog()
    plan = tmp_path / 'example.json'
    plan.write_text('{}', encoding='utf-8')
    for name, row in http.items():
        spec = catalog.by_id(name)
        family, verb = name.split('.')
        assert mcp_server._cli_target(spec) == (family, verb)
        assert (row['family'], row['verb']) == (family, '' if name == 'version.version' else verb)
        args = {item['name']: _value(item) for item in row['args']}
        if spec.file_flag:
            args['file'] = str(plan)
        tool_args = dict(args)
        if spec.file_flag:
            tool_args[spec.file_flag[2:].replace('-', '_')] = tool_args.pop('file')
        for prompt in ('old', 'new', 'password_stdin'):
            tool_args.pop(prompt, None)
        schema = mcp[_tool(name)].inputSchema
        public = {k for k, v in schema['properties'].items() if k != 'ticket' and not v.get('writeOnly')}
        if 'json' in public:
            # HTTP always requests JSON. MCP also accepts the CLI's global switch.
            assert schema['properties']['json']['type'] == 'boolean'
            tool_args['json'] = True
        assert tool_args.keys() == public, name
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
                if name != 'host.serve':  # CLI startup is handled before RootApp.run.
                    handler = root_cli._HANDLERS[(family, actual)]
                    assert callable(getattr(root_cli.RootApp, handler)), name


def test_every_mapped_tool_is_documented(surfaces):
    for http, mcp in surfaces.values():
        for name, row in http.items():
            tool = mcp[_tool(name)]
            assert row['summary'].strip()
            assert tool.description == f"{row['summary']} (command {name})"
            for key, value in tool.inputSchema['properties'].items():
                assert value.get('description', '').strip(), (name, key)


def test_remote_tools_take_a_profile_id(surfaces):
    http, mcp = surfaces['owner']
    for name in {key for key in http if key.startswith(('remote.', 'workspace.'))} | {
            'analysis.review', 'analysis.delegate', 'analysis.collect', 'analysis.request-assets', 'analysis.cancel-remote'}:
        schema = mcp[_tool(name)].inputSchema
        if name == 'remote.list':
            assert not schema.get('required') and 'name' not in schema['properties']
            continue
        fields = {'target', 'expected_root_id', 'expected_account'} if not name.startswith('remote.') else {'name'}
        if name == 'remote.logout':
            fields.update(('expected_root_id', 'expected_account', 'expected_expires_at'))
            assert schema['properties']['local_only']['type'] == 'boolean'
            assert 'local_only' not in schema['required']
        assert fields <= set(schema['required']), name
        assert fields <= {arg['name'] for arg in http[name]['args'] if arg['required']}
        assert all(schema['properties'][field]['type'] == 'string' for field in fields)


def test_remote_add_catalog_defaults_to_https_and_retains_ssh(surfaces):
    for role, (http, mcp) in surfaces.items():
        if role == 'agent':
            assert 'remote.add' not in http and 'remote__add' not in mcp
            continue
        row, schema = http['remote.add'], mcp['remote__add'].inputSchema
        assert set(row['roles']) == {'owner', 'admin'} and row['requires_receipt']
        args = {arg['name']: arg for arg in row['args']}
        assert schema['required'] == ['name'] and not args['channel']['required']
        assert args['channel']['enum'] == schema['properties']['channel']['enum'] == ['https', 'ssh']
        assert 'default: https' in schema['properties']['channel']['description'].lower()
        assert 'exec' not in args and 'exec' not in schema['properties']
        for name in ('remote.add', 'remote.check', 'remote.connect'):
            assert not any(word in http[name]['summary'].lower() for word in ('loopback', 'vpn', '--exec'))


def test_remote_add_rejects_private_transports_and_exec_before_invocation(tmp_path, monkeypatch, record_property):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    accounts.create('owner', 'owner')
    key = accounts.issue_mcp_key('owner', scope='remote.add')['key']
    token = accounts.issue_local_session('owner', source='local', channel='cli')['token']
    origin = 'https://127.0.0.1:8443'
    bad = [{'channel': 'vpn'}, {'channel': 'loopback'}, {'exec': 'unused', 'target': origin},
           {'channel': 'loopback', 'exec': 'unused'},
           {'channel': 'ssh', 'ssh_host': '127.0.0.1', 'exec': 'unused'}]
    monkeypatch.setattr(root_cli.RemoteAdapter, 'probe', lambda *a, **kw: pytest.fail('unexpected probe'))

    async def exercise():
        async with create_connected_server_and_client_session(mcp_server.build_server(tmp_path, key)) as session:
            for args in bad:
                assert (await session.call_tool('remote__add', dict(args, name='rejected'))).isError
            reply = await session.call_tool('remote__add', {'name': 'mcp', 'target': origin})
            assert not reply.isError
            return json.loads(reply.content[0].text)

    mcp = asyncio.run(exercise())
    with TestClient(create_app(tmp_path), headers={'Authorization': 'Bearer ' + token}) as client:
        for args in bad:
            reply = client.post('/api/execute', json={'command': 'remote.add', 'args': dict(args, name='rejected')})
            assert reply.status_code == 400 and reply.json()['error']['code'] == 'invalid_argument'
        response = client.post('/api/execute', json={'command': 'remote.add', 'args': {'name': 'web', 'target': origin}})
        web = response.raise_for_status().json()['result']
    for profile in (mcp, web):
        assert profile['channel'] == 'https' and profile['service_address'] == origin + '/'
        assert profile['state'] == 'unverified' and not profile['logged_in'] and not profile['account']
        assert not profile['selectable'] and 'exec' not in profile
    files = (tmp_path / 'data' / 'root' / 'remotes').glob('*.json')
    assert {file.stem for file in files} == {'web', 'mcp'}
    record_property('default_channels', json.dumps({'http': web['channel'], 'mcp': mcp['channel']}))
    record_property('invalid_cases_per_surface', len(bad))


def test_allowlisted_methods_bring_a_reason():
    assert all(len(reason.strip()) >= 20 for reason in ALLOWLIST.values())
    assert len(set(ALLOWLIST.values())) == len(ALLOWLIST)


def test_invalid_catalog_arguments_rejected_before_invocation(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    accounts.create('owner', 'owner')
    key = accounts.issue_mcp_key('owner')['key']
    token = accounts.issue_local_session('owner', source='local', channel='cli')['token']
    bad = {'account.create': {'name': 'invalid', 'role': 'owner'},
           'receipt.show': {'id': 'example', 'remote': 'lab'},
           'root.audit': {'bundle': True}}

    async def exercise():
        async with create_connected_server_and_client_session(mcp_server.build_server(tmp_path, key)) as session:
            for name, args in bad.items():
                assert (await session.call_tool(_tool(name), args)).isError
            result = await session.call_tool('root__audit', {'limit': 2, 'verify': True})
            assert not result.isError
            body = json.loads(result.content[0].text)
            assert len(body['entries']) == 2 and body['verified'] == {'ok': True, 'entries': body['total']}
            assert 'bundle' not in body
            refused = await session.call_tool('host__serve', {})
            assert refused.isError and 'invalid_arguments' in refused.content[0].text

    asyncio.run(exercise())
    with TestClient(create_app(tmp_path)) as client:
        for name, args in bad.items():
            reply = client.post('/api/execute', headers={'Authorization': 'Bearer ' + token},
                                json={'command': name, 'args': args})
            assert reply.status_code == 400 and reply.json()['error']['code'] == 'invalid_argument'
    assert accounts.list_elevated() == []
    assert [row['username'] for row in accounts.list()] == ['owner']
    assert not (tmp_path / 'data' / 'receipts').exists()
