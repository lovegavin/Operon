"""Same-host control wiring fixtures; synthetic receipts are not remote E2E."""
from contextlib import contextmanager
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from operonsi.cluster.executors.ssh_pool import CAPABILITY, SSHPoolExecutor
from operonsi.cluster.invocation import ConsumerIntent, ConsumerTemplate, consumer_intent
from operonsi.cluster.receipts import Dispatch
from operonsi.cluster.scheduler import ClusterController
from operonsi.cluster.host import HostControllerEndpoint
from operonsi.cluster.invocation import project_unit
from operonsi.contracts.base import ContractError
from operonsi.documents import CommandError
from operonsi.contracts.run_plan import RunPlan
from test_cluster_invocation import binding, source_plan
from test_cluster_artifact_bindings import producer


def template(*, workspace='/work/alice', host='host-pool', node='node'):
    raw = source_plan(inputs={'data': 'artifact:parent/result'}, dependent=True).model_dump(mode='json')
    raw['edges'] = [{'source': 'parent', 'target': 'unit', 'source_handle': 'result', 'target_handle': 'data'}]
    source = RunPlan.model_validate(raw).with_identity()
    return ConsumerTemplate(workspace=workspace, source_plan=source, source_unit_id='unit', binding=binding(),
                            target_node_id=node, target_host_identity=host)


def producer_row(value=None):
    value = value or template()
    result = {'principal': 'alice', 'run_id': 'cluster-run', 'plan_id': value.source_plan.plan_id,
        'unit_id': 'parent', 'spec': value.source_plan.units[0].model_dump(mode='json'),
        'controller_id': 'controller', 'node_id': value.target_node_id, 'executor': 'ssh',
        'request_key': 'producer-key', 'command_id': 'producer-command', 'attempt_id': 'producer-attempt',
        'external_handle': 'host-run', 'host_fence': 17, 'state': 'succeeded', 'unit_state': 'succeeded'}
    result['evidence'] = {'principal': 'alice', 'request_key': 'producer-key', 'command_id': 'producer-command',
        'cluster_run_id': 'cluster-run', 'cluster_unit_id': 'parent', 'cluster_attempt_id': 'producer-attempt',
        'host_identity': value.target_host_identity, 'host_run_id': 'host-run', 'host_unit_id': 'host-unit',
        'host_attempt_id': 'host-attempt', 'host_fence': 17, 'submission_kind': 'plan', 'state': 'succeeded',
        'tree_exited': True, 'resources_released': True, 'artifact_committed': True,
        'artifact': {'artifact_id': 'artifact', 'digest': 'd' * 64}}
    return result


def intent(value=None, rows=None, *, epoch=7):
    value = value or template()
    return consumer_intent(value, [producer_row(value)] if rows is None else rows,
        principal='alice', cluster_run_id='cluster-run', controller_id='controller', controller_epoch=epoch)


def test_intent_contains_owned_producer_identities_and_no_materialized_paths():
    prepared = intent()
    producer = prepared.producers['artifact:parent/result']
    assert producer.cluster_run_id == prepared.cluster_run_id
    assert producer.host_attempt_id == 'host-attempt' and producer.host_fence == 17
    assert producer.artifact_id == 'artifact' and producer.output_port == 'result'
    assert prepared.binding.inputs == {} and prepared.materialized_inputs == {}
    assert 'path' not in type(producer).model_fields
    assert intent(epoch=8).identity_payload() == prepared.identity_payload()


@pytest.mark.parametrize('field,value,code', [
    ('node_id', 'other-host', 'cross_host_artifact_unavailable'),
    ('executor', 'slurm', 'cross_host_artifact_unavailable'),
    ('run_id', 'other-run', 'unverified_artifact_provenance'),
    ('principal', 'bob', 'unverified_artifact_provenance'),
    ('plan_id', 'e' * 64, 'unverified_artifact_provenance'),
    ('controller_id', 'other-controller', 'unverified_artifact_provenance'),
    ('unit_state', 'running', 'producer_not_committed'),
])
def test_consumer_rejects_cross_host_or_other_run_receipts(field, value, code):
    row = producer_row()
    row[field] = value
    with pytest.raises(ContractError) as failure:
        intent(rows=[row])
    assert failure.value.code == code


@pytest.mark.parametrize('field,value', [
    ('host_identity', 'different-pool'), ('host_fence', 18), ('tree_exited', False),
    ('resources_released', False), ('artifact_committed', False), ('state', 'running'),
    ('cluster_attempt_id', 'other-attempt'),
])
def test_consumer_requires_current_complete_host_receipt(field, value):
    row = producer_row()
    row['evidence'][field] = value
    with pytest.raises(ContractError) as failure:
        intent(rows=[row])
    assert failure.value.code == 'producer_not_committed'


def test_consumer_cannot_substitute_another_named_port_or_static_input():
    raw = intent().model_dump(mode='json')
    raw['producers']['artifact:parent/result']['output_port'] = 'other'
    with pytest.raises(ValueError, match='frozen port'):
        ConsumerIntent.model_validate(raw)
    raw = template().model_dump(mode='json')
    raw['materialized_inputs'] = {'artifact:parent/result': {'representation': 'json',
        'path': 'client-local/value.json', 'size_bytes': 2, 'sha256': 'a' * 64}}
    with pytest.raises(ValueError, match='Static paths'):
        ConsumerTemplate.model_validate(raw)


