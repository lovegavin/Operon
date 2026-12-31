from extension_fixtures import write_extension
"""Drop-ins are validated transactions, with real workers and version retention."""
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from operonsi.dropins import single_file_wheel, snapshot
from operonsi.plugins import PluginManager, run_process
from operonsi.bytecode import io_path
from src.web.api import create_app
from src.web.models import Graph
from src.web.service import Settings
from test_packages import run_worker

ROOT = Path(__file__).resolve().parents[1]
REPORT = '''from operonsi_sdk import Step
class Hello(Step):
    name = "lab.hello"
    category = "Quality control"
    icon = "CheckCircle"
    input_contracts = []
    output_contract = {"mode": "report"}
    parameters_schema = {"type": "object"}
    def run(self, ctx, inputs): pass
    def export(self, ctx): return {"value": 1}
'''


def test_single_file_dropin_manifest_upgrades_legacy_descriptor(tmp_path):
    source = tmp_path / 'legacy.py'
    write_extension(source, "OPERONSI_PLUGIN = {'name': 'lab-legacy'}\n" + REPORT)
    wheel = single_file_wheel(source, tmp_path / 'wheels')
    with zipfile.ZipFile(wheel) as archive:
        manifest_name = next(name for name in archive.namelist() if name.endswith('.dist-info/operonsi.json'))
        manifest = json.loads(archive.read(manifest_name))
    assert manifest['protocol_version'] == 1
    descriptor = manifest['descriptors'][0]
    assert descriptor['protocol_version'] == 1
    assert descriptor['protocol_revision'] == '1.0'
    assert descriptor['required_assets'] == []
    assert descriptor['data_formats'] == {'inputs': [], 'outputs': []}


def test_probe_transport_preserves_unicode_and_failure_details(monkeypatch):
    monkeypatch.setenv('PYTHONIOENCODING', 'ascii')
    script = 'print(chr(0x4e2d) + chr(0xb2))'
    for environment in (None, dict(os.environ)):
        assert run_process([sys.executable, '-c', script], env=environment).strip() == '\u4e2d\u00b2'
    with pytest.raises(ValueError) as failure:
        run_process([sys.executable, '-c',
            'import sys; print("Dependency conflict details"); '
            'print("Resolver failed", file=sys.stderr); sys.exit(2)'])
    assert 'Dependency conflict details' in str(failure.value)
    assert 'Resolver failed' in str(failure.value)


def test_deep_inbox_refresh_preserves_logical_directory_and_sidecars(tmp_path):
    profile = tmp_path
    while len(str(profile.resolve())) < 280:
        profile /= 'nested-profile-' + 'x' * 32
    manager = PluginManager(profile, source_root=None, manifest_only=True)
    source = manager.inbox / 'hello.py'
    write_extension(io_path(source), REPORT)
    result = manager.refresh()
    assert result['updated'] == ['hello.py']
    assert result['directory'] == str(manager.inbox)
    assert not result['directory'].startswith('\\\\?\\')
    descriptor = next(d for d in manager.state()['descriptors'] if d['id'] == 'lab.hello')
    assert descriptor['category'] == 'Quality control'
    assert manager.refresh()['updated'] == []


def test_single_file_wrapper_is_deterministic_and_does_not_execute(tmp_path):
    source = tmp_path / 'a' / 'hello.py'
    source.parent.mkdir()
    write_extension(source, 'raise AssertionError("must not import here")\n' + REPORT)
    other = tmp_path / 'b' / 'hello.py'
    other.parent.mkdir()
    shutil.copy2(source, other)
    for parameter in source.parent.glob("*.parameters.json"):
        shutil.copy2(parameter, other.parent / parameter.name)
    first = single_file_wheel(source, tmp_path / 'w1')
    second = single_file_wheel(other, tmp_path / 'w2')
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as archive:
        assert any(n.endswith('/entry_points.txt') for n in archive.namelist())
        assert all(str(tmp_path).encode() not in archive.read(n) for n in archive.namelist())
    write_extension(source, 'OPERONSI_PLUGIN = {"dependencies": ["numpy\\nInvalid: value"]}\n' + REPORT)
    with pytest.raises(ValueError, match='requirement strings'):
        single_file_wheel(source, tmp_path / 'bad')


