"""Historical canvas receipts stay readable without preparing or executing a plan."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_native_runtime_snapshot import provider, graph
from operonsi.canvas_plans import CanvasPlans
from operonsi.contracts.base import ContractError
from operonsi.export.automatic import collect_canvas_code
from operonsi.planning import WorkflowCompiler
from operonsi.documents import CommandError

ROOT = Path(__file__).resolve().parents[1]


def test_collector_includes_provider_data_without_import_and_rejects_code_drift(provider, tmp_path):
    import sys
    root, catalog = provider
    resource = root / 'owned_native_provider' / 'palette.txt'
    resource.write_text('blue', encoding='utf-8')
    plan = WorkflowCompiler().compile(graph(root), None, catalog, root=root, freeze_defaults=False)
    destination = tmp_path / 'collected'
    manifests = collect_canvas_code(plan, destination, application_root=ROOT, roots=[ROOT, root])
    assert set(manifests) == {'OwnedReader', 'owned.identity'}
    assert (destination / 'owned_native_provider/palette.txt').read_text() == 'blue'
    assert 'owned_native_provider.operators' not in sys.modules
    code = root / 'owned_native_provider/operators.py'
    code.write_text(code.read_text() + '\n# changed code\n')
    with pytest.raises(ContractError, match='differs'):
        collect_canvas_code(plan, tmp_path / 'changed', application_root=ROOT, roots=[ROOT, root])


def test_provider_src_imports_join_the_frozen_kernel(tmp_path):
    from operonsi.export.automatic import local_import_modules, provider_kernel_modules
    app = tmp_path / 'app'
    (app / 'src/core').mkdir(parents=True)
    (app / 'src/core/__init__.py').write_text('', encoding='utf-8')
    (app / 'src/core/numeric.py').write_text(
        'def compact_numeric(data):\n    return data\n', encoding='utf-8')
    provider_root = tmp_path / 'provider'
    (provider_root / 'readers').mkdir(parents=True)
    (provider_root / 'readers/__init__.py').write_text('', encoding='utf-8')
    demo = provider_root / 'readers/demo.py'
    demo.write_text('from src.core.numeric import compact_numeric\n', encoding='utf-8')
    assert local_import_modules([demo], app) == {'src.core.numeric'}
    plan = SimpleNamespace(implementations={'Demo': {}},
                           diagnostics={'native_descriptor_audit': {
                               'Demo': {'entry_point': 'provider.readers.demo:Demo'}}})
    assert provider_kernel_modules(plan, [tmp_path], app) == {'src.core.numeric'}


def minimal_app(tmp_path):
    service = SimpleNamespace(root=tmp_path, directory=tmp_path / '.studio')
    service.directory.mkdir()
    return SimpleNamespace(service=service)


def test_preparation_or_replay_cannot_submit_an_archived_canvas(tmp_path):
    canvas = CanvasPlans(minimal_app(tmp_path))
    assert not canvas.directory.exists()
    with pytest.raises(CommandError) as failure:
        canvas.start({"nodes": []}, "old")
    assert failure.value.code == "capsule_required" and not canvas.directory.exists()
    canvas.directory.mkdir()
    record = {"status": "ready", "prepared": {"profile_id": "remote", "plan": {}, "binding": {}}}
    path = canvas._path("old")
    path.write_text(json.dumps(record))
    for action in ("run", "export"):
        with pytest.raises(CommandError) as rejected:
            canvas.execute("old", action=action, request_id="same")
        assert rejected.value.status == 410
    assert canvas.status("old") == record and canvas.history() == []
    assert list(canvas.directory.iterdir()) == [path]


def test_archive_rejects_outside_alias_and_cancel(tmp_path):
    from operonsi.environment_store.canvas import archive_tree
    root = tmp_path / 'runtime'; root.mkdir()
    (root / 'data').write_text('x')
    with pytest.raises(InterruptedError):
        archive_tree(root, tmp_path / 'cancel.tar', cancel=lambda: True)
    assert (root / 'data').read_text() == 'x'


def test_remote_plan_reference_cannot_escape_or_name_unowned_run(tmp_path):
    canvas = CanvasPlans(minimal_app(tmp_path))
    with pytest.raises(ContractError):
        canvas.remote_reference('../secrets')
    name = 'remote-plan-' + 'a' * 64
    with pytest.raises(ContractError):
        canvas.remote_reference(name)
    reference = {'profile_id': 'server', 'run_id': 'existing'}
    canvas.directory.mkdir()
    (canvas.directory / (name + '.json')).write_text(json.dumps(reference))
    assert canvas.remote_reference(name) == reference


def test_abandoned_owner_is_terminal_without_rewriting_history(tmp_path):
    from operonsi.contracts.base import sha256_hex
    canvas = CanvasPlans(minimal_app(tmp_path))
    canvas.directory.mkdir()
    record = {'request_id': 'crashed', 'graph_digest': 'old', 'status': 'preparing', 'owner': None}
    path = canvas._path('crashed')
    path.write_text(json.dumps(record))
    pending = {"body": {"action": "run"}, "status": "pending"}
    action = canvas.directory / ('action-' + sha256_hex("lost") + '.json')
    action.write_text(json.dumps(pending))
    assert canvas.status('crashed')['code'] == 'preparation_interrupted'
    assert not canvas.active
    assert canvas.history() == [pending] and canvas.outcome('lost') == pending
    assert json.loads(path.read_text()) == record and set(canvas.directory.iterdir()) == {path, action}


def test_remote_canvas_capabilities_and_writes_are_consistent(monkeypatch):
    from operonsi.remote.server import RemoteService

    remote = RemoteService.__new__(RemoteService)
    monkeypatch.setattr(remote, '_purge_transport_leases', lambda: None)
    assert remote.dispatch("canvas.capabilities", {})["prepare"] is False
    for action in ("prepare", "execute", "cancel"):
        with pytest.raises(CommandError) as error:
            remote.dispatch("canvas." + action, {})
        assert error.value.code == "capsule_required" and error.value.status == 410


def test_resource_paths_packaged_without_guessing_strings(provider):
    from operonsi.export.automatic import bind_declared_resources
    root, catalog = provider
    (root / 'reference.txt').write_text('reference data')
    plan = WorkflowCompiler().compile(graph(root), None, catalog, root=root, freeze_defaults=False)
    data = plan.model_dump(mode='json')
    descriptor = data['diagnostics']['native_descriptor_audit']['owned.identity']
    descriptor['parameters_schema']['properties']['reference'] = {'type': 'string', 'x-operonsi-path': 'workflow'}
    values = data['units'][0]['payload']['task_manifest']['steps'][0]['params']
    values.update(reference='reference.txt', title='not-a-file.txt')
    files = bind_declared_resources(data, workspace=root, base_dir=str(root), input_roots=[root])
    assert len(files) == 1 and values['reference'].startswith('storage://__code__/resources/')
    assert values['title'] == 'not-a-file.txt'
    assert list(data['execution_policy']['packaged_resources'].values()) == [next(iter(files.values()))['sha256']]
    values['reference'] = '../not-authorized.txt'
    with pytest.raises(ValueError):
        bind_declared_resources(data, workspace=root, base_dir=str(root), input_roots=[root])


def test_native_isolation_uses_frozen_targets_not_shared_import(provider, monkeypatch):
    from operonsi.execution.native_bootstrap import NativeRuntimeSnapshot, register_native_runtime
    from src.task.step import STEPS
    from operonsi.planning.descriptor_snapshot import execution_descriptor
    import operonsi.isolation
    root, catalog = provider
    plan = WorkflowCompiler().compile(graph(root), None, catalog, root=root, freeze_defaults=False)
    audit = deepcopy(plan.diagnostics['native_descriptor_audit'])
    audit['owned.identity']['execution'] = {'mode': 'isolated', 'paths': ['original-target']}
    descriptors = [execution_descriptor(d) for d in audit.values()]
    seen = []
    monkeypatch.setattr(operonsi.isolation, 'proxy_step', lambda d, state: seen.append((d, state)) or type('Owned', (), {}))
    monkeypatch.setenv('OPERONSI_ENVIRONMENT_ROOT', str(root))
    snapshot = NativeRuntimeSnapshot(descriptors=descriptors, implementations=plan.units[0].payload['native_implementations'],
        audit_descriptors=audit, isolation_targets={'owned.identity': ['targets/one']}, environment_requirement_digest='a' * 64)
    register_native_runtime(snapshot, plan.units[0].payload['task_manifest'])
    STEPS.get('owned.identity')
    assert seen[0][0]['execution']['paths'] == ['targets/one']
    assert seen[0][1]['_runtime_root'] == str(root)


def test_application_compiles_imported_script_canvas_without_library(tmp_path, monkeypatch):
    from operonsi.application import Application
    from operonsi.workflow_spec import load_workflow
    from operonsi.execution.native_bootstrap import validate_native_descriptors
    from src.web.service import Settings
    monkeypatch.setenv('OPERONSI_REGISTRY_MAINTENANCE', '1')
    app = Application(Settings(tmp_path, tmp_path / '.studio', tmp_path / 'no-ui',
                               testing=True, code_root=ROOT),
                      catalog={'operators': [], 'readers': []})
    try:
        document = load_workflow(ROOT / 'examples/workflows/script_pipeline/workflow.yaml')
        prepared = app.prepare(document)
        checked = app.validate(prepared, require_files=True)
        bound = app._execution_binding(prepared, checked)
        plan = app.compile_plan(bound, require_files=True)
        assert len(plan.units[0].node_ids) == 3 and len(plan.edges) == 2
        payload = plan.units[0].payload
        validate_native_descriptors(payload['native_descriptors'], plan.implementations, payload['task_manifest'])
    finally:
        app.shutdown()


def test_historical_preparation_never_captures_python_or_touches_remote(tmp_path, monkeypatch):
    import operonsi.environment_store.canvas as environment_module

    def forbidden(*args, **kwargs):
        pytest.fail("Attempted to prepare an environment or contact a remote host")

    monkeypatch.setattr(environment_module, "prepare_python", forbidden)
    app = minimal_app(tmp_path)
    app.service.remotes = SimpleNamespace(call=forbidden)
    canvas = CanvasPlans(app)
    for graph in ({}, {"runtime": {"execution": {"kind": "ssh", "profile_id": "server"}}}):
        with pytest.raises(CommandError) as error:
            canvas.prepare(graph)
        assert error.value.code == "capsule_required" and not canvas.directory.exists()