def test_missing_or_ambiguous_producers_never_prepare_dispatch():
    for rows in ([], [producer_row(), producer_row()]):
        with pytest.raises(ContractError) as failure:
            intent(rows=rows)
        assert failure.value.code == 'producer_not_committed'


def test_scheduler_enriches_after_ranking_without_remote_work():
    value, calls = template(), []
    repository = SimpleNamespace(producer_receipts=lambda *args: calls.append(args) or [producer_row(value)])
    controller = ClusterController.__new__(ClusterController)
    controller.repository, controller.leadership = repository, SimpleNamespace(epoch=7)
    controller._db = lambda function, *args, **kwargs: function(*args, **kwargs)
    args = {'run_id': 'cluster-run', 'unit_id': 'unit', 'node_id': 'node', 'controller_id': 'controller',
            'payload': value.model_dump(mode='json'), 'binding_id': 'env-binding'}
    ready = [{'run_id': 'cluster-run', 'unit_id': 'unit', 'principal': 'alice', 'plan_id': value.source_plan.plan_id}]
    enriched = controller._prepared_arguments(args, ready)
    assert args['payload']['format'] == 'operonsi.cluster-consumer-template'
    assert enriched['payload']['format'] == 'operonsi.cluster-consumer-intent'
    assert enriched['binding_id'] == 'env-binding'
    assert calls == [('alice', 'cluster-run', {'parent'})]


def test_unsupported_consumer_does_not_starve_other_pending_dispatches():
    controller = ClusterController.__new__(ClusterController)
    claimed, launched = [], []
    pending = SimpleNamespace(command_id='good-command')
    controller.leadership = SimpleNamespace(epoch=7, assert_current=lambda **kw: None)
    controller._pending, controller._next_poll, controller._recovery = {}, {}, False
    controller._collect = lambda: None
    controller._db = lambda function, *args, **kwargs: function(*args, **kwargs)
    controller.repository = SimpleNamespace(cancellations=lambda: (), ready=lambda: [], nodes=lambda: [],
        dispatches=lambda **kw: [pending] if kw.get('pending') else (),
        prepare_dispatch=lambda **kw: claimed.append(kw), claim_dispatch=lambda *a, **kw: pending)
    bad, good = ({'run_id': 'run', 'unit_id': unit, 'payload': {}} for unit in ('bad', 'good'))
    controller.planner = lambda *_: [bad, good]
    def prepare(arguments, ready):
        if arguments['unit_id'] == 'bad':
            raise ContractError('Transfer is unsupported', code='cross_host_artifact_unavailable')
        return arguments
    controller._prepared_arguments = prepare
    controller._launch = lambda dispatch, operation: launched.append((dispatch, operation))
    controller.step()
    assert [value['unit_id'] for value in claimed] == ['good']
    assert launched == [(pending, 'launch')]
    assert controller.preparation_errors[('run', 'bad')]['code'] == 'cross_host_artifact_unavailable'


def consumer_dispatch():
    return Dispatch('consumer-command', 'consumer-attempt', 'cluster-run', 'unit', 'node', 'ssh',
        'consumer-key', 'alice', 'controller', 7, json.dumps(intent().model_dump(mode='json')))


class ConsumerHost:
    def __init__(self): self.calls = []
    def supports(self, capability): return capability == CAPABILITY
    def call(self, method, params):
        self.calls.append((method, params))
        return {'submission_kind': 'plan', 'request_key': params['request_key'], 'command_id': params['command_id'],
            'cluster_attempt_id': params['cluster_attempt_id'], 'host_identity': 'host-pool',
            'host_run_id': 'consumer-host-run', 'host_attempt_id': 'consumer-host-attempt', 'lease_id': 'lease',
            'host_fence': 81, 'state': 'running'}


def test_consumer_historical_lookup_and_cancel_keep_one_host_key():
    host, leases = ConsumerHost(), []
    @contextmanager
    def lease(node_id, lane):
        leases.append((node_id, lane))
        yield host
    executor = SSHPoolExecutor(lease, controller_epoch=lambda: 8, expected_host_identity=lambda _: 'host-pool')
    dispatch = consumer_dispatch()
    assert executor.launch(dispatch).phase == 'capsule_required' and not leases
    observed = executor.reconcile(dispatch)
    assert observed.state == 'running'
    owned = replace(dispatch, external_handle=observed.external_handle, host_fence=observed.host_fence)
    assert executor.cancel(owned).state == 'running'
    assert [call[0] for call in host.calls] == ['cluster.plan.lookup', 'cluster.plan.cancel']
    assert {call[1]['request_key'] for call in host.calls} == {'consumer-key'}
    assert {call[1]['controller_epoch'] for call in host.calls} == {8}
    assert {node for node, _ in leases} == {'node'}
    assert host.calls[-1][1]['host_run_id'] == 'consumer-host-run'


