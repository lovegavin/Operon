"""Per-run evidence under docs/protocol/{capsule,capsule-run}.md."""
from copy import deepcopy
import hashlib
import json

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.analysis_queue import LocalQueue, work_once
from operonsi.capsules.frozen import verify


@pytest.fixture
def project(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    queue = LocalQueue(accounts, accounts.create('alice')['account'])
    return accounts, queue, queue.workspace


def freeze_example(ws, graph=None):
    example = analysis.discover()['example']
    revision = ws.save(json.dumps(graph or example['graph']))['revision']
    capsule = ws.build(revision, json.dumps(example['inputs']))['capsule_id']
    path = ws.capsules / capsule / 'plan.json'
    plan = json.loads(path.read_bytes())
    assert plan['manifest']['graph.json'] == revision
    assert plan['capsule_id'] == capsule
    return capsule, path, plan


def test_provenance_contains_only_used_operators_before_and_after_library_removal(project, monkeypatch):
    _, _, ws = project
    assert len(analysis.discover()['operators']) == 4
    capsule, path, plan = freeze_example(ws)
    original = path.read_bytes(), path.stat().st_mtime_ns
    graph, _, operators = verify(plan)
    assert {name for _, _, name in operators} == {'table.group', 'chart.bar', 'report.summary'}
    monkeypatch.setattr(analysis, 'TABLES', ws.data / 'removed')
    assert not analysis.discover()['operators']
    run = ws.run(capsule)
    assert len(run['steps']) == len(graph['nodes']) == 3
    for node, step in zip(graph['nodes'], run['steps']):
        assert node['operator'] == step['operator']
        key = ('tables', '1.1.0', step['operator']['operator_id'])
        meta, source = operators[key]
        assert step['source_sha256'] == hashlib.sha256(source.encode()).hexdigest()
        assert step['metadata_sha256'] == analysis._digest(meta)
        assert step['outputs_sha256'] == analysis._digest(step['outputs'])
    assert (path.read_bytes(), path.stat().st_mtime_ns) == original


def test_repeated_operator_keeps_separate_outputs_and_single_implementation(project):
    _, _, ws = project
    graph = analysis.discover()['example']['graph']
    node = deepcopy(next(n for n in graph['nodes'] if n['operator']['operator_id'] == 'report.summary'))
    node['id'] = 'second_report'
    graph['nodes'].append(node)
    graph['outputs']['second'] = 'second_report.report'
    capsule, _, plan = freeze_example(ws, graph)
    assert len(verify(plan)[2]) == 3
    assert sum(name.endswith('/operator.py') for name in plan['files']) == 3
    run = ws.run(capsule)
    reports = [step for step in run['steps'] if step['operator']['operator_id'] == 'report.summary']
    assert len(reports) == 2 and reports[0]['id'] != reports[1]['id']
    assert reports[0]['source_sha256'] == reports[1]['source_sha256']
    assert run['result']['second'] == run['result']['report'] == reports[0]['outputs']['report']


def test_completed_job_and_rerun_have_two_truthful_records_and_no_legacy_copy(project):
    accounts, queue, ws = project
    capsule, path, _ = freeze_example(ws)
    before = path.read_bytes()
    first = ws.run(capsule, 'direct')
    next_job = queue.submit(capsule, 'queued')
    assert work_once(accounts)
    second = ws.result(capsule, next_job['run_id'])
    assert first['run_id'] != second['run_id']
    assert {**first, 'run_id': second['run_id']} == second
    records = path.parent / 'runs'
    assert {p.stem for p in records.iterdir()} == {first['run_id'], second['run_id']}
    for run in (first, second):
        saved = json.loads((records / (run['run_id'] + '.json')).read_bytes())
        assert saved == {'record': run, 'sha256': analysis._digest(run)}
        assert run['result_sha256'] == analysis._digest(run['result'])
    assert path.read_bytes() == before
    assert not (ws.data / 'runs').exists() and not (ws.data / 'jobs').exists()
    assert not list((ws.base / 'cache').iterdir())


@pytest.mark.parametrize('name', ['tasks', 'elsewhere'])
def test_graph_cannot_redirect_record_storage(project, tmp_path, name):
    _, _, ws = project
    graph = analysis.discover()['example']['graph']
    graph['base_dir'] = name if name == 'tasks' else str(tmp_path / name)
    with pytest.raises(analysis.AnalysisError) as rejected:
        ws.save(json.dumps(graph))
    assert rejected.value.code == 'invalid_graph'
    assert not (tmp_path / name).exists() and not ws.capsules.exists()


@pytest.mark.parametrize('staged', [True, False])
def test_record_publication_recovers_only_completed_outcomes_without_replay(project, monkeypatch, staged):
    _, _, ws = project
    capsule, path, _ = freeze_example(ws)
    before = path.read_bytes()
    publish = analysis._publish
    count = 0
    finished = []

    def refuse_result(dest, value):
        nonlocal count
        if dest.parent == path.parent / 'runs':
            count += 1
            finished.append(value['record'])
            raise OSError('cannot write result')
        if not staged and 'outcome' in value:
            raise OSError('cannot stage result')
        return publish(dest, value)

    with monkeypatch.context() as patch:
        patch.setattr(analysis, '_publish', refuse_result)
        with pytest.raises((OSError, analysis.AnalysisError)):
            ws.run(capsule, 'lost-write')
    assert count == 1 and path.read_bytes() == before
    with monkeypatch.context() as patch:
        patch.setattr(analysis.interpreter, '_run', lambda *_: pytest.fail('replayed'))
        original, = finished
        assert original['status'] == 'succeeded' and len(original['steps']) == 3
        if staged:
            assert ws.run(capsule, 'lost-write') == original
            assert ws.result(capsule, original['run_id']) == original
        else:
            with pytest.raises(analysis.AnalysisError) as lost:
                ws.run(capsule, 'lost-write')
            assert lost.value.code == 'worker_interrupted'
    assert not list((ws.base / 'cache').iterdir())
    assert ws.run(capsule, 'retry')['status'] == 'succeeded'
    assert path.read_bytes() == before
