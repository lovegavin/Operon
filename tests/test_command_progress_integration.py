"""Executor callback integration: actual build/run observations reach the durable task."""

from operon import command_tasks, run_service


def _watch(tmp_path, monkeypatch, kind):
    task = command_tasks.create(tmp_path, command="test", kind=kind, account="alice")
    command_tasks.update(tmp_path, task["task_id"], state="running")
    monkeypatch.setenv("OPERON_COMMAND_TASK_ID", task["task_id"])
    return task["task_id"]


def test_real_run_observations_update_durable_task(tmp_path, monkeypatch):
    from test_run_service import _env, _capsule, _plan

    env = _env(tmp_path)
    capsule_id = _capsule(tmp_path, env)
    task_id = _watch(env["data"], monkeypatch, "run")
    events = []
    record = run_service.start(
        env["data"], capsule_id, asset_plan=_plan(env), actor="alice",
        on_progress=lambda event: events.append(event),
    )
    assert record["status"] == "succeeded"
    assert [e["phase"] for e in events] == ["run_start", "run_step_start", "run_step_done", "run_done"]
    # The bridge callback is exactly the callback installed by root_cli.
    for event in events:
        command_tasks.progress_from_environment(env["data"], event)
    document = command_tasks.read(env["data"], task_id)
    assert [(s["key"], s["status"]) for s in document["steps"]] == [
        ("run:prepare", "succeeded"), ("run:1", "succeeded")
    ]
    assert document["steps"][1]["label"] == "执行步骤 1/1 · align"
    assert document["steps"][1]["detail"] == "产物 0 项"


def test_real_build_observations_close_each_phase(tmp_path, monkeypatch):
    from test_run_service import _env, LIBRARY, VERSION, OPERATOR, SLOT_NAME
    from operon.capsules import build as capsule_build
    from operon.graphs import store as graph_store
    env = _env(tmp_path)
    task_id = _watch(env["data"], monkeypatch, "capsule.build")
    graph = {
        "graph_id": "align-graph", "name": "Align", "nodes": [{
            "id": "align", "operator": {"library": {"name": LIBRARY, "version": VERSION}, "operator": OPERATOR},
            "params": {"limit": 3},
        }], "edges": [],
    }
    graph_store.save_graph(env["data"], graph, created_by="alice")
    declaration = {
        "title": "Align rows", "entry": "operators.align:run",
        "params_schema": {"type": "object", "properties": {"limit": {"type": "integer"}}},
        "outputs": [{"name": "rows", "media_type": "text/plain"}], "artifacts": [],
        "runtime": {"slot": {"name": SLOT_NAME, "protocol": 1}},
    }
    capsule_build.build_capsule(
        env["data"], "align-graph", created_by="alice",
        resolver=lambda *_: declaration,
        on_progress=lambda event: command_tasks.progress_from_environment(env["data"], event),
    )
    document = command_tasks.read(env["data"], task_id)
    assert [(s["key"], s["status"]) for s in document["steps"]] == [
        ("build:graph", "succeeded"), ("build:1", "succeeded"), ("build:store", "succeeded")
    ]
    assert raw_keys(document) == ["build:graph", "build:1", "build:store"]


def raw_keys(document):
    return [step["key"] for step in document["steps"]]