def test_snapshot_ignores_build_products_and_detects_real_changes(tmp_path):
    source = tmp_path / 'project'
    source.mkdir()
    (source / 'pyproject.toml').write_text('[project]\nname="hello"')
    write_extension(source / 'hello.py', REPORT)
    first = snapshot(source, tmp_path / 'one')
    (source / 'dist').mkdir()
    (source / 'dist/hello.whl').write_bytes(b'build artifact')
    assert snapshot(source, tmp_path / 'two') == first
    write_extension(source / 'hello.py', REPORT + '\n# changed\n')
    assert snapshot(source, tmp_path / 'three') != first


def test_empty_and_syntax_failure_leave_registry_unchanged(tmp_path, monkeypatch):
    manager = PluginManager(tmp_path, source_root=None)
    initial = manager.state()
    monkeypatch.setattr(manager, '_install_many', lambda *a, **kw: pytest.fail('must not install'))
    assert manager.refresh()['updated'] == []
    write_extension(manager.inbox / 'good.py', REPORT)
    (manager.inbox / 'bad.py').write_text('class Broken(')
    with pytest.raises(ValueError, match='bad.py'):
        manager.refresh()
    assert manager.state() == initial
    assert not list((manager.directory / 'staging').iterdir())


def test_dropins_hot_run_update_rollback_and_retained_pins(tmp_path, monkeypatch):
    manager = PluginManager(tmp_path / 's', source_root=None)
    hello = manager.inbox / 'hello.py'
    write_extension(hello, 'OPERONSI_PLUGIN = {"name": "lab-hello", "dependencies": ["numpy>=1.26"]}\n' + REPORT)
    resource = manager.inbox / 'resources.py'
    shutil.copy2(ROOT / 'examples/resource_plugin/resource_example/__init__.py', resource)
    for parameter in (ROOT / 'examples/resource_plugin/resource_example').glob('*.parameters.json'):
        shutil.copy2(parameter, resource.parent / parameter.name)
    before_modules = set(sys.modules)
    result = manager.refresh()
    assert result['updated'] == ['hello.py', 'resources.py']
    assert not any(n.startswith('operonsi_dropin_') for n in set(sys.modules) - before_modules)
    old = manager.state()
    descriptor = next(d for d in old['descriptors'] if d['id'] == 'lab.hello')
    assert descriptor['category'] == 'Quality control' and descriptor['icon'] == 'CheckCircle'
    path = tmp_path / 'array.npy'
    np.save(path, np.arange(12).reshape(3, 4))
    report, summary = run_worker(manager, old, tmp_path / 'run',
        {'X': {'path': str(path), 'dims': ['sample', 'feature']}},
        [{'name': 'example.stream_sum', 'inputs': ['X']}, {'name': 'lab.hello', 'inputs': []}])
    assert report['plans'][0]['mode'] == 'stream'
    assert report['event_counts']['source_prepare_complete'] == 1
    exported = json.loads(io_path(tmp_path / 'run/output' / summary['steps'][0]['export_path']).read_text())
    assert exported['sum'] == 66
    graph = Graph.model_validate({'nodes': [{'id': 'hello', 'kind': 'operator', 'operator': 'lab.hello',
                                            'position': {'x': 0, 'y': 0}}], 'edges': []})
    pinned = manager.pin(graph)
    # Changing the implementation without changing its version must invalidate the hash.
    hello.write_text(hello.read_text().replace('"value": 1', '"value": 2'))
    assert manager.refresh()['updated'] == ['hello.py']
    current = manager.state()
    assert current['generation'] != old['generation']
    assert manager.snapshot(pinned)['generation'] == old['generation']
    for state, expected, name in [(old, 1, 'old'), (current, 2, 'new')]:
        _, summary = run_worker(manager, state, tmp_path / name, {}, [{'name': 'lab.hello', 'inputs': []}])
        assert json.loads(io_path(tmp_path / name / 'output' / summary['steps'][0]['export_path']).read_text())['value'] == expected
    manager.manage('lab-hello', 'disable')
    disabled = manager.state()
    with monkeypatch.context() as scoped:
        scoped.setattr(manager, '_install_many', lambda *a, **kw: pytest.fail('unchanged refresh rebuilt environment'))
        assert manager.refresh()['updated'] == []
        assert manager.state() == disabled
    # A valid edit plus a duplicate ID must fail as one batch; neither is published.
    hello.write_text(hello.read_text().replace('"value": 2', '"value": 3'))
    duplicate = manager.inbox / 'duplicate.py'
    write_extension(duplicate, REPORT)
    with pytest.raises(ValueError, match='same ID'):
        manager.refresh()
    assert manager.state() == disabled
    duplicate.unlink()
    manager.refresh()
    assert next(p for p in manager.state()['packages'] if p['name'] == 'lab-hello')['enabled'] is False
    manager.manage('lab-hello', 'remove')
    assert manager.refresh()['updated'] == []  # Refresh must not undo an explicit removal.
    assert not any(p['name'] == 'lab-hello' for p in manager.state()['packages'])