def test_missing_controller_capability_never_falls_back_to_raw_plan_or_graph():
    host = ConsumerHost()
    host.supports = lambda value: False
    @contextmanager
    def lease(*_): yield host
    executor = SSHPoolExecutor(lease, controller_epoch=lambda: 7, expected_host_identity=lambda _: 'host-pool')
    assert executor.reconcile(consumer_dispatch()).state == 'recovery_required'
    assert not host.calls


@pytest.fixture
def consumer_host(producer):
    """Real producer evidence must not be converted into a new host submission."""
    p = producer
    raw = template().source_plan.model_dump(mode='json')
    raw['units'][0].update(unit_id='producer', node_ids=['producer'],
        output_contracts=[{'name': 'result', 'representation': 'table'}],
        payload={'outputs': {'result': {'path': 'table.csv', 'representation': 'table'}}})
    raw['units'][1]['input_bindings'] = {'data': 'artifact:producer/result'}
    raw['edges'][0]['source'] = 'producer'
    source = RunPlan.model_validate(raw).with_identity()
    projected = project_unit(source, unit_id='producer', workspace=str(p['workspace']), binding=binding())
    run = p['store'].run(p['request']['host_run_id'])
    saved = {**run['plan'], 'graph': projected.plan.model_dump(mode='json')}
    # Bring the existing committed-file fixture under this exact source plan.
    # Its synthetic process evidence remains explicitly a module fixture.
    with p['store'].transaction():
        p['store'].connection.execute('UPDATE runs SET plan_json=? WHERE id=?', (json.dumps(saved), run['id']))
    workspace = SimpleNamespace(root=p['workspace'], directory=p['workspace'],
                                engine=SimpleNamespace(workspace_id='workspace'))

    pool = SimpleNamespace(resolve=lambda _: workspace, _authorize=lambda _, principal: principal,
        engine=SimpleNamespace(store=p['store'], epoch=2,
                               spec=SimpleNamespace(pool_id='host-pool', capacity_domain='fixture')),
        plan_details=lambda _, run_id, **kwargs: p['store'].run(run_id))
    endpoint = HostControllerEndpoint(pool, authenticated_controller_id='controller')
    consumer = ConsumerTemplate(workspace=str(p['workspace']), source_plan=source, source_unit_id='unit',
        binding=binding(), target_node_id='node', target_host_identity='host-pool')
    control = {'controller_id': 'controller', 'controller_epoch': 7, 'principal': 'alice',
        'workspace': str(p['workspace']), 'request_key': 'consumer-key', 'command_id': 'consumer-command',
        'cluster_run_id': 'cluster-run', 'cluster_unit_id': 'unit', 'cluster_attempt_id': 'consumer-attempt'}
    parent_control = {**control, **{key: p['request'][key] for key in ('request_key', 'command_id',
        'cluster_run_id', 'cluster_unit_id', 'cluster_attempt_id')}}
    receipt = endpoint.dispatch('cluster.plan.lookup', parent_control)
    row = dict(principal='alice', run_id='cluster-run', plan_id=source.plan_id, unit_id='producer',
        spec=source.units[0].model_dump(mode='json'), controller_id='controller', node_id='node', executor='ssh',
        request_key=p['request']['request_key'], command_id=p['request']['command_id'],
        attempt_id=p['request']['cluster_attempt_id'], external_handle=p['request']['host_run_id'],
        host_fence=p['request']['host_fence'], state='succeeded', unit_state='succeeded', evidence=receipt)
    prepared = consumer_intent(consumer, [row], principal='alice', cluster_run_id='cluster-run',
                              controller_id='controller', controller_epoch=7)
    return SimpleNamespace(endpoint=endpoint, control=control, intent=prepared, producer=p)


@pytest.mark.parametrize('changed_proof', [False, True])
def test_rejected_consumer_preserves_producer_and_consumes_no_request(consumer_host, changed_proof):
    case = consumer_host
    producer = case.producer
    if changed_proof:
        proof = json.loads(producer['proof'].read_text(encoding='utf-8'))
        proof['identity']['created'] += 1
        producer['proof'].write_text(json.dumps(proof), encoding='utf-8')
        with pytest.raises(ContractError) as invalid:
            producer['resolver'].resolve(producer['request'], principal='alice')
        assert invalid.value.code == 'producer_not_stopped'
    before = producer['store'].list_runs()
    data = (producer['output'] / 'table.csv').read_bytes()
    for epoch in (7, 8):
        control = {**case.control, 'controller_epoch': epoch}
        preparation = case.intent.model_dump(mode='json')
        for parent in preparation['producers'].values():
            parent['controller_epoch'] = epoch
        for extra in ({'preparation': preparation}, {'plan': preparation['source_plan'], 'binding': binding()}):
            with pytest.raises(CommandError) as rejected:
                case.endpoint.dispatch('cluster.plan.submit', {**control, **extra})
            assert rejected.value.code == 'capsule_required'
        assert case.endpoint.dispatch('cluster.plan.lookup', control)['found'] is False
    assert producer['store'].list_runs() == before
    assert (producer['output'] / 'table.csv').read_bytes() == data
