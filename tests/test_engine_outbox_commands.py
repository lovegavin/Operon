"""Outbox command handling: no dead 'dispatch' rows, unknown commands are retired."""
import sqlite3

from operonsi.engine.contracts import PoolSpec
from operonsi.engine.coordinator import Coordinator
from operonsi.engine.executor import ExecutionResult
from operonsi.engine.state import StateStore


class InstantExecutor:
    capability = 'fake'
    resizable = False

    def launch(self, context):
        return ExecutionResult(state='running')

    def poll(self, context):
        return ExecutionResult(state='succeeded', exit_code=0)

    def cancel(self, context, *, timeout=10.0):
        return ExecutionResult(state='cancelled')

    def reconcile(self, context):
        return ExecutionResult(state='running')


def ready_pool(tmp_path):
    store = StateStore(tmp_path / 'state.sqlite3')
    spec = PoolSpec('pool-outbox', 'tester', 'host', 64 * 1024 * 1024, 1024 * 1024, 4)
    store.ensure_pool(spec)
    store.register_workspace('ws', 'pool-outbox', str(tmp_path), 'tester')
    executor = InstantExecutor()
    coordinator = Coordinator(store, spec, executor, workspace_id='ws', principal='tester', root=tmp_path)
    coordinator.claim()
    return store, coordinator


def one_unit():
    return [{'unit_id': 'a', 'node_ids': ['a'], 'depends_on': [],
             'requirement': {'managed_budget_bytes': 1024, 'process_reservation_bytes': 2048,
                             'cpu_threads': 1}}]


def test_submission_does_not_enqueue_a_dispatch_command(tmp_path):
    store, coordinator = ready_pool(tmp_path)
    coordinator.submit(key='k1', digest='d1', graph={}, parameters={}, execution={}, units=one_unit())
    rows = store.connection.execute('SELECT command, COUNT(*) FROM outbox GROUP BY command').fetchall()
    assert rows == [], rows
    assert store.pending_outbox(limit=100) == []


def test_unknown_outbox_command_is_acknowledged_once(tmp_path):
    store, coordinator = ready_pool(tmp_path)
    store.add_outbox(outbox_id='future:1', command='future_command', run_id='run-x',
                     payload={'hello': 'world'})
    coordinator.run_once()
    row = store.connection.execute('SELECT state, attempts FROM outbox WHERE id=?', ('future:1',)).fetchone()
    assert row[0] == 'acked', row
    diagnostics = [item for item in coordinator.diagnostics if item['kind'] == 'outbox_unsupported_command']
    assert diagnostics and diagnostics[-1]['command'] == 'future_command', coordinator.diagnostics
    coordinator.run_once()
    assert [item for item in coordinator.diagnostics if item['kind'] == 'outbox_unsupported_command'] == diagnostics


def test_legacy_dispatch_rows_do_not_block_the_loop(tmp_path):
    store, coordinator = ready_pool(tmp_path)
    # Simulate a database written by an older build that still enqueued 'dispatch'.
    with sqlite3.connect(tmp_path / 'state.sqlite3') as connection:
        connection.execute(
            'INSERT OR IGNORE INTO outbox(id, attempt_id, run_id, command, payload_json, state, created_at, updated_at) '
            "VALUES('dispatch:run-legacy', NULL, 'run-legacy', 'dispatch', '{}', 'pending', 'x', 'x')")
    coordinator.run_once()
    row = store.connection.execute('SELECT state FROM outbox WHERE id=?', ('dispatch:run-legacy',)).fetchone()
    assert row[0] == 'acked', row
