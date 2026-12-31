"""Invocation projection and real host-journal fixtures, not two-host E2E."""
import hashlib
import json

import pytest

from operonsi.cluster.invocation import InvocationDispatch, InvocationTemplate, project_unit
from operonsi.contracts.base import ContractError, sha256_hex
from operonsi.contracts.run_plan import RunPlan
from operonsi.pool_service import PoolClient, PoolControlServer
from test_pool_service import pool


def source_plan(*, inputs=None, dependent=False):
    unit = {'unit_id': 'unit', 'node_ids': ['unit'], 'invocation': {
        'kind': 'command', 'argv': ['fixture-only'], 'code_ref': {'kind': 'file', 'ref': 'tool'},
        'parameters_ref': {'kind': 'none'}, 'environment_ref': 'runtime'},
        'input_bindings': inputs or {}, 'output_contracts': [{'name': 'result', 'representation': 'json'}],
        'resource_request': {'process_reservation_bytes': 1024, 'cpu_threads': 1},
        'placement': {'executor': 'ssh', 'target': {'os': 'linux', 'arch': 'x86_64'}}}
    units = [unit]
    if dependent:
        units = [{**unit, 'unit_id': 'parent', 'node_ids': ['parent'], 'input_bindings': {}}, unit]
    return RunPlan.model_validate({'plan_id': 'pending', 'workflow_revision': 'a' * 64,
        'parameters_digest': 'b' * 64, 'compiler_version': 'cluster-fixture', 'units': units,
        'execution_policy': {'environment_refs': {'runtime': 'c' * 64}}}).with_identity()


def binding(*, inputs=None):
    return {'package_root': 'package', 'environment_store': 'environments',
            'environments': {'runtime': {'generation_id': 'generation', 'executable': 'bin/tool'}},
            'storage': {}, 'inputs': inputs or {}}


def prepared_payload(workspace='/test'):
    return project_unit(source_plan(), unit_id='unit', workspace=workspace, binding=binding()).model_dump(mode='json')


def test_projection_is_deterministic_and_preserves_immutable_invocation_and_external_input():
    reference = {'representation': 'json', 'path': 'data/input.json', 'size_bytes': 2,
                 'sha256': hashlib.sha256(b'{}').hexdigest(), 'metadata': {}}
    source = source_plan(inputs={'data': 'input:data'})
    kwargs = dict(unit_id='unit', workspace='/work', binding=binding(inputs={'data': reference}))
    first, second = project_unit(source, **kwargs), project_unit(source, **kwargs)
    assert first == second and first.plan.plan_id != source.plan_id
    assert source.units[0].placement.executor == 'ssh'
    assert first.plan.units[0].placement.executor == 'local'
    assert first.plan.units[0].invocation == source.units[0].invocation
    assert first.plan.units[0].resource_request == source.units[0].resource_request
    assert first.plan.units[0].output_contracts == source.units[0].output_contracts
    assert first.binding.inputs['data'].sha256 == reference['sha256']
    assert first.source_unit_digest == sha256_hex(source.units[0])
    assert first.source_plan_id == source.plan_id and first.source_unit_id == 'unit'


def test_cross_unit_artifacts_cannot_be_replaced_by_static_expected_hashes():
    source = source_plan(inputs={'data': 'artifact:parent/result'}, dependent=True)
    with pytest.raises(ContractError) as missing:
        project_unit(source, unit_id='unit', workspace='/work', binding=binding())
    assert missing.value.code == 'unresolved_artifact_input'
    reference = {'representation': 'json', 'path': 'staged/result.json', 'size_bytes': 2,
                 'sha256': hashlib.sha256(b'{}').hexdigest(), 'metadata': {}}
    with pytest.raises(ContractError) as unverified:
        project_unit(source, unit_id='unit', workspace='/work', binding=binding(),
                     materialized_inputs={'artifact:parent/result': reference})
    assert unverified.value.code == 'unverified_artifact_provenance'


def test_typed_dispatch_rejects_legacy_graph_and_unresolved_artifact_input():
    with pytest.raises(ValueError):
        InvocationDispatch.model_validate({'workspace': '/work', 'graph': {}})
    payload = prepared_payload()
    raw = payload['plan']
    raw['units'][0]['input_bindings'] = {'data': 'artifact:parent/result'}
    payload['plan'] = RunPlan.model_validate(raw).with_identity().model_dump(mode='json')
    with pytest.raises(ValueError):
        InvocationDispatch.model_validate(payload)


def test_projected_host_retry_policy_is_rejected_without_rewriting():
    raw = source_plan().model_dump(mode='json')
    raw['units'][0]['retry_policy']['maximum_attempts'] = 2
    source = RunPlan.model_validate(raw).with_identity()
    with pytest.raises(ContractError) as failure:
        project_unit(source, unit_id='unit', workspace='/work', binding=binding())
    assert failure.value.code == 'unsupported_retry_policy'
    assert source.units[0].retry_policy.maximum_attempts == 2
    payload = prepared_payload()
    payload['plan']['units'][0]['retry_policy']['maximum_attempts'] = 2
    payload['plan'] = RunPlan.model_validate(payload['plan']).with_identity().model_dump(mode='json')
    with pytest.raises(ValueError, match='single host attempt'):
        InvocationDispatch.model_validate(payload)


def test_host_rejects_old_projected_plan_without_consuming_a_request_key(pool, monkeypatch):
    from operonsi.documents import CommandError
    from test_cluster_host import envelope

    service, _, workspace, _ = pool
    payload = prepared_payload(str(workspace))
    control = envelope(workspace, cluster_unit_id='unit')
    extra = {key: value for key, value in payload.items() if key not in ('workspace', 'format', 'schema_version')}
    server = PoolControlServer(service, token='cluster-plan', controller_id='configured').start()
    client = PoolClient(server.address, 'cluster-plan', capabilities=server.capabilities())
    try:
        def unexpected(*args, **kwargs):
            pytest.fail('Attempted preparation or submission of a historical plan')

        monkeypatch.setattr('operonsi.environment_store.EnvironmentStore', unexpected)
        assert service.coordinator is None
        monkeypatch.setattr(service.engine.store, 'claim_submission', unexpected)
        with pytest.raises(CommandError) as rejected:
            service.submit_plan(workspace, payload['plan'], payload['binding'], request_id='plan', principal='alice')
        assert rejected.value.code == 'capsule_required'
        with pytest.raises(CommandError) as refused:
            server.dispatch('cluster.plan.submit', {**control, **extra, '_token': 'cluster-plan'})
        assert refused.value.code == 'capsule_required'
        assert client.request('cluster.plan.lookup', control)['found'] is False
        assert service.engine.store.cluster_request(controller_id='configured', epoch=4,
            principal='alice', request_key=control['request_key']) is None
        assert not service.engine.store.list_runs()
    finally:
        server.close()
