"""Historical receipts stay accessible without creating new RunPlan executions."""
from types import SimpleNamespace

import pytest

from operonsi.documents import CommandError
from operonsi.contracts.plan_operations import PlanExecutionBinding, PlanSubmitControl
from operonsi.contracts.run_plan import RunPlan
from operonsi.plan_service import PlanService


def sample_plan():
    return RunPlan.model_validate({
        'plan_id': 'pending', 'workflow_revision': '1' * 64, 'parameters_digest': '2' * 64,
        'compiler_version': 'synthetic-test-v1', 'units': [{
            'unit_id': 'one', 'node_ids': ['one'], 'invocation': {
                'kind': 'command', 'argv': ['synthetic-command'],
                'code_ref': {'kind': 'file', 'ref': 'fixture.bin'},
                'parameters_ref': {'kind': 'none'}, 'environment_ref': 'runtime'},
            'resource_request': {'process_reservation_bytes': 1024},
            'placement': {'executor': 'local', 'target': {'os': 'linux', 'arch': 'x86_64'}}}]
    }).with_identity()


def sample_binding():
    return {'package_root': 'package', 'environment_store': 'environments',
            'environments': {'runtime': {'generation_id': 'generation-fixture', 'executable': 'bin/tool'}},
            'storage': {}, 'inputs': {}}


class Pool:
    def __init__(self): self.calls = []
    def submit_plan(self, workspace, plan, binding, **kwargs):
        self.calls.append(('submit', workspace, plan, binding, kwargs))
        return {'run_id': 'run-fixture', 'state': 'queued'}
    def plan_details(self, workspace, run_id, **kwargs):
        self.calls.append(('details', workspace, run_id, kwargs))
        return {'run_id': run_id, 'state': 'running'}
    def plan_cancel(self, workspace, run_id, **kwargs):
        self.calls.append(('cancel', workspace, run_id, kwargs))
        return {'run_id': run_id, 'state': 'cancelling'}


def application(tmp_path):
    pool = Pool()
    app = SimpleNamespace(stopping=False, service=SimpleNamespace(root=tmp_path,
        pool_remote=False, pool=pool, _pool_principal='owner', engine=SimpleNamespace(principal='owner')))
    app.compile_calls = []
    def compile_plan(workflow, values, **options):
        app.compile_calls.append((workflow, values, options))
        return sample_plan()
    app.compile_plan = compile_plan
    return app, PlanService(app), pool


@pytest.mark.parametrize("remote", [False, True])
def test_historical_submissions_never_reach_the_pool_or_the_catalog(tmp_path, remote):
    app, plans, pool = application(tmp_path)
    app.service.pool_remote = remote
    app.service._ensure_pool_session = lambda: pytest.fail("opened a pool session")
    request = {"plan": sample_plan(), "binding": sample_binding(), "request_id": "stable-key"}
    for send in (lambda: plans.compile({"workflow": {}}), lambda: plans.submit(request),
                 lambda: plans.submit({}), lambda: plans._call("submit", run_id="old"),
                 lambda: plans._call("submit", run_id="remote-plan-old")):
        with pytest.raises(CommandError) as raised:
            send()
        assert raised.value.code == "capsule_required" and raised.value.status == 410
    assert not app.compile_calls and not pool.calls and not list(tmp_path.iterdir())


@pytest.mark.parametrize('field,value', [('package_root', '../package'), ('environment_store', '/global/env'),
                                         ('package_root', 'C:\\package')])
def test_binding_roots_are_strictly_workspace_relative(field, value):
    binding = sample_binding()
    binding[field] = value
    with pytest.raises(ValueError):
        PlanExecutionBinding.model_validate(binding)


def test_binding_nested_paths_sizes_and_control_fields_are_strict():
    binding = sample_binding()
    binding['storage'] = {'input': '../outside'}
    with pytest.raises(ValueError): PlanExecutionBinding.model_validate(binding)
    binding = sample_binding()
    binding['inputs'] = {'in': {'representation': 'file', 'path': 'input.txt',
                               'size_bytes': True, 'sha256': 'a' * 64}}
    with pytest.raises(ValueError): PlanExecutionBinding.model_validate(binding)
    with pytest.raises(ValueError):
        PlanSubmitControl(workspace='workspace', plan=sample_plan(), binding=sample_binding(),
                          request_id='key', unexpected=True)


def test_remote_details_and_cancel_use_the_same_pool_session(tmp_path):
    app, plans, pool = application(tmp_path)
    calls = []
    app.service.pool_remote = True
    app.service.pool_principal = 'owner'
    app.service.pool_session_id = 'session'
    app.service._ensure_pool_session = lambda: None
    app.service.pool_client = SimpleNamespace(request=lambda method, payload: calls.append((method, payload)) or {})
    plans.details('run-fixture')
    plans.cancel('run-fixture')
    assert [call[0] for call in calls] == ['plan.details', 'plan.cancel']
    assert all(call[1] == {'workspace': str(tmp_path), 'principal': 'owner',
                          'session_id': 'session', 'run_id': 'run-fixture'} for call in calls)
    assert not pool.calls


def test_previously_submitted_plan_keeps_its_result_and_cancel_operations(tmp_path):
    _, plans, pool = application(tmp_path)
    assert plans.details('run-fixture') == {'run_id': 'run-fixture', 'state': 'running'}
    assert plans.cancel('run-fixture') == {'run_id': 'run-fixture', 'state': 'cancelling'}
    assert [call[0] for call in pool.calls] == ['details', 'cancel']


@pytest.mark.parametrize("action", ["compile", "submit", "export"])
def test_cli_rejects_historical_plan_writes_before_reading_any_file(action):
    from operonsi import cli
    with pytest.raises(SystemExit) as rejected:
        cli.parser().parse_args(["plan", action, "unknown.json"])
    assert rejected.value.code == 2


@pytest.mark.parametrize('action,run_scope', [('details', False), ('cancel', True)])
def test_cli_plan_permissions_and_forwarding(tmp_path, monkeypatch, action, run_scope):
    from operonsi import cli
    created, calls = [], []

    class Client:
        def __init__(self, *args, **kwargs):
            created.append(kwargs)

        def request(self, path, payload=None):
            calls.append((path, payload))
            return {'ok': True}

        def close(self):
            pass

    monkeypatch.setattr(cli, 'Client', Client)
    cli.execute(cli.parser().parse_args(['--workspace', str(tmp_path), 'plan', action, 'run-fixture']))
    assert ('run' in created[0]['scopes']) is run_scope
    assert 'edit' not in created[0]['scopes']
    path = '/v1/plans/run-fixture'
    assert calls == ([(path + '/cancel', {})] if run_scope else [(path, None)])
