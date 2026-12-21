"""Machine-readable CLI. JSON results go to stdout; diagnostics go to stderr."""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import quote, urlencode

from .client import Client, ClientError, data_directory


def read_graph_file(path):
    if path is None:
        raise ValueError('A workflow file is required')
    path = Path(path)
    if path.suffix.lower() in ('.yaml', '.yml'):
        from .workflow_spec import load_workflow
        return load_workflow(path)
    if path.suffix.lower() in ('.zip', '.operon'):
        from src.web.parameters import import_bundle
        return import_bundle(path.read_bytes()).model_dump(mode="json")
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    return value.get('graph', value)


def _plan_payload(args, workspace):
    """Read only explicitly selected plan/workflow files before connecting."""
    from .contracts.plan_operations import PlanCompileRequest, PlanSubmitRequest
    from .contracts.workflow import FrozenParameters
    from .planning.authoring_v2 import parse
    from .workflow_spec import resolve_resource

    def document(path):
        with Path(path).open('rb') as stream:
            data = stream.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise ValueError('Plan/workflow document exceeds 10 MiB')
        return parse(data.decode('utf-8-sig'))

    if args.action in ('details', 'cancel', 'events', 'attempts', 'artifacts', 'logs',
                       'export-status', 'export-lookup', 'export-cancel'):
        return None
    path = Path(args.value).expanduser().resolve()
    value = document(path)
    if args.action == 'export':
        from .contracts.plan_export import PlanExportRequest
        if args.export_request is None:
            raise ValueError('plan export requires --request with explicit export bindings/manifests')
        request = document(args.export_request)
        if 'plan' in request:
            raise ValueError('Export request file must not duplicate the separately selected plan')
        if args.request_id:
            if request.get('request_id', args.request_id) != args.request_id:
                raise ValueError('Export request IDs disagree')
            request['request_id'] = args.request_id
        return PlanExportRequest(plan=value, **request).model_dump(mode='json')
    if args.action == 'submit':
        if args.binding is None or not args.request_id:
            raise ValueError('plan submit requires --binding and a stable --request-id')
        return PlanSubmitRequest(plan=value, binding=document(args.binding),
                                 request_id=args.request_id).model_dump(mode='json')
    authoring = value.get('format') == 'operon.workflow' and value.get('schema_version') == 2
    payload = {'kind': 'authoring-v2' if authoring else 'graph', 'require_files': args.require_files,
               'workflow': value if authoring else read_graph_file(path)}
    if authoring:
        try:
            payload['directory'] = path.parent.relative_to(Path(workspace).resolve()).as_posix() or '.'
        except ValueError as exc:
            raise ValueError('Authoring-v2 project must be inside the selected application workspace') from exc
        payload.update(profile=args.plan_profile, initial=args.initial)
        for field, option, fallback in (('parameters', args.parameters, value.get('params_file', 'parameters.json')),
                                         ('inputs', args.inputs, value.get('inputs_file')),
                                         ('environments', args.environments, value.get('environments_file'))):
            sidecar = option or (resolve_resource(path.parent, fallback) if fallback else None)
            payload[field] = document(sidecar) if sidecar and Path(sidecar).exists() else {}
            if sidecar and not Path(sidecar).exists() and not (field == 'parameters' and args.initial):
                raise ValueError('Required authoring sidecar is missing: ' + str(sidecar))
    elif any((args.parameters, args.inputs, args.environments, args.plan_profile, args.initial)):
        raise ValueError('Authoring sidecar/profile/initial options require an authoring-v2 workflow')
    if args.values is not None:
        payload['values'] = FrozenParameters.from_values(document(args.values)).model_dump(mode='json')
    return PlanCompileRequest.model_validate(payload).model_dump(mode='json')


def _payload_option(args, *, allow_file=True):
    """Read a JSON payload from ``--payload-file``, ``--payload`` or stdin."""

    if getattr(args, 'payload_file', None):
        return json.loads(Path(args.payload_file).read_text(encoding='utf-8-sig'))
    value = getattr(args, 'payload', None)
    if value is None:
        return {}
    text = str(value).strip()
    if allow_file and text and not text.startswith(('{', '[')):
        candidate = Path(text).expanduser()
        if candidate.is_file():
            return json.loads(candidate.read_text(encoding='utf-8-sig'))
    return json.loads(text)


def execute_gateway(args):
    """The top-level ``operon gateway`` command: the root gateway role."""
    from . import gateway
    action = args.action or 'status'
    if action == 'serve':
        from .gateway_serve import serve
        return serve(host=args.host, port=args.port)
    if action == 'status':
        return gateway.status()
    if action == 'start':
        try:
            return gateway.ensure_gateway(supervise=True)
        except gateway.GatewayError as error:
            return {'running': False, 'configured': True, 'error': error.as_dict()}
    return gateway.stop_gateway(timeout=5.0, reason='cli_stop')


