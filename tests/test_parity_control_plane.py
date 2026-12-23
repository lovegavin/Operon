"""Historical CLI reads and rejection of former MCP operations by the current service."""
import asyncio
import json
from pathlib import Path

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from operon import cli, mcp_server
from operon.accounts import Accounts

ROOT = Path(__file__).resolve().parents[1]

RETIRED = (
    "operon_capabilities",
    "operon_browse",
    "operon_service_status",
    "operon_service_stop",
    "operon_engine_status",
    "operon_engine_events",
    "operon_environment_status",
    "operon_resource_limits",
    "operon_job_parameters",
    "operon_viewers",
    "operon_viewer_configure",
    "operon_viewer_default",
    "operon_viewer_prepare",
    "operon_storage_roots",
    "operon_storage_browse",
    "operon_storage_stat",
    "operon_storage_preview",
    "operon_storage_close",
    "operon_storage_status",
    "operon_plugins",
    "operon_remote_save",
    "operon_remote_connect",
    "operon_remote_trust",
    "operon_remote_library_plan",
    "operon_remote_library_status",
    "operon_remote_library_sync",
    "operon_environment_dependency_install",
    "operon_resource_download",
    "operon_canvas_prepare",
    "operon_canvas_status",
    "operon_canvas_cancel",
    "operon_canvas_execute",
    "operon_canvas_history",
    "operon_canvas_outcome",
    "operon_context",
    "operon_apply",
    "operon_submit",
    "operon_viewer",
    "operon_plan_compile",
    "operon_plan_submit",
    "operon_plan_export",
)


def test_authenticated_mcp_rejects_historical_tools_and_exposes_capsule_operations(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("owner", "owner", password="Local-Plan-Test-12345")
    key = accounts.issue_mcp_key("owner")["key"]

    async def check():
        async with create_connected_server_and_client_session(mcp_server.build_server(tmp_path, key)) as session:
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert {"analysis__save", "analysis__build", "analysis__run", "analysis__export"} <= names
            assert names.isdisjoint(RETIRED)
            for name in (*RETIRED, "plan.submit", "canvas.execute", "plan__submit", "canvas__execute"):
                reply = await session.call_tool(name, {})
                assert reply.isError
                assert json.loads(reply.content[0].text)["error"]["code"] == "tool_unknown"

    asyncio.run(check())


class RecordingClient:
    instances = []

    def __init__(self, directory, **kwargs):
        self.calls = []
        self.scopes = list(kwargs.get('scopes') or [])
        RecordingClient.instances.append(self)

    def request(self, *args, **kwargs):
        self.calls.append(args)
        return {'ok': True}

    def close(self):
        pass


def run(monkeypatch, tmp_path, argv):
    monkeypatch.setattr(cli, 'Client', RecordingClient)
    RecordingClient.instances = []
    cli.execute(cli.parser().parse_args(['--workspace', str(tmp_path)] + argv))
    client = RecordingClient.instances[-1]
    return client.calls, client


# argv -> expected HTTP call
CLI_FORWARDS = {
    ('capabilities',): ('/v1/capabilities',),
    ('engine', 'status'): ('/v1/engine',),
    ('engine', 'events', '--after', '3'): ('/v1/engine/events?after=3&limit=200',),
    ('jobs', 'parameters', 'job-1'): ('/v1/jobs/job-1/parameters',),
    ('resources', 'limits'): ('/v1/resources',),
    ('storage', 'roots'): ('/v1/storage/roots',),
    ('storage', 'close'): ('/v1/storage/browse/close', {}),
    ('environment', 'retry', 'web'): ('/v1/environments/web/retry', {}),
    ('environment', 'retry', 'web', '--profile', 'box'):
        ('/remote/box/environments/web/retry', {}),
    ('environment', 'dependency', 'web', 'pip', 'numpy', '--profile', 'box'):
        ('/remote/box/environments/web/dependencies/download',
         {'kind': 'pip', 'name': 'numpy'}),
    ('resources', 'download', 'genome', '--profile', 'box'):
        ('/remote/box/resources/genome/download',
         {'root': None, 'overwrite': False, 'unit': None}),
    ('servers', 'install', 'box'): ('/remote/box/install', {}),
    ('servers', 'setup', 'box'): ('/remote/box/setup',),
    ('browse', '--path', '/tmp'): ('/browse', {'files': True, 'path': '/tmp'}),
    ('canvas', 'history'): ('/v1/canvas-plans/history',),
    ('canvas', 'status', 'r'): ('/v1/canvas-plans/status?request_id=r',),
    ('canvas', 'outcome', '--request-id', 'r'): ('/v1/canvas-plans/outcome?request_id=r',),
}


@pytest.mark.parametrize('argv', list(CLI_FORWARDS))
def test_cli_verb_forwards_to_the_shared_route(monkeypatch, tmp_path, argv):
    calls, _ = run(monkeypatch, tmp_path, list(argv))
    assert calls == [CLI_FORWARDS[argv]]


@pytest.mark.parametrize("action", ["prepare", "execute", "cancel"])
def test_cli_cannot_send_canvas_writes(action):
    with pytest.raises(SystemExit) as failure:
        cli.parser().parse_args(["canvas", action, "--request-id", "r"])
    assert failure.value.code == 2


@pytest.mark.parametrize("command", [["history"], ["status", "id"], ["outcome", "--request-id", "id"]])
def test_cli_canvas_history_needs_context_only(monkeypatch, tmp_path, command):
    _, client = run(monkeypatch, tmp_path, ['canvas', *command])
    assert client.scopes == ['context']


def test_cli_parser_accepts_every_parity_verb():
    for command, action in (('environment', 'retry'), ('storage', 'roots'),
                            ('storage', 'close'), ('jobs', 'parameters'),
                            ('servers', 'install'), ('servers', 'setup'),
                            ('resources', 'limits')):
        assert cli.parser().parse_args([command, action]).action == action
    assert cli.parser().parse_args(['capabilities']).command == 'capabilities'
    for action in ('status', 'history', 'outcome'):
        assert cli.parser().parse_args(['canvas', action]).action == action


def test_agent_bridge_exposes_the_parity_routes():
    source = (ROOT / 'operon' / 'bridge.py').read_text(encoding='utf-8')
    for route in ('/api/agent/browse',
                  '/api/agent/remote/{key}/browse',
                  '/api/agent/remote/{key}/library/plan',
                  '/api/agent/remote/{key}/library/status',
                  '/api/agent/remote/{key}/library/sync',
                  '/api/agent/remote/{key}/environments/{name}/retry',
                  '/api/agent/remote/{key}/environments/{name}/cancel',
                  '/api/agent/remote/{key}/environments/{name}/dependencies/download',
                  '/api/agent/remote/{key}/resources/{name}/download'):
        assert route in source, route
