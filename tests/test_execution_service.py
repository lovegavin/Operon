"""Saved workflow inspection and archived child results in Studio."""

from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from operonsi.documents import CommandError
from src.web.models import Graph, SaveWorkflow
from src.web.parameters import export_bundle, import_bundle
from test_execution_resume_product import archived_job, KEY, LOCAL, PEER
from test_studio_capsule_history import _login, studio as authenticated_studio


@pytest.fixture
def studio(authenticated_studio):
    app = authenticated_studio.app.state.application
    local = app.service
    source = local.root / 'input.csv'
    source.write_text('a,b,c,d\n1,2,4,8\n2,5,7,3\n3,8,1,6\n7,2,9,4\n', encoding='utf-8')
    return SimpleNamespace(local=local, executions=app.executions, profile=PEER['profile_id'],
                           source=source, ssh=PEER)


def workflow(studio, *, environment=None):
    return Graph.model_validate({'name': 'Scientific execution integration', 'memory': {
        'enabled': True, 'auto_spill': True, 'budget_mb': 32, 'process_limit_mb': 512,
        'chunk_mb': .01, 'io_buffer_kb': 4},
        'runtime': {'execution': {'mode': 'manual', 'max_parallel_tasks': 2, **(environment or LOCAL)}},
        'nodes': [
            {'id': 'input', 'kind': 'source', 'position': {'x': 0, 'y': 0}, 'input_count': 0,
             'source': {'path': str(studio.source), 'location': LOCAL, 'dims': ['sample', 'feature'],
                        'labels': {'sample': 'auto', 'feature': 'builtin'}}},
            {'id': 'normalize', 'kind': 'operator', 'operator': 'normalize', 'position': {'x': 1, 'y': 0},
             'params': {'dim': 'sample', 'method': 'total', 'output': 'normalized'}},
            {'id': 'pca', 'kind': 'operator', 'operator': 'pca', 'position': {'x': 2, 'y': 0},
             'params': {'dim': 'feature', 'n_components': 2, 'output': 'pcs'}},
            {'id': 'describe', 'kind': 'operator', 'operator': 'describe', 'position': {'x': 3, 'y': 0}}],
        'edges': [{'id': f'e{i}', 'source': left, 'target': right} for i, (left, right) in enumerate(
            [('input', 'normalize'), ('normalize', 'pca'), ('pca', 'describe')])]})


@pytest.mark.parametrize('layout', ['local', 'server', 'mixed', 'remote_input'])
def test_legacy_graphs_never_start_or_stage_files(studio, monkeypatch, layout):
    graph = workflow(studio, environment=studio.ssh if layout == 'server' else None)
    if layout == 'mixed':
        graph.runtime['execution']['node_targets'] = {'pca': studio.ssh}
        graph.nodes[1].params['output'] = 'outputs'
    if layout == 'remote_input':
        from src.web.models import ExecutionTarget
        graph.nodes[0].source.location = ExecutionTarget.model_validate(studio.ssh)
    before = studio.source.read_bytes()
    guard = lambda *a, **kw: pytest.fail('contacted remote or launched a local job')
    monkeypatch.setattr(studio.local, 'launch', guard)
    monkeypatch.setattr(studio.local.remotes, 'call', guard)
    monkeypatch.setattr(studio.local.remotes, 'ensure', guard)
    for _ in range(2):
        with pytest.raises(CommandError) as exc:
            studio.executions.launch(graph)
        assert exc.value.status == 410 and exc.value.code == 'capsule_required'
    assert not studio.local.jobs and not studio.executions.history()
    assert studio.source.read_bytes() == before
    assert not (studio.local.directory / 'exchange').exists()