def execute_pool(args):
    if args.action in ('plans', 'instruction'):
        # Plans and instructions only need the gateway/plan seam, so they keep
        # working while the pool transport modules are refactored elsewhere.
        from . import pool_plans
        spec = args.gateway_action
        if args.action == 'instruction':
            if spec not in (None, 'issue'):
                raise ValueError(f'unknown instruction action {spec!r}; expected issue')
            if not args.plan_id:
                raise ValueError('pool instruction issue requires --plan-id')
            return pool_plans.instruction_service().issue(
                args.op, args.plan_id, args.plan_sha256,
                target_gateway=args.gateway or pool_plans.DEFAULT_GATEWAY,
                idempotency_key=args.idempotency_key,
                payload=_payload_option(args))
        store = pool_plans.plan_store()
        if spec in (None, 'list'):
            versions = store.list(args.tree, args.scope, include_stale=args.include_stale)
            latest = store.latest(args.tree, args.scope) if args.tree and args.scope else None
            return {'plans': [pool_plans.plan_brief(item) for item in versions],
                    'latest': pool_plans.plan_brief(latest) if latest else None}
        if not (args.tree and args.scope):
            raise ValueError(f'pool plans {spec} requires --tree and --scope')
        if spec == 'publish':
            return store.publish(args.tree, args.scope, _payload_option(args),
                                 ttl_seconds=args.ttl, notes=args.notes,
                                 created_by=args.principal)
        if not args.sha:
            raise ValueError(f'pool plans {spec} requires --sha')
        if spec == 'get':
            return store.get(args.tree, args.scope, args.sha, include_stale=args.include_stale)
        if spec == 'revoke':
            return store.revoke(args.tree, args.scope, args.sha)
        raise ValueError(f'unknown plans action {spec!r}')
    import secrets
    from .pool_service import PoolClient, PoolControlServer, PoolService
    if args.action == 'gateway':
        from . import gateway
        root = gateway.pool_root()
        action = args.gateway_action or 'status'
        command = args.gateway_command
        idle = args.gateway_idle_seconds
        if action == 'status':
            return gateway.status(root=root, command=command, idle_seconds=idle)
        if action == 'serve':
            from .gateway_serve import serve
            return serve(host=args.gateway_host, port=args.gateway_port)
        if action == 'start':
            try:
                return gateway.ensure_gateway(root=root, command=command,
                                              idle_seconds=idle, supervise=True)
            except gateway.GatewayError as error:
                return {'running': False, 'configured': gateway.configured(command=command),
                        'error': error.as_dict()}
        try:
            return gateway.stop_gateway(root=root, timeout=5.0, reason='cli_stop')
        except gateway.GatewayError as error:
            return {'running': True, 'stopped': False, 'error': error.as_dict()}
    if args.action == 'serve':
        if not args.config:
            raise ValueError('pool serve requires --config')
        config = json.loads(Path(args.config).read_text(encoding='utf-8-sig'))
        root = Path(config['root']).expanduser().resolve()
        admission = Path(config.get('admission_dir') or root / 'admission').expanduser().resolve()
        token = args.token or os.environ.get('OPERON_POOL_TOKEN') or config.get('token')
        token_file = None
        if not token:
            token = secrets.token_urlsafe(32)
            token_file = root / 'pool-token'
            token_file.parent.mkdir(parents=True, exist_ok=True)
            token_file.write_text(token, encoding='utf-8')
            try:
                os.chmod(token_file, 0o600)
            except OSError:
                pass
        service = PoolService(
            root=root, admission_dir=admission,
            workspaces=config.get('workspaces') or [],
            catalog=None, code_root=config.get('code_root'),
            capacity_bytes=config.get('capacity_bytes'),
            cpu_threads=config.get('cpu_threads'),
            environment_gate=config.get('environment_gate'))
        server = PoolControlServer(service, token=token, host='127.0.0.1',
                                   port=int(args.port or config.get('port', 0))).start()
        announcement = {'address': list(server.address), 'pid': os.getpid(),
                        'token_file': str(token_file) if token_file else None,
                        'pool': service.status()}
        print(json.dumps(announcement, ensure_ascii=False, indent=2), flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            server.close()
            service.shutdown()
            return {'address': list(server.address), 'stopped': True}
    address = args.address or os.environ.get('OPERON_POOL_ADDRESS')
    token = args.token or os.environ.get('OPERON_POOL_TOKEN')
    if not address and not token and args.action in ('status', 'stop'):
        from .managed_pool import inspect_pool
        result = inspect_pool(stop=args.action == 'stop')
        if args.action == 'stop':
            from . import gateway
            result['gateway'] = gateway.stop_gateway(timeout=3, reason='pool_stop')
        return result
    if not address or not token:
        raise ValueError('pool client commands require --address/OPERON_POOL_ADDRESS and --token/OPERON_POOL_TOKEN')
    host, port = address.rsplit(':', 1)
    client = PoolClient((host, int(port)), token)
    if args.action == 'stop':
        return client.request('pool.retire')
    if args.action == 'status':
        return client.status()
    if args.action == 'stop-workspace':
        return client.stop_workspace(args.workspace, principal=args.principal)
    if not args.workspace:
        raise ValueError('pool submit/cancel requires --workspace')
    if args.action == 'submit':
        graph = read_graph_file(args.file)
        return client.submit(args.workspace, graph, request_id=args.request_id,
                             principal=args.principal)
    if not args.run_id:
        raise ValueError('pool cancel requires --run-id')
    return client.cancel(args.workspace, args.run_id, principal=args.principal)


def _wait_job(client, job, timeout, *, view='full', progress=False):
    from .agent_views import wait_job
    previous = None
    def update(current):
        nonlocal previous
        message = f"{current['id']}: {current['status']}"
        if current.get('progress'):
            message += ' ' + json.dumps(current['progress'], ensure_ascii=False)[:240]
        if message != previous:
            print(message, file=sys.stderr, flush=True)
            previous = message
    return wait_job(client, job, timeout, view=view, on_update=update if progress else None)


def parser():
    root = argparse.ArgumentParser(prog="operon", description=__doc__)
    from . import __version__
    root.add_argument('--version', action='version', version='Operon ' + __version__)
    root.add_argument("--profile-dir", type=Path)
    root.add_argument("--workspace", type=Path)
    root.add_argument("--data-dir", type=Path, help="Data directory inside an explicit workspace")
    root.add_argument("--instance")
    root.add_argument("--session")
    root.add_argument("--json", action="store_true", help="JSON is the default output format")
    root.add_argument('--compact', action='store_true', help='Print JSON without indentation')
    commands = root.add_subparsers(dest="command", required=True)
    guide = commands.add_parser('help', aliases=['guide'], help='Read an installed operating guide without starting a service')
    guide.add_argument('topic', nargs='?', default='start')
    guide.add_argument('--if-sha256', help='Omit guide text if this content hash is unchanged')
    commands.add_parser(
        'bootstrap',
        help='Print the MCP bootstrap prompt (tool inventory, graph and delivery contracts)',
    )
    serve = commands.add_parser('serve', help='Run the application API without a desktop window')
    serve.add_argument('--port', type=int, default=0, help='Port; 0 selects an available port')
    serve.add_argument('--host', default='127.0.0.1',
                       help='Bind address: a loopback address or 0.0.0.0 (default 127.0.0.1)')
    serve.add_argument('--allow-remote', action='store_true',
                       help="Trust this machine's LAN addresses; server.allowed_origins is stricter")
    gateway_command = commands.add_parser(
        'gateway', help='Serve or inspect this installation root gateway (GATEWAY-v1)')
    gateway_command.add_argument('action', nargs='?', default='status',
                                 choices=['serve', 'status', 'start', 'stop'])
    gateway_command.add_argument('--host', default=None,
                                 help='Loopback bind address for serve (default 127.0.0.1)')
    gateway_command.add_argument('--port', type=int, default=None,
                                 help='Loopback port for serve; 0 selects an available one')
    commands.add_parser('service').add_argument('action', choices=['start', 'status', 'stop'])
    migrate = commands.add_parser("migrate", help="Preview explicit protocol migration (v1/v2 graphs, legacy sources to the current protocol); --apply backs up and writes")
    migrate.add_argument("path", nargs="?", type=Path, help="Graph/workspace JSON, task YAML, or extension Python; omit to migrate the selected profile")
    migrate.add_argument("--manifest", type=Path, help="Old descriptor JSON for Python source conversion")
    migrate.add_argument("--apply", action="store_true")
    registry = commands.add_parser("registry", help="Discover, validate and build repository indexes without a running Studio")
    registry.add_argument("action", choices=["discover", "check", "build", "formats"])
    registry.add_argument("path", nargs='?', type=Path)
    registry.add_argument("--apply", action='store_true', help='Apply reviewed static format proposals; default is inspection only')
    registry.add_argument("--source-ref")
    registry.add_argument("--route-root", action="append")
    registry.add_argument("--output-dir", type=Path)
    registry.add_argument("--scope", choices=["all", "packages", "routes"], default="all")
    selfcheck = commands.add_parser(
        "selfcheck",
        help="Check the installation, asset store, library and protocol versions without writing")
    selfcheck.add_argument("--stable-root", type=Path, help=argparse.SUPPRESS)
    commands.add_parser("sessions").add_argument("action", choices=["list"], default="list", nargs="?")
    context = commands.add_parser("context")
    context.add_argument("action", choices=["get"], default="get", nargs="?")
    context.add_argument("--scope", choices=["selection", "document"], default="selection")
    operators = commands.add_parser("operators")
    operators.add_argument("action", choices=["list", "search", "describe"])
    operators.add_argument("id", nargs="?")
    operators.add_argument('--query', default='')
    operators.add_argument('--kind', choices=['operator', 'reader'])
    operators.add_argument('--category')
    operators.add_argument('--limit', type=int, default=5)
    operators.add_argument('--offset', type=int, default=0)
    operators.add_argument('--section', action='append', help='Documentation section; * includes the complete Markdown')
    operators.add_argument('--generation', help='Pinned job plugin generation')
    operators.add_argument('--view', choices=['brief', 'schema', 'docs', 'full'], help='Search defaults to brief; describe defaults to schema')
    workflow = commands.add_parser('workflow', help='Saved workflows independent of canvas sessions')
    workflow.add_argument('action', choices=['init', 'lint', 'format', 'list', 'get', 'save', 'prepare', 'prepare-environment', 'validate', 'export'],
                          help='prepare-environment explicitly authorizes installing this route\'s dependencies; prepare/validate never install')
    workflow.add_argument('value', nargs='?', help='Workflow ID for get; graph/YAML/bundle path for save/prepare/prepare-environment/validate/export')
    workflow.add_argument('--id', help='Existing workflow to update')
    workflow.add_argument('--expected-version', type=int)
    workflow.add_argument('--require-files', action='store_true')
    workflow.add_argument('--output', type=Path)
    workflow.add_argument('--check', action='store_true', help='Check canonical formatting without writing')
    workflow.add_argument('--format', choices=['bundle', 'yaml', 'portable'], default='bundle')
    workflow.add_argument('--view', choices=['brief', 'full'], default='brief',
                           help='Saved-workflow detail for list: labels only, or every stored contract')
    workflow.add_argument('--template', choices=['csv-pca'], default='csv-pca')
    workflow.add_argument('--runtime-dir', type=Path, help='Prepared relocatable runtime for portable export')
    environment = commands.add_parser('environment', help='Inspect, prepare, repair and cancel isolated environments')
    environment.add_argument('action', choices=['status', 'check', 'prepare', 'list', 'install', 'cancel',
                                         'dependency', 'log', 'retry', 'repair'])
    environment.add_argument('file', nargs='?', type=Path, help='YAML, graph JSON or workflow ZIP for check/prepare, or a name for install/cancel')
    environment.add_argument('names', nargs='*', help='Environment names; install without names prepares every environment that needs it')
    environment.add_argument('--profile', default='', help='Configured server id; empty means this host')
    environment.add_argument('--require-files', action='store_true', help='Also verify input files during check')
    environment.add_argument('--kind', default='', help='Dependency kind for the dependency action')
    environment.add_argument('--requirement', default='', help='Declared dependency entry to install')
    environment.add_argument('--limit', type=int, default=400, help='Log line limit for the log action')
    resource = commands.add_parser('resources', help='Inspect and manage large resources and their official units')
    resource.add_argument('action', choices=['list', 'download', 'link', 'unlink', 'cancel', 'log', 'limits'])
    resource.add_argument('name', nargs='?', help='Resource id')
    resource.add_argument('--source', default='', help='Existing absolute path for link')
    resource.add_argument('--unit', default='', help='Official unit name; empty means the whole resource')
    resource.add_argument('--replace', action='store_true', help='Replace an existing link')
    resource.add_argument('--root', default='', help='Destination root for download')
    resource.add_argument('--profile', default='', help='Configured server id; empty means this host')
    resource.add_argument('--limit', type=int, default=200, help='Log line limit for the log action')
    engine = commands.add_parser('engine', help='Inspect the durable backend engine and its resumable events')
    engine.add_argument('action', choices=['status', 'events'])
    engine.add_argument('--after', type=int, default=0, help='Resume after this durable event cursor')
    engine.add_argument('--limit', type=int, default=200, help='Maximum events per page (1–1000)')
    pool = commands.add_parser('pool', help='Run or query the dedicated multi-workspace resource pool')
    pool.add_argument('action', choices=['serve', 'status', 'stop', 'submit', 'cancel',
                                         'stop-workspace', 'gateway', 'plans', 'instruction'])
    pool.add_argument('gateway_action', nargs='?',
                      choices=['status', 'start', 'stop', 'serve',
                               'publish', 'list', 'get', 'revoke', 'issue'],
                      help='Gateway action, plans action (publish/list/get/revoke) or instruction action (issue)')
    pool.add_argument('--gateway-command', help='Gateway argv (string or JSON list); overrides configuration')
    pool.add_argument('--gateway-idle-seconds', type=float,
                      help='Retire the gateway after this many idle seconds')
    pool.add_argument('--gateway-host', default=None,
                      help='Loopback address for pool gateway serve (default 127.0.0.1)')
    pool.add_argument('--gateway-port', type=int, default=None,
                      help='Loopback port for pool gateway serve; 0 selects one')
    pool.add_argument('--config', type=Path, help='Pool config JSON for serve')
    pool.add_argument('--address', help='Pool control address host:port for client commands')
    pool.add_argument('--token', help='Pool control token (or OPERON_POOL_TOKEN)')
    pool.add_argument('--workspace', type=Path, help='Registered workspace for submit/cancel')
    pool.add_argument('--file', type=Path, help='Workflow graph/YAML/bundle for submit')
    pool.add_argument('--run-id', help='Run ID for cancel')
    pool.add_argument('--request-id', help='Stable idempotency key for submit')
    pool.add_argument('--principal', help='Trusted scheduling principal for the workspace')
    pool.add_argument('--port', type=int, default=0, help='Loopback port; 0 selects an available port')
    pool.add_argument('--tree', help='Publisher tree_fp for plans (PLAN-PUBLISH-v1)')
    pool.add_argument('--scope', choices=['asset', 'capsule-init', 'capsule-run'],
                      help='Plan scope: asset, capsule-init or capsule-run')
    pool.add_argument('--sha', help='Plan version: full sha256 or its 16-hex prefix')
    pool.add_argument('--payload', help='Plan payload as inline JSON or a JSON file path')
    pool.add_argument('--payload-file', type=Path, help='Plan/instruction payload JSON file')
    pool.add_argument('--ttl', type=int, default=None, help='Plan lifetime in seconds (default: no expiry)')
    pool.add_argument('--notes', default=None, help='Free-form publisher note stored with a plan')
    pool.add_argument('--include-stale', action='store_true', help='Include expired/revoked plan versions')
    pool.add_argument('--op', help='Instruction op: asset.install/asset.query/capsule.pack/capsule.run')
    pool.add_argument('--plan-id', help='Plan id: <tree_fp>/<scope> (newest) or <tree_fp>/<scope>/<sha16>')
    pool.add_argument('--plan-sha256', help='Pin the exact plan version (sha256)')
    pool.add_argument('--gateway', default=None,
                      help='Target gateway id; defaults to current (this gateway resolves it)')
    pool.add_argument('--idempotency-key', help='Replays the same response for 24h; auto-generated when omitted')
    script = commands.add_parser('script', help='Inspect scripts and extract parameters without executing code')
    script.add_argument('action', choices=['inspect', 'parameters', 'extract', 'package'])
    script.add_argument('path', type=Path)
    script.add_argument('--names', help='Comma-separated explicitly selected parameter names')
    script.add_argument('--output', type=Path, help='Write extracted snapshot JSON; the original script remains unchanged')
    script.add_argument('--id', help='Namespaced operator ID for a promoted package')
    script.add_argument('--title', help='Library label for a promoted package')
    script.add_argument('--category', default='data')
    script.add_argument('--version', default='0.1.0')
    graph = commands.add_parser("graph")
    graph.add_argument("action", choices=["get", "validate", "open", "apply", "undo", "redo", "diff"])
    graph.add_argument("file", nargs="?", type=Path)
    graph.add_argument("--document")
    graph.add_argument("--expected-revision", type=int)
    graph.add_argument("--request-id")
    graph.add_argument('--transaction-id', help='Committed transaction to inspect or conditionally undo/redo')
    graph.add_argument('--offset', type=int, default=0, help='Diff pagination offset')
    graph.add_argument('--limit', type=int, default=20, help='Maximum diff fields (1–50)')
    graph.add_argument("--new-tab", action="store_true", help="Open always creates a new tab")
    events = commands.add_parser("events")
    events.add_argument("action", choices=["watch", "get"], default="watch", nargs="?")
    events.add_argument("--after", type=int, default=0)
    events.add_argument('--limit', type=int, default=20, help='Maximum events per page (1–100); continue at next_cursor')
    run = commands.add_parser("run")
    run.add_argument('file', nargs='?', type=Path, help='Workflow YAML with sidecars, graph JSON, or workflow ZIP')
    run.add_argument('--workflow', help='Saved workflow ID')
    run.add_argument('--expected-version', type=int)
    run.add_argument('--request-id', help='Stable idempotency key for retrying the same submission')
    run.add_argument('--tree', help='tree_fp to execute on; required when several trees are installed')
    run.add_argument('--wait', action='store_true')
    run.add_argument('--progress', action='store_true', help='Wait with status changes on stderr; stdout remains JSON')
    run.add_argument('--timeout', type=float, default=0, help='Maximum wait seconds; 0 waits until terminal')
    run.add_argument('--brief', action='store_true', help='Return status/receipt without the full graph and report')
    run.add_argument("--document")
    run.add_argument("--expected-revision", type=int)
    jobs = commands.add_parser("jobs")
    jobs.add_argument("action", choices=["list", "get", "cancel", 'logs', 'wait', 'parameters'])
    jobs.add_argument("id", nargs='?')
    jobs.add_argument('--offset', type=int, default=0)
    jobs.add_argument('--limit', type=int, default=4096)
    jobs.add_argument('--follow', action='store_true')
    jobs.add_argument('--encoding', choices=['text', 'base64', 'both'], default='text')
    jobs.add_argument('--view', choices=['brief', 'full'], default='brief')
    jobs.add_argument('--brief', action='store_true', help='Explicitly select the default brief status view')
    jobs.add_argument('--timeout', type=float, default=30, help='jobs wait timeout; 0 waits until terminal, never cancels')
    artifacts = commands.add_parser('artifacts')
    artifacts.add_argument('action', choices=['list', 'get', 'preview', 'copy', 'report', 'figure', 'viewers', 'open', 'prepare-viewer'])
    artifacts.add_argument('job')
    artifacts.add_argument('id', nargs='?')
    artifacts.add_argument('--output', type=Path)
    artifacts.add_argument('--role')
    artifacts.add_argument('--format')
    artifacts.add_argument('--figure-id')
    artifacts.add_argument('--viewer')
    viewers = commands.add_parser('viewers', help='Discover or configure desktop result viewers')
    viewers.add_argument('action', choices=['list', 'configure', 'default'])
    viewers.add_argument('id', nargs='?')
    viewers.add_argument('--executable', help='Absolute executable/GUI JAR path; omit to clear a configured path')
    viewers.add_argument('--refresh', action='store_true')
    viewers.add_argument('--viewer', help='Default desktop viewer ID; omit to restore automatic selection')
    servers = commands.add_parser('servers')
    servers.add_argument('action', choices=['list', 'save', 'connect', 'trust', 'install', 'setup'])
    servers.add_argument('value', nargs='?')
    servers.add_argument('--credentials-stdin', action='store_true', help='Read password/passphrase JSON from stdin; never command arguments')
    servers.add_argument('--fingerprint')
    storage = commands.add_parser('storage', help='Inspect explicitly configured storage without starting remote compute')
    storage.add_argument('action', choices=['browse', 'stat', 'preview', 'status', 'roots', 'close'])
    storage.add_argument('storage_id', nargs='?')
    storage.add_argument('path', nargs='?', default='.')
    storage.add_argument('--page-size', type=int)
    storage.add_argument('--pages', type=int, default=1, help='Browse up to 1–20 pages in this connection; handles close on exit')
    storage.add_argument('--hidden', action='store_true')
    storage.add_argument('--bytes', dest='byte_limit', type=int)
    storage.add_argument('--rows', dest='row_limit', type=int)
    plan = commands.add_parser('plan', help='Compile or explicitly submit a frozen RunPlan through the shared host pool')
    plan.add_argument('action', choices=['compile', 'submit', 'details', 'cancel', 'export',
                                         'export-status', 'export-lookup', 'export-cancel',
                                         'events', 'attempts', 'artifacts', 'logs'])
    plan.add_argument('value', help='Workflow/RunPlan file, run ID, export receipt ID, or original export request ID')
    plan.add_argument('--binding', type=Path, help='Explicit workspace-relative execution binding JSON')
    plan.add_argument('--request', dest='export_request', type=Path, help='Strict RunPlan export request JSON without the plan field')
    plan.add_argument('--request-id', help='Stable key for the same plan submission or export request')
    plan.add_argument('--output', type=Path, help='Write the compiled plan JSON to this file')
    plan.add_argument('--values', type=Path, help='Independent frozen graph parameters JSON')
    plan.add_argument('--parameters', type=Path, help='Authoring-v2 frozen parameters sidecar')
    plan.add_argument('--inputs', type=Path, help='Authoring-v2 inputs sidecar')
    plan.add_argument('--environments', type=Path, help='Authoring-v2 environments sidecar')
    plan.add_argument('--profile', dest='plan_profile')
    plan.add_argument('--initial', action='store_true', help='Explicitly permit first-import default extraction for authoring-v2')
    plan.add_argument('--require-files', action='store_true')
    plan.add_argument('--after', help='Returned event cursor or attempt/artifact page cursor')
    plan.add_argument('--limit', type=int, default=100, help='Result records per page (1–200)')
    plan.add_argument('--max-bytes', type=int, help='Maximum page JSON bytes or raw log bytes (at most 65536)')
    plan.add_argument('--attempt-id', help='Owned attempt ID from plan attempts/events; required for logs')
    plan.add_argument('--offset', type=int, default=0, help='Log byte offset; continue with next_offset')
    plan.add_argument('--encoding', choices=['text', 'base64'], default='text')
    examples = commands.add_parser("examples", help="Inspect read-only example graphs")
    examples_actions = examples.add_subparsers(dest="examples_action", required=True)
    examples_actions.add_parser("list", help="List example graphs")
    examples_show = examples_actions.add_parser("show", aliases=["get"], help="Show one example graph")
    examples_show.add_argument("id")
    examples_open = examples_actions.add_parser("open", help="Return the editable graph an example opens into")
    examples_open.add_argument("id")
    examples_verify = examples_actions.add_parser("verify", help="Verify stored examples")
    examples_verify.add_argument("id", nargs="?")
    examples_verify.add_argument("--all", action="store_true", dest="verify_all",
                                 help="Verify every stored example (default)")

    assets = commands.add_parser("assets", help="Inspect and preinstall operator assets from signed manifests")
    assets_actions = assets.add_subparsers(dest="assets_action", required=True)
    assets_plan = assets_actions.add_parser("plan", help="Build, publish, list, show, prepare or remove asset plans")
    plan_actions = assets_plan.add_subparsers(dest="plan_action", required=True)
    plan_build = plan_actions.add_parser("build", help="Derive a plan from an environment lock or a capsule manifest")
    plan_build.add_argument("--manifest", type=Path, required=True)
    plan_build.add_argument("--keyring", type=Path, required=True)
    plan_source = plan_build.add_mutually_exclusive_group(required=True)
    plan_source.add_argument("--lock", type=Path)
    plan_source.add_argument("--from-capsule", type=Path)
    plan_build.add_argument("--platform")
    plan_build.add_argument("--out", type=Path, help="Also write the plan to this path")
    plan_build.add_argument("--publish", action="store_true", help="Publish into the asset store")
    plan_build.add_argument("--store", type=Path, help="Asset store root used by --publish")
    plan_publish = plan_actions.add_parser("publish", help="Publish a plan into the asset store")
    plan_publish.add_argument("plan", type=Path)
    plan_publish.add_argument("--store", type=Path, required=True)
    plan_import = plan_actions.add_parser("import", help="Import operator plans from a capsule or a peer")
    plan_import.add_argument("plans", nargs="*", type=Path, help="Plan JSON files imported from a peer")
    plan_import.add_argument("--from-capsule", type=Path, help="Publish every operator plan a staged capsule carries")
    plan_import.add_argument("--from-library", type=Path, help="Inject the plans a trusted library bundle carries")
    plan_import.add_argument("--store", type=Path, help="Store root; defaults to <data-dir>")
    plan_inject = plan_actions.add_parser("inject", help="Inject trusted plans from a library bundle or a capsule directory")
    inject_source = plan_inject.add_mutually_exclusive_group(required=True)
    inject_source.add_argument("--from-library", type=Path, help="Library bundle zip or directory")
    inject_source.add_argument("--from-capsule", type=Path, help="Staged capsule directory")
    plan_inject.add_argument("--store", type=Path, help="Store root; defaults to <data-dir>")
    plan_list = plan_actions.add_parser("list", help="List published plans")
    plan_list.add_argument("--store", type=Path, help="Store root; defaults to <data-dir>")
    plan_show = plan_actions.add_parser("show", help="Show one published plan")
    plan_show.add_argument("plan_id")
    plan_show.add_argument("--store", type=Path, help="Store root; defaults to <data-dir>")
    plan_remove = plan_actions.add_parser("remove", help="Remove one published plan")
    plan_remove.add_argument("plan_id")
    plan_remove.add_argument("--store", type=Path, help="Store root; defaults to <data-dir>")
    plan_prepare = plan_actions.add_parser("prepare", help="Check a plan against the signed manifest and the store without downloading")
    plan_prepare.add_argument("plan_id", nargs="?")
    plan_prepare.add_argument("--plan", type=Path, help="Read the plan from this file instead of the plan directory")
    plan_prepare.add_argument("--manifest", type=Path, help="Signed manifest; omit for an operator-authored plan")
    plan_prepare.add_argument("--keyring", type=Path, help="Trusted keyring; required with --manifest")
    plan_prepare.add_argument("--store", type=Path, help="Store root; defaults to <data-dir>")
    plan_prepare.add_argument("--check", action="store_true", help="Only report status; never install or download")
    prepare_source = plan_prepare.add_mutually_exclusive_group()
    prepare_source.add_argument("--lock", type=Path)
    prepare_source.add_argument("--from-capsule", type=Path)
    plan_sync = plan_actions.add_parser("sync", help="Create declaration plans for operators that have none")
    plan_sync.add_argument("--library-root", type=Path, required=True)
    plan_union = plan_actions.add_parser("union", help="Merge operator plans into the library-level union plan")
    plan_union.add_argument("--library-root", type=Path, required=True)
    plan_union.add_argument("--out", type=Path, help="Write the union plan here; defaults to <library-root>/asset-plan.json")
    plan_catalog = plan_actions.add_parser("verify-catalog", help="Compare the library resource catalog with the signed manifest")
    plan_catalog.add_argument("--manifest", type=Path, required=True)
    plan_catalog.add_argument("--keyring", type=Path, required=True)
    plan_catalog.add_argument("--catalog", type=Path, required=True)
    assets_probe = assets_actions.add_parser("probe", help="Probe every source of one plan without installing it")
    assets_probe.add_argument("plan_id", nargs="?", help="Published plan id, plan name or a plan JSON file")
    assets_probe.add_argument("--plan", type=Path, help="Plan JSON file (compatibility alias)")
    assets_probe.add_argument("--plan-file", type=Path, help="Plan JSON file")
    assets_probe.add_argument("--store", type=Path, help="Asset store root; defaults to <data-dir>")
    assets_probe.add_argument("--manifest", type=Path, help="Signed manifest for lock or capsule plans")
    assets_probe.add_argument("--keyring", type=Path, help="Trusted keyring; required with --manifest")
    assets_install = assets_actions.add_parser("install", help="Install the entries of one plan into the asset store")
    assets_install.add_argument("plan_id", nargs="?", help="Published plan id, plan name or a plan JSON file")
    assets_install.add_argument("--plan", type=Path, help="Plan JSON file (compatibility alias)")
    assets_install.add_argument("--plan-file", type=Path, help="Plan JSON file")
    assets_install.add_argument("--store", type=Path, help="Asset store root; defaults to <data-dir>")
    assets_install.add_argument("--manifest", type=Path, help="Signed manifest for lock or capsule plans")
    assets_install.add_argument("--keyring", type=Path, help="Trusted keyring; required with --manifest")
    assets_install.add_argument("--mode", choices=("auto", "link", "copy"), default="auto",
                                help="How local sources are attached to the store")
    assets_install.add_argument("--dry-run", action="store_true", dest="dry_run",
                                help="Report the sources without downloading or writing anything")
    assets_install.add_argument("--force", action="store_true",
                                help="Replace entries that already exist")
    assets_install.add_argument("--max-bytes", type=int, dest="max_bytes",
                                help="Skip entries whose declared size exceeds this many bytes")
    assets_install.add_argument("--record-sha256", action="store_true", dest="record_sha256",
                                help="Download sources that declare no sha256 and record the computed digest")
    assets_install.add_argument("--out-plan", type=Path, dest="out_plan",
                                help="Write the plan with recorded sha256 digests to this file")
    assets_prepare = assets_actions.add_parser("prepare", help="Check a plan against the store without downloading")
    assets_prepare.add_argument("plan_id", nargs="?")
    assets_prepare.add_argument("--plan", type=Path, help="Read the plan from this file or published id")
    assets_prepare.add_argument("--manifest", type=Path, help="Signed manifest; omit for an authored plan")
    assets_prepare.add_argument("--keyring", type=Path, help="Trusted keyring; required with --manifest")
    assets_prepare.add_argument("--store", type=Path, help="Store root; defaults to <data-dir>")
    assets_prepare.add_argument("--check", action="store_true", help="Only report status; never install or download")
    assets_prepare.add_argument("--apply", action="store_true",
                                help="Install the plan into the store before reporting status")
    prepare_source = assets_prepare.add_mutually_exclusive_group()
    prepare_source.add_argument("--lock", type=Path)
    prepare_source.add_argument("--from-capsule", type=Path)
    assets_status = assets_actions.add_parser("status", help="Report a plan's install readiness from the store")
    assets_status.add_argument("plan_id")
    assets_status.add_argument("--store", type=Path, help="Asset store root; defaults to <data-dir>")
    from .capsule.cli import capsule_parser
    capsule_parser(commands)
    from .remote_ops import remote_parser
    remote_parser(commands)

    plugin = commands.add_parser("plugin")
    plugin.add_argument("action", choices=["init", "check", "test", "build", "export-library", "install", "list", "refresh", "declarations", "remove", "enable", "disable", "restore"])
    plugin.add_argument("path", nargs="?")
    plugin.add_argument("--library-version", default="1.0.0")
    plugin.add_argument("--template", choices=["operator", "reader"], default="operator")
    library = commands.add_parser("library", help="Manage named Operon 5.0.0 operator-library branches and wheels")
    library.add_argument("action", choices=["install", "list", "remove", "publish"])
    library.add_argument("path", nargs="?")
    library.add_argument("--name", help="Library name; publish defaults to the manifest package name")
    library.add_argument("--version", help="Library version; publish defaults to the manifest package version")
    library.add_argument("--library-root", type=Path,
                         help="publish: library root (or one operator directory) to package in place")
    library.add_argument("--operator", help="publish: package only this operator id into an operator wheel")
    library.add_argument("--output", type=Path,
                         help="publish: output directory or wheel file; defaults to <library-root>/dist")
    routes = commands.add_parser("routes", help="Import a route collection built for the installed library")
    routes.add_argument("action", choices=["import"])
    routes.add_argument("path")
    schema = commands.add_parser("schema")
    schema.add_argument("name", choices=["operator", "package", "graph", "workspace", "workflow"])
    browse = commands.add_parser('browse', help='List a directory so an agent can pick a path')
    browse.add_argument('--path', help='Directory to list; defaults to the file system roots')
    browse.add_argument('--no-files', dest='files', action='store_false',
                        help='Return only directories')
    mcp = commands.add_parser("mcp")
    mcp.add_argument("--allow-run", action="store_true")
    mcp.add_argument("--read-only", action="store_true")
    mcp.add_argument("--allow-plugins", action="store_true")
    commands.add_parser('capabilities', help='Describe the service capabilities, versions and permission scopes')
    canvas = commands.add_parser('canvas', help='Prepare, inspect and run canvas plans through the shared host pool')
    canvas.add_argument('action', choices=['prepare', 'status', 'cancel', 'execute', 'history', 'outcome'])
    canvas.add_argument('value', nargs='?', help='Request id, or the workflow file for prepare')
    canvas.add_argument('--file', type=Path, help='Workflow YAML, graph JSON or bundle ZIP for prepare')
    canvas.add_argument('--request-id', help='Stable key for the same canvas preparation or execution')
    canvas.add_argument('--preparation-id', help='Preparation id returned by canvas prepare')
    canvas.add_argument('--intent', default='run', help='Execution intent handed to the canvas runner')
    canvas.add_argument('--output', help='Output the intent should produce')
    from .action_cli import add_actions_parser
    add_actions_parser(commands)
    return root


def execute(args):
    # Shell-relative selectors must be resolved before the shared profile policy
    # (whose relative paths are intentionally anchored to the application/home).
    if args.workspace is not None:
        args.workspace = args.workspace.expanduser().resolve()
    if args.command == 'run' and args.progress:
        args.wait = True
    if args.command == "examples":
        from .examples.cli import run as run_examples
        return run_examples(args)
    if args.command == 'actions':
        # Catalogue inspection and argument validation never start a service.
        from .action_cli import prepare_actions
        _action_result = prepare_actions(args)
        if (_action_result is not None or getattr(args, 'list', False)
                or getattr(args, '_action_described', False)):
            return _action_result
    if args.command == 'script':
        from .script_operators import inspect_script, parameter_candidates, extract_parameters, validate_script, export_script_package
        if args.path.suffix.lower() == '.json':
            document = json.loads(args.path.read_text(encoding='utf-8-sig'))
            snapshot = validate_script(document.get('script', document))
        else:
            snapshot = inspect_script(args.path)
        if args.action == 'package':
            if not args.output or not args.id or not args.title:
                raise ValueError('script package requires --output, --id and --title')
            return export_script_package(snapshot, args.output, operator_id=args.id, title=args.title,
                                         category=args.category, version=args.version)
        if args.action == 'inspect':
            return snapshot
        if args.action == 'parameters':
            if snapshot['language'] != 'python':
                raise ValueError('Automatic parameter candidates currently support Python')
            return {'candidates': parameter_candidates(snapshot['code'])}
        result = extract_parameters(snapshot, (args.names or '').split(','))
        if args.output:
            from src.web.storage import atomic_json
            atomic_json(args.output, result)
        return result
    if args.command == 'workflow' and args.action in ('init', 'lint', 'format'):
        from .workflow_spec import init_workflow, load_workflow, format_workflow
        if not args.value:
            raise ValueError('A workflow file or project directory is required')
        if args.action == 'init':
            return init_workflow(args.value)
        if args.action == 'format':
            return format_workflow(args.value, check=args.check)
        graph = load_workflow(args.value)
        return {'valid': True, 'nodes': len(graph['nodes']), 'edges': len(graph['edges']), 'name': graph['name']}
    if args.command == 'run' or args.command == 'jobs' and args.action == 'wait':
        import math
        if not math.isfinite(args.timeout) or args.timeout < 0:
            raise ValueError('timeout must be a finite non-negative number')
    if args.command in ('help', 'guide'):
        from .guidance import guide
        return guide(args.topic, if_sha256=args.if_sha256)
    if args.command == 'bootstrap':
        from .guidance import guide

        print(guide('bootstrap')['content'])
        return 0
    if args.command == 'serve':
        from .headless import serve
        return serve(profile_dir=args.profile_dir, workspace=args.workspace, data_dir=args.data_dir,
                     port=args.port, host=args.host, allow_remote=args.allow_remote)
    if args.command == 'gateway':
        return execute_gateway(args)
    if args.command == 'pool':
        return execute_pool(args)
    if args.command == "migrate":
        from .migrate import migrate
        return migrate(path=args.path, profile_dir=args.profile_dir, workspace=args.workspace,
                       data_dir=args.data_dir, manifest=args.manifest, apply=args.apply)
    if args.command == "assets":
        from .assets.plan import execute_assets
        return execute_assets(args)
    if args.command == "capsule":
        from .capsule.cli import execute_capsule
        return execute_capsule(args)
    if args.command == "remote":
        from .remote_ops import execute_remote
        return execute_remote(args)
    if args.command == "registry":
        if args.action == 'formats':
            from .format_migration import migrate
            if args.path is None:
                raise ValueError('registry formats requires an explicit source directory')
            return migrate(args.path, apply=args.apply)
        if args.path is not None or args.apply:
            raise ValueError('A source path and --apply are only valid for registry formats')
        from .registry import inventory, maintain
        if args.source_ref and args.action != "discover":
            raise ValueError("--source-ref is for static discovery only")
        os.environ["OPERON_REGISTRY_MAINTENANCE"] = "1"
        roots = [str(Path(path).resolve()) for path in args.route_root] if args.route_root else None
        return inventory(source_ref=args.source_ref, route_roots=roots) if args.action == "discover" else maintain(
            args.action, route_roots=roots, output_dir=args.output_dir, scope=args.scope)
    if args.command == "schema":
        if args.name == 'workflow':
            from .workflow_spec import json_schema
            return json_schema()
        from operon_sdk.protocol import Descriptor, PackageDescriptor
        from src.web.models import Graph, Workspace
        return {"operator": Descriptor, "package": PackageDescriptor, "graph": Graph, "workspace": Workspace}[args.name].model_json_schema()
    if args.command == "plugin":
        from . import developer
        from .plugins import PluginManager, run_process
        if args.action == "init":
            return developer.scaffold(args.path, args.template)
        if args.action == "check":
            return json.loads(run_process([sys.executable, "-m", "operon.developer", "check", Path(args.path).resolve()]))
        if args.action == "test":
            path = Path(args.path).resolve()
            environment = dict(os.environ, PYTHONPATH=os.pathsep.join([str(path), str(path / "src"), str(Path(__file__).resolve().parents[1])]))
            output = run_process([sys.executable, "-m", "pytest", "-q", path / "tests"], env=environment)
            return {"passed": True, "output": output}
        if args.action == "build":
            return developer.build(args.path)
        manager = PluginManager(data_directory(args.profile_dir, args.workspace, args.data_dir))
        if args.action == 'export-library':
            raise ValueError(
                'plugin export-library was removed in Operon 5.0.0; build libraries with '
                'python -m operon_library_builder build --source <seed> --output <dir>'
            )
        if args.action == "list":
            from .source_library import directories
            return {**manager.state(), "inbox": str(manager.inbox),
                    "source_directories": {kind: str(path) for kind, path in directories(manager.source_root).items()}}
        if args.action == "declarations":
            return manager.update_declarations(json.loads(Path(args.path).read_text(encoding="utf-8")))
        if args.action == "refresh":
            return manager.refresh()
        if args.action in {"enable", "disable", "restore"}:
            return manager.manage(args.path, args.action)
        return manager.install(args.path, remove=args.path if args.action == "remove" else None)
    if args.command == "library" and args.action == "publish":
        from .library_wheel import LibraryWheelError, build_library_wheel

        source = Path(args.library_root or args.path or ".").expanduser()
        root = source.resolve()
        if not root.exists():
            raise ValueError(f"library publish source does not exist: {root}")
        manifest = root / "operon" / "builtin_packages.json"
        default_name = default_version = None
        if manifest.is_file():
            document = json.loads(manifest.read_text(encoding="utf-8"))
            packages = document.get("packages") if isinstance(document, dict) else None
            if isinstance(packages, list) and packages and isinstance(packages[0], dict):
                default_name = packages[0].get("name")
                default_version = packages[0].get("version")
        name = args.name or default_name
        version = args.version or default_version
        if not name or not version:
            raise ValueError(
                "library publish requires --name/--version (or an operon/builtin_packages.json with a package)")
        output = Path(args.output).expanduser() if args.output else root / "dist"
        built = build_library_wheel(root, output, name=name, version=version,
                                    operator=args.operator or None)
        return {key: built[key] for key in (
            "path", "sha256", "size", "name", "version", "scope", "operator",
            "distribution", "operators", "readers", "files", "protocol_version",
            "library_sha256")}
    if args.command == "mcp":
        from .mcp_server import serve
        return serve(args)
    storage_payload = None
    if args.command == 'storage':
        from .storage import BrowseRequest, PreviewRequest, reference
        if not 1 <= args.pages <= 20:
            raise ValueError('storage --pages must be between 1 and 20')
        if args.action not in ('status', 'roots', 'close'):
            if not args.storage_id:
                raise ValueError('storage browse/stat/preview requires a configured storage ID')
            base = {'storage_id': args.storage_id, 'relative_path': args.path}
            if args.action == 'browse':
                storage_payload = BrowseRequest(**base, page_size=args.page_size, hidden=args.hidden).model_dump(mode='json')
            elif args.action == 'preview':
                storage_payload = PreviewRequest(**base, byte_limit=args.byte_limit, row_limit=args.row_limit).model_dump(mode='json')
            else:
                storage_payload = reference(args.storage_id, args.path).model_dump(mode='json')
    graph_file = (args.value if args.command == 'workflow' and args.action not in ('list', 'get')
                  else args.file if args.command == 'run'
                  or args.command == 'environment' and args.action in ('check', 'prepare') else None)
    # Reject malformed/missing projects before creating a persistent service.
    graph_value = read_graph_file(graph_file) if graph_file is not None else None
    if args.command == 'environment' and args.action in ('check', 'prepare') and graph_value is None:
        raise ValueError('environment check/prepare requires a workflow file')
    scopes = ['context'] if args.command in ('storage', 'plan') else ["context", "edit"]
    if args.command == 'plan' and args.action in ('submit', 'cancel', 'export', 'export-cancel'):
        scopes.append('run')
    if args.command == 'library':
        scopes.append('plugins')
    is_remote = bool(getattr(args, 'profile', '') or '')
    if args.command == 'resources' and args.action in ('download', 'link', 'unlink'):
        scopes.append('run' if is_remote else 'plugins')
    elif args.command == 'resources' and args.action == 'cancel':
        scopes.append('run')
    if args.command == 'environment' and args.action in ('install', 'retry', 'repair'):
        scopes.append('plugins')
    elif args.command == 'environment' and args.action == 'cancel':
        scopes.extend(['plugins', 'run'])
    if (args.command == 'workflow' and args.action == 'prepare-environment'
            or args.command == 'environment' and args.action == 'prepare'):
        if graph_value is None:
            raise ValueError('workflow prepare-environment requires a graph, YAML or bundle file')
        scopes.append('plugins')
    if (args.command == 'viewers' and args.action in ('configure', 'default')
            or args.command == 'artifacts' and args.action in ('open', 'prepare-viewer')):
        scopes.append('run')
    if args.command == 'run' or args.command == 'jobs' and args.action == 'cancel' or args.command == 'service' and args.action == 'stop' or args.command == 'servers' and args.action in ('connect', 'install'):
        scopes.append("run")
    if args.command == 'canvas' and args.action in ('prepare', 'cancel', 'execute'):
        scopes.append("run")
    if args.command == 'actions':
        from .action_cli import resolve as _resolve_action, scopes_for as _action_scopes
        try:
            scopes.extend(_action_scopes(_resolve_action(getattr(args, 'id', None))))
        except Exception:
            pass
    directory = data_directory(args.profile_dir, args.workspace, args.data_dir)
    from src.web.profile import resolve_profile
    profile = resolve_profile(Path(__file__).resolve().parents[1], profile_dir=args.profile_dir, workspace=args.workspace, data_dir=args.data_dir)
    plan_payload = _plan_payload(args, profile.workspace) if args.command == 'plan' else None
    if args.command == 'service' and args.action == 'status':
        from .client import instances
        return {'instances': [{k: v for k, v in instance.items() if k != 'secret'} for instance in instances(directory)]}
    client = Client(directory, instance=args.instance, name="Operon CLI", scopes=scopes,
                    auto_start=not (args.command == 'service' and args.action == 'stop'), workspace=profile.workspace,
                    require_api=1 if args.command in ('operators', 'workflow', 'environment', 'engine', 'jobs', 'artifacts', 'servers', 'service', 'viewers', 'routes', 'library', 'storage', 'plan', 'capabilities', 'canvas', 'browse', 'actions') or args.command == 'run' and (args.file or args.workflow) else 0)
    try:
        if args.command == 'actions':
            from .action_cli import execute_actions
            return execute_actions(args, client)
        if args.command == 'plan':
            if args.action == 'export':
                return client.request('/v1/plan-exports', plan_payload)
            if args.action == 'export-lookup':
                return client.request('/v1/plan-exports/lookup?' + urlencode({'request_id': args.value}))
            if args.action in ('export-status', 'export-cancel'):
                path = '/v1/plan-exports/' + quote(args.value, safe='')
                return client.request(path + '/cancel', {}) if args.action == 'export-cancel' else client.request(path)
            if args.action == 'compile':
                result = client.request('/v1/plans/compile', plan_payload)
                if args.output:
                    from src.web.storage import atomic_json
                    atomic_json(args.output.expanduser().resolve(), result)
                return result
            if args.action == 'submit':
                return client.request('/v1/plans', plan_payload)
            path = '/v1/plans/' + quote(args.value, safe='')
            if args.action in ('events', 'attempts', 'artifacts', 'logs'):
                from .contracts.plan_operations import PlanEventsQuery, PlanPageQuery, PlanLogsQuery
                if args.action == 'logs':
                    query = PlanLogsQuery(attempt_id=args.attempt_id, offset=args.offset,
                        max_bytes=args.max_bytes if args.max_bytes is not None else 16384, encoding=args.encoding)
                else:
                    model = PlanEventsQuery if args.action == 'events' else PlanPageQuery
                    after = int(args.after or 0) if args.action == 'events' else (args.after or '')
                    query = model(after=after, limit=args.limit,
                                  max_bytes=args.max_bytes if args.max_bytes is not None else 32768)
                return client.request(path + '/' + args.action + '?' + urlencode(query.model_dump()))
            return client.request(path + '/cancel', {}) if args.action == 'cancel' else client.request(path)
        if args.command == 'storage':
            if args.action == 'roots':
                return client.request('/v1/storage/roots')
            if args.action == 'close':
                return client.request('/v1/storage/browse/close', {})
            if args.action == 'status':
                return client.request('/v1/storage/status')
            if args.action != 'browse':
                return client.request('/v1/storage/' + args.action, storage_payload)
            pages = []
            for _ in range(args.pages):
                page = client.request('/v1/storage/browse', storage_payload)
                pages.append(page)
                if page['complete']:
                    break
                storage_payload = {**storage_payload, 'cursor': page['next_cursor']}
            # Each CLI invocation has its own authenticated connection. Do not
            # return a cursor which will immediately expire on client.close().
            cursor = pages[-1]['next_cursor']
            if cursor:
                client.request('/v1/storage/browse/cancel', {'cursor': cursor})
            for page in pages:
                page['next_cursor'] = None
            complete = pages[-1]['complete']
            return {'pages': pages, 'complete': complete, 'cursor_closed': True,
                    'next_actions': [] if complete else [{'action': 'restart_browse',
                        'message': 'The requested page bound was reached; increase --pages (maximum 20) or use the paginated API for a longer session'}]}
        if args.command == 'library':
            if args.action == 'list':
                return client.request('/v1/libraries')
            if args.action == 'remove':
                target = args.name or args.path
                if not target:
                    raise ValueError('library remove requires a library branch name')
                return client.request('/v1/libraries/' + quote(str(target), safe=''), method='DELETE')
            if not args.path:
                raise ValueError('library install requires a bundle path')
            path = Path(args.path).expanduser().resolve()
            payload = {'path': str(path)}
            if args.name:
                payload['name'] = args.name
            if args.version:
                payload['version'] = args.version
            return client.request('/v1/libraries/install', payload)
        if args.command == 'routes':
            path = Path(args.path).expanduser().resolve()
            return client.request('/v1/routes/import-collection', {'path': str(path)})
        if args.command == 'environment':
            if args.action == 'list':
                profile_id = getattr(args, 'profile', '') or ''
                path = ('/remote/' + quote(profile_id, safe='') + '/environments') if profile_id else '/v1/environments'
                return client.request(path)
            if args.action == 'status':
                names = list(getattr(args, 'names', []) or [])
                leading = getattr(args, 'file', None)
                if leading is not None:
                    names.insert(0, str(leading))
                target = names[0] if names else ''
                profile_id = getattr(args, 'profile', '') or ''
                root = ('/remote/' + quote(profile_id, safe='') + '/environments') if profile_id else '/v1/environments'
                if not target:
                    return client.request('/v1/environment')
                data = client.request(root)
                item = (data.get('environments') or {}).get(target)
                if item is None:
                    raise ValueError('unknown isolated environment: ' + target)
                return item
            if args.action in ('install', 'cancel', 'repair'):
                names = list(getattr(args, 'names', []) or [])
                leading = getattr(args, 'file', None)
                if leading is not None:
                    names.insert(0, Path(leading).name if isinstance(leading, Path) else str(leading))
                if not names and args.action != 'install':
                    raise ValueError('At least one environment name is required')
                profile_id = getattr(args, 'profile', '') or ''
                prefix = ('/remote/' + quote(profile_id, safe='')) if profile_id else '/v1'
                if args.action == 'install':
                    return client.request(prefix + '/environments/prepare',
                                          {'names': names} if names else {})
                suffix = '/environments/' + quote(names[0], safe='')
                return client.request(prefix + suffix + ('/repair' if args.action == 'repair' else '/cancel'), {})
            if args.action == 'dependency':
                names = list(getattr(args, 'names', []) or [])
                if getattr(args, 'file', None) is not None:
                    names = [str(args.file)] + names
                name = names[0] if names else ''
                kind = args.kind or (names[1] if len(names) > 1 else '')
                requirement = args.requirement or (names[2] if len(names) > 2 else '')
                if not (name and kind and requirement):
                    raise ValueError(
                        'usage: operon environment dependency <name> <kind> <requirement>')
                profile_id = getattr(args, 'profile', '') or ''
                suffix = ('/environments/' + quote(name, safe='') + '/dependencies/download')
                path = ('/remote/' + quote(profile_id, safe='') + suffix) if profile_id else '/v1' + suffix
                return client.request(path, {'kind': kind, 'name': requirement})
            if args.action == 'retry':
                names = list(getattr(args, 'names', []) or [])
                name = names[0] if names else ''
                if not name and getattr(args, 'file', None) is not None:
                    name = str(args.file)
                if not name:
                    raise ValueError('usage: operon environment retry <name>')
                profile_id = getattr(args, 'profile', '') or ''
                suffix = '/environments/' + quote(name, safe='') + '/retry'
                path = ('/remote/' + quote(profile_id, safe='') + suffix) if profile_id else '/v1' + suffix
                return client.request(path, {})
            if args.action == 'log':
                names = list(getattr(args, 'names', []) or [])
                name = names[0] if names else ''
                if not name and getattr(args, 'file', None) is not None:
                    name = str(args.file)
                if not name:
                    raise ValueError('usage: operon environment log <name>')
                profile_id = getattr(args, 'profile', '') or ''
                suffix = '/environments/' + quote(name, safe='') + '/log'
                path = ('/remote/' + quote(profile_id, safe='') + suffix) if profile_id else '/v1' + suffix
                return client.request(path + '?' + urlencode({'limit': args.limit}), method='GET')
            if args.action == 'status':
                return client.request('/v1/environment')
            payload = {'graph': graph_value}
            if args.action == 'check':
                payload['require_files'] = args.require_files
            if args.action == 'check' and not args.require_files:
                return client.request('/v1/workflows/check-environment', {'graph': graph_value})
            return client.request('/v1/workflows/' + ('validate' if args.action == 'check' else 'prepare-environment'), payload)
        if args.command == 'resources':
            if args.action == 'limits':
                return client.request('/v1/resources')
            profile_id = getattr(args, 'profile', '') or ''
            prefix = ('/remote/' + quote(profile_id, safe='') + '/resources') if profile_id else '/v1/large-resources'
            if args.action == 'list':
                return client.request(prefix)
            name = args.name or ''
            if not name:
                raise ValueError('A resource name is required')
            if args.action == 'download':
                payload = {'root': args.root or None, 'overwrite': bool(args.replace),
                           'unit': args.unit or None}
                return client.request(prefix + '/' + quote(name, safe='') + '/download', payload)
            if args.action == 'link':
                if not args.source:
                    raise ValueError('--source is required for link')
                return client.request(prefix + '/' + quote(name, safe='') + '/link',
                                      {'source': args.source, 'replace': bool(args.replace),
                                       'unit': args.unit or None})
            if args.action == 'unlink':
                return client.request(prefix + '/' + quote(name, safe='') + '/link?' +
                                      urlencode({'unit': args.unit or 'tree'}), {},
                                      method='DELETE')
            if args.action == 'cancel':
                return client.request(prefix + '/' + quote(name, safe='') + '/cancel', {})
            return client.request(prefix + '/' + quote(name, safe='') + '/log?' +
                                  urlencode({'limit': int(args.limit)}))
        if args.command == 'engine':
            if args.action == 'status':
                return client.request('/v1/engine')
            return client.request(f'/v1/engine/events?after={int(args.after)}&limit={int(args.limit)}')
        if args.command == 'service':
            return client.request('/v1/service/stop', {}) if args.action == 'stop' else client.request('/v1/service')
        if args.command == 'browse':
            body = {'files': bool(args.files)}
            if args.path:
                body['path'] = args.path
            return client.request('/browse', body)

        if args.command == 'capabilities':
            return client.request('/v1/capabilities')
        if args.command == 'canvas':
            if args.action == 'history':
                return client.request('/v1/canvas-plans/history')
            if args.action == 'prepare':
                request_id = args.request_id
                if not request_id:
                    raise ValueError('canvas prepare requires --request-id')
                target = args.file or args.value
                if not target:
                    raise ValueError('canvas prepare requires a workflow file')
                return client.request('/v1/canvas-plans/prepare',
                                      {'graph': read_graph_file(target), 'request_id': request_id})
            if args.action == 'execute':
                if not args.preparation_id:
                    raise ValueError('canvas execute requires --preparation-id')
                if not args.request_id:
                    raise ValueError('canvas execute requires --request-id')
                return client.request('/v1/canvas-plans/execute',
                                      {'preparation_id': args.preparation_id,
                                       'request_id': args.request_id,
                                       'action': args.intent, 'output': args.output})
            request_id = args.request_id or args.value
            if not request_id:
                raise ValueError('A canvas request id is required')
            if args.action == 'cancel':
                return client.request('/v1/canvas-plans/cancel', {'request_id': request_id})
            return client.request('/v1/canvas-plans/' + args.action + '?' +
                                  urlencode({'request_id': request_id}))
        if args.command == 'workflow':
            if args.action == 'list':
                return client.request('/v1/workflows?' + urlencode({'view': args.view}))
            if args.action == 'get':
                return client.request('/v1/workflows/' + quote(args.value or '', safe=''))
            graph = graph_value
            payload = {'graph': graph}
            if args.action == 'save':
                payload.update(workflow_id=args.id, expected_version=args.expected_version)
                return client.request('/v1/workflows', payload)
            if args.action == 'export':
                if not args.output:
                    raise ValueError('workflow export requires --output')
                if args.format in ('yaml', 'portable'):
                    prepared = client.request('/v1/workflows/prepare', payload)
                    if args.format == 'yaml':
                        from .workflow_spec import export_workflow
                        return export_workflow(prepared, args.output)
                    from .portable import export_portable
                    return export_portable(prepared, args.output, runtime_dir=args.runtime_dir)
                return client.download('/v1/workflows/export', args.output, payload)
            if args.action == 'validate':
                payload['require_files'] = args.require_files
            result = client.request('/v1/workflows/' + args.action, payload)
            if args.action == 'prepare':
                client.request('/v1/workflows/validate', {'graph': result, 'require_files': args.require_files})
                if args.output:
                    if args.format == 'yaml':
                        from .workflow_spec import export_workflow
                        export_workflow(result, args.output)
                    else:
                        from src.web.storage import atomic_json
                        args.output.parent.mkdir(parents=True, exist_ok=True)
                        atomic_json(args.output, result)
            return result
        if args.command == 'run' and (args.file or args.workflow):
            if args.document or (args.file and args.workflow):
                raise ValueError('Choose a file, a saved workflow, or a canvas document, not multiple sources')
            payload = {'graph': graph_value} if args.file else {'workflow_id': args.workflow, 'expected_version': args.expected_version}
            if args.request_id:
                payload['request_id'] = args.request_id
            if args.tree:
                payload['tree_fp'] = args.tree
            job = client.request('/v1/jobs', payload)
            from .agent_views import job_view
            view = 'brief' if args.brief else 'full'
            return _wait_job(client, job, args.timeout, view=view, progress=args.progress) if args.wait else job_view(job, view)
        if args.command == 'run' and not args.document:
            raise ValueError('run requires a workflow file, --workflow, or --document with --expected-revision')
        if args.command == 'viewers':
            if args.action == 'list':
                return client.request('/v1/viewers' + ('?refresh=true' if args.refresh else ''))
            if args.action == 'default':
                if not args.id:
                    raise ValueError('A file extension is required, for example .hic')
                return client.request('/v1/viewers/default', {'extension': args.id, 'viewer': args.viewer})
            if not args.id:
                raise ValueError('A viewer ID is required')
            return client.request('/v1/viewers/' + quote(args.id, safe='') + '/configure', {'executable': args.executable})
        if args.command == 'artifacts':
            prefix = '/v1/jobs/' + quote(args.job, safe='')
            if args.action == 'list':
                return client.request(prefix + '/artifacts')
            if not args.id:
                raise ValueError('An artifact ID or report index is required')
            if args.action in ('viewers', 'open', 'prepare-viewer'):
                if not args.role:
                    raise ValueError('A retained file --role is required')
                path = prefix + '/artifacts/' + quote(args.id, safe='')
                if args.action == 'viewers':
                    return client.request(path + '/viewers?' + urlencode({'role': args.role}))
                if args.action == 'open':
                    return client.request(path + '/open-viewer', {'role': args.role, 'viewer': args.viewer})
                return client.request(path + '/prepare-viewer', {'role': args.role})
            if args.action in ('report', 'figure'):
                path = prefix + '/reports/' + str(int(args.id))
                if args.action == 'figure':
                    path += '/figure?' + urlencode({k: v for k, v in {'format': args.format, 'figure_id': args.figure_id}.items() if v})
            else:
                path = prefix + '/artifacts/' + quote(args.id, safe='')
                if args.action == 'preview':
                    path += '/preview'
                elif args.action == 'copy':
                    path += '/file' + ('?' + urlencode({'role': args.role}) if args.role else '')
                if args.action in ('get', 'preview'):
                    return client.request(path)
            if not args.output:
                raise ValueError('Copying an artifact/report/figure requires --output')
            return client.download(path, args.output)
        if args.command == 'servers':
            if args.action == 'list':
                return client.request('/v1/remotes')
            if args.action == 'save':
                return client.request('/v1/remotes', json.loads(Path(args.value).read_text(encoding='utf-8')))
            if args.action in ('install', 'setup'):
                target = '/remote/' + quote(args.value or '', safe='') + '/' + args.action
                return client.request(target) if args.action == 'setup' else client.request(target, {})
            payload = {'fingerprint': args.fingerprint} if args.action == 'trust' else (json.load(sys.stdin) if args.credentials_stdin else {})
            return client.request('/v1/remotes/' + quote(args.value or '', safe='') + '/' + args.action, payload)
        if args.command == "sessions":
            return client.sessions()
        if args.command == "operators":
            if args.action == 'list':
                # Preserve the original CLI catalog shape for existing scripts;
                # search is the bounded, agent-oriented discovery operation.
                return client.request('/catalog')
            if args.action == 'describe':
                if not args.id:
                    raise ValueError('operators describe requires an operator/Reader ID')
                result = client.request('/v1/operators/describe', {'ids': args.id.split(','), 'sections': args.section,
                                        'generation': args.generation, 'view': args.view or 'schema'})
                if len(result['items']) == 1:
                    item = result['items'][0]
                    return {**item['descriptor'], 'documentation': item['documentation'], 'generation': result['generation']}
                return result
            query = {'query': args.query or (args.id or ''), 'limit': args.limit, 'offset': args.offset, 'view': args.view or 'brief'}
            query.update({k: v for k, v in {'kind': args.kind, 'category': args.category}.items() if v})
            return client.request('/v1/operators?' + urlencode(query))
        if args.command == "context":
            return client.context(args.session, args.scope)
        if args.command == "jobs":
            if args.action == 'list':
                return client.request('/v1/jobs')
            if not args.id:
                raise ValueError('A job ID is required')
            path = '/v1/jobs/' + quote(args.id, safe='')
            if args.action == 'parameters':
                return client.request(path + '/parameters')
            if args.action == 'logs':
                cursor = args.offset
                while True:
                    value = client.request(path + '/logs?' + urlencode({'offset': cursor, 'limit': args.limit, 'encoding': args.encoding}))
                    if not args.follow:
                        return value
                    print(json.dumps(value, ensure_ascii=False), flush=True)
                    cursor = value['offset']
                    if value['done']:
                        return None
                    time.sleep(.4)
            from .agent_views import job_view
            view = 'brief' if args.brief else args.view
            if args.action == 'cancel':
                return job_view(client.request(path + '/cancel', {}), view)
            job = client.request(path + '?view=' + view)
            return _wait_job(client, job, args.timeout, view=view) if args.action == 'wait' else job
        if args.command == "graph" and args.action == "validate":
            return client.request("/validate", {"graph": read_graph_file(args.file)})
        session = client.session(args.session)
        if args.command == "events":
            cursor = args.after
            while True:
                result = client.request(f"/sessions/{session}/events?" + urlencode({'after': cursor, 'limit': args.limit}))
                if args.action == "get":
                    return result
                if result["reset"]:
                    print(json.dumps({"type": "reset", "seq": result["seq"]}), flush=True)
                for event in result["events"]:
                    print(json.dumps(event, ensure_ascii=False), flush=True)
                cursor = result.get('next_cursor', result['seq'])
                time.sleep(.35)
        if args.command == "graph" and args.action == "get":
            snapshot = client.request(f"/sessions/{session}")
            if args.document:
                return next(doc for doc in snapshot["workspace"]["documents"] if doc["id"] == args.document)
            return snapshot
        if args.command == 'graph' and args.action == 'diff':
            if not args.transaction_id:
                raise ValueError('graph diff requires --transaction-id from an edit receipt or event')
            return client.request(f'/sessions/{session}/transactions/' + quote(args.transaction_id, safe='') + '?'
                                  + urlencode({'offset': args.offset, 'limit': args.limit}))
        if args.expected_revision is None:
            raise ClientError("Edits require --expected-revision from the context snapshot", "revision_required")
        payload = {"expected_revision": args.expected_revision, "document_id": args.document}
        if args.command == "run":
            if args.request_id:
                payload['request_id'] = args.request_id
            job = client.request(f"/sessions/{session}/run", payload)
            from .agent_views import job_view
            view = 'brief' if args.brief else 'full'
            return _wait_job(client, job, args.timeout, view=view, progress=args.progress) if args.wait else job_view(job, view)
        if args.action == "open":
            payload["graph"] = read_graph_file(args.file)
        elif args.action == "apply":
            value = json.loads(args.file.read_text(encoding="utf-8"))
            payload.update(commands=value if isinstance(value, list) else value["commands"], request_id=args.request_id)
        elif args.action == "redo":
            payload["redo"] = True
        if args.action in ('undo', 'redo') and args.transaction_id:
            payload['transaction_id'] = args.transaction_id
        return client.request(f"/sessions/{session}/{'undo' if args.action == 'redo' else args.action}", payload)
    finally:
        client.close()


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["tree"]:
        from .tree_cli import main as tree_main
        return tree_main(raw[1:])
    from .installation_maintenance import require_idle
    require_idle()
    from .installation import configure_environment
    configure_environment(Path(__file__).resolve().parents[1])
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    # Accept common global selectors anywhere, including after a subcommand.
    argv = list(sys.argv[1:] if argv is None else argv)
    # Registry-declared aliases (operon library package) become operon actions.
    from .action_cli import rewrite_aliases
    argv = rewrite_aliases(argv)
    global_args, rest = [], []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item in ("--profile-dir", "--workspace", "--data-dir", "--instance", "--session") and index + 1 < len(argv):
            global_args.extend(argv[index:index+2]); index += 2
        elif item in ('--json', '--compact'):
            global_args.append(item); index += 1
        else:
            rest.append(item); index += 1
    args = parser().parse_args(global_args + rest)
    if args.command == 'selfcheck':
        from .selfcheck import cli as selfcheck_cli
        return selfcheck_cli(json_output=args.json, stable_root=args.stable_root)
    try:
        # MCP and JSONL streams own stdout; imports/calculation logs elsewhere
        # are redirected so clients always receive a parseable JSON document.
        if (args.command in ('mcp', 'events', 'serve', 'assets', 'actions')
                or args.command == 'jobs' and args.action == 'logs' and args.follow):
            result = execute(args)
        else:
            with redirect_stdout(sys.stderr):
                result = execute(args)
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.compact else 2,
                             **({'separators': (',', ':')} if args.compact else {})))
            if args.command == 'registry' and args.action == 'formats' and result['review_required']:
                raise SystemExit(2)
            if args.command == "registry" and (result.get("errors") or (args.action == "check" and result["changed"])):
                raise SystemExit(1)
            if args.command == 'workflow' and args.action == 'format' and args.check and result['changed']:
                raise SystemExit(1)
            if ((args.command == 'workflow' and args.action in ('validate', 'prepare-environment')
                 or args.command == 'environment' and args.action in ('check', 'prepare'))
                    and result.get('readiness', {}).get('status') != 'ready'):
                raise SystemExit(1)
            if args.command == 'run' and args.wait or args.command == 'jobs' and args.action == 'wait':
                if result.get('wait_timed_out'):
                    raise SystemExit(124)
                if result.get('status') not in ('complete',):
                    raise SystemExit(1)
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as error:
        if args.command in ('serve', 'pool'):
            import traceback
            traceback.print_exc(file=sys.stderr)
        code = getattr(error, "code", "invalid_request")
        print(json.dumps({"error": {"code": code, "message": str(error), "details": getattr(error, "details", None)}}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(3 if code == "revision_conflict" else 4 if code in ("not_connected", "ambiguous_session", "no_active_session") else 2)
