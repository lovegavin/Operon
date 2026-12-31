"""The display rename must not strand existing commands or canvas sessions."""
import asyncio
import importlib
from pathlib import Path
import subprocess
import sys
import tomllib
from types import SimpleNamespace

import pytest

from operonsi.client import Client, ClientError
from operonsi.documents import DocumentHub


ROOT = Path(__file__).resolve().parents[1]


def test_new_and_legacy_console_aliases_target_the_same_cli(tmp_path):
    manifest = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    aliases = manifest['project']['scripts']
    assert aliases['operonsi'] == aliases['operonsi'] == 'operonsi.cli:main'
    module, function = aliases['operonsi'].split(':')
    assert callable(getattr(importlib.import_module(module), function))
    # The historical module invocation still handles the new advertised command surface.
    result = subprocess.run([sys.executable, '-m', 'operonsi', '--help'], cwd=ROOT,
                            capture_output=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0 and 'usage: operonsi ' in result.stdout
    assert not (tmp_path / '.studio').exists()


def test_mcp_display_name_changes_without_renaming_existing_tools():
    from operonsi.mcp_server import create_server
    server = create_server(SimpleNamespace())
    assert server.name == 'OperonSI'
    names = {tool.name for tool in asyncio.run(server.list_tools())}
    assert {'operonsi_context', 'operonsi_apply', 'operonsi_workflow_prepare_environment', 'operonsi_submit'} <= names


def test_new_session_display_name_and_legacy_session_identity_coexist(tmp_path):
    service = SimpleNamespace(directory=tmp_path, routes=SimpleNamespace(save_workspace=lambda _: None))
    hub = DocumentHub(service)
    workspace = {'schema_version': 1, 'active_id': 'main', 'documents': [{'id': 'main', 'graph': {'nodes': [], 'edges': []}}]}
    old = hub.create(workspace, name='OperonSI Studio')
    new = hub.create(workspace)
    assert old['name'] == 'OperonSI Studio' and new['name'] == 'OperonSI'
    restored = DocumentHub(service)
    assert restored.get(old['id'])['name'] == 'OperonSI Studio'
    assert restored.get(new['id'])['name'] == 'OperonSI'
    assert old['id'] != new['id']


def test_missing_service_advertises_operonsi_without_changing_error_code(tmp_path, monkeypatch):
    monkeypatch.setattr('operonsi.client.instances', lambda _: [])
    with pytest.raises(ClientError) as failure:
        Client(tmp_path)
    assert failure.value.code == 'not_connected'
    assert 'operonsi serve' in str(failure.value) and 'OperonSI Studio' not in str(failure.value)