def test_saved_execution_and_parameters_are_independent_immutable_versions(studio):
    first = workflow(studio)
    first.name = 'Local document'
    first.memory['budget_mb'] = 16
    second = workflow(studio, environment=studio.ssh)
    second.name = 'Server document'
    second.memory['budget_mb'] = 64
    second.runtime['execution']['max_parallel_tasks'] = 3
    second.nodes[2].params['n_components'] = 3
    saved_a = studio.local.routes.save(SaveWorkflow(graph=first))
    saved_b = studio.local.routes.save(SaveWorkflow(graph=second))
    directory = studio.local.routes.directory
    paths_a = [directory/saved_a[key] for key in ('parameters_file', 'execution_file')]
    paths_b = [directory/saved_b[key] for key in ('parameters_file', 'execution_file')]
    before_a, before_b = [p.read_bytes() for p in paths_a], [p.read_bytes() for p in paths_b]
    persisted = json.loads((directory/(saved_b['id']+'.json')).read_text(encoding='utf-8'))
    assert 'memory' not in persisted['graph']
    assert 'execution' not in persisted['graph'].get('runtime', {})
    config = json.loads(paths_b[1].read_text(encoding='utf-8'))
    assert config['memory']['budget_mb'] == 64 and config['execution']['profile_id'] == studio.profile
    loaded = Graph.model_validate(deepcopy(saved_b['graph']))
    loaded.memory['budget_mb'] = 48
    loaded.runtime['execution']['max_parallel_tasks'] = 1
    loaded.nodes[2].params['n_components'] = 1
    newer = studio.local.routes.save(SaveWorkflow(id=saved_b['id'], expected_version=1, graph=loaded))
    assert newer['parameters_file'] != saved_b['parameters_file']
    assert newer['execution_file'] != saved_b['execution_file']
    assert [p.read_bytes() for p in paths_a] == before_a
    assert [p.read_bytes() for p in paths_b] == before_b
    original_a = Graph.model_validate(studio.local.routes.get(saved_a['id'])['graph'])
    assert original_a.memory['budget_mb'] == 16 and original_a.nodes[2].params['n_components'] == 2
    assert original_a.runtime['execution']['kind'] == 'local'
    restored = import_bundle(export_bundle(Graph.model_validate(saved_b['graph'])))
    assert restored.memory['budget_mb'] == 64 and restored.nodes[2].params['n_components'] == 3
    assert restored.runtime['execution']['max_parallel_tasks'] == 3
    assert restored.runtime['execution']['profile_id'] == studio.profile


def test_cancel_archived_parent_closes_event_stream_and_cannot_restart(authenticated_studio):
    client = authenticated_studio
    service = client.app.state.service
    header = _login(client, "owner")
    record = archived_job(service.directory, "queued")
    before = record.read_bytes()
    url = "/api/jobs/" + KEY
    assert client.post(url + "/cancel", json={}).status_code in (401, 403)
    assert client.get(url, headers=header).json()["status"] == "queued"
    assert record.read_bytes() == before
    cancelled = client.post(url + "/cancel", json={}, headers=header).json()
    assert cancelled["status"] == "cancelled" and cancelled["logs_complete"]
    assert not service.jobs
    saved = record.read_bytes()
    with client.stream("GET", url + "/events", headers=header) as events:
        assert events.status_code == 200
        payloads = [json.loads(line[6:]) for line in events.iter_lines() if line.startswith("data: ")]
    assert payloads[-1]["done"] and payloads[-1]["job"]["status"] == "cancelled"
    assert payloads[-1]["events"][-1]["event"] == "execution_cancelled"
    assert client.post(url + "/cancel", json={}, headers=header).json() == cancelled
    assert record.read_bytes() == saved


def test_saved_reports_and_explicit_download_choose_the_correct_host(studio, monkeypatch):
    calls = []
    children = [{"unit_id": "stage_" + str(i), "target": target, "id": "same", "status": "complete"}
                for i, target in enumerate((LOCAL, PEER), 1)]
    record = archived_job(studio.local.directory, "complete", children=children)
    for child in children:
        folder = record.parent / child["unit_id"]
        folder.mkdir()
        result = {"summary": {"steps": [{"name": child["unit_id"]}]},
                  "report": {"artifacts": [{"artifact_id": "outputs"}]}}
        (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")

    def fetch(profile, job, kind, **fields):
        calls.append((profile, job, kind, fields))
        return "explicit"

    monkeypatch.setattr(studio.local.remotes, "fetch_output", fetch)
    monkeypatch.setattr(studio.local, "export_file", lambda key, index: (key, index))
    current = studio.executions
    assert current.details(KEY)["summary"]["n_steps"] == 2
    assert current.export_file(KEY, 0) == ("same", 0)
    assert not calls
    assert current.export_file(KEY, 1) == "explicit"
    assert current.artifact(KEY, "stage_2-outputs")[0] == "explicit"
    assert current.result_file(KEY, "stages/1/report.txt") == "explicit"
    assert calls == [(studio.profile, "same", "export", {"index": 0}),
                     (studio.profile, "same", "artifact", {"artifact_id": "outputs"}),
                     (studio.profile, "same", "result", {"path": "report.txt"})]
