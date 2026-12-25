"""Placement of synthetic table runs through docs/protocol/capsule-run.md."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from operon import analysis, nodes
from operon.accounts import Accounts
from operon.analysis import AnalysisError
from operon.analysis_delegation import Inbox, Outbox
from operon.analysis_queue import LocalQueue, work_once
from operon.capsules import interpreter


@pytest.fixture
def local(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    queue = LocalQueue(accounts, accounts.create('alice')['account'])
    ws = queue.workspace
    example = analysis.discover()['example']
    revision = ws.save(json.dumps(example['graph']))['revision']
    capsule = ws.build(revision, json.dumps(example['inputs']))['capsule_id']
    return queue, ws, capsule


class Scheduler:
    """Simulate only Slurm. The real isolated worker must process every operator."""

    inventory = (
        'closed|other|down|idle|0/8/0/8|1000|1000|gpu:1\n'
        'draining|all|up|drain|0/8/0/8|1000|1000|gpu:1\n'
        'busy|all|up|mix|8/0/0/8|1000|1000|gpu:1\n'
        'unready|all|up|idle|0/8/0/8|1000|1000|gpu:1\n'
        'small|all|up|mix|4/4/0/8|1000|400|none\n'
        'roomy|batch*|up|idle|0/8/0/8|1000|950|none\n'
    )
    identity = 'roomy'
    inventory_error = False
    fail_at = None
    poll = None

    def __init__(self, monkeypatch):
        monkeypatch.delenv('SLURM_CONF', raising=False)
        self.config = {}
        self.probes = []
        self.steps = []
        self.snapshots = 0
        self.launch = subprocess.run
        monkeypatch.setattr(nodes, '_READY_CACHE', {})
        monkeypatch.setattr(nodes.shutil, 'which', lambda name: '/test/' + name)
        monkeypatch.setattr(subprocess, 'run', self.run)

    def run(self, argv, **kwargs):
        if argv[0] == '/test/sinfo':
            assert kwargs['env'] == self.config
            self.snapshots += 1
            return subprocess.CompletedProcess(argv, int(self.inventory_error), stdout=self.inventory)
        assert argv[0] == '/test/srun', 'unexpected local dispatch'
        assert '--immediate=2' in argv
        name = argv[argv.index('--nodelist') + 1]
        worker = argv[argv.index('--export=ALL') + 1:]
        if worker[0] == '/usr/bin/test':
            assert kwargs['env'] == self.config
            assert str(kwargs['cwd']) == worker[5]
            self.probes.append(name)
            assert worker[1:5] == ['-x', sys.executable, '-a', '-d']
            assert len(list(Path(worker[5]).iterdir())) == 3
            return subprocess.CompletedProcess(argv, int(name.startswith('unready')))
        assert argv[argv.index('--partition') + 1] == 'batch'
        assert worker[:5] == [sys.executable, '-I', '-B', '-S', '-c']
        directory = kwargs['env']['HOME']
        assert kwargs['env'] == {'HOME': directory, 'TMPDIR': directory, **self.config}
        assert worker[-2:] == [name, directory]
        overlong = interpreter.sys.platform == 'win32' and len(directory.encode('utf-16-le')) // 2 >= 259
        assert kwargs['cwd'] == (None if overlong else directory)
        self.steps.append(name)
        if self.poll:
            self.poll()
        if self.fail_at == len(self.steps):
            return subprocess.CompletedProcess(argv, 1, stderr=b'private scheduler diagnostics')
        kwargs['env']['SLURMD_NODENAME'] = self.identity
        return self.launch(worker, **kwargs)


def test_long_windows_process_path_preserves_worker_directory(tmp_path, monkeypatch, record_property):
    directory = tmp_path / ('a' * 100) / ('b' * 100) / ('c' * 60)
    directory.mkdir(parents=True)
    scheduler = Scheduler(monkeypatch)
    monkeypatch.setattr(interpreter, 'sys', SimpleNamespace(executable=sys.executable, platform='win32'))
    source = ('def run(inputs, params):\n'
              '    import os\n'
              '    return {"worker_directory": os.path.samefile(os.getcwd(), os.environ["HOME"])}\n')
    result = interpreter._run({'HOME': str(directory), 'TMPDIR': str(directory)}, ({}, source), {}, {},
                              node={'name': 'roomy', 'partition': 'batch'})
    assert scheduler.steps == ['roomy'] and result == {'worker_directory': True}
    record_property('launch', json.dumps(dict(native=sys.platform, worker_directory=result['worker_directory'],
                                              path_units=len(str(directory).encode('utf-16-le')) // 2)))


def test_slurm_config_follows_dispatch_into_private_run_directory(local, monkeypatch, tmp_path):
    queue, ws, capsule = local
    scheduler = Scheduler(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('SLURM_CONF', 'custom cluster.conf')
    monkeypatch.setenv('SINFO_PARTITION', 'ignored')
    monkeypatch.setenv('SLURM_JOB_ID', '123')
    scheduler.config = {'SLURM_CONF': str(tmp_path / 'custom cluster.conf')}
    run = queue.submit(capsule, 'custom')['run_id']
    assert work_once(queue.accounts)
    assert scheduler.probes == ['unready', 'roomy'] and scheduler.steps == ['roomy'] * 3
    assert ws.result(capsule, run)['status'] == 'succeeded'


def test_queue_pins_best_ready_node_and_never_redispatches(local, monkeypatch):
    queue, ws, capsule = local
    path = ws.capsules / capsule / 'plan.json'
    before = path.read_bytes()
    scheduler = Scheduler(monkeypatch)
    run = queue.submit(capsule, 'first')['run_id']
    assert not scheduler.snapshots
    samples = []
    scheduler.poll = lambda: samples.append(queue.status(run))
    assert work_once(queue.accounts)
    assert scheduler.probes == ['unready', 'roomy']
    assert scheduler.steps == ['roomy'] * 3
    assert [s['progress']['completed'] for s in samples] == [0, 1, 2]
    record = ws.result(capsule, run)
    receipt = nodes.placement_fields(record)
    assert receipt == {'compute_node': 'roomy', 'compute_node_selection': 'auto',
                       'compute_node_score': nodes.readiness_score(dict(
                           memory_mb=1000, memory_free_mb=950, cpus=8, cpus_idle=8, state='idle'))}
    assert all(nodes.placement_fields(s) == receipt for s in samples)
    final = {'capsule_id': capsule, 'run_id': run, 'state': 'succeeded', **receipt}
    assert queue.status(run) == queue.submit(capsule, 'first') == final
    assert queue.jobs() == {'jobs': [final]}
    assert not work_once(queue.accounts) and scheduler.snapshots == 1
    assert record['result']['groups'] and path.read_bytes() == before
    assert not list((ws.base / 'cache').iterdir())


def test_dispatch_probes_beyond_the_public_node_limit(local, monkeypatch, record_property):
    queue, ws, capsule = local
    scheduler = Scheduler(monkeypatch)
    unready = [f'unready{i:03}' for i in range(256)]
    scheduler.inventory = ''.join(f'{name}|all|up|idle|0/8/0/8|1000|1000|gpu:1\n' for name in unready) + (
        'small|batch|up|idle|0/8/0/8|1000|100|none\n'
        'roomy|batch|up|idle|0/8/0/8|1000|950|none\n')
    visible = nodes.snapshot(ws.data)['slurm']['nodes']
    assert [row['name'] for row in visible] == unready
    run = queue.submit(capsule, 'beyond-limit')['run_id']
    assert work_once(queue.accounts)
    receipt = queue.status(run)
    record_property('placement', json.dumps(dict(inventory=258, visible=len(visible), probes=len(scheduler.probes),
                                                 dispatched=scheduler.steps, receipt=receipt)))
    assert scheduler.probes == [*unready, 'roomy']
    assert scheduler.steps == ['roomy'] * 3
    assert receipt['state'] == 'succeeded' and receipt['compute_node'] == 'roomy'
    assert ws.result(capsule, run)['compute_node'] == 'roomy'


@pytest.mark.parametrize('case', ['unavailable', 'inventory', 'wrong_node', 'lost'])
def test_no_host_retry_on_dispatch_failure(local, monkeypatch, case):
    queue, ws, capsule = local
    scheduler = Scheduler(monkeypatch)
    if case == 'unavailable':
        scheduler.inventory = 'lost|all|up|idle*|0/8/0/8|1000|900|none\n'
    elif case == 'inventory':
        scheduler.inventory_error = True
    elif case == 'wrong_node':
        scheduler.identity = 'other'
    else:
        scheduler.fail_at = 2
    with pytest.raises(AnalysisError) as caught:
        ws.run(capsule, 'retry')
    assert caught.value.code == 'compute_node_unavailable'
    assert 'private' not in str(caught.value)
    run = caught.value.details['run_id']
    with pytest.raises(AnalysisError) as retry:
        ws.run(capsule, 'retry')
    assert retry.value.code == caught.value.code and retry.value.details == caught.value.details
    assert scheduler.snapshots == 1
    actual = analysis._read(ws.capsules / capsule / 'runs' / (run + '.json'))['record']
    assert actual['status'] == 'failed' and 'result' not in actual
    assert len(actual['steps']) == int(case == 'lost')
    assert scheduler.steps == ['roomy'] * {'wrong_node': 1, 'lost': 2}.get(case, 0)
    assert not list((ws.base / 'cache').iterdir())
    if case == 'lost':
        assert actual['checkpoint_count'] == 1
        scheduler.fail_at = None
        assert ws.run(capsule, resume_from=run)['reused_steps'] == 1
        assert scheduler.steps == ['roomy'] * 4


def test_delegated_progress_and_verified_result_match(local, monkeypatch, tmp_path):
    _, ws, capsule = local
    accounts = Accounts(tmp_path / 'b/data', tmp_path / 'b/secrets')
    accounts.create('worker')
    token = accounts.issue_remote_session('worker')['session_token']
    accounts.create('owner', 'owner')
    accounts.set_compute_grant('worker', 'root-b', granted=True, actor='owner')
    accounts.set_compute_limits('worker', 'root-b', actor='owner', binding=accounts.compute_binding('worker', 'root-b'),
                                limits=dict(max_plan_bytes=4194304, max_runs=4, max_running=1, step_budget=12))
    peer, out = Inbox(accounts, 'root-b', token), Outbox(ws)
    scheduler = Scheduler(monkeypatch)
    run = out.prepare(capsule, peer.target)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)['state'] == 'queued'
    assert not scheduler.snapshots
    samples = []
    scheduler.poll = lambda: samples.append(out._observe(request, peer.status(request)))
    status = peer.execute(request)
    assert status['state'] == 'succeeded' and status['compute_node'] == 'roomy'
    assert all(nodes.placement_fields(s) == nodes.placement_fields(status) for s in samples)
    assert analysis._read(out.directory / (run + '.progress'))['compute_node'] == 'roomy'
    reply = peer.fetch(request)
    for patch in ({'compute_node': 'other'}, {'compute_node_score': True}, {'compute_node': 'bad node'}):
        altered = deepcopy(reply)
        obj = altered['envelope']
        obj['record'].update(patch)
        obj['sha256'] = analysis._digest(obj['record'])
        with pytest.raises(AnalysisError) as exc:
            out.collect(run, peer.target, altered)
        assert exc.value.code == 'integrity_error'
    record = out.collect(run, peer.target, reply)
    assert ws.result(capsule, run) == record
    assert nodes.placement_fields(record) == nodes.placement_fields(status)
    assert scheduler.snapshots == 1 and scheduler.steps == ['roomy'] * 3


def test_failed_preparation_does_not_query_scheduler(local, monkeypatch):
    _, ws, capsule = local
    scheduler = Scheduler(monkeypatch)

    def fail(*args):
        raise ValueError('cannot assemble')

    monkeypatch.setattr(interpreter, '_prepare', fail)
    with pytest.raises(AnalysisError) as caught:
        ws.run(capsule)
    assert caught.value.code == 'environment_failed'
    assert not scheduler.snapshots and not scheduler.steps