def test_long_cached_wheel_paths_support_reinstall_and_failed_transaction(tmp_path):
    from operonsi.bytecode import filesystem_path
    from operonsi.install_targets import execution_digest, wheel_entries

    source = tmp_path / 'hello.py'
    write_extension(source, REPORT)
    wheel = single_file_wheel(source, tmp_path / 'wheel')
    profile = tmp_path
    while len(str(profile.resolve())) < 280:
        profile /= 'nested-profile-' + 'x' * 32
    manager = PluginManager(profile, source_root=None, manifest_only=True)
    first = manager.install(wheel)
    package = next(p for p in first['packages'] if p['origin'] == 'wheel')
    cached = manager.directory / package['wheel']
    assert len(str(cached)) > 260
    assert not Path(package['wheel']).is_absolute()
    assert not package['wheel'].startswith('\\\\?\\')
    assert all(not Path(path).is_absolute() for path in first['code_paths'])
    assert Path(filesystem_path(cached)).read_bytes() == Path(filesystem_path(wheel)).read_bytes()
    assert wheel_entries(cached)[0]['expected']['id'] == 'lab.hello'
    assert execution_digest(cached) == package['execution_sha']

    # Read the cached long path again, including the declaration-only branch.
    second = manager.install(cached)
    assert second['code_paths'] == first['code_paths']
    duplicate = tmp_path / 'duplicate.py'
    write_extension(duplicate, REPORT)
    with pytest.raises(ValueError, match='same ID'):
        manager.install(single_file_wheel(duplicate, tmp_path / 'duplicate-wheel'))
    assert manager.state()['generation'] == second['generation']
    run_directory = tmp_path / 'retained-run'
    _, summary = run_worker(manager, first, run_directory, {},
                            [{'name': 'lab.hello', 'inputs': []}])
    exported = run_directory / 'output' / summary['steps'][0]['export_path']
    assert json.loads(io_path(exported).read_text()) == {'value': 1}


def test_refresh_api_is_async_token_protected_and_reports_errors(tmp_path, monkeypatch):
    app = create_app(Settings(tmp_path, tmp_path / 's', ROOT / 'frontend/dist', testing=True))
    manager = app.state.service.plugins
    entered, release = threading.Event(), threading.Event()
    def refresh():
        entered.set()
        assert release.wait(10)
        raise ValueError('broken.py: invalid output_contract')
    monkeypatch.setattr(manager, 'refresh', refresh)
    with TestClient(app) as client:
        token = client.get('/api/bootstrap').json()['token']
        assert client.post('/api/plugins/refresh').status_code == 403
        assert client.post('/api/plugins/open-folder').status_code == 403
        client.headers['X-Studio-Token'] = token
        assert client.post('/api/plugins/open-folder', json={'kind': []}).status_code == 422
        initial = manager.state()
        result = client.post('/api/plugins/refresh').json()
        assert entered.wait(5)
        assert client.post('/api/plugins/refresh').status_code == 409
        assert client.get('/api/operators').status_code == 200
        assert client.get('/api/plugins').json()['inbox'] == str(manager.inbox)
        release.set()
        for _ in range(100):
            operation = client.get('/api/plugins/operations/' + result['id']).json()
            if operation['status'] != 'running':
                break
            time.sleep(.01)
        assert operation['status'] == 'failed' and 'broken.py' in operation['error']
        assert manager.state() == initial


def test_refresh_preserves_installed_independent_library_without_reseeding(tmp_path, monkeypatch):
    """5.x refresh must preserve an imported library, not rebuild the retired seed."""
    from test_library_install_500 import _library_wheel, install_library, OPERATOR

    manager = PluginManager(tmp_path / 'data')
    install_library(manager, _library_wheel(tmp_path))
    before = manager.state()
    assert any(d['id'] == OPERATOR for d in before['descriptors'])
    assert before['library_detached'] is True
    assert not manager.source_root.exists()
    monkeypatch.setattr('operonsi.source_library.seed_sources',
                        lambda *a, **k: pytest.fail('refresh reseeded a retired source library'))
    monkeypatch.setattr(manager, '_install_many',
                        lambda *a, **k: pytest.fail('refresh rebuilt the installed library'))

    result = manager.refresh()

    assert result['updated'] == []
    assert result['generation'] == before['generation']
    assert manager.state() == before
    assert not manager.source_root.exists()
