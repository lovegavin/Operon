"""Historical CLI reads and rejection of former MCP operations by the current service."""
import asyncio
import json
from pathlib import Path

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from operonsi import cli, mcp_server
from operonsi.accounts import Accounts

ROOT = Path(__file__).resolve().parents[1]

RETIRED = (
    "operonsi_capabilities",
    "operonsi_browse",
    "operonsi_service_status",
    "operonsi_service_stop",
    "operonsi_engine_status",
    "operonsi_engine_events",
    "operonsi_environment_status",
    "operonsi_resource_limits",
    "operonsi_job_parameters",
    "operonsi_viewers",
    "operonsi_viewer_configure",
    "operonsi_viewer_default",
    "operonsi_viewer_prepare",
    "operonsi_storage_roots",
    "operonsi_storage_browse",
    "operonsi_storage_stat",
    "operonsi_storage_preview",
    "operonsi_storage_close",
    "operonsi_storage_status",
    "operonsi_plugins",
    "operonsi_remote_save",
    "operonsi_remote_connect",
    "operonsi_remote_trust",
    "operonsi_remote_library_plan",
    "operonsi_remote_library_status",
    "operonsi_remote_library_sync",
    "operonsi_environment_dependency_install",
    "operonsi_resource_download",
    "operonsi_canvas_prepare",
    "operonsi_canvas_status",
    "operonsi_canvas_cancel",
    "operonsi_canvas_execute",
    "operonsi_canvas_history",
    "operonsi_canvas_outcome",
    "operonsi_context",
    "operonsi_apply",
    "operonsi_submit",
    "operonsi_viewer",
    "operonsi_plan_compile",
    "operonsi_plan_submit",
    "operonsi_plan_export",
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
    source = (ROOT / 'operonsi' / 'bridge.py').read_text(encoding='utf-8')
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
